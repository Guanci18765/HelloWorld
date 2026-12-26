"""Suchlauf: Quellen → Dedupe → Hard-Filter → Speichern → Embeddings → Score. Weitere Schritte folgen in späteren Etappen."""
import json
import threading
from collections.abc import Callable
from dataclasses import replace
from datetime import date

from . import embed, filters, sources
from .db import Database, now
from .sources import RawJob

MAX_ENRICH = 150            # Detailabrufe pro Lauf (Bundesagentur), Rest im nächsten Lauf
RUN_LOCK = threading.Lock()


class RunBusy(Exception):
    pass


def _insert(db: Database, job: RawJob, key: str, chash: str, reason: str | None) -> int | None:
    lo, hi = filters.detect_salary(job)
    remote = filters.detect_remote(job)
    cur = db.execute(
        """INSERT INTO jobs(source, external_id, url, url_key, content_hash, title, company, location, remote,
                            salary_min, salary_max, posted_at, found_at, text, status, filter_reason, raw)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT DO NOTHING""",
        (job.source, job.external_id, job.url, key, chash, job.title, job.company, job.location,
         None if remote is None else int(remote), lo, hi, job.posted_at, now(), job.text,
         "filtered" if reason else "new", reason, json.dumps(job.raw, ensure_ascii=False)))
    return cur.lastrowid if cur.rowcount else None


def refilter(db: Database, profile: dict) -> dict:
    """Anstellungsart auf schon gefundene Stellen anwenden (nach Änderung der Einstellung): passende zurückholen,
    unpassende aussortieren. Stellen mit Bewerbung bleiben unberührt."""
    wanted = profile.get("employment") or []
    out = {"filtered": 0, "restored": 0}
    def raw_job(r) -> RawJob:
        try:
            raw = json.loads(r["raw"] or "{}")
        except ValueError:
            raw = {}
        return RawJob(source=r["source"], external_id=r["external_id"] or "", url=r["url"] or "", title=r["title"],
                      text=r["text"], raw=raw if isinstance(raw, dict) else {})
    rows = db.all("""SELECT * FROM jobs WHERE status IN ('new', 'scored', 'verified', 'extracted', 'ready')
                     AND id NOT IN (SELECT job_id FROM applications)""")
    back = db.all("SELECT * FROM jobs WHERE status = 'filtered' AND filter_reason LIKE 'Anstellungsart%'")
    with db.transaction() as c:
        for r in rows:
            reason = filters.employment_reason(raw_job(r), wanted, partial=not r["text"])
            if reason:
                c.execute("UPDATE jobs SET status = 'filtered', filter_reason = ? WHERE id = ?", (reason, r["id"]))
                out["filtered"] += 1
        for r in back:
            if not filters.employment_reason(raw_job(r), wanted, partial=not r["text"]):
                c.execute("UPDATE jobs SET status = CASE WHEN score IS NULL THEN 'new' ELSE 'scored' END, filter_reason = NULL "
                          "WHERE id = ?", (r["id"],))
                out["restored"] += 1
    if out["filtered"] or out["restored"]:
        db.log_event("refilter", **out)
    return out


def _missing_text(db: Database, profile: dict, today: date | None, budget: int, counts: dict, errors: list[str]) -> None:
    """Stellen, die ohne Anzeigentext aussortiert und später zurückgeholt wurden: Text nachladen und ganz prüfen."""
    for r in db.all("SELECT * FROM jobs WHERE status = 'new' AND source = 'ba' AND text = '' ORDER BY id DESC LIMIT ?", (max(0, budget),)):
        job = RawJob(source="ba", external_id=r["external_id"] or "", url=r["url"] or "", title=r["title"], company=r["company"],
                     location=r["location"], remote=None if r["remote"] is None else bool(r["remote"]), salary_min=r["salary_min"],
                     salary_max=r["salary_max"], posted_at=r["posted_at"], raw=json.loads(r["raw"] or "{}"))
        try:
            job = sources.ba_enrich(job)
        except sources.SourceError as e:
            counts["enrichFailed"] += 1
            errors.append(str(e))
            continue
        reason = filters.hard_filter(job, profile, today)
        lo, hi = filters.detect_salary(job)
        remote = filters.detect_remote(job)
        db.execute("UPDATE jobs SET text = ?, raw = ?, remote = ?, salary_min = ?, salary_max = ?, status = ?, filter_reason = ? WHERE id = ?",
                   (job.text, json.dumps(job.raw, ensure_ascii=False), None if remote is None else int(remote), lo, hi,
                    "filtered" if reason else "new", reason, r["id"]))


def abort_stale_runs(db: Database) -> int:
    """Beim Serverstart: Läufe eines beendeten Prozesses abschließen. Sonst sperren sie Suchknopf und Zeitplan für immer."""
    return db.execute("UPDATE runs SET status = 'failed', finished_at = ?, error = ? WHERE status = 'running'",
                      (now(), "Durch einen Neustart des Servers abgebrochen.")).rowcount


def start_run(db: Database) -> int:
    return db.execute("INSERT INTO runs(started_at) VALUES(?)", (now(),)).lastrowid


def fail_run(db: Database, run_id: int, error: str) -> None:
    db.execute("UPDATE runs SET finished_at = ?, status = 'failed', error = ? WHERE id = ?", (now(), error[:500], run_id))


def run_search(db: Database, settings: dict, emb: embed.Embedder, today: date | None = None,
               search: Callable[[dict, dict], tuple[list[RawJob], list[str]]] | None = None, keys=None,
               run_id: int | None = None) -> dict:
    """Ein Suchlauf. Gibt die Zähler zurück; Ergebnis steht auch in der Tabelle runs."""
    if not RUN_LOCK.acquire(blocking=False):
        raise RunBusy("Es läuft bereits eine Suche.")
    try:
        run_id = run_id or start_run(db)
        counts = {"found": 0, "duplicates": 0, "filtered": 0, "employment": 0, "new": 0, "enrichFailed": 0, "scored": 0, "relevant": 0}
        errors: list[str] = []
        try:
            profile = settings["profile"]
            refilter(db, profile)
            found, errors = (search or (lambda p, src: default_search(p, src, keys)))(profile, settings["sources"])
            counts["found"] = len(found)
            enriched = 0
            for job in found:
                key = filters.url_key(job)
                if db.one("SELECT 1 FROM jobs WHERE url_key = ?", (key,)):
                    counts["duplicates"] += 1
                    continue
                reason = filters.hard_filter(job, profile, today, partial=not job.text)   # ohne Text nur Vorprüfung
                if not reason and job.source == "ba" and not job.text:
                    if job.company and db.one("SELECT 1 FROM jobs WHERE content_hash = ?", (filters.content_hash(job),)):
                        counts["duplicates"] += 1                     # schon über ein anderes Portal gefunden: Abruf sparen
                        continue
                    if enriched >= MAX_ENRICH:
                        continue
                    enriched += 1
                    try:
                        job = sources.ba_enrich(replace(job, raw=dict(job.raw)))
                    except sources.SourceError as e:
                        counts["enrichFailed"] += 1
                        errors.append(str(e))
                        continue                                      # nächster Lauf versucht es erneut
                if not reason:
                    reason = filters.hard_filter(job, profile, today)
                job_id = _insert(db, job, key, filters.content_hash(job), reason)
                if job_id is None:
                    counts["duplicates"] += 1
                elif reason:
                    counts["filtered"] += 1
                    counts["employment"] += reason.startswith("Anstellungsart")
                else:
                    counts["new"] += 1
            _missing_text(db, profile, today, MAX_ENRICH - enriched, counts, errors)
            # alle aktiven Stellen: neue, zurückgeholte und nach einem Wechsel des Embedding-Modells (nur fehlende werden berechnet)
            embed.store_vectors(db, emb, [r["id"] for r in db.all(
                "SELECT id FROM jobs WHERE status IN ('new', 'scored', 'verified', 'extracted', 'ready')")])
            counts["scored"] = embed.rescore(db, emb, profile)
            db.execute("UPDATE jobs SET status = 'scored' WHERE status = 'new' AND score IS NOT NULL")
            counts["relevant"] = db.one("SELECT COUNT(*) FROM jobs WHERE status = 'scored' AND score >= ?",
                                        (settings["relevance_threshold"],))[0]
            db.execute("UPDATE runs SET finished_at=?, status='done', counts=?, error=? WHERE id=?",
                       (now(), json.dumps(counts), "\n".join(errors[:20]) or None, run_id))
        except Exception as e:
            db.execute("UPDATE runs SET finished_at=?, status='failed', counts=?, error=? WHERE id=?",
                       (now(), json.dumps(counts), f"{type(e).__name__}: {e}"[:500], run_id))
            raise
        db.log_event("search_run", run=run_id, **counts)
        return {"run": run_id, **counts, "errors": errors[:20]}
    finally:
        RUN_LOCK.release()


def default_search(profile: dict, srcs: dict, keys=None) -> tuple[list[RawJob], list[str]]:
    """Alle eingeschalteten Quellen; ein Fehler in einer Quelle stoppt die anderen nicht."""
    found, errors = [], []
    if srcs["ba"]:
        f, e = sources.ba_search(profile)
        found += f
        errors += e
    if srcs["adzuna"]:
        f, e = sources.adzuna_search(profile, keys.get("adzuna_id") if keys else "", keys.get("adzuna_key") if keys else "")
        found += f
        errors += e
    if srcs["arbeitnow"]:
        f, e = sources.arbeitnow_search(profile)
        found += f
        errors += e
    if srcs["rss"]:
        f, e = sources.rss_search(srcs["rss"])
        found += f
        errors += e
    return found, errors


def set_feedback(db: Database, emb: embed.Embedder, profile: dict, job_id: int, vote: int) -> None:
    """vote: 1 = 👍, -1 = 👎, 0 = zurücknehmen. Danach werden alle Scores neu berechnet."""
    if vote not in (-1, 0, 1):
        raise ValueError("vote muss -1, 0 oder 1 sein")
    if not db.one("SELECT 1 FROM jobs WHERE id = ?", (job_id,)):
        raise LookupError("Stelle nicht gefunden")
    if vote == 0:
        db.execute("DELETE FROM feedback WHERE job_id = ?", (job_id,))
    else:
        db.execute("INSERT INTO feedback(job_id, vote, at) VALUES(?,?,?) "
                   "ON CONFLICT(job_id) DO UPDATE SET vote=excluded.vote, at=excluded.at", (job_id, vote, now()))
    embed.store_vectors(db, emb, [job_id])
    embed.rescore(db, emb, profile)
