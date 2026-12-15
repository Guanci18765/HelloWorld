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


def ba_queries(profile: dict) -> list[dict]:
    words = profile["keywords"] or [""]
    places = profile["locations"] or [""]
    out = []
    for was, wo, art in itertools.product(words, places, profile["offer_types"]):
        q = {"angebotsart": art, "size": BA_PAGE_SIZE, "page": 1, "veroeffentlichtseit": profile["max_age_days"]}
        if was:
            q["was"] = was
        if wo:
            q["wo"] = wo
            q["umkreis"] = profile["radius_km"]
        if profile["remote"] == "only":
            q["arbeitszeit"] = "ho"
        out.append(q)
    return out[:MAX_BA_QUERIES]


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
    if d.get("arbeitszeitHeimarbeit") is True or "HEIM_TELEARBEIT" in json.dumps(d.get("arbeitszeitmodelle") or ""):
        job.remote = True
    return job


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
