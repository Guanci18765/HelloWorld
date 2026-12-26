"""Dedupe-Schlüssel und Hard-Filter (reiner Code, kein LLM)."""
import hashlib
import re
from datetime import date
from urllib.parse import parse_qsl, urlencode, urlsplit

from .sources import RawJob

_TRACKING = re.compile(r"^(utm_|mc_|fbclid$|gclid$|ref$|source$|trk$|trackingid$)", re.I)
_REMOTE = re.compile(r"\b(remote|home[- ]?office|mobiles arbeiten|mobile work|work from home|100\s?%\s?remote)\b", re.I)
_FULL_REMOTE = re.compile(r"(100\s?%\s?remote|fully remote|full remote|komplett remote|vollständig remote|remote[- ]only)", re.I)
_REMOTE_WORD = re.compile(r"\b(remote|work from home)\b", re.I)
_HYBRID = re.compile(r"hybrid|teilweise|anteilig|\btage?n?\b[^.\n]{0,20}\bwoche|days? (?:a|per) week|kein(?:e|en)?\s+(?:remote|home)", re.I)
_NUM = r"(\d{2,3}[.\s]\d{3}|\d{5,6})(?:,\d{2})?"
_CUR = r"\s*(?:€|eur\b|euro\b)"
_MONEY_RANGE = re.compile(rf"{_NUM}(?:{_CUR})?\s*(?:-|–|bis)\s*{_NUM}{_CUR}", re.I)
_MONEY = re.compile(rf"{_NUM}{_CUR}", re.I)
_GENDER = re.compile(r"\((?:m|w|d|f|x|div|gn|all)(?:\s*[/|,]\s*(?:m|w|d|f|x|div|gn|all))*\)|\*", re.I)


EMPLOYMENT = ("werkstudent", "teilzeit", "minijob", "praktikum", "ausbildung", "vollzeit")
EMPLOYMENT_LABEL = {"werkstudent": "Werkstudent", "teilzeit": "Teilzeit", "minijob": "Minijob", "praktikum": "Praktikum",
                    "ausbildung": "Ausbildung/Duales Studium", "vollzeit": "Vollzeit"}
_HOURS = r"(?:std\.?|stunden|h)\s*(?:/|pro|je|in der|per|a|/\s*)\s*(?:woche|wo\.?|week)"
_EMPLOYMENT_RE = {
    "werkstudent": re.compile(r"werk[\s-]?student|working[\s-]student|studentische[rn]?\s+(?:aushilfe|hilfskraft|mitarbeit)|"
                              r"student(?:ische)?\s+(?:assistant|job|worker)|studentenjob|\bhiwi\b", re.I),
    "praktikum": re.compile(r"praktik(?:um|ant)|internship|\bintern\b|trainee", re.I),
    "ausbildung": re.compile(r"\bausbildung\s+(?:zum|zur|als)\b|auszubildende|\bazubi|duale[sr]?\s+stud|apprentice", re.I),
    "minijob": re.compile(r"minijob|mini-job|geringfügig|\b(?:520|538|556|603)\s?(?:€|eur)", re.I),
    "teilzeit": re.compile(rf"teilzeit|part[\s-]time|\b(?:[5-9]|[12]\d|30)\s*(?:-\s*\d{{1,2}}\s*)?{_HOURS}", re.I),
    "vollzeit": re.compile(rf"vollzeit|full[\s-]time|\b(?:3[5-9]|40)\s*(?:-\s*\d{{1,2}}\s*)?{_HOURS}", re.I),
}
_STRUCT = {"vz": "vollzeit", "tz": "teilzeit", "mj": "minijob", "full_time": "vollzeit", "part_time": "teilzeit",
           "full-time": "vollzeit", "part-time": "teilzeit", "working student": "werkstudent", "werkstudent": "werkstudent",
           "internship": "praktikum", "praktikum": "praktikum", "minijob": "minijob",
           "ausbildung": "ausbildung", "apprenticeship": "ausbildung"}


def _found(text: str) -> set[str]:
    return {k for k, rx in _EMPLOYMENT_RE.items() if rx.search(text or "")}


def detect_employment(job: RawJob, title_only: bool = False) -> set[str]:
    """Anstellungsart aus Titel (hat Vorrang), Angaben der Quelle und Anzeigentext. Leere Menge = unbekannt."""
    t = _found(job.title)
    if t:
        return t
    tags = job.raw.get("arbeitszeit") or job.raw.get("job_types") or []
    tags = ([job.raw["contract_time"]] if job.raw.get("contract_time") else []) + (tags if isinstance(tags, list) else [])
    out = {_STRUCT[str(x).strip().lower()] for x in tags if str(x).strip().lower() in _STRUCT}
    if title_only:
        return out
    return out | _found(job.text)


def employment_reason(job: RawJob, wanted: list[str], partial: bool = False) -> str | None:
    if not wanted:
        return None
    types = detect_employment(job, title_only=partial)
    if not types:
        return None if partial or "vollzeit" in wanted else "Anstellungsart nicht erkennbar"
    if types & set(wanted):
        return None
    return "Anstellungsart: " + ", ".join(EMPLOYMENT_LABEL[t] for t in EMPLOYMENT if t in types)


def url_key(job: RawJob) -> str:
    """Gleiche Stelle = gleicher Schlüssel (Bundesagentur: Referenznummer; sonst normalisierte URL)."""
    if job.source == "ba":
        return "ba:" + job.external_id
    u = urlsplit(job.url.strip())
    host = (u.hostname or "").lower().removeprefix("www.")
    query = urlencode(sorted((k, v) for k, v in parse_qsl(u.query) if not _TRACKING.match(k)))
    return f"{host}{u.path.rstrip('/') or '/'}" + (f"?{query}" if query else "")


def _norm(s: str) -> str:
    s = _GENDER.sub(" ", s.lower())
    return re.sub(r"[^0-9a-zäöüß]+", " ", s).strip()


def _city(location: str) -> str:
    """„20095, Hamburg“ → Hamburg, „Köln, Nordrhein-Westfalen“ → Köln (sonst gelten Stellen in Köln und Bonn als doppelt)."""
    return next((p for p in location.split(",") if re.search(r"[^\W\d_]", p)), "")


def content_hash(job: RawJob) -> str:
    """Gleiche Anzeige auf verschiedenen Portalen: Titel + Firma + Ort; ohne Firma zusätzlich der Textanfang."""
    parts = [_norm(job.title), _norm(job.company), _norm(_city(job.location))]
    if not job.company:
        parts.append(_norm(job.text[:1000]))
    return hashlib.sha256("|".join(parts).encode()).hexdigest()


def detect_remote(job: RawJob) -> bool | None:
    if job.remote is not None:
        return job.remote
    return True if _REMOTE.search(f"{job.title}\n{job.text}") else None


def detect_salary(job: RawJob) -> tuple[int | None, int | None]:
    """Jahresgehalt in Euro aus „45.000 – 55.000 €“ o. Ä.; Monatswerte (< 10.000) werden ignoriert."""
    if job.salary_min or job.salary_max:
        return job.salary_min, job.salary_max
    text = f"{job.raw.get('verguetung', '')}\n{job.text}"
    found = [x for pair in _MONEY_RANGE.findall(text) for x in pair] + _MONEY.findall(text)
    vals = [int(re.sub(r"\D", "", m)) for m in found]
    vals = [v for v in vals if 10_000 <= v <= 500_000]
    return (min(vals), max(vals)) if vals else (None, None)


def _word_hit(word: str, text: str) -> bool:
    return re.search(r"(?<![0-9a-zäöüß])" + re.escape(word.lower()) + r"(?![0-9a-zäöüß])", text.lower()) is not None


def hard_filter(job: RawJob, profile: dict, today: date | None = None, partial: bool = False) -> str | None:
    """Grund für das Aussortieren oder None. Unbekannte Angaben (kein Gehalt, kein Ort) führen nie zum Ausschluss.
    partial=True: nur Prüfungen ohne Anzeigentext (Ausschlusswörter, Alter), vor dem Detailabruf."""
    for w in profile["exclude"]:
        if _word_hit(w, f"{job.title} {job.company}"):
            return f"Ausschlusswort „{w}“"
    if job.posted_at:
        try:
            age = ((today or date.today()) - date.fromisoformat(job.posted_at[:10])).days
        except ValueError:
            age = 0
        if age > profile["max_age_days"]:
            return f"älter als {profile['max_age_days']} Tage"
    reason = employment_reason(job, profile.get("employment") or [], partial)
    if reason:
        return reason
    if partial:
        return None
    remote = detect_remote(job)
    if profile["remote"] == "only" and not remote:
        return "nicht remote"
    # „2 Tage Homeoffice“ oder „hybrid“ ersetzt den Weg zur Arbeit nicht: nur echte Remote-Stellen dürfen anderswo sitzen
    body = f"{job.title}\n{job.text}"
    full_remote = job.remote is True or bool(_FULL_REMOTE.search(body)) or bool(_REMOTE_WORD.search(body) and not _HYBRID.search(body))
    if profile["remote"] == "no" and _FULL_REMOTE.search(f"{job.title}\n{job.text}"):
        return "nur remote"
    lo, hi = detect_salary(job)
    if profile["salary_min"] and hi is not None and hi < profile["salary_min"]:
        return f"Gehalt unter {profile['salary_min']} €"
    if job.source not in ("ba", "adzuna") and profile["locations"] and job.location and not full_remote:   # BA/Adzuna filtern mit Umkreis selbst
        loc = job.location.lower()
        if not any(p.lower() in loc for p in profile["locations"]):
            return "anderer Ort"
    return None
