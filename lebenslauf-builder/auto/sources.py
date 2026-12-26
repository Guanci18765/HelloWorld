"""Stellenquellen: Bundesagentur-Jobsuche (inoffiziell dokumentiert: github.com/bundesAPI/jobsuche-api) und RSS/Atom.
Suche liefert Kandidaten ohne Volltext; den Text lädt enrich() erst für neue Stellen (spart Anfragen)."""
import base64
import itertools
import json
import os
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import quote, urlencode

import jobs
from . import fetch

BA_KEY = "jobboerse-jobsuche"          # öffentliche clientId der Jobbörse
BA_PAGE_SIZE = 50
MAX_BA_QUERIES = 20                    # Suchbegriffe × Orte × Angebotsarten, gedeckelt
MAX_RSS_ITEMS = 200
MAX_TEXT = 30_000


@dataclass
class RawJob:
    source: str
    external_id: str
    url: str
    title: str
    company: str = ""
    location: str = ""
    remote: bool | None = None
    salary_min: int | None = None
    salary_max: int | None = None
    posted_at: str | None = None       # ISO-Datum
    text: str = ""
    raw: dict = field(default_factory=dict)


class SourceError(Exception):
    pass


def _s(v, n: int = 300) -> str:
    return re.sub(r"\s+", " ", str(v)).strip()[:n] if v not in (None, "") else ""


# ───────── Bundesagentur ─────────
def ba_base() -> str:
    return (os.environ.get("BA_BASE_URL") or "https://rest.arbeitsagentur.de/jobboerse/jobsuche-service").rstrip("/")


def _ba_get(path: str) -> dict:
    try:
        body, _ = fetch.get(ba_base() + path, {"X-API-Key": BA_KEY, "Accept": "application/json"})
        data = json.loads(body)
    except fetch.FetchError as e:
        raise SourceError(f"Bundesagentur: {e}") from None
    except ValueError:
        raise SourceError("Bundesagentur: ungültige Antwort.") from None
    if not isinstance(data, dict):
        raise SourceError("Bundesagentur: ungültige Antwort.")
    return data


def ba_arbeitszeit(profile: dict) -> str | None:
    """Arbeitszeit-Filter der Bundesagentur (Semikolon = oder). Werkstudentenstellen stehen dort als Teilzeit."""
    emp = set(profile.get("employment") or [])
    if not emp or "vollzeit" in emp:
        return "ho" if profile["remote"] == "only" else None
    codes = (["tz"] if emp & {"werkstudent", "teilzeit", "praktikum"} else []) + (["mj"] if "minijob" in emp else [])
    return ";".join(codes) or None


def ba_offer_types(profile: dict) -> list[int]:
    """Angebotsart der Bundesagentur aus „Art der Stelle“: 1 Arbeit, 34 Praktikum/Trainee, 4 Ausbildung/Duales Studium.
    Ohne Auswahl gilt die gespeicherte Angebotsart (ältere Einstellungen)."""
    emp = set(profile.get("employment") or [])
    if not emp:
        return list(profile["offer_types"])
    return sorted(({1} if emp & {"werkstudent", "teilzeit", "minijob", "vollzeit"} else set())
                  | ({34} if "praktikum" in emp else set()) | ({4} if "ausbildung" in emp else set()))


def ba_queries(profile: dict) -> list[dict]:
    words = profile["keywords"] or [""]
    places = profile["locations"] or [""]
    emp = set(profile.get("employment") or [])
    arts = ba_offer_types(profile)
    az = ba_arbeitszeit(profile)
    out = []
    if "werkstudent" in emp and "vollzeit" not in emp and 1 in arts:
        # Werkstudentenstellen sind bei der BA oft falsch als Vollzeit markiert: eigene Suche ohne Arbeitszeit-Filter;
        # was nicht passt, sortiert danach der Titel-/Textfilter bzw. die Relevanz aus
        for wo in places:
            q = {"angebotsart": 1, "size": BA_PAGE_SIZE, "page": 1, "veroeffentlichtseit": profile["max_age_days"], "was": "Werkstudent"}
            if wo:
                q.update(wo=wo, umkreis=profile["radius_km"])
            out.append(q)
    for was, wo, art in itertools.product(words, places, arts):
        q = {"angebotsart": art, "size": BA_PAGE_SIZE, "page": 1, "veroeffentlichtseit": profile["max_age_days"]}
        if was:
            q["was"] = was
        if wo:
            q["wo"] = wo
            q["umkreis"] = profile["radius_km"]
        if az and art == 1:
            q["arbeitszeit"] = az
        out.append(q)
    return out[:MAX_BA_QUERIES]


_BA_AZ = {"arbeitszeitVollzeit": "vz", "arbeitszeitTeilzeitAbend": "tz", "arbeitszeitTeilzeitNachmittag": "tz",
          "arbeitszeitTeilzeitVormittag": "tz", "arbeitszeitTeilzeitFlexibel": "tz", "istGeringfuegigeBeschaeftigung": "mj"}


def _ba_arbeitszeit_codes(o: dict) -> list[str]:
    codes = sorted({c for k, c in _BA_AZ.items() if o.get(k) is True})
    art = str(o.get("stellenangebotsart") or "").upper()
    if "PRAKTIKUM" in art:
        codes.append("praktikum")
    if "AUSBILDUNG" in art:
        codes.append("ausbildung")
    return codes


def ba_parse_offer(o: dict) -> RawJob | None:
    """Neues Format (`ergebnisliste`, seit Ende 2026) und älteres Format (`stellenangebote`)."""
    ref = _s(o.get("referenznummer") or o.get("refnr"), 100)
    title = _s(o.get("stellenangebotsTitel") or o.get("titel") or o.get("hauptberuf") or o.get("beruf"))
    if not ref or not title:
        return None
    locs = o.get("stellenlokationen")
    ort = locs[0].get("adresse") if isinstance(locs, list) and locs and isinstance(locs[0], dict) else o.get("arbeitsort")
    ort = ort if isinstance(ort, dict) else {}
    loc = ", ".join(x for x in (_s(ort.get("plz"), 10), _s(ort.get("ort"), 100)) if x)
    zr = o.get("veroeffentlichungszeitraum") if isinstance(o.get("veroeffentlichungszeitraum"), dict) else {}
    posted = _s(zr.get("von") or o.get("aktuelleVeroeffentlichungsdatum") or o.get("veroeffentlichungsdatum")
                or o.get("datumErsteVeroeffentlichung"), 10) or None
    ext = _s(o.get("externeURL") or o.get("externeUrl"), 500)
    job = RawJob(source="ba", external_id=ref, url=f"https://www.arbeitsagentur.de/jobsuche/jobdetail/{quote(ref, safe='')}",
                 title=title, company=_s(o.get("firma") or o.get("arbeitgeber"), 200), location=loc, posted_at=posted,
                 raw={"externeUrl": ext} if ext.startswith(("http://", "https://")) else {})
    if o.get("homeofficemoeglich") is True:
        job.remote = True
    if _ba_arbeitszeit_codes(o):
        job.raw["arbeitszeit"] = _ba_arbeitszeit_codes(o)
    if o.get("verguetungsangabe") == "JAHRESGEHALT":
        lo, hi = o.get("gehaltsspanneVon"), o.get("gehaltsspanneBis")
        job.salary_min = int(lo) if isinstance(lo, (int, float)) and not isinstance(lo, bool) and lo > 0 else None
        job.salary_max = int(hi) if isinstance(hi, (int, float)) and not isinstance(hi, bool) and hi > 0 else None
    return job


def ba_search(profile: dict) -> tuple[list[RawJob], list[str]]:
    """Alle Suchanfragen; einzelne Fehler brechen die Suche nicht ab (werden gemeldet)."""
    found: dict[str, RawJob] = {}
    errors: list[str] = []
    for q in ba_queries(profile):
        try:
            data = _ba_get("/pc/v6/jobs?" + urlencode(q))
        except SourceError as e:
            errors.append(str(e))
            continue
        offers = data.get("ergebnisliste") or data.get("stellenangebote") or []
        for o in offers if isinstance(offers, list) else []:
            job = ba_parse_offer(o) if isinstance(o, dict) else None
            if job and job.external_id not in found:
                found[job.external_id] = job
    return list(found.values()), errors


def ba_enrich(job: RawJob) -> RawJob:
    code = base64.b64encode(job.external_id.encode()).decode()
    d = _ba_get(f"/pc/v4/jobdetails/{quote(code, safe='=')}")     # „=“ bleibt wie bei anderen Clients, „/“ und „+“ kodiert
    job.text = (d.get("stellenangebotsBeschreibung") or d.get("stellenbeschreibung") or "")[:MAX_TEXT]
    job.text = jobs.html_to_text(job.text)[0] if "<" in job.text else job.text.strip()
    if d.get("verguetung"):
        job.raw["verguetung"] = _s(d["verguetung"], 200)
    if _ba_arbeitszeit_codes(d) and not job.raw.get("arbeitszeit"):
        job.raw["arbeitszeit"] = _ba_arbeitszeit_codes(d)
    if d.get("arbeitszeitHeimarbeit") is True or "HEIM_TELEARBEIT" in json.dumps(d.get("arbeitszeitmodelle") or ""):
        job.remote = True
    return job


# ───────── Adzuna (sammelt Anzeigen vieler Jobbörsen; kostenloser Key: developer.adzuna.com) ─────────
MAX_ADZUNA_QUERIES = 10                # kostenloses Kontingent schonen
ADZUNA_PAGE_SIZE = 50


def adzuna_base() -> str:
    return (os.environ.get("ADZUNA_BASE_URL") or "https://api.adzuna.com/v1/api/jobs/de").rstrip("/")


def adzuna_queries(profile: dict) -> list[dict]:
    out = []
    for was, wo in itertools.product(profile["keywords"] or [""], profile["locations"] or [""]):
        q = {"results_per_page": ADZUNA_PAGE_SIZE, "max_days_old": profile["max_age_days"], "content-type": "application/json"}
        if was:
            q["what"] = was
        if wo:
            q["where"] = wo
            q["distance"] = profile["radius_km"]
        out.append(q)
    return out[:MAX_ADZUNA_QUERIES]


def adzuna_parse(r: dict) -> RawJob | None:
    rid, title, url = _s(r.get("id"), 100), _s(r.get("title")), _s(r.get("redirect_url"), 1000)
    if not rid or not title or not url.startswith(("http://", "https://")):
        return None
    comp = r.get("company") if isinstance(r.get("company"), dict) else {}
    loc = r.get("location") if isinstance(r.get("location"), dict) else {}
    job = RawJob(source="adzuna", external_id=rid, url=url, title=title, company=_s(comp.get("display_name"), 200),
                 location=_s(loc.get("display_name"), 200), posted_at=_s(r.get("created"), 10) or None,
                 text=_s(r.get("description"), MAX_TEXT))                # Adzuna liefert nur einen Ausschnitt
    if r.get("contract_time") in ("full_time", "part_time"):
        job.raw["contract_time"] = r["contract_time"]
    if not r.get("salary_is_predicted") or str(r.get("salary_is_predicted")) == "0":
        for attr in ("salary_min", "salary_max"):
            v = r.get(attr)
            if isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 10_000:
                setattr(job, attr, int(v))
    return job


def adzuna_search(profile: dict, app_id: str, app_key: str) -> tuple[list[RawJob], list[str]]:
    if not app_id or not app_key:
        return [], ["Adzuna: App-ID und Key fehlen (Suche & Automatik)."]
    found: dict[str, RawJob] = {}
    errors: list[str] = []
    for q in adzuna_queries(profile):
        url = adzuna_base() + "/search/1?" + urlencode({"app_id": app_id, "app_key": app_key, **q})
        try:
            body, _ = fetch.get(url, {"Accept": "application/json"})
            data = json.loads(body)
        except fetch.FetchError as e:
            msg = str(e).replace(app_key, "***").replace(app_id, "***")       # Keys nie in Fehlermeldungen
            errors.append(f"Adzuna: {msg}")
            if "401" in msg or "403" in msg:
                break
            continue
        except ValueError:
            errors.append("Adzuna: ungültige Antwort.")
            continue
        results = data.get("results") if isinstance(data, dict) else None
        for r in results if isinstance(results, list) else []:
            job = adzuna_parse(r) if isinstance(r, dict) else None
            if job and job.external_id not in found:
                found[job.external_id] = job
    return list(found.values()), errors


# ───────── Arbeitnow (kostenlos, ohne Key; Filter nach Suchbegriffen und Ort hier) ─────────
ARBEITNOW_PAGES = 3                    # je bis zu 100 Anzeigen, neueste zuerst


def arbeitnow_url() -> str:
    return os.environ.get("ARBEITNOW_URL") or "https://www.arbeitnow.com/api/job-board-api"


def _words(s: str) -> list[str]:
    return [w for w in re.split(r"[^\wäöüß+#.-]+", s.lower()) if w]


def arbeitnow_match(job: RawJob, tags: list, profile: dict) -> bool:
    hay = " ".join([job.title, " ".join(map(str, tags)), job.text[:3000]]).lower()
    kw = profile["keywords"]
    # kurze Begriffe („C“, „IT“, „SAP“) nur als ganzes Wort, längere auch in Zusammensetzungen („Softwareentwickler“)
    hit = lambda w: w in hay if len(w) > 3 else re.search(rf"(?<![\w+#]){re.escape(w)}(?![\w+#])", hay) is not None
    if kw and not any(all(hit(w) for w in _words(k)) for k in kw):
        return False
    places = profile["locations"]
    if places and not job.remote and not any(p.lower() in job.location.lower() for p in places):
        return False
    return True


def arbeitnow_parse(d: dict) -> tuple[RawJob, list] | None:
    slug, title, url = _s(d.get("slug"), 300), _s(d.get("title")), _s(d.get("url"), 1000)
    if not slug or not title or not url.startswith(("http://", "https://")):
        return None
    desc = str(d.get("description") or "")
    text = jobs.html_to_text(desc)[0] if "<" in desc else desc
    ts = d.get("created_at")
    posted = datetime.fromtimestamp(ts, timezone.utc).date().isoformat() if isinstance(ts, (int, float)) and not isinstance(ts, bool) else None
    tags = d.get("tags") if isinstance(d.get("tags"), list) else []
    types = [_s(t, 40) for t in d.get("job_types") or [] if isinstance(t, str)][:5] if isinstance(d.get("job_types"), list) else []
    return RawJob(source="arbeitnow", external_id=slug, url=url, title=title, company=_s(d.get("company_name"), 200),
                  location=_s(d.get("location"), 200), remote=True if d.get("remote") is True else None,
                  posted_at=posted, text=text[:MAX_TEXT], raw={"job_types": types} if types else {}), tags


def arbeitnow_search(profile: dict) -> tuple[list[RawJob], list[str]]:
    found: dict[str, RawJob] = {}
    for page in range(1, ARBEITNOW_PAGES + 1):
        try:
            body, _ = fetch.get(f"{arbeitnow_url()}?page={page}", {"Accept": "application/json"})
            data = json.loads(body)
        except fetch.FetchError as e:
            return list(found.values()), [f"Arbeitnow: {e}"]
        except ValueError:
            return list(found.values()), ["Arbeitnow: ungültige Antwort."]
        items = data.get("data") if isinstance(data, dict) else None
        for d in items if isinstance(items, list) else []:
            parsed = arbeitnow_parse(d) if isinstance(d, dict) else None
            if parsed and arbeitnow_match(parsed[0], parsed[1], profile):
                found.setdefault(parsed[0].external_id, parsed[0])
        if not isinstance(data, dict) or not (data.get("links") or {}).get("next"):
            break
    return list(found.values()), []


# ───────── RSS / Atom ─────────
_ATOM = "{http://www.w3.org/2005/Atom}"


def _date(v: str) -> str | None:
    v = (v or "").strip()
    if not v:
        return None
    try:
        return parsedate_to_datetime(v).astimezone(timezone.utc).date().isoformat()
    except (TypeError, ValueError):
        pass
    try:
        return datetime.fromisoformat(v.replace("Z", "+00:00")).date().isoformat()
    except ValueError:
        return None


def rss_parse(xml: bytes, feed_url: str) -> list[RawJob]:
    if b"<!ENTITY" in xml[:5000]:
        raise SourceError("RSS: Entitäten sind nicht erlaubt.")
    if re.match(rb"\s*(<!doctype html|<html)", xml[:500], re.I):
        raise SourceError("das ist eine Webseite, kein RSS-Feed.")
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        raise SourceError("kein gültiger RSS-Feed.") from None
    out: list[RawJob] = []
    items = root.iter("item") if root.tag != f"{_ATOM}feed" else root.iter(f"{_ATOM}entry")
    for it in itertools.islice(items, MAX_RSS_ITEMS):
        if it.tag == "item":
            title, link = it.findtext("title"), it.findtext("link")
            desc = it.findtext("{http://purl.org/rss/1.0/modules/content/}encoded") or it.findtext("description") or ""
            date, guid = it.findtext("pubDate"), it.findtext("guid")
        else:
            title = it.findtext(f"{_ATOM}title")
            el = it.find(f"{_ATOM}link[@rel='alternate']")      # Element ohne Kinder ist falsy: kein „or“
            if el is None:
                el = it.find(f"{_ATOM}link")
            link = el.get("href") if el is not None else ""
            desc = it.findtext(f"{_ATOM}content") or it.findtext(f"{_ATOM}summary") or ""
            date, guid = it.findtext(f"{_ATOM}updated") or it.findtext(f"{_ATOM}published"), it.findtext(f"{_ATOM}id")
        link = _s(link, 500)
        if not title or not link.startswith(("http://", "https://")):
            continue
        text = jobs.html_to_text(desc)[0] if "<" in desc else _s(desc, MAX_TEXT)
        out.append(RawJob(source="rss", external_id=_s(guid or link, 300), url=link, title=_s(title), posted_at=_date(date),
                          text=text[:MAX_TEXT], raw={"feed": feed_url}))
    return out


def rss_search(feeds: list[str]) -> tuple[list[RawJob], list[str]]:
    found, errors = [], []
    for url in feeds:
        try:
            body, _ = fetch.get(url, {"Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml"})
            found.extend(rss_parse(body, url))
        except (fetch.FetchError, SourceError) as e:
            errors.append(f"RSS {url[:80]}: {e}")
    return found, errors
