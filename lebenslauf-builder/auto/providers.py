"""Provider-Adapter: ein Schritt der Pipeline fragt JSON nach einem Schema an, egal bei welchem Anbieter.

- Claude: offizielles anthropic-SDK, Structured Outputs (output_config.format), Prompt Caching, Batch API.
- Gemini, OpenAI, OpenAI-kompatibel (z. B. Ollama): vorhandener HTTP-Code aus ai.py, synchron, ohne Batch.
Stabile Teile (Systemprompt, Kontext wie Lebenslauf/Skill-DB) stehen vorne und werden gecacht, die variable Eingabe hinten."""
import json
import os
import re
from dataclasses import dataclass, field

import ai
from .db import Database, now
from .keystore import Keystore
from .pricing import Usage, cost_usd
from .settings import STEPS

FALLBACK_BETA = "server-side-fallback-2026-07-01"
# Bei Ablehnung (stop_reason "refusal") wiederholt die API die Anfrage serverseitig auf einem passenden Modell.
# Nicht in der Batch API erlaubt.
FALLBACK_MODELS = {"claude-sonnet-5-6", "claude-opus-5-6", "claude-sonnet-5-5", "claude-opus-5-5", "claude-fable-5-2", "claude-fable-5-1", "claude-opus-5"}
_CUSTOM_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


@dataclass(frozen=True)
class JsonRequest:
    system: str                     # stabil
    text: str                       # variabel (Anzeige, Fragen …)
    schema: dict                    # JSON Schema; jedes Objekt mit additionalProperties: false
    context: str = ""               # stabil und groß (Lebenslauf, Skill-DB) → gecacht
    max_tokens: int = 1500


@dataclass
class Result:
    data: dict | None
    usage: Usage = field(default_factory=Usage)
    model: str = ""
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None and self.data is not None


class ProviderError(Exception):
    """retry=True: vorübergehend (Überlastung, Limit, Netz)."""

    def __init__(self, msg: str, retry: bool = False):
        super().__init__(msg)
        self.retry = retry


def is_gen5(model: str) -> bool:
    m = ai._CLAUDE_GEN.match(model)
    return bool(m and int(m.group(1)) >= 5)


# ───────── Claude ─────────
class ClaudeProvider:
    name = "anthropic"
    supports_batch = True

    def __init__(self, key: str, model: str, client=None):
        import anthropic  # erst hier: Server läuft auch ohne SDK (dann ohne Automatisierung)

        self._anthropic = anthropic
        self.model = model
        self.client = client or anthropic.Anthropic(api_key=key, base_url=os.environ.get("ANTHROPIC_BASE_URL") or None,
                                                    max_retries=2, timeout=120.0)

    def params(self, req: JsonRequest) -> dict:
        system = [{"type": "text", "text": req.system}]
        if req.context:
            system.append({"type": "text", "text": req.context})
        system[-1]["cache_control"] = {"type": "ephemeral"}
        output_config: dict = {"format": {"type": "json_schema", "schema": req.schema}}
        max_tokens = req.max_tokens
        if is_gen5(self.model):       # denkt immer mit: wenig Aufwand, Reserve für Denk-Tokens
            output_config["effort"] = "low"
            max_tokens += ai.THINK_RESERVE
        return {"model": self.model, "max_tokens": max_tokens, "system": system,
                "messages": [{"role": "user", "content": req.text}], "output_config": output_config}

    def _usage(self, u) -> Usage:
        return Usage(input_tokens=getattr(u, "input_tokens", 0) or 0, output_tokens=getattr(u, "output_tokens", 0) or 0,
                     cache_write_tokens=getattr(u, "cache_creation_input_tokens", 0) or 0,
                     cache_read_tokens=getattr(u, "cache_read_input_tokens", 0) or 0)

    def _result(self, msg) -> Result:
        usage, model = self._usage(msg.usage), msg.model or self.model
        if msg.stop_reason == "refusal":
            return Result(None, usage, model, "Die KI hat die Anfrage abgelehnt.")
        if msg.stop_reason == "max_tokens":
            return Result(None, usage, model, "Antwort abgeschnitten (Ausgabelimit erreicht).")
        text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
        try:
            data = json.loads(text)
        except ValueError:
            return Result(None, usage, model, "Die KI hat kein gültiges JSON geliefert.")
        if not isinstance(data, dict):
            return Result(None, usage, model, "Die KI hat kein JSON-Objekt geliefert.")
        return Result(data, usage, model)

    def _error(self, e: Exception) -> ProviderError:
        a = self._anthropic
        if isinstance(e, a.AuthenticationError | a.PermissionDeniedError):
            return ProviderError("Der Anthropic-Key wurde abgelehnt.")
        if isinstance(e, a.NotFoundError):
            return ProviderError(f"Modell {self.model} nicht gefunden.")
        if isinstance(e, a.RateLimitError):
            return ProviderError("Anthropic: zu viele Anfragen oder Kontingent aufgebraucht.", retry=True)
        if isinstance(e, a.BadRequestError):
            return ProviderError(f"Anthropic lehnt die Anfrage ab: {str(getattr(e, 'message', e))[:200]}")
        if isinstance(e, a.APIStatusError):
            return ProviderError(f"Anthropic-Fehler (HTTP {e.status_code}).", retry=e.status_code >= 500)
        if isinstance(e, a.APIConnectionError):
            return ProviderError("Anthropic ist nicht erreichbar.", retry=True)
        return ProviderError(f"Anthropic: {type(e).__name__}")

    def complete(self, req: JsonRequest) -> Result:
        p = self.params(req)
        try:
            if self.model in FALLBACK_MODELS:
                msg = self.client.beta.messages.create(betas=[FALLBACK_BETA], fallbacks="default", **p)
            else:
                msg = self.client.messages.create(**p)
        except self._anthropic.APIError as e:
            raise self._error(e) from None
        return self._result(msg)

    def submit_batch(self, items: dict[str, JsonRequest]) -> str:
        if not items:
            raise ValueError("leerer Batch")
        bad = [c for c in items if not _CUSTOM_ID_RE.match(c)]
        if bad:
            raise ValueError(f"ungültige custom_id: {bad[:3]}")
        try:
            batch = self.client.messages.batches.create(
                requests=[{"custom_id": cid, "params": self.params(req)} for cid, req in items.items()])
        except self._anthropic.APIError as e:
            raise self._error(e) from None
        return batch.id

    def poll_batch(self, batch_id: str) -> dict[str, Result] | None:
        """None = noch nicht fertig. Sonst Ergebnis je custom_id (Reihenfolge der API ist beliebig)."""
        try:
            batch = self.client.messages.batches.retrieve(batch_id)
            if batch.processing_status != "ended":
                return None
            out: dict[str, Result] = {}
            for r in self.client.messages.batches.results(batch_id):
                kind = r.result.type
                if kind == "succeeded":
                    out[r.custom_id] = self._result(r.result.message)
                elif kind == "errored":
                    err = getattr(getattr(r.result, "error", None), "error", None)
                    out[r.custom_id] = Result(None, error=f"Fehler: {getattr(err, 'type', 'unbekannt')}", model=self.model)
                else:   # canceled | expired → erneut einreichen
                    out[r.custom_id] = Result(None, error=kind, model=self.model)
            return out
        except self._anthropic.APIError as e:
            raise self._error(e) from None


# ───────── Gemini / OpenAI / OpenAI-kompatibel ─────────
class HttpProvider:
    """Synchron über ai.call_tool (Werkzeug mit dem Schema). Token-Verbrauch wird nicht gemeldet."""
    supports_batch = False

    def __init__(self, provider: str, key: str, model: str, base_url: str = ""):
        model = ai.normalize_model(provider, model)      # auch früher gespeicherte Schreibweisen
        self.name, self.model = provider, model
        if provider == "gemini":
            base, check = (os.environ.get("GEMINI_BASE_URL") or "https://generativelanguage.googleapis.com").rstrip("/"), False
        elif provider == "openai":
            base, check = (os.environ.get("OPENAI_BASE_URL") or "https://api.openai.com/v1").rstrip("/"), False
        elif provider == "custom":
            try:
                base, _, _ = ai._validate_base(base_url)
            except ai.ConfigError as e:
                raise ProviderError(str(e)) from None
            check = True
        else:
            raise ProviderError(f"Unbekannter Anbieter: {provider}")
        self.cfg = {"provider": provider, "key": key or "ollama", "model": model, "base": base, "check": check, "source": "user"}

    def complete(self, req: JsonRequest) -> Result:
        tool = {"name": "result", "description": "Speichert das Ergebnis.", "input_schema": req.schema}
        system = req.system + (f"\n\n{req.context}" if req.context else "")
        try:
            data = ai.call_tool(self.cfg, system, req.text, tool, max_tokens=req.max_tokens)
        except ai.AiError as e:
            raise ProviderError(str(e), retry=e.retry) from None
        return Result(data if isinstance(data, dict) else None, Usage(), self.model,
                      None if isinstance(data, dict) else "Kein JSON-Objekt.")


# ───────── Auswahl und Protokoll ─────────
def make_provider(step: str, settings: dict, keys: Keystore, claude_client=None) -> ClaudeProvider | HttpProvider:
    if step not in STEPS:
        raise ValueError(f"unbekannter Schritt: {step}")
    conf = settings["providers"][step]
    provider, model = conf["provider"], conf["model"]
    if provider == "anthropic":
        return make_claude(keys, model, claude_client)
    key = keys.get(provider)
    if not key and provider != "custom":
        raise ProviderError(f"Kein Key für {provider} hinterlegt (Suche & Automatik → KI-Anbieter).")
    return HttpProvider(provider, key, model, settings.get("custom_base_url", ""))


def make_claude(keys: Keystore, model: str, claude_client=None) -> ClaudeProvider:
    key = keys.get("anthropic") or os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if not key and claude_client is None:
        raise ProviderError("Kein Anthropic-Key hinterlegt (Suche & Automatik → KI-Anbieter).")
    return ClaudeProvider(key, model, client=claude_client)


def log_call(db: Database, step: str, provider: str, result: Result, batch: bool = False, job_id: int | None = None) -> float | None:
    cost = cost_usd(result.model, result.usage, batch)
    u = result.usage
    db.execute("""INSERT INTO llm_calls(at, step, provider, model, batch, job_id, input_tokens, output_tokens,
                  cache_write_tokens, cache_read_tokens, cost_usd, ok, error) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
               (now(), step, provider, result.model, int(batch), job_id, u.input_tokens, u.output_tokens,
                u.cache_write_tokens, u.cache_read_tokens, cost or 0.0, int(result.ok), result.error))
    return cost
