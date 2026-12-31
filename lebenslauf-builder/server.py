#!/usr/bin/env python3
"""Lebenslauf-Builder: Auslieferung der App, Sync (/api/cv) und PDF-Erzeugung (/api/pdf)."""
import base64
import binascii
import hashlib
import json
import os
import re
import shutil
import threading
import time
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import ai
import jobs
from auto import gaps as auto_gaps
from auto import keystore as auto_keys
from auto import send as auto_send
from auto import settings as auto_settings
from auto import tailor as auto_tailor
from auto.db import Database
from auto.db import now as auto_now

APP = Path(__file__).resolve().parent
DATA = Path(os.environ.get("DATA_DIR", APP / "data"))
PORT = int(os.environ.get("PORT", "8080"))
MAX_BODY = 5 * 1024 * 1024
KEEP_BACKUPS = 7
CV_FILE = DATA / "cv.json"
HTML = "text/html; charset=utf-8"
STATIC = {
    "/": ("index.html", HTML),
    "/index.html": ("index.html", HTML),
    "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
    "/icon.svg": ("icon.svg", "image/svg+xml"),
}


_AUTO_LOCK = threading.Lock()
_EMB_LOCK = threading.Lock()         # eigenes Schloss: der erste Modell-Download dauert Minuten und darf sonst nichts blockieren
_SEARCH_LOCK = threading.Lock()      # vom Klick bis zum Ende des Suchlaufs
_CV_LOCK = threading.Lock()
_AUTO: dict = {}


def auto_db() -> Database:
    """Automatisierung: eine Datenbank pro Prozess, beim ersten Zugriff angelegt."""
    with _AUTO_LOCK:
        if "db" not in _AUTO:
            _AUTO["db"] = Database(DATA / "auto.db")
        return _AUTO["db"]


def auto_keystore() -> auto_keys.Keystore:
    return auto_keys.Keystore(DATA / "secrets.json")


def auto_available() -> bool:
    try:
        import anthropic  # noqa: F401
        return True
    except ImportError:
        return False


def auto_embedder(model: str):
    """Embedding-Modell einmal pro Prozess laden. AUTO_EMBEDDER=hash nur für Tests (ohne Modell-Download)."""
    with _EMB_LOCK:
        cache = _AUTO.setdefault("emb", {})
        if model not in cache:
            from auto import embed
            cache[model] = embed.HashEmbedder() if os.environ.get("AUTO_EMBEDDER") == "hash" \
                else embed.FastEmbedder(model, DATA / "models")
        return cache[model]


def start_search() -> int | None:
    """Suchlauf im Hintergrund. Gibt die Nummer des Laufs zurück, None, wenn schon einer läuft."""
    from auto import pipeline

    if not _SEARCH_LOCK.acquire(blocking=False):
        return None
    try:
        db = auto_db()
        cfg = auto_settings.load(db)
        run_id = pipeline.start_run(db)      # sofort sichtbar, auch während das Modell noch lädt
    except BaseException:
        _SEARCH_LOCK.release()
        raise

    def search() -> bool:
        try:
            try:
                emb = auto_embedder(cfg["embedding_model"])
            except Exception as e:  # noqa: BLE001  Modell fehlt/Download gescheitert: als fehlgeschlagener Lauf sichtbar
                pipeline.fail_run(db, run_id, f"Embedding-Modell: {type(e).__name__}: {e}")
                return False
            try:
                pipeline.run_search(db, cfg, emb, keys=auto_keystore(), run_id=run_id)
            except pipeline.RunBusy as e:
                pipeline.fail_run(db, run_id, str(e))
                return False
            except Exception as e:  # noqa: BLE001  steht bereits als fehlgeschlagener Lauf in der Datenbank
                print("Suchlauf fehlgeschlagen:", type(e).__name__, flush=True)
                return False
            return True
        finally:
            _SEARCH_LOCK.release()

    def work():
        if not search():
            return
        start_checks()                       # neue relevante Stellen gleich verifizieren
        try:
            from auto import audit
            audit.run(db, auto_settings.load(db), auto_keystore())     # Prüflauf nur per Code (kostenlos)
        except Exception as e:  # noqa: BLE001
            print("Prüflauf fehlgeschlagen:", type(e).__name__, flush=True)

    threading.Thread(target=work, daemon=True, name="auto-search").start()
    return run_id


BATCH_POLL_S = float(os.environ.get("AUTO_BATCH_POLL", "60"))
SCHEDULE_TICK_S = float(os.environ.get("AUTO_SCHEDULE_TICK", "60"))


def start_scheduler() -> None:
    """Zeitplan: startet die Suche, wenn die letzte länger als „schedule_hours“ her ist (0 = nur manuell)."""
    from auto import audit

    def loop():
        while True:
            try:
                db = auto_db()
                if audit.schedule_due(db, auto_settings.load(db)):
                    start_search()
            except Exception as e:  # noqa: BLE001  Zeitplan darf den Server nie stoppen
                print("Zeitplan:", type(e).__name__, flush=True)
            time.sleep(SCHEDULE_TICK_S)

    threading.Thread(target=loop, daemon=True, name="auto-schedule").start()


def load_cv() -> dict | None:
    try:
        return json.loads(CV_FILE.read_text(encoding="utf-8")) if CV_FILE.exists() else None
    except (OSError, ValueError):
        return None


def start_checks() -> None:
    """Prüflauf (Verifizierung + Extraktion) im Hintergrund. Solange Batches offen sind, wird regelmäßig
    nachgesehen. Läuft schon einer, wird er nur geweckt."""
    from auto import checks

    with _AUTO_LOCK:
        t = _AUTO.get("checker")
        if t and t.is_alive():
            _AUTO["wake"].set()
            return
        wake = _AUTO["wake"] = threading.Event()

        def work():
            db = auto_db()
            try:
                while True:
                    wake.clear()
                    try:
                        checks.run_checks(db, auto_settings.load(db), auto_keystore(), load_cv())
                    except checks.ChecksBusy:
                        pass
                    with _AUTO_LOCK:
                        if not wake.is_set() and not db.one("SELECT 1 FROM batches WHERE status = 'pending'"):
                            _AUTO.pop("checker", None)
                            return
                    wake.wait(BATCH_POLL_S)
            except Exception as e:  # noqa: BLE001  steht unter checks_last
                print("Prüflauf fehlgeschlagen:", type(e).__name__, flush=True)
                with _AUTO_LOCK:
                    _AUTO.pop("checker", None)

        _AUTO["checker"] = threading.Thread(target=work, daemon=True, name="auto-checks")
        _AUTO["checker"].start()


JOB_FIELDS = ("id", "source", "url", "title", "company", "location", "remote", "salary_min", "salary_max",
              "posted_at", "found_at", "status", "filter_reason", "score")


def list_jobs(db: Database, query: str) -> dict:
    q = parse_qs(query)
    status = (q.get("status") or ["active"])[0]
    if status not in ("all", "active", "new", "filtered", "scored", "verified", "rejected", "extracted", "ready", "applied", "archived"):
        raise ValueError("status")
    limit = min(max(int((q.get("limit") or ["100"])[0]), 1), 500)
    if status == "all":
        where, params = "", ()
    elif status == "active":                 # bewertet und nicht verworfen
        where, params = "WHERE j.status IN ('scored', 'verified', 'extracted', 'ready')", ()
    else:
        where, params = "WHERE j.status = ?", (status,)
    rows = db.all(f"""SELECT j.*, f.vote, cv.result AS verify, ce.result AS extract FROM jobs j
                      LEFT JOIN feedback f ON f.job_id = j.id
                      LEFT JOIN job_checks cv ON cv.job_id = j.id AND cv.kind = 'verify'
                      LEFT JOIN job_checks ce ON ce.job_id = j.id AND ce.kind = 'extract' {where}
                      ORDER BY j.score IS NULL, j.score DESC, j.found_at DESC LIMIT ?""", (*params, limit))
    items = [{**{k: r[k] for k in JOB_FIELDS}, "remote": None if r["remote"] is None else bool(r["remote"]),
              "vote": r["vote"] or 0, "verify": json.loads(r["verify"]) if r["verify"] else None,
              "extract": json.loads(r["extract"]) if r["extract"] else None} for r in rows]
    return {"items": items, "threshold": auto_settings.load(db)["relevance_threshold"]}


def review_with_applications(db: Database) -> dict:
    from auto import checks

    r = auto_gaps.review(db, checks.cv_to_text(load_cv()))
    for j in r["jobs"]:
        j["application"] = auto_tailor.application(db, j["id"])
    r["testMail"] = auto_send.test_info(auto_settings.load(db))
    return r


def application_cv(db: Database, app_id: int) -> dict | None:
    """Angepasste Version, sonst der gespeicherte Lebenslauf (Freigabe nur mit Anschreiben)."""
    try:
        return auto_tailor.version_cv(db, app_id)
    except LookupError:
        return load_cv()


def send_application(db: Database, app_id: int, how: str) -> dict:
    test = None
    if how == "send":
        test = auto_send.send_email(db, auto_settings.load(db), auto_keystore(), app_id, lambda i: application_cv(db, i), render_application_pdf)
    else:
        auto_send.mark_manual(db, app_id)
    app = auto_tailor.application(db, db.one("SELECT job_id FROM applications WHERE id = ?", (app_id,))["job_id"])
    return {**app, "testMail": test} if test else app


def update_application(db: Database, app_id: int, body: dict) -> dict:
    app = auto_tailor.update(db, app_id, body)
    if body.get("status") != "approved":
        return app
    auto_send.auto_send(db, auto_settings.load(db), auto_keystore(), app_id, lambda i: application_cv(db, i), render_application_pdf)
    return auto_tailor.application(db, app["jobId"])


RESTORABLE = ("new", "filtered", "scored", "verified", "rejected", "extracted", "ready")


def archive_job(db: Database, job_id: int, body: dict) -> dict:
    """Stelle aus Feed/Review-Queue nehmen (Verwerfen) oder mit dem vorherigen Status zurückholen (Rückgängig)."""
    status = body.get("status")
    if status != "archived" and status not in RESTORABLE:
        raise ValueError("status")
    with db.transaction():
        job = db.one("SELECT status FROM jobs WHERE id = ?", (job_id,))
        if not job:
            raise LookupError
        if status == "archived":
            if job["status"] == "applied":
                raise auto_send.SendError("Diese Bewerbung ist schon versendet. Den Stand änderst du unter „Bewerbungen“.")
            db.execute("UPDATE applications SET status = 'draft', approved_at = NULL, updated_at = ? WHERE job_id = ? AND status = 'approved'",
                       (auto_now(), job_id))
        elif job["status"] != "archived":
            raise auto_send.SendError("Diese Stelle ist nicht verworfen.")
        db.execute("UPDATE jobs SET status = ? WHERE id = ?", (status, job_id))
        db.log_event("job_archived" if status == "archived" else "job_restored", job_id=job_id)
    return {"ok": True, "previous": job["status"]}


def latest_run(db: Database) -> dict | None:
    r = db.one("SELECT * FROM runs ORDER BY id DESC LIMIT 1")
    if not r:
        return None
    return {"id": r["id"], "startedAt": r["started_at"], "finishedAt": r["finished_at"], "status": r["status"],
            "counts": json.loads(r["counts"]), "error": r["error"]}


def usage_summary(db: Database) -> dict:
    rows = db.all("""SELECT step, COUNT(*) AS calls, SUM(cost_usd) AS cost, SUM(1 - ok) AS failed,
                     SUM(input_tokens + cache_write_tokens + cache_read_tokens) AS tokens_in, SUM(output_tokens) AS tokens_out
                     FROM llm_calls GROUP BY step ORDER BY step""")
    steps = {r["step"]: {"calls": r["calls"], "costUsd": round(r["cost"] or 0, 6), "failed": r["failed"],
                         "tokensIn": r["tokens_in"] or 0, "tokensOut": r["tokens_out"] or 0} for r in rows}
    return {"steps": steps, "totalUsd": round(sum(v["costUsd"] for v in steps.values()), 6)}


def render_pdf(cv: dict, fit: bool = False, letter: bool = False) -> bytes:
    """Rendert den Lebenslauf mit Chromium als A4-PDF (echter Text, ATS-tauglich).
    fit: angepasste Bewerbungs-Versionen möglichst auf 1 Seite bringen, wie „Auf 1 Seite einpassen“
    (nur bis zur lesbaren Mindestgröße FIT_MIN; passt es nicht, bleibt das Layout unverändert).
    letter: statt des Lebenslaufs das Anschreiben (cv["letter"]) rendern."""
    from playwright.sync_api import sync_playwright

    with jobs.BROWSER_LOCK, sync_playwright() as p:
        browser = p.chromium.launch(args=["--no-sandbox", "--disable-dev-shm-usage"])
        try:
            page = browser.new_page()
            page.goto((APP / "index.html").as_uri(), wait_until="domcontentloaded")
            page.evaluate("([cv, doc]) => { docView = doc; CV = normalizeCV(cv); renderCV(); }", [cv, "letter" if letter else "cv"])   # fehlende Felder (alte Stände) mit Standardwerten
            try:
                page.wait_for_function("document.fonts.status === 'loaded'", timeout=5000)
            except Exception:
                pass
            if letter:                               # Schriften geladen: neu messen und einpassen
                page.evaluate("renderCV()")
            elif fit:                                # erst nach dem Laden der Schriften messen
                page.evaluate("() => { renderCV(); if (pageCount() > 1) fitOnePage(); }")
            page.emulate_media(media="print")
            return page.pdf(format="A4", print_background=True, prefer_css_page_size=True)   # Ränder aus @page (Folgeseiten)
        finally:
            browser.close()


def render_application_pdf(cv: dict) -> bytes:
    return render_pdf(cv, fit=True)


class CvConflict(Exception):
    """Auf dem Server liegt ein anderer Stand als der, von dem der Browser ausgegangen ist."""


def cv_rev() -> str:
    """Kennung des gespeicherten Stands ("" = noch keiner)."""
    return hashlib.sha256(CV_FILE.read_bytes()).hexdigest()[:16] if CV_FILE.exists() else ""


def save_cv(cv: dict, expected: str | None = None) -> str:
    """Speichert den Lebenslauf. expected: Kennung des Stands, der überschrieben werden darf (None = ohne Prüfung)."""
    with _CV_LOCK:
        if expected is not None and cv_rev() not in ("", expected):
            raise CvConflict
        _write_cv(cv)
        return cv_rev()


def _write_cv(cv: dict) -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    if CV_FILE.exists():  # erste Änderung des Tages sichert den Stand davor
        daily = DATA / f"cv-{date.today():%Y%m%d}.json.bak"
        if not daily.exists():
            shutil.copy2(CV_FILE, daily)
            for old in sorted(DATA.glob("cv-*.json.bak"))[:-KEEP_BACKUPS]:
                old.unlink()
    tmp = CV_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(cv, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, CV_FILE)


class Handler(BaseHTTPRequestHandler):
    server_version = "LebenslaufBuilder"

    def log_message(self, fmt, *args):
        print(self.address_string(), fmt % args, flush=True)

    def _send(self, code, body=b"", ctype="application/json", extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code, obj):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"))

    def _read_cv(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0:
            raise ValueError("leerer Body")
        if n > MAX_BODY:
            raise OverflowError("zu groß")
        data = json.loads(self.rfile.read(n))
        if not isinstance(data, dict) or not isinstance(data.get("personal"), dict) \
                or not isinstance(data.get("experience"), list):
            raise ValueError("kein Lebenslauf-Format")
        return data

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/healthz":
            return self._send(200, b"ok", "text/plain")
        if path == "/api/status":
            cfg = ai.server_cfg()
            return self._json(200, {"ai": bool(cfg), "model": cfg["model"] if cfg else None, "byok": True,
                                    "providers": {k: {"label": v["label"], "model": v["model"]} for k, v in ai.PROVIDERS.items()},
                                    "allowLocal": ai.allow_local(), "auto": auto_available()})
        if path == "/api/auto/settings":
            return self._auto(lambda: {"settings": auto_settings.load(auto_db()), "keys": auto_keystore().masked()})
        if path == "/api/auto/usage":
            return self._auto(lambda: usage_summary(auto_db()))
        if path == "/api/auto/jobs":
            return self._auto(lambda: list_jobs(auto_db(), urlsplit(self.path).query))
        if path == "/api/auto/checks":
            from auto import checks
            return self._auto(lambda: checks.status(auto_db()))
        if path == "/api/auto/review":
            return self._auto(lambda: review_with_applications(auto_db()))
        m = re.fullmatch(r"/api/auto/applications/(\d{1,12})/cv", path)
        if m:
            return self._auto(lambda: auto_tailor.version_cv(auto_db(), int(m.group(1))))
        if path == "/api/auto/dashboard":
            def dash():
                from auto import audit
                db = auto_db()
                return audit.dashboard(db, auto_settings.load(db))
            return self._auto(dash)
        if path == "/api/auto/applications":
            return self._auto(lambda: auto_send.tracker(auto_db(), auto_settings.load(auto_db())))
        if path == "/api/auto/skills":
            return self._auto(lambda: {"skills": auto_gaps.list_skills(auto_db())})
        if path == "/api/auto/runs/latest":
            return self._auto(lambda: {"run": latest_run(auto_db())})
        if path == "/api/cv":
            if CV_FILE.exists():
                raw = CV_FILE.read_bytes()
                return self._send(200, raw, extra={"X-CV-Rev": hashlib.sha256(raw).hexdigest()[:16]})
            return self._json(404, {"error": "kein Stand gespeichert"})
        entry = STATIC.get(path)
        if not entry:
            return self._json(404, {"error": "nicht gefunden"})
        self._send(200, (APP / entry[0]).read_bytes(), entry[1])

    def _api_write(self, handler):
        try:
            handler(self._read_cv())
        except OverflowError:
            self._json(413, {"error": "Anfrage zu groß"})
        except (ValueError, json.JSONDecodeError) as e:
            self._json(400, {"error": str(e)})
        except Exception as e:  # noqa: BLE001  Details (Pfade, Chromium-Ausgabe) nur ins Protokoll
            print("Fehler:", type(e).__name__, str(e)[:500], flush=True)
            self._json(500, {"error": f"Fehler: {type(e).__name__}"})

    def _auto(self, fn):
        """Automatisierungs-Endpunkte: einheitliche Fehlerbehandlung, Keys nie im Klartext in Antworten."""
        try:
            self._json(200, fn())
        except OverflowError:
            self._json(413, {"error": "Anfrage zu groß.", "code": "too_large"})
        except (auto_settings.SettingsError, auto_keys.KeystoreError, auto_gaps.GapError, auto_tailor.TailorError,
                auto_send.SendError) as e:
            self._json(400, {"error": str(e), "code": "invalid"})
        except LookupError:
            self._json(404, {"error": "Nicht gefunden.", "code": "not_found"})
        except (ValueError, json.JSONDecodeError):
            self._json(400, {"error": "Ungültige Anfrage.", "code": "bad_request"})
        except Exception as e:  # noqa: BLE001
            self._json(500, {"error": f"Fehler: {type(e).__name__}", "code": "server_error"})

    def _feedback(self, job_id):
        from auto import pipeline

        try:
            vote = self._auto_body(1000).get("vote")
            if isinstance(vote, bool) or vote not in (-1, 0, 1):
                return self._json(400, {"error": "vote: -1, 0 oder 1.", "code": "bad_request"})
            db = auto_db()
            cfg = auto_settings.load(db)
            pipeline.set_feedback(db, auto_embedder(cfg["embedding_model"]), cfg["profile"], job_id, vote)
            self._json(200, {"ok": True})
        except LookupError:
            self._json(404, {"error": "Stelle nicht gefunden.", "code": "not_found"})
        except (ValueError, json.JSONDecodeError):
            self._json(400, {"error": "Ungültige Anfrage.", "code": "bad_request"})
        except Exception as e:  # noqa: BLE001
            self._json(500, {"error": f"Fehler: {type(e).__name__}", "code": "server_error"})

    def _auto_body(self, limit=100_000):
        if (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/json":
            raise ValueError("JSON erwartet")
        return self._read_json(limit)

    def do_PUT(self):
        route = self.path.split("?", 1)[0]
        if route == "/api/auto/settings":
            def save():
                from auto import pipeline
                db = auto_db()
                cfg = auto_settings.save(db, self._auto_body())
                return {"settings": cfg, "refilter": pipeline.refilter(db, cfg["profile"])}
            return self._auto(save)
        if route == "/api/auto/keys":
            return self._auto(lambda: {"keys": auto_keystore().update(self._auto_body(10_000))})
        m = re.fullmatch(r"/api/auto/jobs/(\d{1,12})/feedback", route)
        if m:
            return self._feedback(int(m.group(1)))
        m = re.fullmatch(r"/api/auto/jobs/(\d{1,12})/status", route)
        if m:
            return self._auto(lambda: archive_job(auto_db(), int(m.group(1)), self._auto_body(1000)))
        m = re.fullmatch(r"/api/auto/questions/(\d{1,12})", route)
        if m:
            def ans():
                b = self._auto_body(2000)
                return auto_gaps.answer(auto_db(), int(m.group(1)), b.get("answer"), b.get("evidence", ""))
            return self._auto(ans)
        m = re.fullmatch(r"/api/auto/applications/(\d{1,12})", route)
        if m:
            return self._auto(lambda: update_application(auto_db(), int(m.group(1)), self._auto_body(10_000)))
        m = re.fullmatch(r"/api/auto/applications/(\d{1,12})/stage", route)
        if m:
            return self._auto(lambda: auto_send.set_stage(auto_db(), int(m.group(1)), self._auto_body(1000).get("status"))
                              or {"ok": True})
        if route == "/api/auto/skills":
            def add():
                b = self._auto_body(2000)
                if not all(isinstance(b.get(k, ""), str) for k in ("name", "status", "evidence")):
                    raise ValueError("Text erwartet")
                sid = auto_gaps.upsert_skill(auto_db(), b.get("name", ""), b.get("status", ""), b.get("evidence", ""), "manuell")
                return {"id": sid, "skills": auto_gaps.list_skills(auto_db())}
            return self._auto(add)
        if route != "/api/cv":
            return self._json(404, {"error": "nicht gefunden"})
        def store(cv):
            try:
                self._json(200, {"ok": True, "rev": save_cv(cv, self.headers.get("X-CV-Rev"))})
            except CvConflict:
                self._json(409, {"error": "Auf dem Server liegt ein neuerer Stand.", "code": "conflict"})
        self._api_write(store)

    def do_DELETE(self):
        m = re.fullmatch(r"/api/auto/skills/(\d{1,12})", self.path.split("?", 1)[0])
        if not m:
            return self._json(404, {"error": "nicht gefunden"})
        def delete():
            if not auto_db().execute("DELETE FROM skills WHERE id = ?", (int(m.group(1)),)).rowcount:
                raise LookupError
            return {"skills": auto_gaps.list_skills(auto_db())}
        self._auto(delete)

    def _job(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if n <= 0:
                return self._json(400, {"error": "Leere Anfrage.", "code": "bad_request"})
            if n > 200_000:
                return self._json(413, {"error": "Der Text ist zu lang.", "code": "too_large"})
            data = json.loads(self.rfile.read(n))
            url, text = data.get("url"), data.get("text")
            if not isinstance(data, dict) or not isinstance(url, (str, type(None))) or not isinstance(text, (str, type(None))):
                return self._json(400, {"error": "Ungültige Anfrage.", "code": "bad_request"})
            if text and len(text) > 30_000:
                return self._json(413, {"error": "Der Text ist zu lang (max. 30.000 Zeichen).", "code": "too_large"})
            cfg = ai.resolve(self.headers)
            if not jobs.rate_ok():
                return self._json(429, {"error": "Zu viele Analysen. Bitte kurz warten.", "code": "rate_limit"})
            prev = data.get("prev") if isinstance(data.get("prev"), dict) else None
            self._json(200, jobs.analyze(url=url, text=text, cfg=cfg, prev=prev))
        except ai.ConfigError as e:
            self._json(400, {"error": str(e), "code": "ai_config"})
        except jobs.JobError as e:
            self._json(e.status, {"error": e.message, "code": e.code, "hint": e.hint})
        except (ValueError, AttributeError):
            self._json(400, {"error": "Ungültige Anfrage.", "code": "bad_request"})
        except Exception as e:  # noqa: BLE001
            self._json(500, {"error": f"Fehler bei der Analyse: {type(e).__name__}", "code": "server_error"})

    def _match(self):
        try:
            data = self._read_json(100_000)
            if not isinstance(data.get("cv"), str) or not isinstance(data.get("requirements"), list):
                return self._json(400, {"error": "Ungültige Anfrage.", "code": "bad_request"})
            cfg = ai.resolve(self.headers)
            if not cfg:
                return self._json(400, {"error": "Kein API-Key hinterlegt.", "code": "no_ai"})
            if not jobs.rate_ok():
                return self._json(429, {"error": "Zu viele Anfragen. Bitte kurz warten.", "code": "rate_limit"})
            self._json(200, jobs.match_cv(cfg, data["cv"], data["requirements"]))
        except ai.ConfigError as e:
            self._json(400, {"error": str(e), "code": "ai_config"})
        except ai.AiError as e:
            self._json(502, {"error": str(e), "code": "ai_busy" if e.retry else "ai_error", "retry": e.retry})
        except jobs.JobError as e:
            self._json(e.status, {"error": e.message, "code": e.code})
        except OverflowError:
            self._json(413, {"error": "Zu groß.", "code": "too_large"})
        except (ValueError, AttributeError):
            self._json(400, {"error": "Ungültige Anfrage.", "code": "bad_request"})
        except Exception as e:  # noqa: BLE001
            self._json(500, {"error": f"Fehler beim Abgleich: {type(e).__name__}", "code": "server_error"})

    def _read_json(self, limit):
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0:
            raise ValueError("leer")
        if n > limit:
            raise OverflowError
        data = json.loads(self.rfile.read(n))
        if not isinstance(data, dict):
            raise ValueError("kein Objekt")
        return data

    def _ai_test(self):
        try:
            cfg = ai.resolve(self.headers)
            if not cfg:
                return self._json(400, {"error": "Kein API-Key hinterlegt.", "code": "no_ai"})
            if not jobs.rate_ok():
                return self._json(429, {"error": "Zu viele Anfragen. Bitte kurz warten.", "code": "rate_limit"})
            ai.test(cfg)
            self._json(200, {"ok": True, "ai": ai.describe(cfg)})
        except ai.ConfigError as e:
            self._json(400, {"error": str(e), "code": "ai_config"})
        except ai.AiError as e:
            self._json(502, {"error": str(e), "code": "ai_busy" if e.retry else "ai_error", "retry": e.retry})
        except Exception as e:  # noqa: BLE001
            self._json(500, {"error": f"Fehler: {type(e).__name__}", "code": "server_error"})

    def _import(self):
        try:
            cfg = ai.resolve(self.headers)
            data = self._read_json(15 * 1024 * 1024)
            raw = data.get("data")
            if not isinstance(raw, str) or not raw:
                return self._json(400, {"error": "Keine Datei übermittelt.", "code": "bad_request"})
            try:
                pdf = base64.b64decode(raw.split(",", 1)[-1], validate=True)
            except (ValueError, binascii.Error):
                return self._json(400, {"error": "Die Datei ist beschädigt.", "code": "bad_request"})
            if cfg and not jobs.rate_ok():
                return self._json(429, {"error": "Zu viele Anfragen. Bitte kurz warten.", "code": "rate_limit"})
            self._json(200, ai.import_pdf(cfg, pdf))
        except OverflowError:
            self._json(413, {"error": "Die Datei ist zu groß (max. 10 MB).", "code": "too_large"})
        except ai.ConfigError as e:
            self._json(400, {"error": str(e), "code": "ai_config"})
        except jobs.JobError as e:
            self._json(e.status, {"error": e.message, "code": e.code, "hint": e.hint})
        except ai.AiError as e:
            self._json(502, {"error": str(e), "code": "ai_busy" if e.retry else "ai_error", "retry": e.retry})
        except (ValueError, json.JSONDecodeError):
            self._json(400, {"error": "Ungültige Anfrage.", "code": "bad_request"})
        except Exception as e:  # noqa: BLE001
            self._json(500, {"error": f"Fehler beim Import: {type(e).__name__}", "code": "server_error"})

    def do_POST(self):
        route = self.path.split("?", 1)[0]
        if route == "/api/ai/test":
            return self._ai_test()
        if route == "/api/auto/search":
            def go():
                self._auto_body(1000)                       # nur JSON-Anfragen (kein Formular fremder Seiten)
                run_id = start_search()
                if run_id is None:
                    raise RuntimeError("busy")
                return {"started": True, "runId": run_id}
            try:
                return self._json(202, go())
            except RuntimeError:
                return self._json(409, {"error": "Es läuft bereits eine Suche.", "code": "busy"})
            except (ValueError, OverflowError, json.JSONDecodeError):
                return self._json(400, {"error": "Ungültige Anfrage.", "code": "bad_request"})
        if route == "/api/auto/checks":
            try:
                self._auto_body(1000)
            except (ValueError, OverflowError, json.JSONDecodeError):
                return self._json(400, {"error": "Ungültige Anfrage.", "code": "bad_request"})
            start_checks()
            return self._json(202, {"started": True})
        m = re.fullmatch(r"/api/auto/jobs/(\d{1,12})/(tailor|letter)", route)
        if m:
            def run():
                self._auto_body(1000)
                db = auto_db()
                fn = auto_tailor.tailor if m.group(2) == "tailor" else auto_tailor.letter
                return fn(db, auto_settings.load(db), auto_keystore(), load_cv(), int(m.group(1)))
            return self._auto(run)
        if route == "/api/auto/audit":
            def go_audit():
                from auto import audit
                body = self._auto_body(1000)
                db = auto_db()
                return audit.run(db, auto_settings.load(db), auto_keystore(), use_ai=body.get("ai") is True)
            return self._auto(go_audit)
        if route == "/api/auto/mail/test":
            def go_test():
                self._auto_body(1000)
                return auto_send.send_test_mail(auto_settings.load(auto_db()), auto_keystore(), load_cv(), render_application_pdf)
            return self._auto(go_test)
        m = re.fullmatch(r"/api/auto/applications/(\d{1,12})/(send|manual)", route)
        if m:
            def go():
                self._auto_body(1000)
                return send_application(auto_db(), int(m.group(1)), m.group(2))
            return self._auto(go)
        if route == "/api/import":
            return self._import()
        if route == "/api/match":
            return self._match()
        if self.path.split("?", 1)[0] == "/api/job":
            return self._job()
        if self.path.split("?", 1)[0] != "/api/pdf":
            return self._json(404, {"error": "nicht gefunden"})
        def make(cv):
            query = (urlsplit(self.path).query or "").split("&")
            letter = "doc=letter" in query
            pdf = render_pdf(cv, fit="fit=1" in query, letter=letter)
            self._send(200, pdf, "application/pdf",
                       {"Content-Disposition": f'attachment; filename="{"Anschreiben" if letter else "Lebenslauf"}.pdf"'})
        self._api_write(make)


if __name__ == "__main__":
    DATA.mkdir(parents=True, exist_ok=True)
    if auto_available() and (DATA / "auto.db").exists():
        from auto import pipeline

        pipeline.abort_stale_runs(auto_db())
        if auto_db().one("SELECT 1 FROM batches WHERE status = 'pending'"):
            start_checks()                   # nach Neustart offene Batches weiter abholen
    if auto_available():
        start_scheduler()
    print(f"Lebenslauf-Builder läuft auf Port {PORT} (Daten: {DATA})", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
