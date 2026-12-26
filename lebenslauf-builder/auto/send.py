"""Etappe 6: Versand und Tracker.

- E-Mail über das eigene Postfach (SMTP): angepasster Lebenslauf als PDF im Anhang, Anschreiben als Text.
  Nur freigegebene Bewerbungen, nur bis zum Wochenlimit. Auto-Versand (Standard aus) schickt direkt nach der Freigabe.
- Portale: kein automatisches Ausfüllen fremder Formulare (Captcha, Login, wechselnde Formulare). Stattdessen
  „Manuell bewerben“: Unterlagen herunterladen, Anzeige öffnen, danach als gesendet markieren.
- Tracker: Status nach dem Versand (Antwort, Interview, Absage) per Hand.
- Test-Modus: jede E-Mail geht an ein lokales Test-Postfach (Mailpit). Kein Login, kein Wochenlimit, kein Auto-Versand,
  die Bewerbung bleibt freigegeben (zählt nicht als gesendet)."""
import re
import smtplib
import ssl
import threading
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import formataddr, make_msgid

from .db import Database, now
from .keystore import Keystore

STAGES = ("sent", "reply", "interview", "rejected")
TIMEOUT = 30
SEND_LOCK = threading.Lock()        # Versand nacheinander: Doppelklick oder zweiter Tab sendet nie zweimal, Wochenlimit gilt exakt
TEST_FROM = "bewerber@lebenslauf.test"
TEST_TO = "personal@firma.test"
TEST_HEADER = "X-Lebenslauf-Test"


class SendError(ValueError):
    """Text für den Nutzer."""


def test_mode(settings: dict) -> bool:
    return settings["test_mail"]["enabled"]


def test_info(settings: dict) -> dict:
    t = settings["test_mail"]
    return {"enabled": t["enabled"], "webUrl": t["web_url"]}


def smtp_problem(settings: dict, keys: Keystore) -> str | None:
    if test_mode(settings):
        return None
    m = settings["smtp"]
    if not m["host"] or not m["from"]:
        return "E-Mail-Versand ist nicht eingerichtet (E-Mail-Versand: Server und Absender)."
    if m["user"] and not keys.get("smtp_password"):
        return "Für den SMTP-Benutzer ist kein Passwort hinterlegt."
    return None


def sent_this_week(db: Database) -> int:
    since = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat(timespec="seconds")
    return db.one("SELECT COUNT(*) FROM applications WHERE channel = 'email' AND sent_at >= ?", (since,))[0]


def _app(db: Database, app_id: int):
    a = db.one("""SELECT a.*, j.title, j.company FROM applications a JOIN jobs j ON j.id = a.job_id WHERE a.id = ?""", (app_id,))
    if not a:
        raise LookupError("Bewerbung nicht gefunden")
    return a


def _filename(cv: dict) -> str:
    name = ((cv.get("personal") or {}).get("name") or "").strip() if isinstance(cv, dict) else ""
    return "Lebenslauf" + ("_" + re.sub(r"[^\w]+", "_", name).strip("_") if name else "") + ".pdf"


def build_message(a, settings: dict, cv: dict, pdf: bytes) -> EmailMessage:
    test = test_mode(settings)
    sender = settings["smtp"]["from"] or (TEST_FROM if test else "")
    name = ((cv.get("personal") or {}).get("name") or "").strip()
    msg = EmailMessage()
    msg["From"] = formataddr((name, sender)) if name else sender
    msg["To"] = a["recipient"] or (TEST_TO if test else "")
    msg["Subject"] = a["subject"] or f"Bewerbung als {a['title']}"
    msg["Message-ID"] = make_msgid(domain=sender.split("@")[-1])
    if test:
        msg[TEST_HEADER] = "1"
    body = (a["cover_letter"] or "").strip() or (
        f"Sehr geehrte Damen und Herren,\n\nanbei sende ich Ihnen meine Bewerbungsunterlagen für die Stelle „{a['title']}“."
        f"\n\nMit freundlichen Grüßen\n{name}")
    msg.set_content(body)
    msg.add_attachment(pdf, maintype="application", subtype="pdf", filename=_filename(cv))
    return msg


def deliver(msg: EmailMessage, settings: dict, keys: Keystore, smtp_cls=None) -> None:
    if test_mode(settings):                 # Mailpit: kein TLS, kein Login, nimmt alles an und stellt nichts zu
        t = settings["test_mail"]
        with (smtp_cls or smtplib.SMTP)(t["host"], t["port"], timeout=TIMEOUT) as s:
            s.send_message(msg)
        return
    m = settings["smtp"]
    ctx = ssl.create_default_context()
    if m["port"] == 465:
        conn = (smtp_cls or smtplib.SMTP_SSL)(m["host"], m["port"], timeout=TIMEOUT, context=ctx)
    else:
        conn = (smtp_cls or smtplib.SMTP)(m["host"], m["port"], timeout=TIMEOUT)
    with conn as s:
        s.ehlo()
        if m["port"] != 465 and m["starttls"]:
            s.starttls(context=ctx)
            s.ehlo()
        if m["user"]:
            s.login(m["user"], keys.get("smtp_password"))
        s.send_message(msg)


def send_email(db: Database, settings: dict, keys: Keystore, app_id: int, cv_for: Callable[[int], dict],
               pdf_for: Callable[[dict], bytes], smtp_cls=None) -> dict | None:
    """Echter Versand: markiert als gesendet. Test-Modus: nur ins Test-Postfach, Rückgabe {to, webUrl}."""
    with SEND_LOCK:
        return _send_email(db, settings, keys, app_id, cv_for, pdf_for, smtp_cls)


def _send_email(db: Database, settings: dict, keys: Keystore, app_id: int, cv_for, pdf_for, smtp_cls) -> dict | None:
    test = test_mode(settings)
    a = _app(db, app_id)
    if a["status"] != "approved":
        raise SendError("Nur freigegebene Bewerbungen können versendet werden.")
    if not a["recipient"] and not test:
        raise SendError("Bitte einen Empfänger (E-Mail-Adresse) eintragen.")
    problem = smtp_problem(settings, keys)
    if problem:
        raise SendError(problem)
    if not test and sent_this_week(db) >= settings["weekly_limit"]:
        raise SendError(f"Wochenlimit erreicht ({settings['weekly_limit']} E-Mails in 7 Tagen).")
    cv = cv_for(app_id)
    if not cv:
        raise SendError("Kein Lebenslauf gespeichert.")
    try:
        pdf = pdf_for(cv)
    except Exception as e:  # noqa: BLE001  (Chromium/Playwright)
        raise SendError(f"PDF konnte nicht erstellt werden ({type(e).__name__}).") from None
    latest = _app(db, app_id)               # während der PDF-Erstellung geändert oder Freigabe zurückgezogen?
    if (latest["status"], latest["updated_at"], latest["cv_version_id"], latest["cover_letter"], latest["recipient"], latest["subject"]) != (
            a["status"], a["updated_at"], a["cv_version_id"], a["cover_letter"], a["recipient"], a["subject"]):
        raise SendError("Die Bewerbung wurde gerade geändert. Bitte prüfen und erneut senden.")
    try:
        msg = build_message(a, settings, cv, pdf)
        deliver(msg, settings, keys, smtp_cls)
    except smtplib.SMTPAuthenticationError:
        err = "Anmeldung am Mailserver fehlgeschlagen (Benutzer/Passwort prüfen)."
    except smtplib.SMTPRecipientsRefused:
        err = "Der Mailserver lehnt den Empfänger ab."
    except (smtplib.SMTPException, OSError, ValueError) as e:
        unreachable = test and isinstance(e, OSError) and not isinstance(e, smtplib.SMTPException)
        err = _test_unreachable(settings, e) if unreachable else f"Versand fehlgeschlagen: {type(e).__name__}"
    else:
        err = None
    if err and test:                        # Probe: Bewerbung bleibt unverändert
        raise SendError(err)
    if err:
        db.execute("UPDATE applications SET error = ?, updated_at = ? WHERE id = ?", (err, now(), app_id))
        db.log_event("send_failed", job_id=a["job_id"], error=err)
        raise SendError(err)
    if test:
        db.log_event("test_mail_sent", job_id=a["job_id"])
        return {"to": msg["To"], "webUrl": settings["test_mail"]["web_url"]}
    _mark_sent(db, a, "email")
    return None


def _test_unreachable(settings: dict, e: Exception) -> str:
    t = settings["test_mail"]
    return (f"Test-Postfach unter {t['host']}:{t['port']} nicht erreichbar ({type(e).__name__}). "
            "Läuft Mailpit? Start: docker compose --profile test up -d")


def send_test_mail(settings: dict, keys: Keystore, cv: dict, pdf_for: Callable[[dict], bytes], smtp_cls=None) -> dict:
    """Probe ohne Bewerbung: aktueller Lebenslauf als PDF, Beispiel-Anschreiben, nur ans Test-Postfach."""
    if not test_mode(settings):
        raise SendError("Testmails gehen nur im Test-Modus (E-Mail-Versand → Test-Postfach).")
    if not cv:
        raise SendError("Kein Lebenslauf gespeichert.")
    try:
        pdf = pdf_for(cv)
    except Exception as e:  # noqa: BLE001
        raise SendError(f"PDF konnte nicht erstellt werden ({type(e).__name__}).") from None
    sample = {"recipient": "", "subject": "Testbewerbung (Probe)", "title": "Beispielstelle", "cover_letter": ""}
    try:
        msg = build_message(sample, settings, cv, pdf)
        deliver(msg, settings, keys, smtp_cls)
    except smtplib.SMTPException as e:
        raise SendError(f"Versand fehlgeschlagen: {type(e).__name__}") from None
    except OSError as e:
        raise SendError(_test_unreachable(settings, e)) from None
    except ValueError:
        raise SendError("Name oder Absender enthält ungültige Zeichen.") from None
    return {"to": msg["To"], "webUrl": settings["test_mail"]["web_url"]}


def auto_send(db: Database, settings: dict, keys: Keystore, app_id: int, cv_for, pdf_for, smtp_cls=None) -> bool:
    """Nach der Freigabe, nur wenn Auto-Versand an ist und ein Empfänger feststeht. Fehler bleiben an der Bewerbung sichtbar."""
    a = _app(db, app_id)
    if not settings["auto_send"] or test_mode(settings) or a["status"] != "approved" or not a["recipient"]:
        return False
    try:
        send_email(db, settings, keys, app_id, cv_for, pdf_for, smtp_cls)
    except SendError as e:
        db.execute("UPDATE applications SET error = ? WHERE id = ?", (f"Auto-Versand: {e}", app_id))
        return False
    return True


def mark_manual(db: Database, app_id: int) -> None:
    with SEND_LOCK:                         # nicht während eines laufenden E-Mail-Versands
        a = _app(db, app_id)
        if a["status"] != "approved":
            raise SendError("Bitte die Bewerbung zuerst freigeben.")
        _mark_sent(db, a, "manual")


def _mark_sent(db: Database, a, channel: str) -> None:
    with db.transaction() as c:
        c.execute("UPDATE applications SET status = 'sent', channel = ?, sent_at = ?, error = NULL, updated_at = ? WHERE id = ?",
                  (channel, now(), now(), a["id"]))
        c.execute("UPDATE jobs SET status = 'applied' WHERE id = ?", (a["job_id"],))
    db.log_event("application_sent", job_id=a["job_id"], channel=channel)


def set_stage(db: Database, app_id: int, stage) -> None:
    a = _app(db, app_id)
    if a["status"] not in STAGES:
        raise SendError("Die Bewerbung ist noch nicht versendet.")
    if stage not in STAGES:
        raise SendError("Status: sent, reply, interview oder rejected.")
    db.execute("UPDATE applications SET status = ?, updated_at = ? WHERE id = ?", (stage, now(), app_id))
    db.log_event("application_stage", job_id=a["job_id"], status=stage)


def tracker(db: Database, settings: dict) -> dict:
    rows = db.all("""SELECT a.*, j.title, j.company, j.url FROM applications a JOIN jobs j ON j.id = a.job_id
                     WHERE a.status != 'draft'
                     ORDER BY a.updated_at DESC, a.id DESC""")
    return {"items": [{"id": r["id"], "jobId": r["job_id"], "title": r["title"], "company": r["company"], "url": r["url"],
                       "status": r["status"], "channel": r["channel"], "sentAt": r["sent_at"], "updatedAt": r["updated_at"],
                       "error": r["error"], "recipient": r["recipient"]} for r in rows],
            "sentThisWeek": sent_this_week(db), "weeklyLimit": settings["weekly_limit"], "autoSend": settings["auto_send"],
            "testMail": test_info(settings)}
