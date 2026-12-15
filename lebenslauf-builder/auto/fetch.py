"""HTTP-GET für Job-APIs und RSS: gleicher SSRF-Schutz wie jobs.fetch_html (jede Weiterleitung geprüft, IP gepinnt)."""
import http.client
from urllib.parse import urljoin

import jobs

MAX_BYTES = 5_000_000
TIMEOUT = 20


class FetchError(Exception):
    pass


def get(url: str, headers: dict[str, str] | None = None, hops: int = 5) -> tuple[bytes, str]:
    """Liefert (Inhalt, Content-Type). Wirft FetchError bei Netzfehler, HTTP ≠ 200 oder gesperrter Adresse."""
    for _ in range(hops + 1):
        try:
            u, port = jobs.parse_url(url)
            ip = jobs.check_public(u.hostname, port)
        except jobs.JobError as e:
            raise FetchError(e.message) from None
        conn = (jobs._PinnedTLS if u.scheme == "https" else jobs._Pinned)(u.hostname, port, ip, TIMEOUT)
        path = (u.path or "/") + (("?" + u.query) if u.query else "")
        try:
            conn.request("GET", path, headers={"User-Agent": jobs.UA, "Accept-Encoding": "identity", "Connection": "close",
                                               **(headers or {})})
            resp = conn.getresponse()
            if resp.status in (301, 302, 303, 307, 308):
                loc = resp.getheader("Location")
                if not loc:
                    raise FetchError("Ungültige Weiterleitung.")
                url = urljoin(url, loc)
                continue
            if resp.status != 200:
                raise FetchError(f"HTTP {resp.status}")
            body = resp.read(MAX_BYTES + 1)
            if len(body) > MAX_BYTES:
                raise FetchError("Antwort zu groß.")
            return body, (resp.getheader("Content-Type") or "").lower()
        except (OSError, http.client.HTTPException) as e:
            raise FetchError(f"nicht erreichbar ({type(e).__name__})") from None
        finally:
            conn.close()
    raise FetchError("Zu viele Weiterleitungen.")
