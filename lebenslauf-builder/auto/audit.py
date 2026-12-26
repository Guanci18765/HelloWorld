"""Etappe 7: Prüflauf und Dashboard.

Prüflauf: Code findet Hänger (offene Batches, freigegeben aber nicht gesendet, lange ohne Antwort, Versandfehler,
fehlgeschlagene Suche, Zeitplan überfällig). Optional fasst die KI (Schritt „audit“, Standard Haiku) die Befunde
in wenigen Sätzen zusammen; sie bekommt nur die Befunde, keinen Lebenslauf und keine Anzeigentexte."""
import json
from datetime import datetime, timedelta, timezone

from . import providers
from .db import Database, now
from .providers import JsonRequest, ProviderError

BATCH_STALE_H = 24
APPROVED_STALE_D = 3
SENT_STALE_D = 21
READY_STALE_D = 14
MAX_ITEMS = 5

SUMMARY_SCHEMA = {"type": "object", "properties": {"summary": {"type": "string", "description": "2–4 kurze Sätze auf Deutsch"}},
                  "required": ["summary"], "additionalProperties": False}
SUMMARY_SYSTEM = ("Du prüfst den Stand einer automatisierten Jobsuche. Du bekommst Befunde eines Prüflaufs als JSON. "
                  "Fasse in 2–4 kurzen Sätzen auf Deutsch zusammen, was der Nutzer als Nächstes tun sollte, wichtigstes zuerst. "
                  "Erfinde nichts, nenne nur, was in den Befunden steht. Antworte über das Werkzeug.")


class AuditError(ValueError):
    """Text für den Nutzer."""


def _ago(days: float = 0, hours: float = 0) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days, hours=hours)).isoformat(timespec="seconds")


def _names(rows) -> str:
    names = [f"{r['title']}" + (f" ({r['company']})" if r["company"] else "") for r in rows[:MAX_ITEMS]]
    return ", ".join(names) + (f" und {len(rows) - MAX_ITEMS} weitere" if len(rows) > MAX_ITEMS else "")


def findings(db: Database, settings: dict) -> list[dict]:
    """Nur Code, keine Kosten. level: warn (sollte erledigt werden) | info."""
    out: list[dict] = []

    def add(level: str, kind: str, text: str, count: int = 1):
        out.append({"level": level, "kind": kind, "text": text, "count": count})

    b = db.all("SELECT * FROM batches WHERE status = 'pending' AND created_at < ?", (_ago(hours=BATCH_STALE_H),))
    if b:
        add("warn", "batch_stale", f"{len(b)} KI-Batch(es) seit über {BATCH_STALE_H} Stunden offen. Läuft der Server durchgehend?", len(b))

    q = """SELECT a.*, j.title, j.company FROM applications a JOIN jobs j ON j.id = a.job_id WHERE j.status != 'archived' AND {} ORDER BY a.updated_at"""
    rows = db.all(q.format("a.error IS NOT NULL AND a.error != '' AND a.status = 'approved'"))
    if rows:
        add("warn", "send_failed", f"Versand fehlgeschlagen: {_names(rows)}. Fehler steht in der Review-Queue.", len(rows))
    rows = db.all(q.format("a.status = 'approved' AND a.approved_at < ?"), (_ago(APPROVED_STALE_D),))
    if rows:
        add("warn", "approved_stale", f"Seit über {APPROVED_STALE_D} Tagen freigegeben, aber nicht gesendet: {_names(rows)}.", len(rows))
    rows = db.all(q.format("a.status = 'sent' AND a.sent_at < ?"), (_ago(SENT_STALE_D),))
    if rows:
        add("info", "no_reply", f"Seit über {SENT_STALE_D} Tagen ohne Antwort: {_names(rows)}. Nachfassen oder im Tracker als Absage markieren.", len(rows))
    rows = db.all(q.format("a.status = 'draft' AND a.updated_at < ?"), (_ago(READY_STALE_D),))
    if rows:
        add("info", "draft_stale", f"Entwurf seit über {READY_STALE_D} Tagen nicht weiterbearbeitet: {_names(rows)}.", len(rows))
    rows = db.all("""SELECT * FROM jobs WHERE status = 'ready' AND found_at < ? AND id NOT IN (SELECT job_id FROM applications)
                     ORDER BY found_at""", (_ago(READY_STALE_D),))
    if rows:
        add("info", "ready_stale", f"Bewerbungsreif seit über {READY_STALE_D} Tagen, aber nicht angefangen: {_names(rows)}. Bewerben oder verwerfen.", len(rows))
    n = db.one("SELECT COUNT(*) FROM questions WHERE status = 'open'")[0]
    if n:
        add("info", "questions", f"{n} offene Frage(n) zu deinen Skills in der Review-Queue.", n)

    run = db.one("SELECT * FROM runs ORDER BY id DESC LIMIT 1")
    hours = settings["schedule_hours"]
    if not run:
        add("info", "no_run", "Noch keine Suche gelaufen.")
    else:
        if run["status"] == "failed":
            add("warn", "run_failed", f"Letzte Suche fehlgeschlagen: {(run['error'] or '')[:200]}")
        elif run["status"] == "running" and run["started_at"] < _ago(hours=2):
            add("warn", "run_stuck", "Eine Suche läuft seit über 2 Stunden. Starte den Server neu, dann wird sie abgebrochen.")
        elif run["error"]:
            add("info", "run_errors", f"Probleme bei der letzten Suche: {run['error'].splitlines()[0][:200]}")
        if hours and run["started_at"] < _ago(hours=2 * hours):
            add("warn", "schedule_late", f"Die automatische Suche (alle {hours} Stunden) ist überfällig. Läuft der Server?")
    failed = db.one("SELECT COUNT(*) FROM llm_calls WHERE ok = 0 AND at > ?", (_ago(1),))[0]
    if failed:
        add("info", "llm_errors", f"{failed} fehlgeschlagene KI-Aufruf(e) in den letzten 24 Stunden.", failed)
    return out


def run(db: Database, settings: dict, keys, use_ai: bool = False, claude_client=None, make=None) -> dict:
    """Prüflauf; Ergebnis wird als Einstellung „audit_last“ gespeichert."""
    found = findings(db, settings)
    summary, error = None, None
    if use_ai and found:
        try:
            p = (make or providers.make_provider)("audit", settings, keys, claude_client)
            res = p.complete(JsonRequest(SUMMARY_SYSTEM, json.dumps(found, ensure_ascii=False), SUMMARY_SCHEMA, max_tokens=400))
            if res.ok and not (isinstance(res.data.get("summary"), str) and res.data["summary"].strip()):
                res.data, res.error = None, "Antwort passt nicht zum Schema."
            providers.log_call(db, "audit", p.name, res)
            if res.ok:
                summary = res.data["summary"].strip()[:1000]
            else:
                error = f"KI-Zusammenfassung fehlgeschlagen: {res.error}"
        except ProviderError as e:
            error = f"KI-Zusammenfassung fehlgeschlagen: {e}"
    elif use_ai:
        summary = "Alles in Ordnung, nichts zu tun."
    result = {"at": now(), "findings": found, "summary": summary, "error": error}
    db.set_setting("audit_last", result)
    db.log_event("audit", warn=sum(f["level"] == "warn" for f in found), info=sum(f["level"] == "info" for f in found))
    return result


def dashboard(db: Database, settings: dict) -> dict:
    """Kennzahlen, Funnel, Kosten, letzter/nächster Lauf, letzter Prüflauf."""
    c = lambda sql, p=(): db.one(sql, p)[0]
    thr = settings["relevance_threshold"]
    funnel = [
        ("found", "Gefunden", c("SELECT COUNT(*) FROM jobs")),
        ("passed", "Nach Filter", c("SELECT COUNT(*) FROM jobs WHERE status != 'filtered'")),
        ("relevant", "Relevant", c("""SELECT COUNT(*) FROM jobs WHERE status IN ('verified', 'rejected', 'extracted', 'ready', 'applied')
                                      OR (status = 'scored' AND score >= ?)""", (thr,))),
        ("verified", "Von der KI bestätigt", c("SELECT COUNT(*) FROM jobs WHERE status IN ('verified', 'extracted', 'ready', 'applied')")),
        ("ready", "Bewerbungsreif", c("SELECT COUNT(*) FROM jobs WHERE status IN ('ready', 'applied')")),
        ("sent", "Gesendet", c("SELECT COUNT(*) FROM applications WHERE status IN ('sent', 'reply', 'interview', 'rejected')")),
        ("reply", "Antwort", c("SELECT COUNT(*) FROM applications WHERE status IN ('reply', 'interview', 'rejected')")),
        ("interview", "Interview", c("SELECT COUNT(*) FROM applications WHERE status = 'interview'")),
    ]
    total = c("SELECT COALESCE(SUM(cost_usd), 0) FROM llm_calls")
    apps = c("SELECT COUNT(*) FROM applications WHERE status != 'draft'")
    per_app = c("""SELECT COALESCE(SUM(l.cost_usd), 0) FROM llm_calls l JOIN applications a ON a.job_id = l.job_id
                   WHERE a.status != 'draft'""")
    month = c("SELECT COALESCE(SUM(cost_usd), 0) FROM llm_calls WHERE at >= ?", (_ago(30),))
    run_row = db.one("SELECT * FROM runs ORDER BY id DESC LIMIT 1")
    hours = settings["schedule_hours"]
    next_run = None
    if hours:
        next_run = now() if not run_row else (datetime.fromisoformat(run_row["started_at"]) + timedelta(hours=hours)).isoformat(timespec="seconds")
    return {
        "funnel": [{"key": k, "label": l, "count": n} for k, l, n in funnel],
        "costs": {"unpriced": c("SELECT COUNT(*) FROM llm_calls WHERE cost_usd = 0 AND ok = 1 AND input_tokens + output_tokens > 0"),
                  "totalUsd": round(total, 4), "last30Usd": round(month, 4),
                  "perApplicationUsd": round(per_app / apps, 4) if apps else None, "applications": apps},
        "lastRun": None if not run_row else {"startedAt": run_row["started_at"], "finishedAt": run_row["finished_at"],
                                            "status": run_row["status"], "counts": json.loads(run_row["counts"])},
        "scheduleHours": hours, "nextRun": next_run,
        "audit": db.get_setting("audit_last"),
    }


def schedule_due(db: Database, settings: dict) -> bool:
    hours = settings["schedule_hours"]
    if not hours or not (settings["profile"]["text"] or settings["profile"]["keywords"]):
        return False                                   # ohne Wunschprofil nicht automatisch suchen
    r = db.one("SELECT started_at, status FROM runs ORDER BY id DESC LIMIT 1")
    if r and r["status"] == "running":
        return False
    return not r or r["started_at"] <= _ago(hours=hours)
