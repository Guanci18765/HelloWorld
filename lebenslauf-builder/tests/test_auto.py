#!/usr/bin/env python3
"""Backend-Tests der Automatisierung (docs/AUTOMATION_SPEC.md). Ohne Netz, ohne echte Keys.
Start:  python tests/test_auto.py"""
import json
import os
import socket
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

from auto import db as dbmod  # noqa: E402
from auto import providers, settings  # noqa: E402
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
                text = outer.raw_text if outer.raw_text is not None else json.dumps(outer.reply)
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
                        if cid.endswith("err"):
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

    def test_rejects_invalid(self):
        bad = [
            {"unbekannt": 1}, {"profile": {"remote": "maybe"}}, {"profile": {"radius_km": True}},
            {"profile": {"offer_types": [True]}}, {"profile": {"offer_types": []}}, {"profile": {"x": 1}},
            {"providers": {"verify": {"provider": "foo", "model": "m"}}}, {"providers": {"verify": {"provider": "anthropic", "model": "a b"}}},
            {"providers": {"verify": {"provider": "custom", "model": "llama3"}}}, {"relevance_threshold": 2},
            {"sources": {"rss": ["ftp://x"]}}, {"smtp": {"from": "kein-mail"}}, {"embedding_model": "x"}, {"auto_send": "ja"},
        ]
        for patch in bad:
            with self.subTest(patch=patch), self.assertRaises(settings.SettingsError):
                settings.validate(patch, settings.DEFAULTS)
        ok = settings.validate({"custom_base_url": "http://localhost:11434/v1",
                                "providers": {"verify": {"provider": "custom", "model": "llama3"}}}, settings.DEFAULTS)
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
        env.update(PORT=str(port), DATA_DIR=str(cls.data))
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

    def call(self, method, path, body=None, ctype="application/json"):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method, headers={"Content-Type": ctype} if data else {})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def test_status_settings_keys_usage(self):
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


if __name__ == "__main__":
    unittest.main(verbosity=2)
