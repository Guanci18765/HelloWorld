#!/usr/bin/env python3
"""Backend-Tests der Automatisierung (docs/AUTOMATION_SPEC.md). Ohne Netz, ohne echte Keys.
Start:  python tests/test_auto.py"""
import base64
from datetime import date, datetime, timezone
import json
import os
import socket
import socketserver
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import anthropic  # noqa: E402

import ai  # noqa: E402
from auto import db as dbmod  # noqa: E402
from auto import audit, checks, embed, gaps, send, tailor, filters, pipeline, providers, settings, sources  # noqa: E402
from auto.db import Database  # noqa: E402
from auto.keystore import Keystore, KeystoreError  # noqa: E402
from auto.pricing import Usage, cost_usd  # noqa: E402

SCHEMA = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"], "additionalProperties": False}


class MockAnthropic:
    """Fake der Messages- und Batch-API. Lehnt wie die echte API temperature und erzwungenes tool_choice ab."""

    def __init__(self):
        outer = self
        self.requests: list[dict] = []
        self.reply: dict = {"ok": True}
        self.stop_reason = "end_turn"
        self.raw_text: str | None = None
        self.status = 200
        self.batches: dict[str, dict] = {}
        self.fail_ids: set[str] = set()       # diese custom_ids liefert die Batch-API als „errored“

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _r(self, code, obj, ctype="application/json"):
                b = obj if isinstance(obj, bytes) else json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(b)))
                self.send_header("request-id", "req_test")
                self.end_headers()
                self.wfile.write(b)

            def _message(self, body):
                reply = outer.reply(body) if callable(outer.reply) else outer.reply
                text = outer.raw_text if outer.raw_text is not None else json.dumps(reply)
                return {"id": "msg_1", "type": "message", "role": "assistant", "model": body["model"],
                        "content": [{"type": "text", "text": text}] if outer.stop_reason != "refusal" else [],
                        "stop_reason": outer.stop_reason, "stop_sequence": None,
                        "usage": {"input_tokens": 100, "output_tokens": 20, "cache_creation_input_tokens": 1000,
                                  "cache_read_input_tokens": 0}}

            def _batch(self, bid):
                b = outer.batches[bid]
                return {"id": bid, "type": "message_batch", "processing_status": b["status"],
                        "request_counts": {"processing": 0, "succeeded": 0, "errored": 0, "canceled": 0, "expired": 0},
                        "created_at": "2026-12-15T00:00:00Z", "expires_at": "2026-12-16T00:00:00Z", "ended_at": None,
                        "archived_at": None, "cancel_initiated_at": None,
                        "results_url": f"{outer.url}/v1/messages/batches/{bid}/results" if b["status"] == "ended" else None}

            def do_GET(self):
                path = self.path.split("?")[0]
                parts = path.strip("/").split("/")
                if len(parts) == 4 and parts[:3] == ["v1", "messages", "batches"]:
                    return self._r(200, self._batch(parts[3]))
                if len(parts) == 5 and parts[4] == "results":
                    b = outer.batches[parts[3]]
                    lines = []
                    for cid, params in reversed(b["requests"]):          # absichtlich andere Reihenfolge
                        if cid.endswith("err") or cid in outer.fail_ids:
                            res = {"type": "errored", "error": {"type": "error", "error": {"type": "invalid_request_error", "message": "x"}}}
                        elif cid.endswith("exp"):
                            res = {"type": "expired"}
                        else:
                            res = {"type": "succeeded", "message": self._message(params)}
                        lines.append(json.dumps({"custom_id": cid, "result": res}))
                    return self._r(200, ("\n".join(lines) + "\n").encode(), "application/binary")
                self._r(404, {"type": "error", "error": {"type": "not_found_error", "message": path}})

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n))
                path = self.path.split("?")[0]
                outer.requests.append({"path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()}, "body": body})
                if outer.status != 200:
                    return self._r(outer.status, {"type": "error", "error": {"type": "authentication_error", "message": "invalid x-api-key"}})
                if path == "/v1/messages/batches":
                    bid = f"msgbatch_{len(outer.batches) + 1}"
                    outer.batches[bid] = {"status": "in_progress", "requests": [(r["custom_id"], r["params"]) for r in body["requests"]]}
                    return self._r(200, self._batch(bid))
                if path == "/v1/messages":
                    if "temperature" in body or (body.get("tool_choice") or {}).get("type") in ("tool", "any"):
                        return self._r(400, {"type": "error", "error": {"type": "invalid_request_error", "message": "not supported"}})
                    return self._r(200, self._message(body))
                self._r(404, {"type": "error", "error": {"type": "not_found_error", "message": path}})

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def client(self) -> anthropic.Anthropic:
        return anthropic.Anthropic(api_key="sk-ant-test-123456", base_url=self.url, max_retries=0)

    def __enter__(self):
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *a):
        self.httpd.shutdown()
        self.httpd.server_close()


class MockOpenAI:
    """OpenAI-kompatibel (z. B. Ollama): /v1/chat/completions mit Werkzeugaufruf."""

    def __init__(self, reply: dict):
        outer = self
        self.requests: list[dict] = []

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
                outer.requests.append({"path": self.path, "body": body, "headers": dict(self.headers)})
                out = {"choices": [{"message": {"role": "assistant", "content": None, "tool_calls": [
                    {"id": "c1", "type": "function", "function": {"name": "result", "arguments": json.dumps(reply)}}]}}]}
                b = json.dumps(out).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}/v1"

    def __enter__(self):
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *a):
        self.httpd.shutdown()
        self.httpd.server_close()


class MockBA:
    """Bundesagentur-Jobsuche: /pc/v6/jobs (Liste) und /pc/v4/jobdetails/{base64(refnr)} (Text)."""

    def __init__(self, offers: list[dict], details: dict[str, dict]):
        outer = self
        self.offers, self.details, self.requests = offers, details, []
        self.arbeitnow, self.adzuna = [], []                          # weitere Quellen (Standard: leer)

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                if self.path.startswith("/pc/"):                       # nur Bundesagentur-Anfragen zählen
                    outer.requests.append({"path": self.path, "key": self.headers.get("X-API-Key")})
                if self.path.startswith("/pc/v6/jobs?"):
                    obj, code = {"ergebnisliste": outer.offers, "maxErgebnisse": len(outer.offers), "page": 1}, 200
                elif self.path.startswith("/pc/v4/jobdetails/"):
                    from urllib.parse import unquote
                    ref = base64.b64decode(unquote(self.path.rsplit("/", 1)[1])).decode()
                    obj = outer.details.get(ref)
                    code = 200 if obj is not None else 404
                elif self.path.startswith("/arbeitnow?page="):
                    first = self.path.endswith("=1")
                    obj, code = {"data": outer.arbeitnow if first else [], "links": {"next": None}}, 200
                elif self.path.startswith("/adzuna/search/1?"):
                    obj, code = ({"results": outer.adzuna}, 200) if "app_key=adz-key" in self.path else ({"error": "auth"}, 401)
                else:
                    obj, code = {}, 404
                b = json.dumps(obj or {}).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        self.env = {"BA_BASE_URL": self.url, "ARBEITNOW_URL": self.url + "/arbeitnow", "ADZUNA_BASE_URL": self.url + "/adzuna",
                    "ALLOW_PRIVATE_FETCH": "1"}

    def __enter__(self):
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *a):
        self.httpd.shutdown()
        self.httpd.server_close()


TODAY = "2026-12-15"
BA_OFFERS = [                                                              # Format von /pc/v6/jobs seit Ende 2026 („ergebnisliste“)
    {"referenznummer": "10001-1", "stellenangebotsTitel": "Python-Entwickler (m/w/d)", "firma": "Alpha GmbH",
     "stellenlokationen": [{"adresse": {"plz": "20095", "ort": "Hamburg", "land": "DEUTSCHLAND"}}],
     "veroeffentlichungszeitraum": {"von": "2026-12-10"}, "datumErsteVeroeffentlichung": "2026-12-01"},
    {"referenznummer": "10001-2", "stellenangebotsTitel": "Werkstudent IT-Support (m/w/d)", "firma": "Beta AG",
     "stellenlokationen": [{"adresse": {"ort": "Hamburg"}}], "veroeffentlichungszeitraum": {"von": "2026-12-12"},
     "externeURL": "https://beta.example/jobs/2"},
    {"referenznummer": "10001-3", "stellenangebotsTitel": "Bäcker (m/w/d)", "firma": "Brot KG",
     "stellenlokationen": [{"adresse": {"ort": "Hamburg"}}], "veroeffentlichungszeitraum": {"von": "2026-12-11"}},
    {"referenznummer": "10001-4", "stellenangebotsTitel": "Senior Java Architekt", "firma": "Gamma",
     "stellenlokationen": [{"adresse": {"ort": "Hamburg"}}], "veroeffentlichungszeitraum": {"von": "2026-10-01"}},   # zu alt
    {"referenznummer": "10001-1", "stellenangebotsTitel": "Python-Entwickler (m/w/d)", "firma": "Alpha GmbH"},   # doppelt in der Liste
    {"stellenangebotsTitel": "ohne Referenznummer"},
]
BA_DETAILS = {
    "10001-1": {"stellenangebotsBeschreibung": "<p>Wir suchen Python, Docker und Kubernetes. Gehalt 55.000 € bis 65.000 €.</p>"},
    "10001-2": {"stellenangebotsBeschreibung": "IT-Support, Windows, Active Directory, Homeoffice möglich."},
    "10001-3": {"stellenangebotsBeschreibung": "Brot und Brötchen backen, Frühschicht."},
}
PROFILE = {**settings.DEFAULTS["profile"], "text": "Softwareentwicklung mit Python, Docker, Kubernetes, IT-Support",
           "keywords": ["Python"], "locations": ["Hamburg"], "exclude": ["Senior"]}


# ───────── Datenbank ─────────
class DatabaseTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def test_schema_and_version(self):
        db = Database(self.tmp / "a.db")
        self.assertEqual(db.version, len(dbmod.MIGRATIONS))
        tables = {r["name"] for r in db.all("SELECT name FROM sqlite_master WHERE type='table'")}
        for t in ("settings", "jobs", "job_vectors", "feedback", "job_checks", "skills", "questions", "cv_versions",
                  "applications", "runs", "batches", "batch_items", "llm_calls", "events"):
            self.assertIn(t, tables)
        self.assertEqual(db.one("PRAGMA foreign_keys")[0], 1)
        db.close()
        db2 = Database(self.tmp / "a.db")          # erneutes Öffnen migriert nichts doppelt
        self.assertEqual(db2.version, len(dbmod.MIGRATIONS))

    def test_newer_database_is_refused(self):
        db = Database(self.tmp / "b.db")
        db.execute(f"PRAGMA user_version = {len(dbmod.MIGRATIONS) + 1}")
        db.close()
        with self.assertRaisesRegex(RuntimeError, "neuer"):
            Database(self.tmp / "b.db")

    def test_failed_migration_rolls_back(self):
        orig = list(dbmod.MIGRATIONS)
        try:
            dbmod.MIGRATIONS.append("CREATE TABLE extra(x INTEGER); CREATE TABLE extra(x INTEGER);")
            with self.assertRaises(Exception):
                Database(self.tmp / "c.db")
        finally:
            dbmod.MIGRATIONS[:] = orig
        db = Database(self.tmp / "c.db")
        self.assertEqual(db.version, len(orig))
        self.assertIsNone(db.one("SELECT name FROM sqlite_master WHERE name='extra'"))

    def test_constraints(self):
        db = Database(":memory:")
        ins = "INSERT INTO jobs(source, url, url_key, content_hash, title, found_at) VALUES(?,?,?,?,?,?)"
        db.execute(ins, ("ba", "https://x/1", "x/1", "h1", "Dev", dbmod.now()))
        with self.assertRaises(Exception):                                   # gleicher Inhalt
            db.execute(ins, ("rss", "https://x/2", "x/2", "h1", "Dev", dbmod.now()))
        with self.assertRaises(Exception):                                   # gleiche URL
            db.execute(ins, ("rss", "https://x/1", "x/1", "h2", "Dev", dbmod.now()))
        with self.assertRaises(Exception):                                   # Status unbekannt
            db.execute("UPDATE jobs SET status='kaputt'")
        with self.assertRaises(Exception):                                   # Feedback nur ±1
            db.execute("INSERT INTO feedback(job_id, vote, at) VALUES(1, 2, 'x')")
        db.execute("INSERT INTO questions(term, kind, created_at) VALUES('Kubernetes', 'unknown', 'x')")
        with self.assertRaises(Exception):                                   # nie doppelt fragen
            db.execute("INSERT INTO questions(term, kind, created_at) VALUES('kubernetes', 'unknown', 'x')")
        db.execute("UPDATE questions SET status='answered'")
        db.execute("INSERT INTO questions(term, kind, created_at) VALUES('kubernetes', 'unknown', 'x')")

    def test_transaction_rolls_back(self):
        db = Database(":memory:")
        with self.assertRaises(ZeroDivisionError):
            with db.transaction() as c:
                c.execute("INSERT INTO settings(key, value) VALUES('a', '1')")
                1 / 0
        self.assertIsNone(db.get_setting("a"))
        db.set_setting("a", {"x": 1})
        self.assertEqual(db.get_setting("a"), {"x": 1})
        db.log_event("test", note="ü")
        self.assertEqual(json.loads(db.one("SELECT detail FROM events")["detail"]), {"note": "ü"})


# ───────── Begriffs-Katalog ─────────
class CatalogTest(unittest.TestCase):
    def test_agile_inflections(self):
        for text in ("agil", "agile Methoden", "agiler Produktentwicklung", "agilen Arbeitsweisen", "agiles Team", "Agilität"):
            with self.subTest(text=text):
                self.assertEqual(gaps.tokens(text), ["Agile"])
        self.assertEqual(gaps.tokens("Fragile Systeme"), [], "kein Treffer mitten im Wort")


# ───────── Einstellungen ─────────
class SettingsTest(unittest.TestCase):
    def test_defaults_valid_and_merge(self):
        s = settings.validate({}, settings.DEFAULTS)
        self.assertFalse(s["auto_send"])
        self.assertEqual(s["providers"]["verify"]["model"], "claude-sonnet-5-5")
        self.assertEqual(s["providers"]["extract"]["model"], "claude-haiku-5-5")
        s2 = settings.validate({"profile": {"keywords": ["Python", "python", " DevOps "]}, "providers": {"audit": {"model": "claude-opus-5-5"}}}, s)
        self.assertEqual(s2["profile"]["keywords"], ["Python", "DevOps"])
        self.assertEqual(s2["profile"]["radius_km"], 30, "Teiländerung behält den Rest")
        self.assertEqual(s2["providers"]["audit"], {"provider": "anthropic", "model": "claude-opus-5-5"})

    def test_gemini_model_spelling(self):
        lite = "gemini-3.5-flash-lite"
        for name in ("Gemini-3.5-Flash-Lite", "gemini 3.5 flash lite", " Gemini 3.5 Flash‑Lite ", "3.5 flash lite", "Gemini3.5 FlashLite",
                     "gemini_3_5_flash_lite", "models/gemini-3.5-flash-lite", "Google Gemini 3,5 Flash-Lite", "Flash Lite", "flash-lite", lite):
            s = settings.validate({"providers": {"verify": {"provider": "gemini", "model": name}}}, settings.DEFAULTS)
            self.assertEqual(s["providers"]["verify"]["model"], lite, name)
            self.assertEqual(providers.HttpProvider("gemini", "k", name).cfg["model"], lite, name)
        for name in ("gemini-3.8-flash", "gemini-3-flash-preview", "gemini-3.1-pro-preview", "gemini-4-argon"):
            self.assertEqual(ai.normalize_model("gemini", name), name)
        self.assertEqual(ai.normalize_model("custom", "Qwen/Qwen3_8B"), "Qwen/Qwen3_8B")

    def test_rejects_invalid(self):
        bad = [
            {"unbekannt": 1}, {"profile": {"remote": "maybe"}}, {"profile": {"radius_km": True}},
            {"profile": {"offer_types": [True]}}, {"profile": {"offer_types": []}}, {"profile": {"x": 1}},
            {"providers": {"verify": {"provider": "foo", "model": "m"}}}, {"providers": {"verify": {"provider": "anthropic", "model": "a b"}}},
            {"providers": {"verify": {"provider": "custom", "model": "llama3"}}}, {"relevance_threshold": 2},
            {"sources": {"rss": ["ftp://x"]}}, {"smtp": {"from": "kein-mail"}}, {"embedding_model": "x"}, {"auto_send": "ja"},
            {"test_mail": {"host": ""}}, {"test_mail": {"host": "a b"}}, {"test_mail": {"web_url": "javascript:alert(1)"}},
            {"test_mail": {"enabled": "ja"}}, {"test_mail": {"x": 1}},
        ]
        for patch in bad:
            with self.subTest(patch=patch), self.assertRaises(settings.SettingsError):
                settings.validate(patch, settings.DEFAULTS)
        local = {"custom_base_url": "http://localhost:11434/v1", "providers": {"verify": {"provider": "custom", "model": "llama3"}}}
        with self.assertRaises(settings.SettingsError):
            settings.validate(local, settings.DEFAULTS)              # http/lokal nur mit AI_ALLOW_LOCAL=1
        os.environ["AI_ALLOW_LOCAL"] = "1"
        try:
            ok = settings.validate(local, settings.DEFAULTS)
        finally:
            del os.environ["AI_ALLOW_LOCAL"]
        self.assertEqual(ok["providers"]["verify"]["provider"], "custom")

    def test_save_and_load(self):
        db = Database(":memory:")
        self.assertEqual(settings.load(db), settings.DEFAULTS)
        settings.save(db, {"weekly_limit": 5})
        self.assertEqual(settings.load(db)["weekly_limit"], 5)
        stored = db.get_setting("auto")
        del stored["cover_letter"]                         # älterer Stand ohne neues Feld
        db.set_setting("auto", stored)
        self.assertEqual(settings.load(db)["cover_letter"], False)
        self.assertEqual(settings.load(db)["weekly_limit"], 5)


# ───────── Keys ─────────
class KeystoreTest(unittest.TestCase):
    def test_store_mask_delete(self):
        path = Path(tempfile.mkdtemp()) / "secrets.json"
        ks = Keystore(path)
        masked = ks.update({"anthropic": "sk-ant-api03-abcdefgh1234", "smtp_password": "geheim pw"})
        self.assertEqual(masked["anthropic"], "•••1234")
        self.assertEqual(masked["smtp_password"], "•••")
        self.assertNotIn("abcdefgh", json.dumps(masked))
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(ks.get("anthropic"), "sk-ant-api03-abcdefgh1234")
        ks.update({"anthropic": ""})
        self.assertEqual(ks.get("anthropic"), "")
        self.assertEqual(ks.get("smtp_password"), "geheim pw")
        for bad in ({"anthropic": "kurz"}, {"anthropic": "mit leerzeichen 123"}, {"x": "sk-1234567890"}, {"smtp_password": "a\nb"}):
            with self.subTest(bad=bad), self.assertRaises(KeystoreError):
                ks.update(bad)


# ───────── Kosten ─────────
class PricingTest(unittest.TestCase):
    def test_cost(self):
        u = Usage(input_tokens=1_000_000, output_tokens=1_000_000, cache_write_tokens=1_000_000, cache_read_tokens=1_000_000)
        self.assertAlmostEqual(cost_usd("claude-sonnet-5-5", u), 2 + 10 + 2.5 + 0.10)
        self.assertAlmostEqual(cost_usd("claude-haiku-5-5", u, batch=True), (0.10 + 0.50 + 0.125 + 0.01) / 2)
        self.assertIsNone(cost_usd("gemini-3.8-flash", u))


# ───────── Provider ─────────
class ClaudeProviderTest(unittest.TestCase):
    def test_request_shape_and_result(self):
        with MockAnthropic() as mock:
            p = providers.ClaudeProvider("", "claude-sonnet-5-5", client=mock.client())
            r = p.complete(providers.JsonRequest(system="SYS", context="LEBENSLAUF", text="ANZEIGE", schema=SCHEMA, max_tokens=500))
            self.assertTrue(r.ok, r.error)
            self.assertEqual(r.data, {"ok": True})
            self.assertEqual((r.usage.input_tokens, r.usage.cache_write_tokens), (100, 1000))
            req = mock.requests[-1]
            body, h = req["body"], req["headers"]
            self.assertEqual(req["path"].split("?")[0], "/v1/messages")
            self.assertIn("server-side-fallback-2026-07-01", h.get("anthropic-beta", ""))
            self.assertEqual(body["fallbacks"], "default")
            self.assertNotIn("temperature", body)
            self.assertNotIn("tool_choice", body)
            self.assertEqual(body["output_config"], {"format": {"type": "json_schema", "schema": SCHEMA}, "effort": "low"})
            self.assertEqual(body["max_tokens"], 500 + 2048)
            self.assertEqual([b["text"] for b in body["system"]], ["SYS", "LEBENSLAUF"])
            self.assertNotIn("cache_control", body["system"][0])
            self.assertEqual(body["system"][1]["cache_control"], {"type": "ephemeral"})
            self.assertEqual(body["messages"], [{"role": "user", "content": "ANZEIGE"}])

            h = providers.ClaudeProvider("", "claude-haiku-5-5", client=mock.client())
            h.complete(providers.JsonRequest(system="SYS", text="T", schema=SCHEMA))
            body = mock.requests[-1]["body"]
            self.assertNotIn("fallbacks", body)
            self.assertNotIn("anthropic-beta", mock.requests[-1]["headers"])
            self.assertEqual(body["system"][0]["cache_control"], {"type": "ephemeral"}, "ohne Kontext: Systemprompt cachen")

            old = providers.ClaudeProvider("", "claude-haiku-4-5", client=mock.client())
            old.complete(providers.JsonRequest(system="S", text="T", schema=SCHEMA, max_tokens=300))
            body = mock.requests[-1]["body"]
            self.assertEqual(body["max_tokens"], 300)
            self.assertNotIn("effort", body["output_config"])

    def test_errors(self):
        with MockAnthropic() as mock:
            p = providers.ClaudeProvider("", "claude-haiku-5-5", client=mock.client())
            req = providers.JsonRequest(system="S", text="T", schema=SCHEMA)
            mock.stop_reason = "refusal"
            self.assertIn("abgelehnt", p.complete(req).error)
            mock.stop_reason = "max_tokens"
            self.assertIn("abgeschnitten", p.complete(req).error)
            mock.stop_reason, mock.raw_text = "end_turn", "kein json"
            self.assertFalse(p.complete(req).ok)
            mock.raw_text = "[1, 2]"
            self.assertFalse(p.complete(req).ok)
            mock.raw_text, mock.status = None, 401
            with self.assertRaises(providers.ProviderError) as cm:
                p.complete(req)
            self.assertIn("abgelehnt", str(cm.exception))
            self.assertFalse(cm.exception.retry)
            self.assertNotIn("sk-ant", str(cm.exception))

    def test_batch(self):
        with MockAnthropic() as mock:
            p = providers.ClaudeProvider("", "claude-haiku-5-5", client=mock.client())
            items = {f"job-{i}": providers.JsonRequest(system="S", text=f"T{i}", schema=SCHEMA) for i in range(3)}
            items["job-9-err"] = providers.JsonRequest(system="S", text="x", schema=SCHEMA)
            items["job-8-exp"] = providers.JsonRequest(system="S", text="x", schema=SCHEMA)
            bid = p.submit_batch(items)
            sent = mock.requests[-1]["body"]["requests"]
            self.assertEqual([r["custom_id"] for r in sent], list(items))
            self.assertTrue(all("fallbacks" not in r["params"] and "temperature" not in r["params"] for r in sent))
            self.assertIsNone(p.poll_batch(bid))
            mock.batches[bid]["status"] = "ended"
            res = p.poll_batch(bid)
            self.assertEqual(set(res), set(items))
            self.assertTrue(all(res[f"job-{i}"].ok for i in range(3)))
            self.assertFalse(res["job-9-err"].ok)
            self.assertEqual(res["job-8-exp"].error, "expired")
            with self.assertRaises(ValueError):
                p.submit_batch({"ungültig id": items["job-0"]})
            with self.assertRaises(ValueError):
                p.submit_batch({})


class HttpProviderTest(unittest.TestCase):
    def test_openai_compatible(self):
        os.environ["AI_ALLOW_LOCAL"] = "1"
        try:
            with MockOpenAI({"ok": True}) as mock:
                p = providers.HttpProvider("custom", "", "llama3", mock.url)
                r = p.complete(providers.JsonRequest(system="S", context="CV", text="T", schema=SCHEMA))
                self.assertTrue(r.ok)
                body = mock.requests[-1]["body"]
                self.assertEqual(body["model"], "llama3")
                self.assertEqual(body["messages"][0], {"role": "system", "content": "S\n\nCV"})
                self.assertEqual(body["tools"][0]["function"]["parameters"], SCHEMA)
        finally:
            del os.environ["AI_ALLOW_LOCAL"]
        with self.assertRaises(providers.ProviderError):
            providers.HttpProvider("custom", "", "llama3", "http://localhost:11434/v1")   # ohne AI_ALLOW_LOCAL nur https


class FactoryTest(unittest.TestCase):
    def test_make_provider_and_log(self):
        tmp = Path(tempfile.mkdtemp())
        ks = Keystore(tmp / "s.json")
        s = settings.DEFAULTS
        env = os.environ.pop("ANTHROPIC_API_KEY", None)
        try:
            with self.assertRaisesRegex(providers.ProviderError, "Kein Anthropic-Key"):
                providers.make_provider("verify", s, ks)
            ks.update({"anthropic": "sk-ant-api03-abcdefgh1234"})
            p = providers.make_provider("verify", s, ks)
            self.assertIsInstance(p, providers.ClaudeProvider)
            self.assertEqual(p.model, "claude-sonnet-5-5")
            s2 = settings.validate({"providers": {"extract": {"provider": "gemini", "model": "gemini-3.8-flash"}}}, s)
            with self.assertRaisesRegex(providers.ProviderError, "gemini"):
                providers.make_provider("extract", s2, ks)
            with self.assertRaises(ValueError):
                providers.make_provider("unbekannt", s, ks)
        finally:
            if env is not None:
                os.environ["ANTHROPIC_API_KEY"] = env
        db = Database(":memory:")
        r = providers.Result({"ok": True}, Usage(input_tokens=1000, output_tokens=100), "claude-haiku-5-5")
        cost = providers.log_call(db, "extract", "anthropic", r, batch=True)
        self.assertAlmostEqual(cost, (1000 * 0.10 + 100 * 0.50) / 1e6 / 2)
        row = db.one("SELECT * FROM llm_calls")
        self.assertEqual((row["step"], row["batch"], row["ok"], row["input_tokens"]), ("extract", 1, 1, 1000))


# ───────── Etappe 2: Quellen, Filter, Embeddings, Suchlauf ─────────
class SourcesTest(unittest.TestCase):
    def test_ba_search_and_enrich(self):
        with MockBA(BA_OFFERS, BA_DETAILS) as ba:
            os.environ.update(ba.env)
            try:
                prof = {**PROFILE, "keywords": ["Python", "IT-Support"], "offer_types": [1, 34], "remote": "only"}
                qs = sources.ba_queries(prof)
                self.assertEqual(len(qs), 4)
                self.assertEqual(qs[0], {"angebotsart": 1, "size": 50, "page": 1, "veroeffentlichtseit": 14, "was": "Python",
                                         "wo": "Hamburg", "umkreis": 30, "arbeitszeit": "ho"})
                found, errors = sources.ba_search(PROFILE)
                self.assertEqual(errors, [])
                self.assertEqual([j.external_id for j in found], ["10001-1", "10001-2", "10001-3", "10001-4"])
                self.assertTrue(all(r["key"] == "jobboerse-jobsuche" for r in ba.requests))
                j = found[0]
                self.assertEqual((j.title, j.company, j.location, j.posted_at), ("Python-Entwickler (m/w/d)", "Alpha GmbH", "20095, Hamburg", "2026-12-10"))
                self.assertEqual(j.url, "https://www.arbeitsagentur.de/jobsuche/jobdetail/10001-1")
                self.assertEqual(found[1].raw, {"externeUrl": "https://beta.example/jobs/2"})
                sources.ba_enrich(j)
                self.assertIn("Python, Docker und Kubernetes", j.text)
                self.assertNotIn("<p>", j.text)
                with self.assertRaises(sources.SourceError):
                    sources.ba_enrich(sources.RawJob("ba", "unbekannt", "u", "t"))
                ba.offers = "kaputt"
                found, errors = sources.ba_search(PROFILE)
                self.assertEqual(found, [])
            finally:
                [os.environ.pop(k) for k in ba.env]

    def test_adzuna_arbeitnow(self):
        with MockBA([], {}) as ba:
            ba.adzuna = [
                {"id": "4711", "title": "Werkstudent DevOps (m/w/d)", "company": {"display_name": "Delta GmbH"},
                 "location": {"display_name": "Norderstedt, Kreis Segeberg"}, "redirect_url": "https://www.adzuna.de/land/ad/4711?utm_source=x",
                 "created": "2026-12-14T08:00:00Z", "description": "Docker, Linux und CI/CD …", "salary_min": 30000, "salary_max": 36000,
                 "salary_is_predicted": "0"},
                {"id": "4712", "title": "Geschätzt", "redirect_url": "https://www.adzuna.de/land/ad/4712", "salary_min": 50000, "salary_is_predicted": "1"},
                {"id": "4713", "title": "ohne Link"}, "kaputt"]
            now = int(datetime(2026, 12, 14, tzinfo=timezone.utc).timestamp())
            ba.arbeitnow = [
                {"slug": "python-dev-hh", "title": "Python Developer", "company_name": "Epsilon", "location": "Hamburg", "remote": False,
                 "url": "https://www.arbeitnow.com/jobs/python-dev-hh", "tags": ["Python"], "description": "<p>Backend mit Python</p>", "created_at": now},
                {"slug": "python-remote", "title": "Senior Python Engineer", "company_name": "Zeta", "location": "Berlin", "remote": True,
                 "url": "https://www.arbeitnow.com/jobs/python-remote", "tags": [], "description": "Python", "created_at": now},
                {"slug": "python-berlin", "title": "Python Dev", "company_name": "Eta", "location": "Berlin", "remote": False,
                 "url": "https://www.arbeitnow.com/jobs/python-berlin", "tags": [], "description": "", "created_at": now},
                {"slug": "baecker", "title": "Bäcker", "company_name": "Brot", "location": "Hamburg", "remote": False,
                 "url": "https://www.arbeitnow.com/jobs/baecker", "tags": [], "description": "Brötchen", "created_at": now}]
            os.environ.update(ba.env)
            try:
                prof = {**PROFILE, "keywords": ["Python", "Werkstudent DevOps"]}
                self.assertEqual(sources.adzuna_queries(prof)[0], {"results_per_page": 50, "max_days_old": 14, "content-type": "application/json",
                                                                  "what": "Python", "where": "Hamburg", "distance": 30})
                found, errors = sources.adzuna_search(prof, "", "")
                self.assertEqual((found, len(errors)), ([], 1))
                found, errors = sources.adzuna_search(prof, "adzid1", "falscher-key")
                self.assertEqual(found, [])
                self.assertEqual(len(errors), 1, "bei 401 keine weiteren Anfragen")
                self.assertNotIn("falscher-key", errors[0])
                found, errors = sources.adzuna_search(prof, "adzid1", "adz-key-123456")
                self.assertEqual((errors, [j.external_id for j in found]), ([], ["4711", "4712"]))
                j = found[0]
                self.assertEqual((j.source, j.company, j.location, j.posted_at, j.salary_min, j.salary_max),
                                 ("adzuna", "Delta GmbH", "Norderstedt, Kreis Segeberg", "2026-12-14", 30000, 36000))
                self.assertIsNone(found[1].salary_min, "geschätztes Gehalt wird nicht übernommen")
                self.assertIsNone(filters.hard_filter(j, prof, date(2026, 12, 15)), "Umkreis-Treffer von Adzuna nicht als anderer Ort aussortieren")
                found, errors = sources.arbeitnow_search(prof)
                self.assertEqual((errors, [j.external_id for j in found]), ([], ["python-dev-hh", "python-remote"]))
                self.assertEqual((found[0].text, found[0].posted_at, found[1].remote), ("Backend mit Python", "2026-12-14", True))
                keys = Keystore(Path(tempfile.mkdtemp()) / "s.json")
                keys.update({"adzuna_id": "adzid1", "adzuna_key": "adz-key-123456"})
                with self.assertRaises(KeystoreError):
                    keys.update({"adzuna_id": "a b"})
                srcs = {**settings.DEFAULTS["sources"], "ba": False, "adzuna": True}
                found, errors = pipeline.default_search(prof, srcs, keys)
                self.assertEqual((errors, sorted(j.source for j in found)), ([], ["adzuna", "adzuna", "arbeitnow", "arbeitnow"]))
            finally:
                [os.environ.pop(k) for k in ba.env]

    def test_ba_employment_queries(self):
        base = {**PROFILE, "keywords": ["Python", "Linux"]}
        self.assertNotIn("arbeitszeit", sources.ba_queries(base)[0])
        q = sources.ba_queries({**base, "employment": ["werkstudent"]})
        self.assertEqual([(x.get("was"), x.get("arbeitszeit"), x["angebotsart"]) for x in q],
                         [("Werkstudent", None, 1), ("Python", "tz", 1), ("Linux", "tz", 1)])
        q = sources.ba_queries({**base, "employment": ["minijob", "teilzeit"]})
        self.assertEqual({x.get("arbeitszeit") for x in q}, {"tz;mj"})
        self.assertEqual({x.get("arbeitszeit") for x in sources.ba_queries({**base, "employment": ["werkstudent", "vollzeit"]})}, {None})
        q = sources.ba_queries({**base, "employment": ["praktikum"]})
        self.assertEqual({(x["angebotsart"], x.get("arbeitszeit")) for x in q}, {(34, None)})
        q = sources.ba_queries({**base, "employment": ["ausbildung"]})
        self.assertEqual({(x["angebotsart"], x.get("arbeitszeit")) for x in q}, {(4, None)})
        q = sources.ba_queries({**base, "employment": ["teilzeit", "praktikum", "ausbildung"]})
        self.assertEqual(sorted({(x["angebotsart"], x.get("arbeitszeit")) for x in q}), [(1, "tz"), (4, None), (34, None)])
        self.assertEqual(sources.ba_offer_types({**base, "employment": [], "offer_types": [4]}), [4], "alte Einstellung ohne Auswahl")
        o = {"referenznummer": "1-2-A", "stellenangebotsTitel": "Mechatroniker*in", "arbeitszeitVollzeit": True, "stellenangebotsart": "AUSBILDUNG"}
        job = sources.ba_parse_offer(o)
        self.assertEqual(job.raw, {"arbeitszeit": ["vz", "ausbildung"]})
        self.assertIsNone(filters.employment_reason(job, ["ausbildung"]))
        self.assertEqual(filters.employment_reason(job, ["werkstudent"]), "Anstellungsart: Ausbildung/Duales Studium, Vollzeit")
        o = {"referenznummer": "1-2-S", "stellenangebotsTitel": "Dev", "arbeitszeitVollzeit": True, "arbeitszeitTeilzeitFlexibel": False}
        self.assertEqual(sources.ba_parse_offer(o).raw, {"arbeitszeit": ["vz"]})
        self.assertEqual(settings.validate({"profile": {"employment": ["vollzeit", "werkstudent", "werkstudent"]}}, settings.DEFAULTS)["profile"]["employment"],
                         ["werkstudent", "vollzeit"])
        with self.assertRaises(settings.SettingsError):
            settings.validate({"profile": {"employment": ["festanstellung"]}}, settings.DEFAULTS)

    def test_ba_parse_formats(self):
        new = sources.ba_parse_offer({            # gekürzt aus einer echten Antwort (15.12.2026)
            "stellenangebotsTitel": "Python-Entwickler (w/m/d) - Hybrid", "verguetungsangabe": "JAHRESGEHALT",
            "gehaltsspanneVon": 60000.0, "gehaltsspanneBis": 80000.0,
            "stellenlokationen": [{"adresse": {"strasse": "Kleine Reichenstraße 5", "plz": "20457", "ort": "Hamburg"}}],
            "homeofficemoeglich": True, "veroeffentlichungszeitraum": {"von": "2026-12-06"},
            "datumErsteVeroeffentlichung": "2026-12-06", "externeURL": "https://germantechjobs.de/jobs/x",
            "hauptberuf": "Softwareentwickler/in", "firma": "Vertec AG", "referenznummer": "17338-c2de5ff0cd55000215-S"})
        self.assertEqual((new.external_id, new.title, new.company, new.location, new.posted_at, new.remote,
                          new.salary_min, new.salary_max, new.raw),
                         ("17338-c2de5ff0cd55000215-S", "Python-Entwickler (w/m/d) - Hybrid", "Vertec AG", "20457, Hamburg",
                          "2026-12-06", True, 60000, 80000, {"externeUrl": "https://germantechjobs.de/jobs/x"}))
        old = sources.ba_parse_offer({"refnr": "10001-1", "titel": "Python-Entwickler", "arbeitgeber": "Alpha GmbH",
                                      "arbeitsort": {"plz": "20095", "ort": "Hamburg"}, "aktuelleVeroeffentlichungsdatum": "2026-12-10",
                                      "externeUrl": "https://a.example/1"})
        self.assertEqual((old.external_id, old.company, old.location, old.posted_at, old.remote, old.salary_min),
                         ("10001-1", "Alpha GmbH", "20095, Hamburg", "2026-12-10", None, None))
        self.assertIsNone(sources.ba_parse_offer({"stellenangebotsTitel": "x"}))
        self.assertIsNone(sources.ba_parse_offer({"referenznummer": "1", "stellenlokationen": "kaputt"}))
        with self.assertRaisesRegex(sources.SourceError, "Webseite"):
            sources.rss_parse(b"<!DOCTYPE html><html><body>Jobs</body></html>", "https://www.stepstone.de/jobs")
        if os.environ.get("BA_LIVE") == "1":                                  # echte API (Netz): python tests/test_auto.py mit BA_LIVE=1
            found, errors = sources.ba_search({**PROFILE, "keywords": ["Python"], "max_age_days": 30})
            self.assertEqual(errors, [])
            self.assertGreater(len(found), 0, "Bundesagentur liefert keine Stellen: Antwortformat prüfen")
            j = sources.ba_enrich(found[0])
            self.assertGreater(len(j.text), 100)

    def test_rss_and_atom(self):
        rss = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>Jobs</title>
            <item><title>DevOps Engineer</title><link>https://jobs.example/a?utm_source=x</link>
            <description>&lt;p&gt;Terraform &amp;amp; AWS&lt;/p&gt;</description><pubDate>Fri, 11 Dec 2026 10:00:00 +0100</pubDate><guid>a1</guid></item>
            <item><title>Ohne Link</title></item>
            <item><title>FTP</title><link>ftp://x</link></item></channel></rss>"""
        items = sources.rss_parse(rss, "https://jobs.example/feed")
        self.assertEqual(len(items), 1)
        self.assertEqual((items[0].title, items[0].posted_at, items[0].external_id), ("DevOps Engineer", "2026-12-11", "a1"))
        self.assertIn("Terraform & AWS", items[0].text)
        atom = b"""<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Data Engineer</title>
            <link rel="alternate" href="https://jobs.example/b"/><id>b1</id><updated>2026-12-13T08:00:00Z</updated>
            <summary>Spark und SQL</summary></entry></feed>"""
        items = sources.rss_parse(atom, "f")
        self.assertEqual((items[0].url, items[0].posted_at, items[0].text), ("https://jobs.example/b", "2026-12-13", "Spark und SQL"))
        with self.assertRaises(sources.SourceError):
            sources.rss_parse(b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><rss/>', "f")
        with self.assertRaises(sources.SourceError):
            sources.rss_parse(b"kein xml", "f")


class FiltersTest(unittest.TestCase):
    def job(self, **kw):
        base = dict(source="rss", external_id="x", url="https://www.Jobs.example/a/?utm_source=x&id=5#top", title="Python Dev (m/w/d)",
                    company="Alpha", location="20095, Hamburg", text="")
        base.update(kw)
        return sources.RawJob(**base)

    def test_employment(self):
        det = lambda **kw: filters.detect_employment(self.job(**kw))
        self.assertEqual(det(title="Werkstudent DevOps (m/w/d)", raw={"arbeitszeit": ["vz"]}), {"werkstudent"}, "Titel hat Vorrang")
        self.assertEqual(det(title="Working Student Platform"), {"werkstudent"})
        self.assertEqual(det(title="Python Dev", raw={"arbeitszeit": ["vz"]}), {"vollzeit"})
        self.assertEqual(det(title="Python Dev", text="Teilzeit, 20 Std./Woche, flexible Zeiten"), {"teilzeit"})
        self.assertEqual(det(title="Python Dev", text="40 Stunden pro Woche"), {"vollzeit"})
        self.assertEqual(det(title="Dev", raw={"contract_time": "part_time"}), {"teilzeit"})
        self.assertEqual(det(title="Dev", raw={"job_types": ["Full-Time"]}), {"vollzeit"})
        self.assertEqual(det(title="Aushilfe", text="Minijob auf 556 € Basis"), {"minijob"})
        self.assertEqual(det(title="Praktikum IT (m/w/d)"), {"praktikum"})
        self.assertEqual(det(title="Ausbildung zum Fachinformatiker (m/w/d)"), {"ausbildung"})
        self.assertEqual(det(title="Duales Studium Informatik"), {"ausbildung"})
        self.assertEqual(det(title="Python Dev", text="Vollzeit. Abgeschlossene Ausbildung oder Studium."), {"vollzeit"},
                         "Ausbildung als Voraussetzung ist keine Ausbildungsstelle")
        self.assertEqual(det(title="Dev", text=""), set())
        reason = filters.employment_reason
        ws = ["werkstudent"]
        self.assertIsNone(reason(self.job(title="Python Dev"), []))
        self.assertEqual(reason(self.job(title="Python Dev", raw={"arbeitszeit": ["vz"]}), ws, partial=True), "Anstellungsart: Vollzeit")
        self.assertIsNone(reason(self.job(title="Python Dev"), ws, partial=True), "ohne Angaben erst nach dem Detailabruf entscheiden")
        self.assertEqual(reason(self.job(title="Python Dev", text="spannende Aufgaben"), ws), "Anstellungsart nicht erkennbar")
        self.assertIsNone(reason(self.job(title="Python Dev", text="spannende Aufgaben"), ["werkstudent", "vollzeit"]))
        self.assertIsNone(reason(self.job(title="Python Dev", text="Wir suchen Werkstudenten (20 h/Woche), später Übernahme in Vollzeit"), ws))
        self.assertIsNone(reason(self.job(title="Python Dev", text="Vollzeit oder Teilzeit"), ["teilzeit"]))
        prof = {**PROFILE, "employment": ["werkstudent"]}
        self.assertEqual(filters.hard_filter(self.job(title="Senior Python Dev", text="Vollzeit"), {**prof, "exclude": []}), "Anstellungsart: Vollzeit")

    def test_keys(self):
        self.assertEqual(filters.url_key(self.job()), "jobs.example/a?id=5")
        self.assertEqual(filters.url_key(self.job(source="ba", external_id="10-1")), "ba:10-1")
        a, b = self.job(), self.job(title="Python Dev (w/m/d)", url="https://other.example/x", location="Hamburg")
        self.assertEqual(filters.content_hash(a), filters.content_hash(b), "gleiche Stelle auf anderem Portal")
        self.assertNotEqual(filters.content_hash(a), filters.content_hash(self.job(company="Beta")))
        self.assertNotEqual(filters.content_hash(self.job(company="", text="A")), filters.content_hash(self.job(company="", text="B")))

    def test_detect(self):
        self.assertTrue(filters.detect_remote(self.job(text="Homeoffice nach Absprache")))
        self.assertIsNone(filters.detect_remote(self.job(text="Vor Ort in Hamburg")))
        self.assertEqual(filters.detect_salary(self.job(text="45.000 – 55.000 € brutto")), (45000, 55000))
        self.assertEqual(filters.detect_salary(self.job(text="4.500 € im Monat")), (None, None))
        self.assertEqual(filters.detect_salary(self.job(text="ab 60000 EUR")), (60000, 60000))

    def test_hard_filter(self):
        from datetime import date
        today, p = date(2026, 12, 15), {**PROFILE}
        f = lambda j, **kw: filters.hard_filter(j, {**p, **kw}, today)
        self.assertIsNone(f(self.job()))
        self.assertIn("Senior", f(self.job(title="Senior Python Dev")))
        self.assertIsNone(f(self.job(title="Seniorenbetreuung IT")), "nur ganze Wörter")
        self.assertEqual(f(self.job(), remote="only"), "nicht remote")
        self.assertIsNone(f(self.job(text="100 % remote"), remote="only"))
        self.assertEqual(f(self.job(text="100 % remote"), remote="no"), "nur remote")
        self.assertIn("Gehalt", f(self.job(text="40.000 €"), salary_min=50000))
        self.assertIsNone(f(self.job(text="keine Angabe"), salary_min=50000), "unbekanntes Gehalt filtert nicht")
        self.assertIn("älter", f(self.job(posted_at="2026-11-01")))
        self.assertEqual(f(self.job(location="München")), "anderer Ort")
        self.assertIsNone(f(self.job(location="München", text="remote")))
        self.assertIsNone(f(self.job(location="")))
        self.assertIsNone(filters.hard_filter(self.job(), {**p, "remote": "only"}, today, partial=True), "Vorprüfung ohne Text")


class EmbedTest(unittest.TestCase):
    def test_score_and_feedback(self):
        db, emb = Database(":memory:"), embed.HashEmbedder()
        ids = []
        for title, text in (("Python Entwickler", "python docker kubernetes"), ("Bäcker", "brot backen brötchen"),
                            ("IT-Support", "windows support active directory")):
            ids.append(db.execute("INSERT INTO jobs(source, content_hash, title, found_at, text) VALUES('rss',?,?,?,?)",
                                  (title, title, dbmod.now(), text)).lastrowid)
        self.assertEqual(embed.store_vectors(db, emb, ids), 3)
        self.assertEqual(embed.store_vectors(db, emb, ids), 0, "vorhandene Vektoren nicht neu berechnen")
        self.assertEqual(embed.rescore(db, emb, {**PROFILE, "text": "", "keywords": []}), 0, "ohne Profil kein Score")
        self.assertEqual(embed.rescore(db, emb, {**PROFILE, "text": "python docker", "keywords": []}), 3)
        score = lambda i: db.one("SELECT score FROM jobs WHERE id=?", (i,))[0]
        self.assertGreater(score(ids[0]), score(ids[1]))
        before = score(ids[2])
        pipeline.set_feedback(db, emb, {**PROFILE, "text": "python docker", "keywords": []}, ids[2], 1)
        self.assertGreater(score(ids[2]), before, "👍 hebt ähnliche Stellen an")
        pipeline.set_feedback(db, emb, {**PROFILE, "text": "python docker", "keywords": []}, ids[2], 0)
        self.assertAlmostEqual(score(ids[2]), before, places=5)
        with self.assertRaises(LookupError):
            pipeline.set_feedback(db, emb, PROFILE, 999, 1)
        with self.assertRaises(ValueError):
            pipeline.set_feedback(db, emb, PROFILE, ids[0], 2)


class PipelineTest(unittest.TestCase):
    def test_run_search(self):
        from datetime import date
        db, emb = Database(":memory:"), embed.HashEmbedder()
        cfg = settings.validate({"profile": PROFILE, "relevance_threshold": 0.1}, settings.DEFAULTS)
        with MockBA(BA_OFFERS, BA_DETAILS) as ba:
            os.environ.update(ba.env)
            try:
                r = pipeline.run_search(db, cfg, emb, today=date(2026, 12, 15))
                details = [q for q in ba.requests if "jobdetails" in q["path"]]
                self.assertEqual(len(details), 3, "Details nur für Stellen, die die Vorprüfung bestehen")
                self.assertEqual({k: r[k] for k in ("found", "duplicates", "filtered", "new", "scored")},
                                 {"found": 4, "duplicates": 0, "filtered": 1, "new": 3, "scored": 3}, r)
                rows = {x["external_id"]: x for x in db.all("SELECT * FROM jobs")}
                self.assertEqual(rows["10001-4"]["status"], "filtered")
                self.assertIn("Senior", rows["10001-4"]["filter_reason"])
                self.assertEqual(rows["10001-1"]["status"], "scored")
                self.assertEqual((rows["10001-1"]["salary_min"], rows["10001-1"]["salary_max"]), (55000, 65000))
                self.assertEqual(rows["10001-2"]["remote"], 1)
                self.assertGreater(rows["10001-1"]["score"], rows["10001-3"]["score"])
                run = db.one("SELECT * FROM runs")
                self.assertEqual(run["status"], "done")
                n = len(ba.requests)
                r2 = pipeline.run_search(db, cfg, emb, today=date(2026, 12, 15))
                self.assertEqual((r2["new"], r2["duplicates"]), (0, 4), "zweiter Lauf: alles bekannt")
                self.assertEqual(len(ba.requests) - n, 1, "keine erneuten Detailabrufe")
                ba.details = {}
                ba.offers = [{"referenznummer": "10001-9", "stellenangebotsTitel": "Python Dev", "firma": "Delta", "veroeffentlichungszeitraum": {"von": "2026-12-14"}}]
                r3 = pipeline.run_search(db, cfg, emb, today=date(2026, 12, 15))
                self.assertEqual((r3["enrichFailed"], r3["new"]), (1, 0))
                self.assertIsNone(db.one("SELECT 1 FROM jobs WHERE external_id='10001-9'"), "beim nächsten Lauf erneut versuchen")
            finally:
                [os.environ.pop(k) for k in ba.env]

    def test_refilter_employment(self):
        db = Database(":memory:")
        full = _job(db, "Python Developer", "Vollzeit, 40 Stunden pro Woche", 0.8)
        ws = _job(db, "Werkstudent Python", "", 0.7)
        unknown = _job(db, "DevOps Engineer", "Spannende Aufgaben", 0.6)
        applied = _job(db, "Backend Developer", "Vollzeit", 0.5, status="ready")
        db.execute("INSERT INTO applications(job_id, created_at, updated_at) VALUES(?, '2026-12-15', '2026-12-15')", (applied,))
        r = pipeline.refilter(db, {**PROFILE, "employment": ["werkstudent"]})
        self.assertEqual(r, {"filtered": 2, "restored": 0})
        st = {row["id"]: (row["status"], row["filter_reason"]) for row in db.all("SELECT id, status, filter_reason FROM jobs")}
        self.assertEqual(st[full], ("filtered", "Anstellungsart: Vollzeit"))
        self.assertEqual(st[unknown], ("filtered", "Anstellungsart nicht erkennbar"))
        self.assertEqual(st[ws][0], "scored")
        self.assertEqual(st[applied][0], "ready", "Stellen mit Bewerbung bleiben")
        r = pipeline.refilter(db, {**PROFILE, "employment": []})
        self.assertEqual(r, {"filtered": 0, "restored": 2})
        self.assertEqual({row["status"] for row in db.all("SELECT status FROM jobs WHERE id IN (?, ?)", (full, unknown))}, {"scored"})

    def test_cross_source_dedupe_and_busy(self):
        db, emb = Database(":memory:"), embed.HashEmbedder()
        cfg = settings.validate({"profile": {**PROFILE, "locations": []}}, settings.DEFAULTS)
        a = sources.RawJob("rss", "1", "https://a.example/1", "Python Dev (m/w/d)", "Alpha", "Hamburg", text="python")
        b = sources.RawJob("rss", "2", "https://b.example/9", "Python Dev (w/m/d)", "Alpha", "Hamburg", text="python")
        r = pipeline.run_search(db, cfg, emb, search=lambda p, s: ([a, b], ["Quelle X: HTTP 500"]))
        self.assertEqual((r["new"], r["duplicates"], r["errors"]), (1, 1, ["Quelle X: HTTP 500"]))
        self.assertIn("HTTP 500", db.one("SELECT error FROM runs")["error"])
        pipeline.RUN_LOCK.acquire()
        try:
            with self.assertRaises(pipeline.RunBusy):
                pipeline.run_search(db, cfg, emb, search=lambda p, s: ([], []))
        finally:
            pipeline.RUN_LOCK.release()

        def boom(p, s):
            raise RuntimeError("kaputt")
        with self.assertRaises(RuntimeError):
            pipeline.run_search(db, cfg, emb, search=boom)
        last = db.one("SELECT * FROM runs ORDER BY id DESC LIMIT 1")
        self.assertEqual((last["status"], last["error"]), ("failed", "RuntimeError: kaputt"))


JOB_TEXT = """Wir sind ein Softwarehaus in Hamburg.
Deine Aufgaben:
• Backend-Entwicklung mit Python
Dein Profil:
• Studium der Informatik oder vergleichbar
• Sehr gute Kenntnisse in Python und Docker
• Deutsch fließend
Wünschenswert:
• Erfahrung mit Kubernetes
Wir bieten:
• Obstkorb und Homeoffice"""
CV = {"personal": {"name": "Max Muster", "title": "Werkstudent IT", "email": "max@example.org", "phone": "+49 170 1234567"},
      "summary": {"text": "Informatikstudent mit Fokus auf Backend."},
      "experience": [{"jobtitle": "IT-Werkstudent", "company": "Beispiel GmbH", "start": "4/2026", "end": "jetzt",
                      "desc": "- Support\n- Python-Tools, Kontakt: max@example.org"}],
      "education": [{"degree": "B.Sc. Informatik", "school": "TU Hamburg", "start": "2023", "end": "Heute"}],
      "skills": [{"name": "Python, Docker"}], "languages": [{"name": "Deutsch", "level": "Muttersprache"}],
      "projects": [], "certifications": [], "hobbies": {"text": ""}}


TAILOR_PATCHES = [
    {"section": "experience", "index": 0, "field": "desc", "old": "- Python-Tools", "new": "- Entwicklung von Python-Tools mit Docker", "reason": "Wortlaut der Anzeige"},
    {"section": "summary", "index": -1, "field": "text", "old": "Fokus auf Backend", "new": "Fokus auf Backend und Kubernetes", "reason": "Anforderung"},
    {"section": "skills", "index": 0, "field": "name", "old": "Rust", "new": "Rust, Go", "reason": "x"},
    {"section": "experience", "index": 5, "field": "desc", "old": "a", "new": "b", "reason": "x"},
]


def check_reply(body: dict) -> dict:
    """Claude: Antwort je Schritt (am Schema erkennbar)."""
    return reply_for(body["output_config"]["format"]["schema"]["properties"], body["messages"][0]["content"])


def reply_for(props: dict, text: str) -> dict:
    """Antwort je Schritt (am Schema erkennbar). Bäcker-Stellen passen nicht."""
    if "summary" in props:
        return {"summary": "Versandfehler prüfen, dann nachfassen."}
    if "patches" in props:
        return {"patches": TAILOR_PATCHES}
    if "letter" in props:
        return {"letter": "Sehr geehrte Damen und Herren,\n\nmit Python und Docker arbeite ich täglich, Jenkins kenne ich auch.\n\nMit freundlichen Grüßen"}
    if "items" in props:                                   # Gap-Check: Kubernetes ist „ähnlich“ (Docker), Rest unbekannt
        import re as _re
        out = []
        for i, term in _re.findall(r"^(\d+)\. (.+) \((?:Muss|Kann)\)$", text, _re.M):
            if "Kubernetes" in term:
                out.append({"id": int(i), "kind": "similar", "cv_evidence": "", "suggestion": "Docker (Container)"})
            elif "Git" == term:
                out.append({"id": int(i), "kind": "renamed", "cv_evidence": "Python-Tools", "suggestion": "Git"})
            else:
                out.append({"id": int(i), "kind": "unknown", "cv_evidence": "", "suggestion": ""})
        return {"items": out}
    if "decision" in props:
        bad = "Bäcker" in text or "Brot" in text
        return {"decision": "passt_nicht" if bad else "passt", "seniority": "passt", "field_match": not bad,
                "dealbreakers": ["Fachfremd"] if bad else [], "reason": "Fachfremd." if bad else "Passt zum Profil."}
    return {"muss": ["Studium der Informatik", "Python", "Docker", "Deutsch fließend"], "kann": ["Kubernetes"],
            "keywords": ["Python", "Docker", "Kubernetes", "Informatik"]}


class MockGemini:
    """Gemini generateContent mit erzwungenem Funktionsaufruf. Antwortet wie reply_for."""

    def __init__(self):
        outer = self
        self.requests: list[dict] = []

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
                outer.requests.append({"path": self.path, "body": body, "key": self.headers.get("x-goog-api-key")})
                fd = body["tools"][0]["functionDeclarations"][0]
                args = reply_for(fd["parameters"]["properties"], body["contents"][0]["parts"][-1]["text"])
                b = json.dumps({"candidates": [{"content": {"parts": [{"functionCall": {"name": fd["name"], "args": args}}]}}]}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def __enter__(self):
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *a):
        self.httpd.shutdown()
        self.httpd.server_close()


def _job(db, title, text, score, status="scored"):
    import hashlib
    return db.execute("""INSERT INTO jobs(source, title, company, location, content_hash, found_at, text, status, score)
                         VALUES('rss', ?, 'Alpha', 'Hamburg', ?, '2026-12-15', ?, ?, ?)""",
                      (title, hashlib.sha1(title.encode()).hexdigest(), text, status, score)).lastrowid


class ChecksTest(unittest.TestCase):
    def setUp(self):
        self.db = Database(":memory:")
        self.keys = Keystore(Path(tempfile.mkdtemp()) / "secrets.json")
        self.cfg = settings.validate({"profile": PROFILE, "relevance_threshold": 0.5}, settings.DEFAULTS)

    def test_texts_and_clean(self):
        t = checks.cv_to_text(CV)
        self.assertIn("IT-Werkstudent, Beispiel GmbH (4/2026–jetzt)", t)
        self.assertIn("Kenntnisse: Python, Docker", t)
        self.assertIn("Deutsch (Muttersprache)", t)
        self.assertNotIn("max@example.org", t)
        self.assertNotIn("Max Muster", t)
        self.assertNotIn("1234567", t)
        self.assertEqual(checks.cv_to_text(None), "")
        self.assertEqual(checks.cv_to_text({"experience": "kaputt", "personal": None, "skills": [1, None]}), "")
        sec = checks.profile_section(JOB_TEXT)
        self.assertIn("Sehr gute Kenntnisse in Python", sec)
        self.assertIn("Kubernetes", sec)
        self.assertNotIn("Obstkorb", sec)
        self.assertNotIn("Backend-Entwicklung", sec)
        self.assertEqual(checks.profile_section("Kurzer Text ohne Abschnitte."), "Kurzer Text ohne Abschnitte.")
        ok = {"decision": "passt", "seniority": "zu_hoch", "field_match": True, "dealbreakers": ["a", "A", " "], "reason": " x  y "}
        self.assertEqual(checks.clean("verify", ok)["dealbreakers"], ["a"])
        self.assertEqual(checks.clean("verify", ok)["reason"], "x y")
        self.assertIsNone(checks.clean("verify", {**ok, "decision": "vielleicht"}))
        self.assertIsNone(checks.clean("verify", {**ok, "field_match": "ja"}))
        self.assertEqual(checks.clean("verify", {**ok, "seniority": "?"})["seniority"], "unklar")
        self.assertIsNone(checks.clean("extract", {"muss": ["a"], "kann": []}))
        self.assertIsNone(checks.clean("extract", {"muss": [1], "kann": [], "keywords": []}))
        self.assertEqual(len(checks.clean("extract", {"muss": [f"m{i}" for i in range(40)], "kann": [], "keywords": []})["muss"]), 25)

    def test_batch_flow(self):
        good = _job(self.db, "Python-Entwickler (m/w/d)", JOB_TEXT, 0.8)
        baker = _job(self.db, "Bäcker (m/w/d)", "Brot backen. " * 30, 0.6)
        low = _job(self.db, "Koch", "Kochen", 0.2)
        with MockAnthropic() as mock:
            mock.reply = check_reply
            client = mock.client()
            r = checks.run_checks(self.db, self.cfg, self.keys, CV, claude_client=client)
            self.assertEqual((r["counts"]["submitted"], r["counts"]["pending"], r["errors"]), (2, 1, []))
            sub = mock.requests[-1]
            self.assertEqual(sub["path"], "/v1/messages/batches")
            reqs = {q["custom_id"]: q["params"] for q in sub["body"]["requests"]}
            self.assertEqual(set(reqs), {f"job-{good}", f"job-{baker}"}, "nur über der Schwelle")
            p = reqs[f"job-{good}"]
            self.assertEqual(p["model"], "claude-sonnet-5-5")
            self.assertEqual(p["output_config"]["effort"], "low")
            self.assertEqual(p["system"][-1]["cache_control"], {"type": "ephemeral"})
            self.assertIn("Kenntnisse: Python, Docker", p["system"][-1]["text"], "Lebenslauf im gecachten Teil")
            self.assertNotIn("max@example.org", json.dumps(p))
            self.assertIn("<anzeige>", p["messages"][0]["content"])
            self.assertNotIn("fallbacks", p, "keine Fallbacks in der Batch API")
            self.assertEqual(self.db.one("SELECT status FROM batches")["status"], "pending")

            n = len(mock.requests)
            r = checks.run_checks(self.db, self.cfg, self.keys, CV, claude_client=client)
            self.assertEqual((r["counts"]["pending"], r["counts"]["submitted"]), (1, 0))
            self.assertEqual(len(mock.requests), n, "nichts doppelt einreichen, solange der Batch läuft")

            for b in mock.batches.values():
                b["status"] = "ended"
            r = checks.run_checks(self.db, self.cfg, self.keys, CV, claude_client=client)
            self.assertEqual({k: r["counts"][k] for k in ("verified", "rejected", "submitted")}, {"verified": 1, "rejected": 1, "submitted": 1})
            st = {x["id"]: x for x in self.db.all("SELECT * FROM jobs")}
            self.assertEqual((st[good]["status"], st[baker]["status"], st[low]["status"]), ("verified", "rejected", "scored"))
            self.assertEqual(st[baker]["filter_reason"], "KI: Fachfremd.")
            ext = mock.requests[-1]["body"]["requests"]
            self.assertEqual([q["custom_id"] for q in ext], [f"job-{good}"])
            self.assertEqual(ext[0]["params"]["model"], "claude-haiku-5-5")
            self.assertNotIn("Obstkorb", ext[0]["params"]["messages"][0]["content"], "nur der Anforderungsteil")
            self.assertIn("Sehr gute Kenntnisse", st[good]["profile_text"])

            for b in mock.batches.values():
                b["status"] = "ended"
            r = checks.run_checks(self.db, self.cfg, self.keys, CV, claude_client=client)
            self.assertEqual({k: r["counts"][k] for k in ("extracted", "pending", "ready", "questions")},
                             {"extracted": 1, "pending": 0, "ready": 1, "questions": 1}, "Gap-Check läuft direkt danach (synchron)")
            self.assertEqual(self.db.one("SELECT status FROM jobs WHERE id = ?", (good,))["status"], "ready")
            gap = mock.requests[-1]
            self.assertEqual((gap["path"].split("?")[0], gap["body"]["model"]), ("/v1/messages", "claude-sonnet-5-5"))
            self.assertIn("0. Kubernetes (Kann)", gap["body"]["messages"][0]["content"], "nur was der Code nicht klären kann")
            self.assertNotIn("Python (Muss)", gap["body"]["messages"][0]["content"])
            q = self.db.one("SELECT * FROM questions")
            self.assertEqual((q["term"], q["kind"], q["suggestion"], q["job_id"]), ("Kubernetes", "similar", "Docker (Container)", good))
            res = json.loads(self.db.one("SELECT result FROM job_checks WHERE job_id = ? AND kind = 'extract'", (good,))["result"])
            self.assertEqual(res["kann"], ["Kubernetes"])
            calls = self.db.all("SELECT * FROM llm_calls ORDER BY id")
            self.assertEqual([(c["step"], c["batch"], c["ok"]) for c in calls], [("verify", 1, 1)] * 2 + [("extract", 1, 1), ("gaps", 0, 1)])
            self.assertTrue(all(c["cost_usd"] > 0 for c in calls))
            self.assertEqual(self.db.one("SELECT COUNT(*) FROM batches WHERE status = 'ended'")[0], 2)
            self.assertEqual(checks.status(self.db)["pendingBatches"], 0)
            self.assertEqual(checks.status(self.db)["last"]["counts"]["extracted"], 1)

    def test_errors_retry_and_sync(self):
        a = _job(self.db, "Python-Entwickler", JOB_TEXT, 0.9)
        r = checks.run_checks(self.db, self.cfg, self.keys, CV)
        self.assertIn("Kein Anthropic-Key", r["errors"][0])
        self.assertEqual(self.db.get_setting("checks_last")["errors"], r["errors"])
        with MockAnthropic() as mock:
            mock.reply = check_reply
            client = mock.client()
            mock.fail_ids = {f"job-{a}"}
            checks.run_checks(self.db, self.cfg, self.keys, CV, claude_client=client)
            for b in mock.batches.values():
                b["status"] = "ended"
            r = checks.run_checks(self.db, self.cfg, self.keys, CV, claude_client=client)
            self.assertEqual((r["counts"]["failed"], r["counts"]["submitted"]), (1, 1), "fehlgeschlagen → neu eingereicht")
            for b in mock.batches.values():
                b["status"] = "ended"
            r = checks.run_checks(self.db, self.cfg, self.keys, CV, claude_client=client)
            self.assertEqual((r["counts"]["failed"], r["counts"]["submitted"]), (1, 0), "nach 2 Versuchen Schluss")
            self.assertEqual(self.db.one("SELECT status FROM jobs WHERE id = ?", (a,))["status"], "scored")

            b2 = _job(self.db, "Backend-Entwickler", JOB_TEXT, 0.9)
            cfg = {**self.cfg, "use_batch": False}
            n = len(mock.requests)
            r = checks.run_checks(self.db, cfg, self.keys, CV, claude_client=client)
            self.assertEqual((r["counts"]["verified"], r["counts"]["extracted"], r["counts"]["ready"]), (1, 1, 1), "synchron: alle Schritte in einem Lauf")
            self.assertEqual(r["counts"]["questions"], 1)
            self.assertEqual([q["path"].split("?")[0] for q in mock.requests[n:]], ["/v1/messages"] * 3)
            self.assertEqual(mock.requests[n]["body"]["fallbacks"], "default", "Sonnet synchron mit Fallbacks")
            self.assertIn(providers.FALLBACK_BETA, mock.requests[n]["headers"]["anthropic-beta"])
            self.assertNotIn("fallbacks", mock.requests[n + 1]["body"], "Haiku ohne Fallbacks")
            self.assertEqual(self.db.one("SELECT status FROM jobs WHERE id = ?", (b2,))["status"], "ready")

            c = _job(self.db, "Data Engineer", JOB_TEXT, 0.9)
            mock.raw_text = "kein json"
            r = checks.run_checks(self.db, cfg, self.keys, CV, claude_client=client)
            self.assertEqual(r["counts"]["failed"], 1)
            self.assertEqual(self.db.one("SELECT error FROM llm_calls ORDER BY id DESC LIMIT 1")["error"], "Die KI hat kein gültiges JSON geliefert.")
            mock.raw_text, mock.status = None, 401
            r = checks.run_checks(self.db, cfg, self.keys, CV, claude_client=client)
            self.assertIn("Anthropic-Key wurde abgelehnt", r["errors"][0])
            self.assertEqual(self.db.one("SELECT status FROM jobs WHERE id = ?", (c,))["status"], "scored")

    def test_other_provider_schema_check(self):
        _job(self.db, "Python-Entwickler", JOB_TEXT, 0.9)
        with MockOpenAI({"decision": "passt"}) as mock:
            self.keys.update({"openai": "sk-test-openai-1234"})
            os.environ["OPENAI_BASE_URL"] = mock.url
            try:
                cfg = settings.validate({"providers": {"verify": {"provider": "openai", "model": "gpt-test"}}}, self.cfg)
                r = checks.run_checks(self.db, cfg, self.keys, None)
            finally:
                del os.environ["OPENAI_BASE_URL"]
            self.assertEqual(r["counts"]["failed"], 1)
            self.assertEqual(len(mock.requests), 1, "kein Batch bei anderen Anbietern")
            self.assertIn("kein Lebenslauf gespeichert", json.dumps(mock.requests[0]["body"], ensure_ascii=False))
            row = self.db.one("SELECT * FROM llm_calls")
            self.assertEqual((row["provider"], row["ok"], row["error"]), ("openai", 0, "Antwort passt nicht zum Schema."))

    def test_gemini_full_chain(self):
        good = _job(self.db, "Python-Entwickler", JOB_TEXT, 0.9)
        baker = _job(self.db, "Bäcker", "Brot backen. " * 30, 0.8)
        self.keys.update({"gemini": "AIza-test-gemini-1234"})
        cfg = settings.validate({"providers": {st: {"provider": "gemini", "model": "gemini-3.8-flash"} for st in settings.STEPS}}, self.cfg)
        with MockGemini() as g:
            os.environ["GEMINI_BASE_URL"] = g.url
            try:
                r = checks.run_checks(self.db, cfg, self.keys, CV)
            finally:
                del os.environ["GEMINI_BASE_URL"]
        self.assertEqual({k: r["counts"][k] for k in ("verified", "rejected", "extracted", "ready", "questions", "submitted", "failed")},
                         {"verified": 1, "rejected": 1, "extracted": 1, "ready": 1, "questions": 1, "submitted": 0, "failed": 0}, r)
        self.assertEqual(r["errors"], [])
        self.assertEqual(len(g.requests), 4, "2× Verifizierung, 1× Extraktion, 1× Gap-Check, alles synchron")
        self.assertTrue(all(q["key"] == "AIza-test-gemini-1234" and "gemini-3.8-flash:generateContent" in q["path"] for q in g.requests))
        self.assertNotIn("additionalProperties", json.dumps(g.requests[0]["body"]["tools"]), "Gemini kennt das Feld nicht")
        self.assertIn("Kenntnisse: Python, Docker", g.requests[0]["body"]["systemInstruction"]["parts"][0]["text"])
        st = {x["id"]: x["status"] for x in self.db.all("SELECT id, status FROM jobs")}
        self.assertEqual((st[good], st[baker]), ("ready", "rejected"))
        self.assertEqual({c["provider"] for c in self.db.all("SELECT provider FROM llm_calls")}, {"gemini"})
        self.assertEqual(self.db.one("SELECT COUNT(*) FROM batches")[0], 0)
        rv = gaps.review(self.db)
        self.assertEqual([q["term"] for q in rv["questions"]], ["Kubernetes"])

    def test_busy(self):
        checks.CHECK_LOCK.acquire()
        try:
            with self.assertRaises(checks.ChecksBusy):
                checks.run_checks(self.db, self.cfg, self.keys, None)
            self.assertTrue(checks.status(self.db)["running"])
        finally:
            checks.CHECK_LOCK.release()


class GapsTest(unittest.TestCase):
    def setUp(self):
        self.db = Database(":memory:")
        self.cv = checks.cv_to_text(CV)

    def test_code_check(self):
        sk = gaps.load_skills(self.db)
        self.assertEqual(gaps.code_check("Sehr gute Kenntnisse in Python und Docker", self.cv, sk), ("cv", "Python, Docker"))
        self.assertEqual(gaps.code_check("Studium der Informatik oder vergleichbar", self.cv, sk)[0], "cv")
        self.assertEqual(gaps.code_check("Python und Kubernetes", self.cv, sk), (None, ""), "ein Teil fehlt → KI")
        self.assertEqual(gaps.code_check("Freude an Kundenkontakt", self.cv, sk), (None, ""))
        self.assertEqual(gaps.code_check("Backend", self.cv, sk), ("cv", "Backend"), "wörtlich im Lebenslauf")
        gaps.upsert_skill(self.db, "Kubernetes", "has_not", "", "Frage")
        gaps.upsert_skill(self.db, "Freude an Kundenkontakt", "has", "Support im Werkstudentenjob", "Frage")
        sk = gaps.load_skills(self.db)
        self.assertEqual(gaps.code_check("Python und Kubernetes", self.cv, sk), ("has_not", ""))
        self.assertEqual(gaps.code_check("freude an kundenkontakt", self.cv, sk), ("skill", "Support im Werkstudentenjob"))
        with self.assertRaises(gaps.GapError):
            gaps.upsert_skill(self.db, " ", "has", "", "x")
        with self.assertRaises(gaps.GapError):
            gaps.upsert_skill(self.db, "Go", "vielleicht", "", "x")

    def test_classification_needs_real_evidence(self):
        items = [{"term": t, "importance": "must"} for t in ("A", "B", "C", "D", "E")]
        gaps.apply_classification(items, {"items": [
            {"id": 0, "kind": "covered", "cv_evidence": "B.Sc. Informatik", "suggestion": ""},
            {"id": 1, "kind": "renamed", "cv_evidence": "Python-Tools", "suggestion": "Python-Skripte"},
            {"id": 2, "kind": "covered", "cv_evidence": "10 Jahre Führungserfahrung", "suggestion": ""},
            {"id": 3, "kind": "similar", "cv_evidence": "", "suggestion": ""},
            {"id": True, "kind": "covered", "cv_evidence": "Python", "suggestion": ""}]}, self.cv)
        self.assertEqual([i["status"] for i in items], ["cv", "renamed", "unknown", "unknown", "unknown"],
                         "erfundener Beleg, leerer Vorschlag und fehlende id → unknown")
        self.assertEqual(items[1]["suggestion"], "Python-Skripte")
        gaps.apply_classification(items, None, self.cv)
        self.assertTrue(all(i["status"] == "unknown" for i in items))

    def test_questions_answers_review(self):
        jid = _job(self.db, "Python-Entwickler", JOB_TEXT, 0.9, status="ready")
        items = [{"term": "Python", "importance": "must", "status": "cv", "evidence": "Python", "suggestion": ""},
                 {"term": "Kubernetes", "importance": "nice", "status": "similar", "evidence": "", "suggestion": "Docker"},
                 {"term": "Jenkins", "importance": "must", "status": "unknown", "evidence": "", "suggestion": ""},
                 {"term": "SAP", "importance": "must", "status": "unknown", "evidence": "", "suggestion": ""}]
        self.db.execute("INSERT INTO job_checks(job_id, kind, result, provider, model, at) VALUES(?, 'gaps', ?, 'x', 'x', 'x')",
                        (jid, json.dumps({"items": items})))
        self.assertEqual(gaps.create_questions(self.db, jid, items), 3)
        self.assertEqual(gaps.create_questions(self.db, jid, items), 0, "nie doppelt fragen")
        r = gaps.review(self.db)
        self.assertEqual([q["term"] for q in r["questions"]], ["Jenkins", "SAP", "Kubernetes"], "Muss zuerst")
        job = r["jobs"][0]
        self.assertEqual((job["fit"], job["openQuestions"], job["title"]), (round(1 / 3, 3), 3, "Python-Entwickler"))
        q = {x["term"]: x["id"] for x in r["questions"]}
        gaps.answer(self.db, q["Jenkins"], "has", "  CI im Uni-Projekt ")
        gaps.answer(self.db, q["Kubernetes"], "similar")
        gaps.answer(self.db, q["SAP"], "skip")
        with self.assertRaises(gaps.GapError):
            gaps.answer(self.db, q["SAP"], "has")
        with self.assertRaises(LookupError):
            gaps.answer(self.db, 999, "has")
        sk = {s["name"]: s for s in gaps.list_skills(self.db)}
        self.assertEqual((sk["Jenkins"]["status"], sk["Jenkins"]["evidence"]), ("has", "CI im Uni-Projekt"))
        self.assertEqual((sk["Kubernetes"]["status"], sk["Kubernetes"]["evidence"]), ("similar_confirmed", "Docker"))
        self.assertNotIn("SAP", sk)
        r = gaps.review(self.db)
        self.assertEqual(r["questions"], [])
        st = {i["term"]: i["status"] for i in r["jobs"][0]["items"]}
        self.assertEqual(st, {"Python": "cv", "Kubernetes": "skill", "Jenkins": "skill", "SAP": "unknown"})
        self.assertEqual(r["jobs"][0]["fit"], round(2 / 3, 3))
        self.assertEqual(gaps.create_questions(self.db, jid, items), 0, "übersprungene Fragen kommen nicht wieder")

        q2 = self.db.execute("INSERT INTO questions(job_id, term, kind, created_at) VALUES(?, 'Go', 'unknown', 'x')", (jid,)).lastrowid
        with self.assertRaises(gaps.GapError):
            gaps.answer(self.db, q2, "similar")
        with self.assertRaises(gaps.GapError):
            gaps.answer(self.db, q2, "has", "x" * 301)


class TailorTest(unittest.TestCase):
    def setUp(self):
        self.db = Database(":memory:")
        self.keys = Keystore(Path(tempfile.mkdtemp()) / "secrets.json")
        self.keys.update({"gemini": "AIza-test-gemini-1234"})
        self.cfg = settings.validate({"profile": PROFILE, "relevance_threshold": 0.5,
                                      "providers": {st: {"provider": "gemini", "model": "gemini-3.8-flash"} for st in settings.STEPS}},
                                     settings.DEFAULTS)

    def test_apply_patches(self):
        allowed = tailor.allowed_terms(self.db, checks.cv_to_text(CV))
        before = json.dumps(CV, sort_keys=True)
        out, res = tailor.apply_patches(CV, TAILOR_PATCHES + [
            {"section": "personal", "index": -1, "field": "title", "old": "Werkstudent IT", "new": "x" * 700, "reason": ""},
            {"section": "personal", "index": -1, "field": "name", "old": "Max", "new": "Moritz", "reason": ""}, "kaputt"], allowed)
        self.assertEqual(json.dumps(CV, sort_keys=True), before, "Master bleibt unverändert")
        self.assertEqual([(r["applied"], r["error"]) for r in res], [
            (True, None), (False, "nicht belegt: Kubernetes"), (False, "Text steht so nicht im Lebenslauf"),
            (False, "Feld gibt es nicht"), (False, "zu lang"), (False, "Feld gibt es nicht")])
        self.assertIn("- Entwicklung von Python-Tools mit Docker", out["experience"][0]["desc"])
        gaps.upsert_skill(self.db, "Kubernetes", "has", "Kurs", "Frage")
        _, res = tailor.apply_patches(CV, TAILOR_PATCHES[:2], tailor.allowed_terms(self.db, checks.cv_to_text(CV)))
        self.assertEqual([r["applied"] for r in res], [True, True], "mit Beleg in der Skill-DB erlaubt")
        self.assertIn('"index": 0', tailor.cv_sections(CV))
        self.assertNotIn("max@example", tailor.cv_sections({"personal": {"email": "max@example.org", "title": "T"}}))

    def test_tailor_letter_update(self):
        jid = _job(self.db, "Python-Entwickler", JOB_TEXT, 0.9, status="extracted")
        with MockGemini() as g:
            os.environ["GEMINI_BASE_URL"] = g.url
            try:
                with self.assertRaises(tailor.TailorError):
                    tailor.tailor(self.db, self.cfg, self.keys, CV, jid)        # noch nicht bewerbungsreif
                self.db.execute("UPDATE jobs SET status = 'ready' WHERE id = ?", (jid,))
                with self.assertRaises(tailor.TailorError):
                    tailor.letter(self.db, self.cfg, self.keys, CV, jid)         # erst anpassen
                with self.assertRaises(tailor.TailorError):
                    tailor.tailor(self.db, self.cfg, self.keys, None, jid)
                a = tailor.tailor(self.db, self.cfg, self.keys, CV, jid)
                self.assertEqual((a["status"], [p["applied"] for p in a["patches"]]), ("draft", [True, False, False, False]))
                self.assertIn("<stelle>", g.requests[-1]["body"]["contents"][0]["parts"][-1]["text"])
                a = tailor.letter(self.db, self.cfg, self.keys, CV, jid)
                self.assertTrue(a["coverLetter"].startswith("Sehr geehrte"))
                self.assertEqual(a["letterWarnings"], ["Jenkins"], "unbelegter Begriff im Anschreiben wird markiert")
            finally:
                del os.environ["GEMINI_BASE_URL"]
        cv2 = tailor.version_cv(self.db, a["id"])
        self.assertIn("mit Docker", cv2["experience"][0]["desc"])
        self.assertEqual(self.db.one("SELECT COUNT(*) FROM cv_versions WHERE base_id IS NULL")[0], 1)
        self.assertEqual({c["step"] for c in self.db.all("SELECT step FROM llm_calls")}, {"tailor", "letter"})
        a = tailor.update(self.db, a["id"], {"dropPatch": 0})
        self.assertEqual(a["patches"][0]["error"], "von dir zurückgenommen")
        self.assertEqual(tailor.version_cv(self.db, a["id"])["experience"][0]["desc"], CV["experience"][0]["desc"])
        for bad in ({"dropPatch": 0}, {"dropPatch": True}, {"status": "sent"}, {"x": 1}, {}, {"coverLetter": 5}):
            with self.subTest(bad=bad), self.assertRaises(tailor.TailorError):
                tailor.update(self.db, a["id"], bad)
        a = tailor.update(self.db, a["id"], {"coverLetter": "  Neuer Text  ", "status": "approved"})
        self.assertEqual((a["coverLetter"], a["status"]), ("Neuer Text", "approved"))
        self.assertIsNotNone(a["approvedAt"])
        a = tailor.update(self.db, a["id"], {"coverLetter": "Geändert"})
        self.assertEqual(a["status"], "draft", "Änderung nach Freigabe braucht neue Freigabe")
        with self.assertRaises(LookupError):
            tailor.update(self.db, 99, {"status": "approved"})
        self.db.execute("UPDATE applications SET status = 'sent'")
        with self.assertRaises(tailor.TailorError):
            tailor.update(self.db, a["id"], {"status": "approved"})


class MockSMTP:
    """Minimaler SMTP-Server (ohne TLS) für Tests: AUTH PLAIN, abgelehnte Empfänger, gespeicherte Nachrichten."""
    def __init__(self, user="max", password="geheim pw"):
        self.messages, self.user, self.password = [], user, password

    def __enter__(self):
        mock = self

        class H(socketserver.StreamRequestHandler):
            def handle(self):
                w = lambda line: self.wfile.write(line.encode() + b"\r\n")
                w("220 mock")
                rcpt, sender = [], None
                while line := self.rfile.readline():
                    cmd = line.decode().strip()
                    up = cmd.upper()
                    if up.startswith(("EHLO", "HELO")):
                        w("250-mock\r\n250-AUTH PLAIN\r\n250 8BITMIME")
                    elif up.startswith("AUTH PLAIN"):
                        _, user, pw = base64.b64decode(cmd.split()[2]).decode().split("\0")
                        w("235 ok" if (user, pw) == (mock.user, mock.password) else "535 bad credentials")
                    elif up.startswith("MAIL FROM"):
                        sender, rcpt = cmd[10:], []
                        w("250 ok")
                    elif up.startswith("RCPT TO"):
                        bad = "reject" in cmd
                        if not bad:
                            rcpt.append(cmd[8:])
                        w("550 no such user" if bad else "250 ok")
                    elif up == "DATA":
                        w("354 go")
                        data = b""
                        while (l := self.rfile.readline()) not in (b".\r\n", b""):
                            data += l
                        mock.messages.append({"from": sender, "to": rcpt, "data": data})
                        w("250 queued")
                    elif up == "QUIT":
                        w("221 bye")
                        return
                    else:
                        w("250 ok")

        self.srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), H)
        self.srv.daemon_threads = True
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *a):
        self.srv.shutdown()
        self.srv.server_close()

    def parsed(self, i=-1):
        import email
        from email import policy
        return email.message_from_bytes(self.messages[i]["data"], policy=policy.default)


def _approved_app(db, title="Python-Entwickler", recipient="jobs@alpha.example", letter="Sehr geehrte Damen und Herren,\nich bewerbe mich."):
    jid = _job(db, title, "Bewerbung an jobs@alpha.example", 0.9, status="ready")
    return db.execute("""INSERT INTO applications(job_id, cover_letter, status, created_at, approved_at, updated_at, recipient, subject)
                         VALUES(?, ?, 'approved', '2026-12-15', '2026-12-15', '2026-12-15', ?, '')""",
                      (jid, letter, recipient)).lastrowid


class RepairTest(unittest.TestCase):
    """Fehler aus der Gesamtprüfung (Dezember 2026), damit sie nicht zurückkommen."""
    def setUp(self):
        self.db = Database(":memory:")

    def test_stale_run_does_not_block(self):
        pipeline.start_run(self.db)
        self.assertEqual((pipeline.abort_stale_runs(self.db), pipeline.abort_stale_runs(self.db)), (1, 0))
        r = self.db.one("SELECT status, error FROM runs")
        self.assertEqual(r["status"], "failed")
        self.assertIn("Neustart", r["error"])

    def test_filter_and_dedupe(self):
        from datetime import date
        from auto.sources import RawJob
        job = lambda **k: RawJob(**{**dict(source="rss", external_id="1", url="", title="Python Dev", company="Alpha", location="München", text="x"), **k})
        f = lambda j: filters.hard_filter(j, {**PROFILE}, date(2026, 12, 15))
        self.assertEqual(f(job(text="Hybrides Arbeiten, 2 Tage remote pro Woche")), "anderer Ort", "hybrid heißt nicht ortsunabhängig")
        self.assertIsNone(f(job(text="100 % remote")))
        h = lambda loc: filters.content_hash(job(location=loc))
        self.assertNotEqual(h("Köln, Nordrhein-Westfalen"), h("Bonn, Nordrhein-Westfalen"))
        self.assertEqual(h("20095, Hamburg"), h("Hamburg"))

    def test_gap_code_check(self):
        from auto import gaps
        chk = lambda term, cv: gaps.code_check(term, cv, {})[0]
        self.assertEqual(chk("Java oder Python", "Python seit 2020"), "cv")
        self.assertIsNone(chk("Java und Python", "Python seit 2020"))
        self.assertEqual(chk("Deutsch B2", "Deutsch C1"), "cv")
        self.assertIsNone(chk("Deutsch C1", "Deutsch B1"), "zu niedriges Niveau gilt nicht als erfüllt")
        item = {"term": "Docker", "importance": "must", "status": "unknown", "evidence": ""}
        self.assertEqual(gaps.overlay([item], {}, set(), "Docker im Projekt")[0]["status"], "cv", "Lebenslauf inzwischen ergänzt")

    def test_corrupt_keystore_recovers(self):
        path = Path(tempfile.mkdtemp()) / "secrets.json"
        path.write_text('{"gemini": "AIza', encoding="utf-8")
        ks = Keystore(path)
        self.assertEqual(ks.masked(), {})
        self.assertTrue(path.with_suffix(".broken").exists(), "beschädigte Datei wird nicht gelöscht")
        ks.update({"smtp_password": "neu"})
        self.assertEqual(ks.get("smtp_password"), "neu")

    def test_update_is_all_or_nothing(self):
        a = _approved_app(self.db)
        with self.assertRaises(tailor.TailorError):
            tailor.update(self.db, a, {"coverLetter": "Neu", "recipient": "keine mail"})
        r = self.db.one("SELECT cover_letter, status FROM applications WHERE id = ?", (a,))
        self.assertTrue(r["cover_letter"].startswith("Sehr geehrte"))
        self.assertEqual(r["status"], "approved")

    def test_parallel_send_goes_out_once(self):
        import threading
        keys = Keystore(Path(tempfile.mkdtemp()) / "secrets.json")
        keys.update({"smtp_password": "geheim pw"})
        db = Database(Path(tempfile.mkdtemp()) / "t.db")
        a, errors = _approved_app(db), []
        with MockSMTP() as smtp:
            cfg = settings.validate({"smtp": {"host": "127.0.0.1", "port": smtp.port, "user": "max", "from": "max@example.org", "starttls": False}}, settings.DEFAULTS)
            def go():
                try:
                    send.send_email(db, cfg, keys, a, lambda i: {"personal": {"name": "Max"}}, lambda cv: time.sleep(0.1) or b"%PDF-1.7")
                except send.SendError as e:
                    errors.append(str(e))
            ts = [threading.Thread(target=go) for _ in range(3)]
            [t.start() for t in ts]
            [t.join() for t in ts]
            self.assertEqual((len(smtp.messages), len(errors)), (1, 2), errors)

    def test_edit_while_sending_stops_mail(self):
        keys = Keystore(Path(tempfile.mkdtemp()) / "secrets.json")
        keys.update({"smtp_password": "geheim pw"})
        a = _approved_app(self.db)
        def pdf(cv):
            self.db.execute("UPDATE applications SET cover_letter = 'anders' WHERE id = ?", (a,))
            return b"%PDF-1.7"
        with MockSMTP() as smtp:
            cfg = settings.validate({"smtp": {"host": "127.0.0.1", "port": smtp.port, "user": "max", "from": "max@example.org", "starttls": False}}, settings.DEFAULTS)
            with self.assertRaisesRegex(send.SendError, "gerade geändert"):
                send.send_email(self.db, cfg, keys, a, lambda i: {"personal": {"name": "Max"}}, pdf)
            self.assertEqual(smtp.messages, [])


class SendTest(unittest.TestCase):
    def setUp(self):
        self.db = Database(":memory:")
        self.keys = Keystore(Path(tempfile.mkdtemp()) / "secrets.json")
        self.smtp = MockSMTP().__enter__()
        self.cfg = settings.validate({"smtp": {"host": "127.0.0.1", "port": self.smtp.port, "user": "max", "from": "max@example.org",
                                               "starttls": False}, "weekly_limit": 2}, settings.DEFAULTS)
        self.cv_for = lambda app_id: {"personal": {"name": "Max Müller"}}
        self.pdf_for = lambda cv: b"%PDF-1.7 test"

    def tearDown(self):
        self.smtp.__exit__()

    def go(self, app_id, cfg=None):
        return send.send_email(self.db, cfg or self.cfg, self.keys, app_id, self.cv_for, self.pdf_for)

    def test_send_limit_errors(self):
        a = _approved_app(self.db)
        with self.assertRaisesRegex(send.SendError, "Passwort"):
            self.go(a)
        with self.assertRaisesRegex(send.SendError, "nicht eingerichtet"):
            self.go(a, settings.DEFAULTS)
        self.keys.update({"smtp_password": "falsch!!"})
        with self.assertRaisesRegex(send.SendError, "Anmeldung"):
            self.go(a)
        self.assertEqual(self.db.one("SELECT status FROM applications WHERE id = ?", (a,))[0], "approved", "Fehler: bleibt freigegeben")
        self.keys.update({"smtp_password": "geheim pw"})
        with self.assertRaisesRegex(send.SendError, "PDF"):
            send.send_email(self.db, self.cfg, self.keys, a, self.cv_for, lambda cv: 1 / 0)
        self.go(a)
        m = self.smtp.parsed()
        self.assertEqual((m["To"], m["Subject"]), ("jobs@alpha.example", "Bewerbung als Python-Entwickler"))
        self.assertIn("max@example.org", m["From"])
        self.assertIn("ich bewerbe mich", m.get_body(("plain",)).get_content())
        att = next(m.iter_attachments())
        self.assertEqual((att.get_filename(), att.get_content()), ("Lebenslauf_Max_Müller.pdf", b"%PDF-1.7 test"))
        row = self.db.one("SELECT a.status, a.channel, a.sent_at, a.error, j.status AS js FROM applications a JOIN jobs j ON j.id = a.job_id")
        self.assertEqual((row["status"], row["channel"], row["error"], row["js"]), ("sent", "email", None, "applied"))
        with self.assertRaisesRegex(send.SendError, "freigegeben"):
            self.go(a)                                                         # nie doppelt
        b = _approved_app(self.db, "Zweite Stelle", recipient="reject@alpha.example")
        with self.assertRaisesRegex(send.SendError, "Empfänger"):
            self.go(b)
        self.assertIn("Empfänger", self.db.one("SELECT error FROM applications WHERE id = ?", (b,))[0])
        c = _approved_app(self.db, "Dritte Stelle")
        self.go(c)
        d = _approved_app(self.db, "Vierte Stelle")
        with self.assertRaisesRegex(send.SendError, "Wochenlimit"):
            self.go(d)
        e = _approved_app(self.db, "Fünfte Stelle", recipient="")
        with self.assertRaisesRegex(send.SendError, "Empfänger"):
            self.go(e)
        self.assertEqual((len(self.smtp.messages), send.sent_this_week(self.db)), (2, 2))

    def test_manual_stage_tracker_auto(self):
        self.keys.update({"smtp_password": "geheim pw"})
        a = _approved_app(self.db)
        self.db.execute("UPDATE applications SET status = 'draft' WHERE id = ?", (a,))
        with self.assertRaises(send.SendError):
            send.mark_manual(self.db, a)
        with self.assertRaises(send.SendError):
            send.set_stage(self.db, a, "reply")                               # noch nicht versendet
        self.db.execute("UPDATE applications SET status = 'approved' WHERE id = ?", (a,))
        send.mark_manual(self.db, a)
        for bad in ("approved", "draft", None, 5):
            with self.subTest(bad=bad), self.assertRaises(send.SendError):
                send.set_stage(self.db, a, bad)
        send.set_stage(self.db, a, "interview")
        with self.assertRaises(LookupError):
            send.set_stage(self.db, 99, "reply")
        t = send.tracker(self.db, self.cfg)
        self.assertEqual([(i["status"], i["channel"]) for i in t["items"]], [("interview", "manual")])
        self.assertEqual((t["sentThisWeek"], t["weeklyLimit"], t["autoSend"]), (0, 2, False), "manuell zählt nicht zum E-Mail-Limit")
        b = _approved_app(self.db, "Zweite Stelle")
        self.assertFalse(send.auto_send(self.db, self.cfg, self.keys, b, self.cv_for, self.pdf_for), "Standard: aus")
        on = settings.validate({"auto_send": True}, self.cfg)
        self.assertTrue(send.auto_send(self.db, on, self.keys, b, self.cv_for, self.pdf_for))
        c = _approved_app(self.db, "Dritte Stelle", recipient="reject@alpha.example")
        self.assertFalse(send.auto_send(self.db, on, self.keys, c, self.cv_for, self.pdf_for))
        self.assertTrue(self.db.one("SELECT error FROM applications WHERE id = ?", (c,))[0].startswith("Auto-Versand:"))
        self.assertEqual(len(self.smtp.messages), 1)

    def test_test_mode(self):
        """Probe-Modus: alles ins Test-Postfach, ohne Login/Limit/Auto-Versand, Bewerbung bleibt freigegeben."""
        test = settings.validate({"test_mail": {"enabled": True, "host": "127.0.0.1", "port": self.smtp.port}, "auto_send": True,
                                  "weekly_limit": 0, "smtp": {"host": "", "user": "", "from": ""}}, self.cfg)
        a = _approved_app(self.db)
        r = self.go(a, test)
        self.assertEqual(r, {"to": "jobs@alpha.example", "webUrl": "http://localhost:8025"})
        m = self.smtp.parsed()
        self.assertEqual((m["To"], m[send.TEST_HEADER]), ("jobs@alpha.example", "1"))
        self.assertIn(send.TEST_FROM, m["From"])
        self.assertEqual(next(m.iter_attachments()).get_content(), b"%PDF-1.7 test")
        row = self.db.one("SELECT status, sent_at, error FROM applications WHERE id = ?", (a,))
        self.assertEqual(tuple(row), ("approved", None, None), "Probe zählt nicht als gesendet")
        self.assertEqual(send.sent_this_week(self.db), 0)
        self.go(a, test)                                                       # beliebig oft wiederholbar
        b = _approved_app(self.db, "Ohne Empfänger", recipient="")
        self.assertEqual(self.go(b, test)["to"], send.TEST_TO)
        self.assertFalse(send.auto_send(self.db, test, self.keys, b, self.cv_for, self.pdf_for), "kein Auto-Versand im Test-Modus")
        self.assertEqual(len(self.smtp.messages), 3)
        r = send.send_test_mail(test, self.keys, {"personal": {"name": "Max Müller"}}, self.pdf_for)
        self.assertEqual((r["to"], self.smtp.parsed()["Subject"]), (send.TEST_TO, "Testbewerbung (Probe)"))
        with self.assertRaisesRegex(send.SendError, "Test-Modus"):
            send.send_test_mail(self.cfg, self.keys, {"personal": {}}, self.pdf_for)
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            dead = settings.validate({"test_mail": {"port": free.getsockname()[1]}}, test)
        with self.assertRaisesRegex(send.SendError, "nicht erreichbar"):
            self.go(a, dead)
        with self.assertRaisesRegex(send.SendError, "nicht erreichbar"):
            send.send_test_mail(dead, self.keys, {"personal": {}}, self.pdf_for)
        self.assertIsNone(self.db.one("SELECT error FROM applications WHERE id = ?", (a,))[0])
        self.assertEqual(send.tracker(self.db, test)["testMail"], {"enabled": True, "webUrl": "http://localhost:8025"})

    def test_tailor_recipient_subject(self):
        a = _approved_app(self.db, recipient="")
        jid = self.db.one("SELECT job_id FROM applications WHERE id = ?", (a,))[0]
        app = tailor.application(self.db, jid)
        self.assertEqual((app["subject"], app["suggestedRecipients"]), ("Bewerbung als Python-Entwickler", ["jobs@alpha.example"]))
        app = tailor.update(self.db, a, {"recipient": " hr@alpha.example ", "subject": "Bewerbung Python"})
        self.assertEqual((app["recipient"], app["subject"], app["status"]), ("hr@alpha.example", "Bewerbung Python", "approved"),
                         "Empfänger/Betreff ändern die Freigabe nicht")
        for bad in ({"recipient": "kein mail"}, {"recipient": 5}, {"subject": "a\nBcc: x@y.z"}, {"subject": "x" * 201}):
            with self.subTest(bad=bad), self.assertRaises(tailor.TailorError):
                tailor.update(self.db, a, bad)


class AuditTest(unittest.TestCase):
    def setUp(self):
        self.db = Database(":memory:")
        self.keys = Keystore(Path(tempfile.mkdtemp()) / "secrets.json")
        self.cfg = settings.validate({"profile": PROFILE, "schedule_hours": 24}, settings.DEFAULTS)

    def _app(self, title, status, days, error=None):
        jid = _job(self.db, title, JOB_TEXT, 0.9, status="applied")
        t = audit._ago(days)
        self.db.execute("""INSERT INTO applications(job_id, status, created_at, approved_at, sent_at, updated_at, error)
                           VALUES(?, ?, ?, ?, ?, ?, ?)""", (jid, status, t, t, t, t, error))
        return jid

    def kinds(self):
        return {f["kind"]: f for f in audit.findings(self.db, self.cfg)}

    def test_findings(self):
        self.assertEqual(set(self.kinds()), {"no_run"})
        self.db.execute("INSERT INTO runs(started_at, status, error) VALUES(?, 'failed', 'BA nicht erreichbar')", (audit._ago(3),))
        self.db.execute("INSERT INTO batches(id, step, provider, model, item_count, created_at) VALUES('b1', 'verify', 'anthropic', 'm', 2, ?)",
                        (audit._ago(2),))
        self.db.execute("INSERT INTO batches(id, step, provider, model, item_count, created_at) VALUES('b2', 'verify', 'anthropic', 'm', 2, ?)",
                        (audit._ago(hours=1),))
        self._app("Alt freigegeben", "approved", 5)
        self._app("Frisch freigegeben", "approved", 1)
        self._app("Kaputt", "approved", 0, error="SMTP: Anmeldung fehlgeschlagen")
        self._app("Lange gesendet", "sent", 30)
        self._app("Frisch gesendet", "sent", 2)
        self._app("Alter Entwurf", "draft", 20)
        old = _job(self.db, "Liegt rum", JOB_TEXT, 0.9, status="ready")
        self.db.execute("UPDATE jobs SET found_at = ? WHERE id = ?", (audit._ago(20), old))
        self.db.execute("INSERT INTO questions(term, kind, created_at) VALUES('Kubernetes', 'similar', ?)", (audit._ago(1),))
        self.db.execute("INSERT INTO llm_calls(at, step, provider, model, ok, error) VALUES(?, 'verify', 'gemini', 'g', 0, 'x')", (audit._ago(hours=2),))
        k = self.kinds()
        self.assertEqual(set(k), {"batch_stale", "send_failed", "approved_stale", "no_reply", "draft_stale", "ready_stale",
                                  "questions", "run_failed", "schedule_late", "llm_errors"})
        self.assertEqual(k["batch_stale"]["count"], 1, "nur der alte Batch")
        self.assertIn("Alt freigegeben", k["approved_stale"]["text"])
        self.assertNotIn("Frisch", k["approved_stale"]["text"] + k["no_reply"]["text"])
        self.assertIn("Kaputt", k["send_failed"]["text"])
        self.assertIn("BA nicht erreichbar", k["run_failed"]["text"])
        self.assertEqual((k["send_failed"]["level"], k["no_reply"]["level"]), ("warn", "info"))
        self.db.execute("UPDATE runs SET status = 'running', started_at = ?", (audit._ago(hours=3),))
        self.assertIn("run_stuck", self.kinds())
        self.db.execute("UPDATE runs SET status = 'done', started_at = ?, error = 'Adzuna: Schlüssel falsch'", (audit._ago(hours=1),))
        k = self.kinds()
        self.assertIn("Adzuna", k["run_errors"]["text"])
        self.assertNotIn("schedule_late", k)
        for i in range(7):
            self._app(f"Viele {i}", "sent", 40)
        self.assertIn("und 3 weitere", self.kinds()["no_reply"]["text"])

    def test_run_with_ai(self):
        r = audit.run(self.db, self.cfg, self.keys, use_ai=True)
        self.assertIn("KI-Zusammenfassung fehlgeschlagen", r["error"])
        self.assertEqual(self.db.get_setting("audit_last")["findings"][0]["kind"], "no_run")
        self.assertEqual(self.db.one("SELECT COUNT(*) FROM llm_calls")[0], 0, "ohne Schlüssel kein Aufruf, Fehler statt Absturz")
        self.assertIsNone(r["summary"])
        self.keys.update({"gemini": "AIza-test-gemini-1234"})
        cfg = settings.validate({"providers": {"audit": {"provider": "gemini", "model": "gemini-3.8-flash"}}}, self.cfg)
        self._app("Kaputt", "approved", 0, error="SMTP-Fehler 535")
        with MockGemini() as g:
            os.environ["GEMINI_BASE_URL"] = g.url
            try:
                r = audit.run(self.db, cfg, self.keys, use_ai=True)
            finally:
                del os.environ["GEMINI_BASE_URL"]
        self.assertEqual(r["summary"], "Versandfehler prüfen, dann nachfassen.")
        sent = g.requests[0]["body"]["contents"][0]["parts"][-1]["text"]
        self.assertIn("send_failed", sent)
        self.assertNotIn("Muster", sent, "kein Lebenslauf an die KI")
        self.assertEqual(self.db.one("SELECT step, provider FROM llm_calls")[:], ("audit", "gemini"))
        self.assertEqual(self.db.get_setting("audit_last")["summary"], r["summary"])
        r = audit.run(self.db, cfg, self.keys)
        self.assertIsNone(r["summary"], "ohne KI nur Code")

    def test_run_without_findings(self):
        self.db.execute("INSERT INTO runs(started_at, finished_at, status) VALUES(?, ?, 'done')", (audit._ago(hours=1), audit._ago(hours=1)))
        r = audit.run(self.db, self.cfg, self.keys, use_ai=True)
        self.assertEqual((r["findings"], r["summary"]), ([], "Alles in Ordnung, nichts zu tun."))
        self.assertEqual(self.db.one("SELECT COUNT(*) FROM llm_calls")[0], 0)

    def test_dashboard_and_schedule(self):
        d = audit.dashboard(self.db, self.cfg)
        self.assertEqual([f["count"] for f in d["funnel"]], [0] * 8)
        self.assertEqual((d["lastRun"], d["costs"]["perApplicationUsd"], d["scheduleHours"]), (None, None, 24))
        self.assertIsNotNone(d["nextRun"])
        _job(self.db, "Gefiltert", "x", None, status="filtered")
        _job(self.db, "Niedrig", "x", 0.1)
        _job(self.db, "Hoch", "x", 0.9)
        _job(self.db, "Abgelehnt", "x", 0.9, status="rejected")
        a = self._app("Gesendet", "interview", 1)
        self._app("Entwurf", "draft", 1)
        self.db.execute("INSERT INTO llm_calls(at, step, provider, model, job_id, cost_usd) VALUES(?, 'tailor', 'gemini', 'g', ?, 0.02)",
                        (audit._ago(1), a))
        self.db.execute("INSERT INTO llm_calls(at, step, provider, model, cost_usd) VALUES(?, 'verify', 'gemini', 'g', 0.5)", (audit._ago(60),))
        self.db.execute("INSERT INTO runs(started_at, status, counts) VALUES(?, 'done', '{\"new\": 3}')", (audit._ago(hours=5),))
        d = audit.dashboard(self.db, self.cfg)
        f = {x["key"]: x["count"] for x in d["funnel"]}
        self.assertEqual(f, {"found": 6, "passed": 5, "relevant": 4, "verified": 2, "ready": 2, "sent": 1, "reply": 1, "interview": 1})
        self.assertEqual(d["costs"], {"unpriced": 0, "totalUsd": 0.52, "last30Usd": 0.02, "perApplicationUsd": 0.02, "applications": 1})
        self.assertEqual(d["lastRun"]["counts"], {"new": 3})
        self.assertGreater(d["nextRun"], d["lastRun"]["startedAt"])
        self.assertFalse(audit.schedule_due(self.db, self.cfg), "letzter Lauf vor 5 von 24 Stunden")
        self.db.execute("UPDATE runs SET started_at = ?", (audit._ago(hours=25),))
        self.assertTrue(audit.schedule_due(self.db, self.cfg))
        self.db.execute("UPDATE runs SET status = 'running'")
        self.assertFalse(audit.schedule_due(self.db, self.cfg), "läuft schon")
        self.db.execute("UPDATE runs SET status = 'done'")
        self.assertFalse(audit.schedule_due(self.db, settings.validate({"schedule_hours": 0}, self.cfg)), "0 = nur manuell")
        self.assertFalse(audit.schedule_due(self.db, settings.validate({"profile": {"text": "", "keywords": []}}, self.cfg)),
                         "ohne Wunschprofil keine Automatik")
        self.assertIsNone(audit.dashboard(self.db, settings.validate({"schedule_hours": 0}, self.cfg))["nextRun"])


@unittest.skipUnless(os.environ.get("AUTO_REAL_EMBED") == "1", "echtes Modell nur mit AUTO_REAL_EMBED=1 (Download)")
class RealEmbeddingTest(unittest.TestCase):
    def test_default_model_ranks_german_jobs(self):
        e = embed.FastEmbedder(settings.DEFAULTS["embedding_model"], Path(os.environ.get("AUTO_MODEL_DIR", tempfile.mkdtemp())))
        v = e.embed(["Softwareentwicklung mit Python und Docker", "Python-Entwickler (m/w/d) für Backend und Container",
                     "Bäckereifachverkäufer (m/w/d) in Teilzeit"])
        self.assertEqual(v.shape[0], 3)
        self.assertAlmostEqual(float((v[0] ** 2).sum()), 1.0, places=4)
        self.assertGreater(float(v[0] @ v[1]), float(v[0] @ v[2]))


# ───────── Server-Endpunkte ─────────
def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class ServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = Path(tempfile.mkdtemp())
        port = _free_port()
        env = {k: v for k, v in os.environ.items() if not k.startswith("ANTHROPIC_")}
        cls.ba = MockBA(BA_OFFERS, BA_DETAILS).__enter__()
        cls.claude = MockAnthropic().__enter__()
        cls.claude.reply = check_reply
        cls.smtp = MockSMTP().__enter__()
        env.update(cls.ba.env)
        env.update(PORT=str(port), DATA_DIR=str(cls.data), AUTO_EMBEDDER="hash", AUTO_SCHEDULE_TICK="3600",
                   ANTHROPIC_BASE_URL=cls.claude.url, AUTO_BATCH_POLL="0.2")
        cls.proc = subprocess.Popen([sys.executable, str(ROOT / "server.py")], env=env,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        cls.base = f"http://127.0.0.1:{port}"
        for _ in range(100):
            try:
                urllib.request.urlopen(cls.base + "/healthz", timeout=1)
                break
            except Exception:
                time.sleep(0.1)
        else:
            cls.proc.kill()
            raise RuntimeError("Server startet nicht")

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(timeout=5)
        cls.ba.__exit__()
        cls.claude.__exit__()
        cls.smtp.__exit__()

    def call(self, method, path, body=None, ctype="application/json"):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method, headers={"Content-Type": ctype} if data else {})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def test_1_status_settings_keys_usage(self):
        st, d = self.call("GET", "/api/status")
        self.assertEqual(st, 200)
        self.assertIs(d["auto"], True)
        st, d = self.call("GET", "/api/auto/settings")
        self.assertEqual(st, 200)
        self.assertEqual(d["settings"], settings.DEFAULTS)
        self.assertEqual(d["keys"], {})
        st, d = self.call("PUT", "/api/auto/settings", {"weekly_limit": 3, "profile": {"locations": ["Hamburg"]}})
        self.assertEqual((st, d["settings"]["weekly_limit"], d["settings"]["profile"]["locations"]), (200, 3, ["Hamburg"]))
        st, d = self.call("PUT", "/api/auto/settings", {"profile": {"remote": "vielleicht"}})
        self.assertEqual(st, 400)
        self.assertIn("Remote", d["error"])
        st, d = self.call("PUT", "/api/auto/settings", {"weekly_limit": 4}, ctype="text/plain")
        self.assertEqual(st, 400, "nur JSON (Schutz vor Formular-Anfragen fremder Seiten)")
        self.assertEqual(self.call("GET", "/api/auto/settings")[1]["settings"]["weekly_limit"], 3)

        key = "sk-ant-api03-SECRETSECRET9876"
        st, d = self.call("PUT", "/api/auto/keys", {"anthropic": key})
        self.assertEqual((st, d["keys"]), (200, {"anthropic": "•••9876"}))
        self.assertNotIn("SECRET", json.dumps(self.call("GET", "/api/auto/settings")[1]))
        self.assertEqual(stat.S_IMODE((self.data / "secrets.json").stat().st_mode), 0o600)
        st, d = self.call("PUT", "/api/auto/keys", {"anthropic": "x"})
        self.assertEqual(st, 400)
        cv = urllib.request.urlopen(self.base + "/api/cv", timeout=5) if (self.data / "cv.json").exists() else None
        self.assertIsNone(cv, "Keys landen nie im Lebenslauf-Sync")

        st, d = self.call("GET", "/api/auto/usage")
        self.assertEqual((st, d), (200, {"steps": {}, "totalUsd": 0}))

    def test_2_search_jobs_feedback(self):
        urllib.request.urlopen(urllib.request.Request(self.base + "/api/cv", data=json.dumps(CV).encode(), method="PUT",
                                                      headers={"Content-Type": "application/json"}), timeout=5)
        st, d = self.call("PUT", "/api/auto/settings", {"profile": {**PROFILE, "max_age_days": 100}, "relevance_threshold": 0.1})
        self.assertEqual(st, 200)
        self.assertEqual(self.call("POST", "/api/auto/search", {}, ctype="text/plain")[0], 400)
        st, d = self.call("POST", "/api/auto/search", {})
        self.assertEqual((st, d["started"]), (202, True))
        self.assertEqual(self.call("GET", "/api/auto/runs/latest")[1]["run"]["id"], d["runId"], "Lauf ist sofort sichtbar")
        for _ in range(100):
            run = self.call("GET", "/api/auto/runs/latest")[1]["run"]
            if run and run["status"] != "running":
                break
            time.sleep(0.1)
        self.assertEqual(run["status"], "done", run)
        self.assertEqual(run["counts"]["new"], 3)
        st, d = self.call("GET", "/api/auto/jobs")
        self.assertEqual(st, 200)
        self.assertEqual(len(d["items"]), 3)
        self.assertEqual(d["items"][0]["title"], "Python-Entwickler (m/w/d)", "bester Score zuerst")
        self.assertTrue(all(set(i) >= {"id", "url", "score", "vote", "status"} for i in d["items"]))
        self.assertNotIn("text", d["items"][0])
        st, d2 = self.call("GET", "/api/auto/jobs?status=all")
        self.assertEqual(len(d2["items"]), 4)
        self.assertEqual(self.call("GET", "/api/auto/jobs?status=kaputt")[0], 400)
        jid = d["items"][-1]["id"]
        self.assertEqual(self.call("PUT", f"/api/auto/jobs/{jid}/feedback", {"vote": 1})[0], 200)
        items = self.call("GET", "/api/auto/jobs")[1]["items"]
        self.assertEqual(next(i for i in items if i["id"] == jid)["vote"], 1)
        self.assertEqual(self.call("PUT", f"/api/auto/jobs/{jid}/feedback", {"vote": 5})[0], 400)
        self.assertEqual(self.call("PUT", f"/api/auto/jobs/{jid}/feedback", {"vote": True})[0], 400)
        self.assertEqual(self.call("PUT", "/api/auto/jobs/99999/feedback", {"vote": 1})[0], 404)

    def wait(self, cond, what):
        for _ in range(100):
            d = self.call("GET", "/api/auto/checks")[1]
            if cond(d):
                return d
            time.sleep(0.1)
        self.fail(f"{what}: {d}")

    def test_3_checks(self):
        d = self.wait(lambda d: d["pendingBatches"] >= 1 and not d["running"], "Suche startet die Verifizierung selbst")
        first = self.claude.requests[0]
        self.assertEqual(first["path"], "/v1/messages/batches")
        self.assertEqual(first["headers"]["authorization"], "Bearer sk-ant-api03-SECRETSECRET9876", "Key aus dem Keystore")
        self.assertIn("Kenntnisse: Python, Docker", first["body"]["requests"][0]["params"]["system"][-1]["text"],
                      "gespeicherter Lebenslauf im gecachten Kontext")
        self.assertEqual(self.call("POST", "/api/auto/checks", {}, ctype="text/plain")[0], 400)

        def drained(d):
            for b in list(self.claude.batches.values()):
                b["status"] = "ended"
            return d["pendingBatches"] == 0 and not d["running"] and d["jobs"]["ready"] == 2
        d = self.wait(drained, "Batches abgeholt, Extraktion und Gap-Check fertig")
        self.assertEqual(d["last"]["errors"], [])
        items = self.call("GET", "/api/auto/jobs?status=ready")[1]["items"]
        self.assertEqual(sorted(i["title"] for i in items), ["Python-Entwickler (m/w/d)", "Werkstudent IT-Support (m/w/d)"])
        self.assertEqual(items[0]["verify"]["decision"], "passt")
        self.assertEqual(items[0]["extract"]["kann"], ["Kubernetes"])
        batch = {(q["body"]["requests"][0]["params"]["model"]) for q in self.claude.requests if "requests" in q["body"]}
        sync = {q["body"]["model"] for q in self.claude.requests if "requests" not in q["body"]}
        self.assertEqual((batch, sync), ({"claude-sonnet-5-5", "claude-haiku-5-5"}, {"claude-sonnet-5-5"}), "Gap-Check synchron mit Sonnet")
        self.assertEqual(len(self.call("GET", "/api/auto/jobs")[1]["items"]), 2, "„Aktuell“ enthält bewerbungsreife Stellen")

        self.assertEqual(self.call("PUT", "/api/auto/settings", {"relevance_threshold": 0})[0], 200)
        self.assertEqual(self.call("POST", "/api/auto/checks", {}), (202, {"started": True}))
        d = self.wait(lambda d: drained(d) and d["jobs"]["rejected"] == 1, "Bäcker unter alter Schwelle, jetzt geprüft")
        rej = self.call("GET", "/api/auto/jobs?status=rejected")[1]["items"]
        self.assertEqual([(i["title"], i["filter_reason"]) for i in rej], [("Bäcker (m/w/d)", "KI: Fachfremd.")])
        usage = self.call("GET", "/api/auto/usage")[1]
        self.assertEqual((usage["steps"]["verify"]["calls"], usage["steps"]["extract"]["calls"]), (3, 2))
        self.assertGreater(usage["totalUsd"], 0)

    def test_4_review_questions_skills(self):
        st, r = self.call("GET", "/api/auto/review")
        self.assertEqual(st, 200)
        self.assertEqual(len(r["jobs"]), 2)
        self.assertEqual([q["term"] for q in r["questions"]], ["Kubernetes"], "nur einmal gefragt, obwohl zwei Stellen")
        q = r["questions"][0]
        self.assertEqual((q["kind"], q["suggestion"]), ("similar", "Docker (Container)"))
        self.assertEqual(self.call("PUT", f"/api/auto/questions/{q['id']}", {"answer": "vielleicht"})[0], 400)
        self.assertEqual(self.call("PUT", f"/api/auto/questions/{q['id']}", {"answer": "has"}, ctype="text/plain")[0], 400)
        self.assertEqual(self.call("PUT", "/api/auto/questions/9999", {"answer": "has"})[0], 404)
        st, d = self.call("PUT", f"/api/auto/questions/{q['id']}", {"answer": "has", "evidence": "Kurs an der Uni"})
        self.assertEqual((st, d), (200, {"ok": True}))
        st, d = self.call("PUT", f"/api/auto/questions/{q['id']}", {"answer": "has"})
        self.assertEqual((st, d["error"]), (400, "Diese Frage ist schon beantwortet."))
        r = self.call("GET", "/api/auto/review")[1]
        self.assertEqual(r["questions"], [])
        k8s = [i for j in r["jobs"] for i in j["items"] if i["term"] == "Kubernetes"]
        self.assertTrue(k8s and all(i["status"] == "skill" and i["evidence"] == "Kurs an der Uni" for i in k8s))
        st, d = self.call("PUT", "/api/auto/skills", {"name": "SAP", "status": "has_not"})
        self.assertEqual(st, 200)
        self.assertEqual([(s["name"], s["status"], s["source"]) for s in d["skills"]], [("Kubernetes", "has", "Frage"), ("SAP", "has_not", "manuell")])
        self.assertEqual(self.call("PUT", "/api/auto/skills", {"name": "X", "status": "egal"})[0], 400)
        sap = d["skills"][1]["id"]
        self.assertEqual(self.call("DELETE", f"/api/auto/skills/{sap}")[0], 200)
        self.assertEqual(self.call("DELETE", f"/api/auto/skills/{sap}")[0], 404)
        self.assertEqual([s["name"] for s in self.call("GET", "/api/auto/skills")[1]["skills"]], ["Kubernetes"])
        jid = r["jobs"][0]["id"]
        self.assertEqual(self.call("PUT", f"/api/auto/jobs/{jid}/status", {"status": "ready"})[0], 400)
        self.assertEqual(self.call("PUT", f"/api/auto/jobs/{jid}/status", {"status": "archived"}), (200, {"ok": True, "previous": "ready"}))
        self.assertEqual(self.call("PUT", "/api/auto/jobs/9999/status", {"status": "archived"})[0], 404)
        self.assertEqual(len(self.call("GET", "/api/auto/review")[1]["jobs"]), 1)
        st, d = self.call("PUT", "/api/auto/settings", {"providers": {"verify": {"provider": "custom", "model": "llama"}},
                                                         "custom_base_url": "http://localhost:11434/v1"})
        self.assertEqual(st, 400)
        self.assertIn("AI_ALLOW_LOCAL", d["error"])


    def test_5_tailor_letter_approve(self):
        jid = self.call("GET", "/api/auto/review")[1]["jobs"][0]["id"]
        self.assertIsNone(self.call("GET", "/api/auto/review")[1]["jobs"][0]["application"])
        self.assertEqual(self.call("POST", f"/api/auto/jobs/{jid}/letter", {})[0], 400, "erst anpassen")
        self.assertEqual(self.call("POST", f"/api/auto/jobs/{jid}/tailor", {}, ctype="text/plain")[0], 400)
        self.assertEqual(self.call("POST", "/api/auto/jobs/9999/tailor", {})[0], 404)
        st, a = self.call("POST", f"/api/auto/jobs/{jid}/tailor", {})
        self.assertEqual(st, 200, a)
        self.assertEqual([p["applied"] for p in a["patches"]], [True, True, False, False], "Kubernetes ist seit test_4 in der Skill-DB")
        self.assertEqual(self.claude.requests[-1]["body"]["model"], "claude-sonnet-5-5")
        st, a = self.call("POST", f"/api/auto/jobs/{jid}/letter", {})
        self.assertEqual((st, a["letterWarnings"]), (200, ["Jenkins"]))
        st, cv = self.call("GET", f"/api/auto/applications/{a['id']}/cv")
        self.assertIn("mit Docker", cv["experience"][0]["desc"])
        self.assertNotIn("mit Docker", json.loads((self.data / "cv.json").read_text())["experience"][0]["desc"], "Master unverändert")
        st, a = self.call("PUT", f"/api/auto/applications/{a['id']}", {"status": "approved"})
        self.assertEqual((st, a["status"]), (200, "approved"))
        self.assertEqual(self.call("PUT", f"/api/auto/applications/{a['id']}", {"status": "sent"})[0], 400)
        self.assertEqual(self.call("GET", "/api/auto/applications/999/cv")[0], 404)
        job = next(j for j in self.call("GET", "/api/auto/review")[1]["jobs"] if j["id"] == jid)
        self.assertEqual(job["application"]["status"], "approved")
        usage = self.call("GET", "/api/auto/usage")[1]["steps"]
        self.assertEqual((usage["tailor"]["calls"], usage["letter"]["calls"]), (1, 1))

    def test_6_send_manual_tracker(self):
        st, t = self.call("GET", "/api/auto/applications")
        self.assertEqual((st, [i["status"] for i in t["items"]], t["autoSend"]), (200, ["approved"], False))
        aid = t["items"][0]["id"]
        st, d = self.call("POST", f"/api/auto/applications/{aid}/send", {})
        self.assertEqual(st, 400)
        self.assertIn("Empfänger", d["error"])
        st, a = self.call("PUT", f"/api/auto/applications/{aid}", {"recipient": "jobs@alpha.example", "subject": "Bewerbung Python"})
        self.assertEqual((st, a["status"], a["recipient"]), (200, "approved", "jobs@alpha.example"))
        st, d = self.call("POST", f"/api/auto/applications/{aid}/send", {})
        self.assertIn("nicht eingerichtet", d["error"])
        st, d = self.call("PUT", "/api/auto/settings", {"smtp": {"host": "127.0.0.1", "port": self.smtp.port, "user": "max",
                                                                  "from": "max@example.org", "starttls": False}})
        self.assertEqual(st, 200, d)
        self.assertEqual(self.call("PUT", "/api/auto/keys", {"smtp_password": "geheim pw"})[0], 200)
        self.assertNotIn("geheim", json.dumps(self.call("GET", "/api/auto/settings")[1]))
        self.assertEqual(self.call("POST", f"/api/auto/applications/{aid}/send", {}, ctype="text/plain")[0], 400)
        self.assertIn("Test-Modus", self.call("POST", "/api/auto/mail/test", {})[1]["error"])
        st, d = self.call("PUT", "/api/auto/settings", {"test_mail": {"enabled": True, "host": "127.0.0.1", "port": self.smtp.port}})
        self.assertEqual(st, 200, d)
        self.assertTrue(self.call("GET", "/api/auto/review")[1]["testMail"]["enabled"])
        st, a = self.call("POST", f"/api/auto/applications/{aid}/send", {})
        self.assertEqual((st, a["status"], a["testMail"]["to"]), (200, "approved", "jobs@alpha.example"), a)
        self.assertEqual(self.smtp.parsed()[send.TEST_HEADER], "1")
        st, r = self.call("POST", "/api/auto/mail/test", {})
        self.assertEqual((st, r["to"]), (200, send.TEST_TO), r)
        self.assertEqual(self.call("PUT", "/api/auto/settings", {"test_mail": {"enabled": False}})[0], 200)
        self.smtp.messages.clear()
        st, a = self.call("POST", f"/api/auto/applications/{aid}/send", {})
        self.assertEqual(st, 200, a)
        self.assertEqual((a["status"], a["channel"]), ("sent", "email"))
        m = self.smtp.parsed()
        self.assertEqual((m["To"], m["Subject"]), ("jobs@alpha.example", "Bewerbung Python"))
        self.assertTrue(next(m.iter_attachments()).get_content().startswith(b"%PDF"))
        self.assertEqual(self.call("POST", f"/api/auto/applications/{aid}/send", {})[0], 400, "nie doppelt")
        self.assertEqual(self.call("POST", "/api/auto/applications/999/manual", {})[0], 404)
        self.assertEqual(self.call("PUT", f"/api/auto/applications/{aid}/stage", {"status": "approved"})[0], 400)
        self.assertEqual(self.call("PUT", f"/api/auto/applications/{aid}/stage", {"status": "interview"})[0], 200)
        st, t = self.call("GET", "/api/auto/applications")
        self.assertEqual(([(i["status"], i["channel"]) for i in t["items"]], t["sentThisWeek"]), ([("interview", "email")], 1))
        self.assertNotIn(aid, [j["application"]["id"] for j in self.call("GET", "/api/auto/review")[1]["jobs"] if j["application"]])

    def test_7_dashboard_audit(self):
        st, d = self.call("GET", "/api/auto/dashboard")
        self.assertEqual(st, 200)
        f = {x["key"]: x["count"] for x in d["funnel"]}
        self.assertGreater(f["found"], 0)
        self.assertGreaterEqual(f["found"], f["passed"])
        self.assertGreaterEqual(f["sent"], 1)
        self.assertEqual(d["lastRun"]["status"], "done")
        self.assertIsNotNone(d["audit"], "nach der Suche lief der Prüflauf per Code")
        st, r = self.call("POST", "/api/auto/audit", {"ai": False})
        self.assertEqual((st, r["summary"], r["error"]), (200, None, None))
        self.assertIsInstance(r["findings"], list)
        self.assertEqual(self.call("GET", "/api/auto/dashboard")[1]["audit"]["at"], r["at"])
        self.assertEqual(self.call("POST", "/api/auto/audit", [1])[0], 400)

    def test_8_cv_conflict(self):
        def put(cv, rev=None):
            h = {"Content-Type": "application/json", **({"X-CV-Rev": rev} if rev else {})}
            try:
                with urllib.request.urlopen(urllib.request.Request(self.base + "/api/cv", json.dumps(cv).encode(), h, method="PUT"), timeout=10) as r:
                    return r.status, json.loads(r.read())
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read())
        first = put({**CV, "x": 1})[1]["rev"]
        self.assertEqual(put({**CV, "x": 2}, first)[0], 200)
        st, d = put({**CV, "x": 3}, first)
        self.assertEqual((st, d["code"]), (409, "conflict"), "veralteter Stand überschreibt nichts")
        with urllib.request.urlopen(self.base + "/api/cv", timeout=10) as r:
            rev, cur = r.headers["X-CV-Rev"], json.loads(r.read())
        self.assertEqual(cur["x"], 2)
        self.assertEqual(put(CV, rev)[0], 200)

    def test_9_archive_and_restore(self):
        jid = self.call("GET", "/api/auto/jobs?status=all")[1]["items"]
        jid = next(j for j in jid if j["status"] not in ("applied", "archived"))
        path = f"/api/auto/jobs/{jid['id']}/status"
        st, d = self.call("PUT", path, {"status": "archived"})
        self.assertEqual((st, d["previous"]), (200, jid["status"]))
        self.assertEqual(self.call("PUT", path, {"status": d["previous"]})[0], 200)
        self.assertEqual(self.call("PUT", path, {"status": d["previous"]})[0], 400, "nur Verworfenes wird zurückgeholt")
        self.assertEqual(next(j for j in self.call("GET", "/api/auto/jobs?status=all")[1]["items"] if j["id"] == jid["id"])["status"], jid["status"])


class ScheduleTest(unittest.TestCase):
    def test_scheduler_starts_search(self):
        data = Path(tempfile.mkdtemp())
        port = _free_port()
        env = {k: v for k, v in os.environ.items() if not k.startswith("ANTHROPIC_")}
        with MockBA(BA_OFFERS, BA_DETAILS) as ba:
            env.update(ba.env)
            env.update(PORT=str(port), DATA_DIR=str(data), AUTO_EMBEDDER="hash", AUTO_SCHEDULE_TICK="0.2")
            proc = subprocess.Popen([sys.executable, str(ROOT / "server.py")], env=env,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            base = f"http://127.0.0.1:{port}"
            try:
                for _ in range(100):
                    try:
                        urllib.request.urlopen(base + "/healthz", timeout=1)
                        break
                    except Exception:
                        time.sleep(0.1)
                time.sleep(0.6)
                self.assertEqual(json.loads(urllib.request.urlopen(base + "/api/auto/dashboard").read())["lastRun"], None,
                                 "ohne Wunschprofil sucht der Zeitplan nicht")
                req = urllib.request.Request(base + "/api/auto/settings", method="PUT", headers={"Content-Type": "application/json"},
                                             data=json.dumps({"profile": PROFILE, "schedule_hours": 24}).encode())
                urllib.request.urlopen(req).read()
                run = None
                for _ in range(100):
                    run = json.loads(urllib.request.urlopen(base + "/api/auto/dashboard").read())["lastRun"]
                    if run and run["status"] != "running":
                        break
                    time.sleep(0.1)
                self.assertEqual(run["status"], "done")
                time.sleep(0.6)
                runs = json.loads(urllib.request.urlopen(base + "/api/auto/dashboard").read())
                self.assertEqual(runs["lastRun"]["startedAt"], run["startedAt"], "erst nach 24 Stunden wieder")
                self.assertIsNotNone(runs["nextRun"])
            finally:
                proc.terminate()
                proc.wait(timeout=5)


if __name__ == "__main__":
    unittest.main(verbosity=2)
