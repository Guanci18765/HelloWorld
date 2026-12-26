"""Einstellungen der Automatisierung: Standardwerte, Prüfung, Speichern in der Datenbank (ohne Keys)."""
import copy
import re

from .db import Database

EMPLOYMENT = ("werkstudent", "teilzeit", "minijob", "praktikum", "ausbildung", "vollzeit")   # = filters.EMPLOYMENT
STEPS = ("search", "verify", "extract", "gaps", "tailor", "letter", "audit")
PROVIDERS = ("anthropic", "gemini", "openai", "custom")
HAIKU, SONNET = "claude-haiku-5-5", "claude-sonnet-5-5"
EMBEDDING_MODELS = (
    "jinaai/jina-embeddings-v2-base-de",
    "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
    "intfloat/multilingual-e5-large",
)

DEFAULTS: dict = {
    "profile": {
        "text": "",                 # Wunschprofil in eigenen Worten (Basis für die Relevanz)
        "keywords": [],             # Suchbegriffe für die Job-APIs
        "locations": [],            # Orte für die Suche
        "radius_km": 30,
        "remote": "any",            # any | only | no
        "salary_min": None,         # Jahresbrutto in Euro; nur gefiltert, wenn die Anzeige ein Gehalt nennt
        "exclude": [],              # Ausschlusswörter (Titel/Firma)
        "offer_types": [1],         # Bundesagentur: 1 Arbeit, 4 Ausbildung/Duales Studium, 34 Praktikum/Trainee
        "employment": [],           # leer = egal; sonst werkstudent | teilzeit | minijob | praktikum | ausbildung | vollzeit
        "max_age_days": 14,
    },
    "sources": {"ba": True, "adzuna": False, "arbeitnow": True, "rss": [], "web_search": False},
    "providers": {
        "search": {"provider": "anthropic", "model": HAIKU},
        "verify": {"provider": "anthropic", "model": SONNET},
        "extract": {"provider": "anthropic", "model": HAIKU},
        "gaps": {"provider": "anthropic", "model": SONNET},
        "tailor": {"provider": "anthropic", "model": SONNET},
        "letter": {"provider": "anthropic", "model": SONNET},
        "audit": {"provider": "anthropic", "model": HAIKU},
    },
    "custom_base_url": "",          # OpenAI-kompatibel, z. B. Ollama: http://host.docker.internal:11434/v1
    "relevance_threshold": 0.55,    # ab diesem Embedding-Score wird verifiziert
    "use_batch": True,              # Claude: Batch API (50 % günstiger, Ergebnis nach Minuten bis Stunden)
    "weekly_limit": 10,
    "auto_send": False,
    "cover_letter": False,
    "embedding_model": EMBEDDING_MODELS[0],
    "schedule_hours": 24,           # 0 = nur manuell
    "smtp": {"host": "", "port": 587, "user": "", "from": "", "starttls": True},
    # Probe-Modus: jede E-Mail geht an ein lokales Test-Postfach (Mailpit), nie an echte Empfänger
    "test_mail": {"enabled": False, "host": "mailpit", "port": 1025, "web_url": "http://localhost:8025"},
}

_MODEL_RE = re.compile(r"^[\w.:/@+-]{1,100}$")
_HOST_RE = re.compile(r"^[A-Za-z0-9.-]{1,253}$")
_EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,255}$")


class SettingsError(ValueError):
    """Ungültige Einstellung (Text für den Nutzer)."""


def _str(v, name: str, limit: int, allow_empty: bool = True) -> str:
    if not isinstance(v, str):
        raise SettingsError(f"{name}: Text erwartet.")
    v = v.strip()
    if len(v) > limit:
        raise SettingsError(f"{name}: höchstens {limit} Zeichen.")
    if not v and not allow_empty:
        raise SettingsError(f"{name}: darf nicht leer sein.")
    return v


def _int(v, name: str, lo: int, hi: int) -> int:
    if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
        raise SettingsError(f"{name}: ganze Zahl von {lo} bis {hi} erwartet.")
    return v


def _bool(v, name: str) -> bool:
    if not isinstance(v, bool):
        raise SettingsError(f"{name}: an/aus erwartet.")
    return v


def _str_list(v, name: str, max_items: int, limit: int) -> list[str]:
    if not isinstance(v, list) or len(v) > max_items:
        raise SettingsError(f"{name}: Liste mit höchstens {max_items} Einträgen erwartet.")
    out: list[str] = []
    for x in v:
        s = _str(x, name, limit)
        if s and s.lower() not in (o.lower() for o in out):
            out.append(s)
    return out


def _known(d, allowed: set[str], name: str) -> dict:
    if not isinstance(d, dict):
        raise SettingsError(f"{name}: Objekt erwartet.")
    extra = set(d) - allowed
    if extra:
        raise SettingsError(f"{name}: unbekannte Felder {sorted(extra)}.")
    return d


def _merge(base: dict, patch: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in patch.items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def validate(patch: dict, current: dict | None = None) -> dict:
    """Prüft eine (Teil-)Änderung und gibt die vollständigen, bereinigten Einstellungen zurück."""
    _known(patch, set(DEFAULTS), "Einstellungen")
    s = _merge(current or DEFAULTS, patch)

    p = _known(s["profile"], set(DEFAULTS["profile"]), "Suchprofil")
    p["text"] = _str(p["text"], "Wunschprofil", 4000)
    p["keywords"] = _str_list(p["keywords"], "Suchbegriffe", 20, 80)
    p["locations"] = _str_list(p["locations"], "Orte", 10, 80)
    p["radius_km"] = _int(p["radius_km"], "Umkreis", 0, 200)
    if p["remote"] not in ("any", "only", "no"):
        raise SettingsError("Remote: any, only oder no erwartet.")
    if p["salary_min"] is not None:
        p["salary_min"] = _int(p["salary_min"], "Mindestgehalt", 0, 1_000_000)
    p["exclude"] = _str_list(p["exclude"], "Ausschlusswörter", 50, 80)
    if not isinstance(p["offer_types"], list) or not p["offer_types"] or any(isinstance(t, bool) or t not in (1, 2, 4, 34) for t in p["offer_types"]):
        raise SettingsError("Angebotsart: 1, 2, 4 oder 34 erwartet.")
    p["offer_types"] = sorted(set(p["offer_types"]))
    p["max_age_days"] = _int(p["max_age_days"], "Alter der Anzeige", 1, 100)
    emp = p["employment"]
    if not isinstance(emp, list) or any(e not in EMPLOYMENT for e in emp):
        raise SettingsError("Art der Stelle: " + ", ".join(EMPLOYMENT) + " erwartet.")
    p["employment"] = [e for e in EMPLOYMENT if e in emp]

    src = _known(s["sources"], set(DEFAULTS["sources"]), "Quellen")
    src["ba"] = _bool(src["ba"], "Bundesagentur")
    src["web_search"] = _bool(src["web_search"], "Websuche")
    src["adzuna"] = _bool(src["adzuna"], "Adzuna")
    src["arbeitnow"] = _bool(src["arbeitnow"], "Arbeitnow")
    src["rss"] = _str_list(src["rss"], "RSS-Feeds", 20, 500)
    for u in src["rss"]:
        if not re.match(r"^https?://\S+$", u):
            raise SettingsError(f"RSS-Feed muss mit http(s):// beginnen: {u[:60]}")

    import ai
    prov = _known(s["providers"], set(STEPS), "Anbieter")
    for step in STEPS:
        c = _known(prov.get(step), {"provider", "model"}, f"Anbieter {step}")
        if c.get("provider") not in PROVIDERS:
            raise SettingsError(f"Anbieter {step}: unbekannt.")
        c["model"] = _str(c.get("model", ""), f"Modell {step}", 100, allow_empty=False)
        c["model"] = ai.normalize_model(c["provider"], c["model"])
        if not _MODEL_RE.match(c["model"]):
            raise SettingsError(f"Modell {step}: ungültiger Name.")
    s["custom_base_url"] = _str(s["custom_base_url"], "API-URL", 300)
    if any(prov[st]["provider"] == "custom" for st in STEPS) and not s["custom_base_url"]:
        raise SettingsError("Für „OpenAI-kompatibel“ bitte die API-URL angeben (z. B. Ollama).")
    if s["custom_base_url"]:
        try:
            ai._validate_base(s["custom_base_url"])
        except ai.ConfigError as e:
            raise SettingsError(str(e)) from None

    t = s["relevance_threshold"]
    if isinstance(t, bool) or not isinstance(t, (int, float)) or not 0 <= t <= 1:
        raise SettingsError("Relevanz-Schwelle: Zahl von 0 bis 1 erwartet.")
    s["relevance_threshold"] = float(t)
    s["use_batch"] = _bool(s["use_batch"], "Batch API")
    s["weekly_limit"] = _int(s["weekly_limit"], "Wochenlimit", 0, 200)
    s["auto_send"] = _bool(s["auto_send"], "Auto-Versand")
    s["cover_letter"] = _bool(s["cover_letter"], "Anschreiben")
    if s["embedding_model"] not in EMBEDDING_MODELS:
        raise SettingsError("Embedding-Modell: unbekannt.")
    s["schedule_hours"] = _int(s["schedule_hours"], "Zeitplan", 0, 168)

    m = _known(s["smtp"], set(DEFAULTS["smtp"]), "SMTP")
    m["host"] = _str(m["host"], "SMTP-Server", 253)
    if m["host"] and not _HOST_RE.match(m["host"]):
        raise SettingsError("SMTP-Server: ungültiger Name.")
    m["port"] = _int(m["port"], "SMTP-Port", 1, 65535)
    m["user"] = _str(m["user"], "SMTP-Benutzer", 254)
    m["from"] = _str(m["from"], "Absender", 254)
    if m["from"] and not _EMAIL_RE.match(m["from"]):
        raise SettingsError("Absender: ungültige E-Mail-Adresse.")
    m["starttls"] = _bool(m["starttls"], "STARTTLS")

    t = _known(s["test_mail"], set(DEFAULTS["test_mail"]), "Test-Postfach")
    t["enabled"] = _bool(t["enabled"], "Test-Modus")
    t["host"] = _str(t["host"], "Test-Postfach: Server", 253, allow_empty=False)
    if not _HOST_RE.match(t["host"]):
        raise SettingsError("Test-Postfach: ungültiger Servername.")
    t["port"] = _int(t["port"], "Test-Postfach: Port", 1, 65535)
    t["web_url"] = _str(t["web_url"], "Test-Postfach: Web-Adresse", 300)
    if t["web_url"] and not re.match(r"^https?://[^\s\"'<>]+$", t["web_url"]):
        raise SettingsError("Test-Postfach: Web-Adresse muss mit http(s):// beginnen.")
    return s


def load(db: Database) -> dict:
    """Gespeicherte Einstellungen, ergänzt um neue Standardfelder (nach App-Updates)."""
    stored = {k: v for k, v in db.get_setting("auto", {}).items() if k in DEFAULTS}
    try:
        return validate(stored, DEFAULTS)
    except SettingsError:
        pass
    s = copy.deepcopy(DEFAULTS)              # ein ungültiger Bereich darf nicht alle anderen zurücksetzen
    for k in sorted(stored, key=lambda k: k != "custom_base_url"):     # „custom“-Anbieter braucht die URL zuerst
        try:
            s = validate({k: stored[k]}, s)
        except SettingsError:
            continue
    return s


def save(db: Database, patch: dict) -> dict:
    s = validate(patch, load(db))
    db.set_setting("auto", s)
    return s
