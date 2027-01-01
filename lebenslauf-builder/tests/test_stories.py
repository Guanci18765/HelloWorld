#!/usr/bin/env python3
"""Prüft alle User Stories aus USER_STORIES.md gegen server.py + index.html.
Start:  python tests/test_stories.py        (benötigt: pip install playwright && playwright install chromium)"""
import contextlib, copy, http.client as hc, json, os, re, shutil, socket, subprocess, sys, tempfile, time
import urllib.error, urllib.request
from datetime import date
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "tests" / "fixtures" / "beispiel-lebenslauf.json"   # erfundene Beispielperson
SEED_CV = json.loads(SEED.read_text(encoding="utf-8"))
STORIES = []


def story(sid, title):
    def deco(fn):
        STORIES.append((sid, title, fn))
        return fn
    return deco


# ───────── Hilfen ─────────
def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


@contextlib.contextmanager
def server(data_dir=None, env=None):
    tmp = Path(data_dir) if data_dir else Path(tempfile.mkdtemp())
    port = free_port()
    full = {k: v for k, v in os.environ.items() if not k.startswith("ANTHROPIC_")}
    full.update(PORT=str(port), DATA_DIR=str(tmp), AUTO_SCHEDULE_TICK="3600")   # Zeitplan nur, wo ein Test ihn prüft
    full.update(env or {})
    proc = subprocess.Popen([sys.executable, str(ROOT / "server.py")], env=full,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = f"http://127.0.0.1:{port}"
    for _ in range(60):
        try:
            urllib.request.urlopen(base + "/healthz", timeout=1); break
        except Exception:
            time.sleep(0.1)
    else:
        proc.kill(); raise RuntimeError("Server startet nicht")
    try:
        yield base, tmp
    finally:
        proc.terminate(); proc.wait(timeout=5)


def http(method, url, body=None, headers=None):
    req = urllib.request.Request(url, data=body, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


def put_cv(base, cv):
    return http("PUT", base + "/api/cv", json.dumps(cv).encode(), {"Content-Type": "application/json"})


def blank_cv():
    c = copy.deepcopy(SEED_CV)
    c["personal"] = {k: "" for k in c["personal"]}
    for k in ("experience", "education", "skills", "languages", "projects", "certifications", "references"):
        c[k] = []
    return c


ICON_STUB = '.ti{font-style:normal}.ti-user::before{content:"u"}'


# Tests schicken nie echte Anfragen an LanguageTool (dessen Regeln verbieten automatische Anfragen).
# Jeder Browser-Kontext bekommt eine leere Antwort; einzelne Tests überschreiben das mit page.route.
from playwright.sync_api import Browser as _Browser
_orig_new_context = _Browser.new_context
def _new_context(self, *a, first_start=False, **k):
    ctx = _orig_new_context(self, *a, **k)
    if not first_start:                            # Einrichtungsfenster (US-83) gilt sonst als erledigt
        ctx.add_init_script("{ const g = Storage.prototype.getItem; Storage.prototype.getItem = function (k) { return k === 'cv-ai-setup' ? '1' : g.call(this, k); }; }")
    ctx.route("https://api.languagetool.org/**", lambda r: r.fulfill(status=200, content_type="application/json",
              headers={"Access-Control-Allow-Origin": "*"}, body='{"matches": []}'))
    return ctx
_Browser.new_context = _new_context


def open_app(b, base, w=1440, h=900, mobile=False, block_api=False, init_script=None, icons=False):
    ctx = b.new_context(viewport={"width": w, "height": h}, accept_downloads=True,
                        device_scale_factor=2 if mobile else 1, is_mobile=mobile, has_touch=mobile)
    if block_api:
        ctx.route("**/api/**", lambda r: r.abort())
    # Icon-Schrift reproduzierbar: icons=True → Stub, sonst blockiert (Text-Fallback), egal ob mit oder ohne Internet (CI)
    if icons:
        ctx.route('**/tabler-icons.min.css', lambda r: r.fulfill(status=200, content_type='text/css', body=ICON_STUB))
    else:
        ctx.route('**/tabler-icons.min.css', lambda r: r.abort())
    if init_script:
        ctx.add_init_script(init_script)
    pg = ctx.new_page()
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(base, wait_until="domcontentloaded")
    pg.wait_for_function("document.querySelector('#cv-page') && document.querySelector('#ed-body').children.length")
    if not block_api:
        pg.wait_for_function("document.getElementById('sync-state').textContent.includes('Sync')", timeout=8000)
    return ctx, pg, errs


def import_seed(pg):
    pg.set_input_files("#file-input", str(SEED))
    pg.wait_for_selector(".cvh-name")


def txt(pg):
    return pg.text_content("#cv-page")


def poll(fn, timeout=8):
    end = time.time() + timeout
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(0.15)
    raise AssertionError("Bedingung nicht eingetreten")


def add_entry(pg, nav_id, label, fields):
    pg.click(nav_id); pg.click(f"text={label}")
    for k, v in fields.items():
        pg.fill(f"#ef-{k}", v)
    pg.click(".inline-editor .add-btn")


def section(pg, title):
    return pg.evaluate("t => { const s=[...document.querySelectorAll('#cv-page .cvs')].find(x=>x.querySelector('.cvs-t').textContent===t);"
                       " return s ? {size:s.style.fontSize, li:s.querySelectorAll('li').length, px:parseFloat(getComputedStyle(s).fontSize)} : null }", title)


def scale_of(pg):
    return pg.evaluate("() => new DOMMatrix(getComputedStyle(document.getElementById('cv-page')).transform).a")


def no_hscroll(pg):
    return pg.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth + 1 && document.body.scrollWidth <= window.innerWidth + 1")


# ───────── Stories ─────────
@story("US-01", "Abschnitte auswählen und befüllen")
def t01(b):
    with server() as (base, _):
        ctx, pg, errs = open_app(b, base)
        names = pg.locator(".nav-btn .nlabel").all_inner_texts()
        for need in ["Persönliche Daten", "Zusammenfassung", "Berufserfahrung", "Ausbildung", "Fähigkeiten", "Sprachen",
                     "Projekte", "Zertifikate", "Referenzen", "Interessen", "Design & Layout", "Abschnitte verwalten"]:
            assert need in names, f"Navigation ohne {need}"
        add_entry(pg, "#nb-experience", "Stelle hinzufügen",
                  {"jobtitle": "Werkstudent Test", "company": "Muster GmbH", "start": "01/2025", "end": "jetzt"})
        assert "Werkstudent Test" in txt(pg) and "Muster GmbH" in txt(pg)
        pg.click("#nb-sections"); pg.locator(".toggle-row", has_text="Berufserfahrung").locator(".tog").click()
        assert "Werkstudent Test" not in txt(pg), "Abschnitt nicht ausgeblendet"
        assert pg.evaluate("CV.experience.length") == 1, "Daten gingen beim Ausblenden verloren"
        assert not errs, errs; ctx.close()


@story("US-02", "Einträge bearbeiten und löschen (2 Klicks)")
def t02(b):
    with server() as (base, _):
        ctx, pg, errs = open_app(b, base)
        add_entry(pg, "#nb-experience", "Stelle hinzufügen", {"jobtitle": "Alt-Titel", "company": "X"})
        pg.click('.entry-card .icon-btn[title="Bearbeiten"]'); pg.fill("#ef-jobtitle", "Neu-Titel")
        pg.click(".inline-editor .add-btn")
        assert "Neu-Titel" in txt(pg) and "Alt-Titel" not in txt(pg)
        pg.click(".entry-card .icon-btn.danger")
        assert pg.locator(".entry-card .icon-btn.danger").inner_text().strip() == "Sicher?"
        assert "Neu-Titel" in txt(pg), "Erster Klick darf noch nicht löschen"
        pg.click(".entry-card .icon-btn.danger")
        assert "Neu-Titel" not in txt(pg), "Zweiter Klick löscht nicht"
        assert not errs, errs; ctx.close()


@story("US-03", "Bullet-Points in allen Abschnitten")
def t03(b):
    with server() as (base, _):
        ctx, pg, errs = open_app(b, base)
        cv = blank_cv(); cv["personal"]["name"] = "Test Person"
        cv["experience"] = [dict(jobtitle="A", company="", location="", start="", end="", desc="Punkt 1\nPunkt 2"),
                            dict(jobtitle="B", company="", location="", start="", end="", desc="Nur Text")]
        cv["education"] = [dict(degree="E", school="", location="", start="", end="", grade="", desc="-X\n-Y\n-Z")]
        cv["projects"] = [dict(name="P", tech="", url="", start="", end="", desc="- Eins")]
        pg.evaluate("c => { CV = c; renderCV(); }", cv)
        assert section(pg, "Berufserfahrung")["li"] == 2
        assert section(pg, "Bildungsweg")["li"] == 3
        assert section(pg, "Projekte")["li"] == 1
        assert "Nur Text" in txt(pg)
        assert not errs, errs; ctx.close()


@story("US-04", "Größe pro Abschnitt einstellen")
def t04(b):
    with server() as (base, _):
        ctx, pg, errs = open_app(b, base)
        import_seed(pg)
        base_px = section(pg, "Berufserfahrung")["px"]
        pg.click("#nb-sections")
        sl = pg.locator("input[oninput*=\"setSectionSize('experience'\"]")
        sl.evaluate("e => { e.value = 130; e.dispatchEvent(new Event('input')); }")
        s = section(pg, "Berufserfahrung")
        assert s["size"] == "1.3em" and s["px"] > base_px * 1.25, s
        sl.evaluate("e => { e.value = 70; e.dispatchEvent(new Event('input')); }")
        assert section(pg, "Berufserfahrung")["size"] == "0.7em"
        assert section(pg, "Bildungsweg")["size"] in ("", "1em"), "Andere Abschnitte dürfen sich nicht ändern"
        assert not errs, errs; ctx.close()


@story("US-05", "Design im Wozber-Stil, Farbe und Schrift")
def t05(b):
    with server() as (base, _):
        ctx, pg, errs = open_app(b, base)
        import_seed(pg)
        assert pg.locator(".cvh-photo").count() == 1 and pg.locator(".cvh-c svg").count() >= 3
        st = pg.evaluate("() => { const t=document.querySelector('.cvs-t'); const c=getComputedStyle(t); return [c.textTransform,c.borderBottomStyle]; }")
        assert st == ["uppercase", "dotted"], st
        page_box = pg.locator("#cv-page").bounding_box(); d = pg.locator(".cve-d").first.bounding_box()
        assert d["x"] + d["width"] >= page_box["x"] + page_box["width"] * 0.85, "Datum nicht rechts"
        pg.click("#nb-design"); pg.click('.color-dot[title="#2563eb"]')
        assert pg.evaluate("getComputedStyle(document.querySelector('.cvs-t')).color") == "rgb(37, 99, 235)"
        pg.select_option("#df-font", "Georgia")
        assert "Georgia" in pg.evaluate("getComputedStyle(document.getElementById('cv-page')).fontFamily")
        assert not errs, errs; ctx.close()


@story("US-06", "Foto hochladen und entfernen")
def t06(b):
    from PIL import Image
    img = Path(tempfile.mkdtemp()) / "foto.png"; Image.new("RGB", (400, 300), (200, 100, 50)).save(img)
    with server() as (base, _):
        ctx, pg, errs = open_app(b, base)
        pg.fill("#pf-name", "Test Person"); pg.click(".save-btn")
        pg.set_input_files("#photo-input", str(img)); pg.wait_for_selector(".cvh-photo")
        assert pg.evaluate("() => { const i=document.querySelector('.cvh-photo'); return [i.src.slice(0,15), i.naturalWidth, i.naturalHeight]; }") == ["data:image/jpeg", 300, 300]
        assert pg.input_value("#pf-name") == "Test Person", "Eingabe ging beim Upload verloren"
        pg.click("text=Entfernen")
        assert pg.locator(".cvh-photo").count() == 0
        assert not errs, errs; ctx.close()


@story("US-07", "ATS-Bewertung live und mit Tipps")
def t07(b):
    with server() as (base, _):
        ctx, pg, errs = open_app(b, base)
        assert pg.inner_text("#ats-badge") == "0%"
        import_seed(pg)
        s1 = int(pg.inner_text("#ats-badge").rstrip("%")); assert s1 > 0
        pg.click("text=Vollständige Analyse"); pg.wait_for_selector("#ats-modal", state="visible")
        assert pg.locator(".ats-check-item").count() == 12 and pg.locator(".atip").count() >= 1
        pg.click(".modal-close")
        pg.click("#nb-summary"); pg.fill("#sf-text", "Motivierter Informatikstudent mit Erfahrung in IT-Support, Systemadministration und Softwareentwicklung im Team.")
        pg.click(".save-btn")
        assert int(pg.inner_text("#ats-badge").rstrip("%")) > s1, "Score steigt nicht"
        assert not errs, errs; ctx.close()


@story("US-08", "Autosave im Browser (ohne Server)")
def t08(b):
    with server() as (base, _):
        ctx, pg, errs = open_app(b, base, block_api=True)
        import_seed(pg); pg.reload(wait_until="domcontentloaded")
        pg.wait_for_selector(".cvh-name")
        assert "Max Mustermann" in txt(pg)
        assert not [e for e in errs], errs; ctx.close()


@story("US-09", "Export und Import als JSON")
def t09(b):
    with server() as (base, _):
        ctx, pg, errs = open_app(b, base)
        import_seed(pg)
        with pg.expect_download() as d:
            pg.locator(".preview-bar .tb-btn", has_text="Speichern").click()
        p = d.value.path(); data = json.loads(Path(p).read_text(encoding="utf-8"))
        assert data["personal"]["name"] == "Max Mustermann"
        pg.click("#reset-btn"); pg.click("#reset-btn"); assert "Fang an" in txt(pg)
        pg.set_input_files("#file-input", str(p)); pg.wait_for_selector(".cvh-name")
        assert "Max Mustermann" in txt(pg)
        assert not errs, errs; ctx.close()


@story("US-10", "Leerer Start und Zurücksetzen (2 Klicks)")
def t10(b):
    with server() as (base, _):
        ctx, pg, errs = open_app(b, base)
        assert "Fang an" in txt(pg)
        assert pg.evaluate("DEFAULT_CV.experience.length === 0 && DEFAULT_CV.personal.name === ''")
        import_seed(pg)
        pg.click("#reset-btn"); assert pg.inner_text("#reset-btn").strip() == "Sicher?" and "Mustermann" in txt(pg)
        pg.click("#reset-btn"); assert "Fang an" in txt(pg)
        assert not errs, errs; ctx.close()


@story("US-11", "PDF mit echtem Text (Server)")
def t11(b):
    with server() as (base, _):
        ctx, pg, errs = open_app(b, base)
        import_seed(pg)
        with pg.expect_download(timeout=60000) as d:
            pg.click("#pdf-btn")
        assert d.value.suggested_filename == "Max_Mustermann_Lebenslauf.pdf", d.value.suggested_filename
        f = Path(d.value.path()); assert f.read_bytes()[:4] == b"%PDF"
        if shutil.which("pdfinfo"):
            info = subprocess.run(["pdfinfo", str(f)], capture_output=True, text=True).stdout
            w, h = map(float, re.search(r"Page size:\s+([\d.]+) x ([\d.]+)", info).groups())
            assert abs(w - 595.3) < 2 and abs(h - 841.9) < 2, ("Kein A4", w, h)
            text = subprocess.run(["pdftotext", str(f), "-"], capture_output=True, text=True).stdout
            for need in ["Max Mustermann", "IT-Werkstudent", "Hackathon", "max.mustermann@example.com"]:
                assert need in text, f"{need} nicht als Text im PDF"
        st, h, body = http("POST", base + "/api/pdf", json.dumps(SEED_CV).encode(), {"Content-Type": "application/json"})
        assert st == 200 and h["Content-Type"] == "application/pdf" and body[:4] == b"%PDF"
        assert not errs, errs; ctx.close()


@story("US-12", "PDF-Fallback ohne Server (Druckdialog)")
def t12(b):
    with server() as (base, _):
        ctx, pg, errs = open_app(b, base, init_script="window.__p = 0; window.print = () => { window.__p++; };")
        import_seed(pg)
        ctx.route("**/api/pdf*", lambda r: r.abort())
        pg.click("#pdf-btn"); poll(lambda: pg.evaluate("window.__p") == 1)
        assert pg.inner_text("#pdf-btn").strip() == "PDF" and pg.is_enabled("#pdf-btn")
        assert not errs, errs; ctx.close()


@story("US-13", "Handy: Tabs, Touch, kein Seitwärts-Scrollen")
def t13(b):
    with server() as (base, _):
        assert put_cv(base, SEED_CV)[0] == 200
        ctx, pg, errs = open_app(b, base, 390, 844, mobile=True)
        pg.wait_for_selector(".cvh-name")
        assert pg.locator(".mobile-bar").is_visible() and pg.locator(".preview-panel").is_visible()
        assert not pg.locator(".sidebar").is_visible() and not pg.locator(".editor").is_visible()
        assert no_hscroll(pg), "Seitwärts-Scrollen auf dem Handy"
        box = pg.locator("#cv-page").bounding_box(); assert box["x"] >= 0 and box["x"] + box["width"] <= 391, box
        pb = pg.locator('#pdf-btn').bounding_box(); assert 0 <= pb['x'] and pb['x'] + pb['width'] <= 391, 'PDF-Button am Handy nicht sichtbar'
        assert pg.evaluate("matchMedia('(pointer: coarse)').matches")
        for sel in (".mobile-bar button",):
            assert min(x["height"] for x in [e.bounding_box() for e in pg.locator(sel).all()]) >= 44
        pg.tap('.mobile-bar [data-v="nav"]'); assert pg.locator(".sidebar").is_visible() and not pg.locator(".preview-panel").is_visible()
        assert pg.locator("#nb-experience").bounding_box()["height"] >= 44
        pg.tap("#nb-experience")
        assert pg.locator(".editor").is_visible() and pg.inner_text("#ed-title") == "Berufserfahrung"
        assert pg.locator(".entry-card").count() == 2
        sv = pg.locator(".save-btn").bounding_box(); assert sv["y"] + sv["height"] <= 844 - 56 + 2, "Speichern verdeckt"
        pg.tap('.mobile-bar [data-v="nav"]'); pg.tap("#nb-personal")
        assert pg.evaluate("getComputedStyle(document.getElementById('pf-name')).fontSize") == "16px"
        pg.tap('.mobile-bar [data-v="nav"]'); pg.tap(".ats-btn"); pg.wait_for_selector("#ats-modal", state="visible")
        mb = pg.locator("#ats-modal .modal-box").bounding_box(); assert mb["x"] >= 0 and mb["x"] + mb["width"] <= 391
        assert no_hscroll(pg) and not errs, errs; ctx.close()
        ctx, pg, errs = open_app(b, base, 820, 1180, mobile=True)   # Tablet hochkant = Tab-Layout
        pg.wait_for_selector(".cvh-name")
        assert pg.locator(".mobile-bar").is_visible() and no_hscroll(pg) and not errs; ctx.close()


@story("US-14", "Tablet quer: Editor + Vorschau nebeneinander (Icon-Leiste bzw. Text-Fallback)")
def t14(b):
    with server() as (base, _):
        put_cv(base, SEED_CV)
        for icons in (True, False):
            ctx, pg, errs = open_app(b, base, 1024, 768, mobile=True, icons=icons)
            pg.wait_for_selector(".cvh-name"); pg.wait_for_timeout(300)
            sb = pg.locator(".sidebar").bounding_box(); ed = pg.locator(".editor").bounding_box(); pv = pg.locator(".preview-panel").bounding_box()
            if icons:
                assert sb["width"] <= 80 and not pg.locator(".nav-btn .nlabel").first.is_visible(), "Icon-Leiste fehlt"
            else:
                assert pg.evaluate("document.documentElement.classList.contains('no-icons')")
                assert pg.locator(".nav-btn .nlabel").first.is_visible() and sb["width"] <= 200, "Text-Fallback fehlt"
            assert pg.locator(".editor").is_visible() and pg.locator(".preview-panel").is_visible() and ed["x"] + ed["width"] <= pv["x"] + 2
            assert not pg.locator(".mobile-bar").is_visible() and no_hscroll(pg)
            k = scale_of(pg); assert 0.5 <= k <= 1.4, k
            assert not errs, errs; ctx.close()


@story("US-15", "Desktop: 3 Spalten, große Vorschau")
def t15(b):
    with server() as (base, _):
        put_cv(base, SEED_CV)
        ctx, pg, errs = open_app(b, base, 1440, 900)
        pg.wait_for_selector(".cvh-name")
        assert pg.locator(".sidebar").bounding_box()["width"] >= 240 and pg.locator(".nav-btn .nlabel").first.is_visible()
        assert pg.locator(".editor").is_visible() and pg.locator(".preview-panel").is_visible() and not pg.locator(".mobile-bar").is_visible()
        k = scale_of(pg); assert 1.1 <= k <= 1.31, k
        w = pg.locator("#cv-scale").bounding_box()["width"]; assert abs(w - 620 * k) < 2
        assert no_hscroll(pg) and not errs, errs; ctx.close()


@story("US-16", "Gerätübergreifender Stand (Sync)")
def t16(b):
    with server() as (base, _):
        ca, pa, ea = open_app(b, base); import_seed(pa)
        poll(lambda: b"Mustermann" in http("GET", base + "/api/cv")[2])
        cb, pb, eb = open_app(b, base, 390, 844, mobile=True)          # zweites Gerät, leerer lokaler Speicher
        pb.wait_for_selector(".cvh-name"); assert "Max Mustermann" in txt(pb)
        pb.tap('.mobile-bar [data-v="nav"]'); pb.tap("#nb-personal"); pb.fill("#pf-title", "Neuer Titel"); pb.tap(".save-btn")
        poll(lambda: b"Neuer Titel" in http("GET", base + "/api/cv")[2])
        pa.reload(wait_until="domcontentloaded"); pa.wait_for_function("document.querySelector('.cvh-title') && document.querySelector('.cvh-title').textContent === 'Neuer Titel'")
        assert not ea and not eb; ca.close(); cb.close()
    with server() as (base, _):                                        # leerer Server darf lokal nichts überschreiben
        put_cv(base, blank_cv())
        init = "localStorage.setItem('cv-builder-v2', %s)" % json.dumps(json.dumps(SEED_CV))
        ctx, pg, errs = open_app(b, base, init_script=init)
        pg.wait_for_selector(".cvh-name"); assert "Max Mustermann" in txt(pg)
        poll(lambda: b"Mustermann" in http("GET", base + "/api/cv")[2])
        assert not errs; ctx.close()


@story("US-17", "Docker-Betrieb: Healthcheck, Persistenz, Dateien")
def t17(b):
    tmp = Path(tempfile.mkdtemp())
    with server(tmp) as (base, _):
        st, _, body = http("GET", base + "/healthz"); assert st == 200 and body == b"ok"
        assert put_cv(base, SEED_CV)[0] == 200
    with server(tmp) as (base, _):                                     # Neustart, gleiches Volume
        assert json.loads(http("GET", base + "/api/cv")[2])["personal"]["name"] == "Max Mustermann"
    df = (ROOT / "Dockerfile").read_text(); dc = (ROOT / "docker-compose.yml").read_text()
    for need in ("HEALTHCHECK", "EXPOSE 8080", "playwright install", "COPY server.py jobs.py ai.py index.html manifest.webmanifest icon.svg"):
        assert need in df, f"Dockerfile ohne {need}"
    for need in ("8080:8080", "./data:/data", "restart: unless-stopped", "shm_size"):
        assert need in dc, f"compose ohne {need}"
    for f in ("server.py", "jobs.py", "ai.py", "index.html", "manifest.webmanifest", "icon.svg"):
        assert (ROOT / f).exists(), f


@story("US-18", "Sicherheit: nur App-Dateien, saubere Fehler")
def t18(b):
    with server() as (base, _):
        host, port = base.replace("http://", "").split(":")
        for path in ("/server.py", "/../server.py", "/%2e%2e/server.py", "/data/cv.json", "/Dockerfile", "/jobs.py", "/ai.py", "/.env", "/tests/test_stories.py"):
            c = hc.HTTPConnection(host, int(port)); c.request("GET", path); r = c.getresponse(); r.read()
            assert r.status == 404, f"{path} → {r.status}"
        assert http("POST", base + "/api/pdf", b"{kaputt", {"Content-Type": "application/json"})[0] == 400
        assert put_cv(base, {"a": 1})[0] == 400
        c = hc.HTTPConnection(host, int(port)); c.putrequest("PUT", "/api/cv"); c.putheader("Content-Length", str(6 * 1024 * 1024)); c.endheaders()
        assert c.getresponse().status == 413
        assert http("GET", base + "/")[1].get("X-Content-Type-Options") == "nosniff"


@story("US-19", "Als App installierbar (PWA)")
def t19(b):
    with server() as (base, _):
        st, h, body = http("GET", base + "/manifest.webmanifest")
        m = json.loads(body); assert st == 200 and "manifest" in h["Content-Type"] and m["name"] and m["icons"] and m["display"] == "standalone"
        st, h, _ = http("GET", base + "/icon.svg"); assert st == 200 and h["Content-Type"] == "image/svg+xml"
        html = http("GET", base + "/")[2].decode()
        for need in ('rel="manifest"', "viewport-fit=cover", 'name="theme-color"', "apple-mobile-web-app-capable"):
            assert need in html, need


@story("US-20", "Tägliche Backups (letzte 7)")
def t20(b):
    with server() as (base, tmp):
        put_cv(base, SEED_CV)
        changed = copy.deepcopy(SEED_CV); changed["personal"]["name"] = "Geändert Name"
        put_cv(base, changed)
        bak = tmp / f"cv-{date.today():%Y%m%d}.json.bak"
        assert bak.exists() and json.loads(bak.read_text(encoding="utf-8"))["personal"]["name"] == "Max Mustermann"
        changed["personal"]["name"] = "Nochmal"; put_cv(base, changed)
        assert json.loads(bak.read_text(encoding="utf-8"))["personal"]["name"] == "Max Mustermann", "Backup wurde überschrieben"
        assert json.loads(http("GET", base + "/api/cv")[2])["personal"]["name"] == "Nochmal"



# ───────── Stellenanzeigen: Testumgebung (lokale Anzeigenseiten + Fake-Claude-API) ─────────
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading

JOB_STATIC = """<html><head><title>Werkstudent IT-Support (m/w/d) – Muster AG</title></head><body><nav>Menü Karriere Kontakt</nav>
<h1>Werkstudent IT-Support (m/w/d)</h1><p>Muster AG in Hamburg sucht Verstärkung für das IT-Team.</p>
<h2>Deine Aufgaben</h2><ul><li>1st und 2nd Level Support für Windows und Linux</li><li>Automatisierung mit Python und PowerShell</li></ul>
<h2>Dein Profil</h2><ul><li>Laufendes Studium der Informatik (Bachelor)</li><li>Erfahrung mit Docker und Kubernetes</li><li>Sehr gute Deutsch- und Englischkenntnisse</li><li>Teamfähigkeit und Eigeninitiative</li></ul>
<h2>Wünschenswert</h2><ul><li>Kenntnisse in Scrum</li></ul>
<h2>Wir bieten</h2><p>Flexible Arbeitszeiten, Homeoffice und ein junges Team in bester Lage. Bewirb dich jetzt mit deinem Lebenslauf.</p></body></html>"""
JOB_PLAIN = """Werkstudent IT-Support (m/w/d)
Muster AG in Hamburg sucht Verstärkung für das IT-Team.
Deine Aufgaben
• 1st und 2nd Level Support für Windows und Linux
• Automatisierung mit Python und PowerShell
Dein Profil
• Laufendes Studium der Informatik (Bachelor)
• Erfahrung mit Docker und Kubernetes
• Sehr gute Deutsch- und Englischkenntnisse
• Teamfähigkeit und Eigeninitiative
Wünschenswert
• Kenntnisse in Scrum
Wir bieten
Flexible Arbeitszeiten, Homeoffice und ein junges Team in bester Lage."""
_LD = {"@context": "https://schema.org", "@type": "JobPosting", "title": "Backend Entwickler", "hiringOrganization": {"@type": "Organization", "name": "LD GmbH"},
       "jobLocation": {"@type": "Place", "address": {"addressLocality": "Berlin"}},
       "description": "<p>Wir suchen eine Backend-Entwicklerin oder einen Backend-Entwickler für unser Produktteam.</p><ul><li>Python und Django im Alltag</li><li>PostgreSQL und Docker</li></ul><p>Du arbeitest eng mit dem Frontend-Team zusammen, schreibst Tests und sorgst für sauberen, wartbaren Code. Erfahrung mit CI/CD ist ein Plus.</p>"}
JOB_LD = "<html><head><title>Karriere</title><script type='application/ld+json'>" + json.dumps(_LD) + "</script></head><body>Lade …</body></html>"
JOB_JS = ("<html><body><div id='app'>Lade …</div><script>setTimeout(()=>{document.getElementById('app').innerHTML="
          "'<h1>Systemadministrator (m/w/d)</h1><p>Du betreust unsere Serverlandschaft mit Ansible und Terraform, pflegst Windows- und Linux-Server, "
          "baust Monitoring auf und bist Ansprechpartner für das Team. Wir erwarten Erfahrung in der Systemadministration und Spaß an Automatisierung. "
          "Zum Team gehören aktuell zwölf Kolleginnen und Kollegen an zwei Standorten.</p>'},150)</script></body></html>")


class Site:
    """Lokale Anzeigenseiten (nur mit ALLOW_PRIVATE_FETCH=1 abrufbar)."""
    def __init__(self):
        outer = self
        self.hits = {}

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_GET(self):
                outer.hits[self.path] = outer.hits.get(self.path, 0) + 1
                pages = {"/job-static": JOB_STATIC, "/job-ld": JOB_LD, "/job-js": JOB_JS, "/empty": "<html><body>Hallo</body></html>", "/secret": "GEHEIM"}
                if self.path == "/403":
                    return self._r(403, "no")
                if self.path == "/redir":
                    self.send_response(302); self.send_header("Location", "/job-static"); self.end_headers(); return
                if self.path == "/to-private":
                    self.send_response(302); self.send_header("Location", f"http://127.0.0.1:{outer.port}/secret"); self.end_headers(); return
                if self.path in pages:
                    return self._r(200, pages[self.path])
                self._r(404, "nf")
            def _r(self, code, body):
                b = body.encode(); self.send_response(code); self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.httpd.server_address[1]

    def url(self, path): return f"http://127.0.0.1:{self.port}{path}"
    def __enter__(self): threading.Thread(target=self.httpd.serve_forever, daemon=True).start(); return self
    def __exit__(self, *a): self.httpd.shutdown(); self.httpd.server_close()


N_PLAIN = 15   # Anforderungen nach der Verankerung: 6 von der KI + 9 bekannte Begriffe aus der Anzeige (Gerüst)
ANALYSIS = {"title": "Werkstudent IT-Support (m/w/d)", "company": "Muster AG", "location": "Hamburg", "seniority": "Werkstudent",
            "summary": "Unterstützung des IT-Teams im Support und bei der Automatisierung.",
            "requirements": [
                {"term": "Python", "variants": [], "category": "skill", "importance": "must"},
                {"term": "Kubernetes", "variants": ["k8s"], "category": "tool", "importance": "must"},
                {"term": "Docker", "variants": [], "category": "tool", "importance": "must"},
                {"term": "Englisch", "variants": ["English"], "category": "language", "importance": "must"},
                {"term": "Scrum", "variants": [], "category": "skill", "importance": "nice"},
                {"term": "Teamfähigkeit", "variants": ["Teamplayer"], "category": "soft", "importance": "must"}],
            "tips": ["Hebe deine Erfahrung im IT-Support hervor."]}


IMPORT_CV = {
    "personal": {"name": "Max Import", "title": "Werkstudent", "email": "max@example.com", "phone": "+49 40 123", "location": "Hamburg", "linkedin": "", "website": ""},
    "summary": "Motivierter Student.",
    "experience": [{"jobtitle": "IT-Support", "company": "Firma A", "location": "Hamburg", "start": "2024", "end": "Heute", "desc": "- Support\n- Doku"},
                   {"jobtitle": "Kellner", "company": "Café B", "location": "", "start": "2021", "end": "2023", "desc": ""}],
    "education": [{"degree": "B.Sc. Informatik", "school": "TU Hamburg", "location": "", "start": "2023", "end": "Heute", "grade": "", "desc": ""}],
    "skills": [{"name": "Python", "level": 4}, {"name": "Docker", "level": 9}, {"name": "Kubernetes"}],
    "languages": [{"name": "Deutsch", "level": "Muttersprache"}, {"name": "Englisch", "level": "C1"}],
    "projects": [{"name": "Homelab", "tech": "Linux", "url": "", "start": "", "end": "", "desc": "- Server"}],
    "certifications": [], "hobbies": "Fußball"}


class MockClaude:
    """Fake für Anthropic (/v1/messages) und OpenAI-kompatible APIs (/chat/completions). Antwortet je nach Werkzeug."""
    def __init__(self):
        outer = self
        self.requests, self.mode, self.analysis, self.import_cv = [], "ok", ANALYSIS, IMPORT_CV
        self.busy_left = 0
        self.verify = {"items": []}
        self.match, self.match_requests = {"items": []}, []
        # Kontextabgleich (cv_match) wird separat aufgezeichnet                             # Antwort auf die Nachprüfung (job_verify)                                      # so viele Anfragen mit 503 beantworten (Überlastung)

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0); body = json.loads(self.rfile.read(n))
                tools = body.get("tools") or [{}]
                name = tools[0].get("name") or tools[0].get("function", {}).get("name") or (tools[0].get("functionDeclarations") or [{}])[0].get("name")
                (outer.match_requests if name == "cv_match" else outer.requests).append(
                    {"path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()}, "body": body})
                if self.path.endswith("/v1/messages") and (body.get("temperature", 1) != 1 or (body.get("tool_choice") or {}).get("type") in ("tool", "any")):
                    return self._r(400, {"type": "error", "error": {"type": "invalid_request_error",   # wie claude-sonnet-5-5
                                                                    "message": "temperature / forced tool_choice not supported for this model"}})
                if outer.busy_left > 0 or outer.mode == "busy":
                    outer.busy_left = max(0, outer.busy_left - 1)
                    return self._r(503, {"error": {"code": 503, "status": "UNAVAILABLE",
                                                   "message": "This model is currently experiencing high demand. Please try again later."}})
                if outer.mode == "refusal" and self.path.endswith("/v1/messages"):
                    return self._r(200, {"id": "msg_1", "type": "message", "role": "assistant", "model": body.get("model"), "content": [],
                                         "stop_reason": "refusal", "stop_details": {"type": "refusal", "category": None, "explanation": None},
                                         "usage": {"input_tokens": 10, "output_tokens": 0}})
                if outer.mode in ("e500", "e401", "e401key", "e404"):
                    code = {"e500": 500, "e404": 404}.get(outer.mode, 401)
                    msg = "invalid x-api-key " + self.headers.get("x-api-key", "") + self.headers.get("authorization", "") + self.headers.get("x-goog-api-key", "") if outer.mode == "e401key" else "boom"
                    return self._r(code, {"type": "error", "error": {"type": "api_error", "message": msg}})
                tools = body.get("tools") or [{}]
                name = tools[0].get("name") or tools[0].get("function", {}).get("name") or (tools[0].get("functionDeclarations") or [{}])[0].get("name")
                inp = {"cv_import": outer.import_cv, "connection_test": {"ok": True}, "job_verify": outer.verify, "cv_match": outer.match}.get(name, outer.analysis)
                if outer.mode == "empty" and name == "job_analysis":
                    inp = {**outer.analysis, "requirements": []}
                if ":generateContent" in self.path:
                    return self._r(200, {"candidates": [{"content": {"role": "model", "parts": [{"functionCall": {"name": name, "args": inp}}]}, "finishReason": "STOP"}]})
                if self.path.endswith("/chat/completions"):
                    return self._r(200, {"id": "chatcmpl-1", "object": "chat.completion", "model": body.get("model"),
                                         "choices": [{"index": 0, "finish_reason": "tool_calls", "message": {"role": "assistant", "content": None,
                                                      "tool_calls": [{"id": "call_1", "type": "function", "function": {"name": name, "arguments": json.dumps(inp)}}]}}]})
                self._r(200, {"id": "msg_1", "type": "message", "role": "assistant", "model": body.get("model"), "stop_reason": "tool_use",
                              "content": [{"type": "tool_use", "id": "toolu_1", "name": name, "input": inp}],
                              "usage": {"input_tokens": 10, "output_tokens": 10}})
            def _r(self, code, obj):
                b = json.dumps(obj).encode(); self.send_response(code); self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"

    @property
    def last(self): return self.requests[-1]
    @property
    def last_text(self):
        b = self.requests[-1]["body"]
        if "contents" in b:                                     # Gemini-Format
            return "\n".join(p.get("text", "") for p in b["contents"][0]["parts"] if "text" in p)
        if "system" not in b:                                   # OpenAI-Format
            return b["messages"][-1]["content"]
        c = b["messages"][0]["content"]
        return c if isinstance(c, str) else "\n".join(x.get("text", "") for x in c if x.get("type") == "text")
    def __enter__(self): threading.Thread(target=self.httpd.serve_forever, daemon=True).start(); return self
    def __exit__(self, *a): self.httpd.shutdown(); self.httpd.server_close()


KEY = "test-key-123"
def ai_env(mock, **extra):
    extra.setdefault("JOB_RATE_LIMIT", "100")
    extra.setdefault("AI_RETRY_DELAYS", "0.05,0.05")
    return dict(ANTHROPIC_API_KEY=KEY, ANTHROPIC_BASE_URL=mock.url, ALLOW_PRIVATE_FETCH="1", **extra)
def job_post(base, **body):
    st, h, raw = http("POST", base + "/api/job", json.dumps(body).encode(), {"Content-Type": "application/json"})
    return st, json.loads(raw or b"{}")
def to_int(x): return int(x + 0.5)


@story("US-21", "Stellenanzeige per Link analysieren (KI)")
def t21(b):
    with Site() as site, MockClaude() as mock, server(env=ai_env(mock)) as (base, _):
        ctx, pg, errs = open_app(b, base); import_seed(pg)
        pg.wait_for_function("typeof JOB_STATUS !== 'undefined'")
        pg.click("#nb-job")
        assert "KI-Analyse aktiv" in pg.inner_text("#ed-body")
        pg.click("#jb-analyze"); assert "Bitte einen Link" in pg.inner_text("#jb-msg")
        pg.fill("#jb-url", site.url("/job-static")); pg.click("#jb-analyze")
        pg.wait_for_selector(".jb-title")
        assert pg.inner_text(".jb-title") == "Werkstudent IT-Support (m/w/d)"
        assert pg.locator(".chip.ok").count() == 9 and pg.locator(".chip.miss").count() == 4 and pg.locator(".chip.muted").count() == 2
        r = mock.requests[-1]; h = r["headers"]; body = r["body"]
        assert r["path"] == "/v1/messages" and h["x-api-key"] == KEY and h["anthropic-version"] == "2023-06-01"
        assert body["model"] == "claude-sonnet-5-5" and body["tool_choice"] == {"type": "auto"} and body["tools"][0]["name"] == "job_analysis"
        txt_sent = mock.last_text
        assert txt_sent.startswith("<stellenanzeige>") and "Docker und Kubernetes" in txt_sent and "Menü Karriere" not in txt_sent
        assert "Mustermann" not in json.dumps(body) and "example.com" not in json.dumps(body), "Lebenslaufdaten dürfen nicht an die KI gehen"
        poll(lambda: b"Werkstudent IT-Support" in http("GET", base + "/api/cv")[2])
        assert not errs, errs; ctx.close()
        ctx, pg, errs = open_app(b, base, 390, 844, mobile=True)          # Handy (Stand kommt vom Server)
        pg.wait_for_selector(".cvh-name")
        pg.tap('.mobile-bar [data-v="nav"]'); pg.tap("#nb-job"); pg.wait_for_selector(".jb-title")
        assert no_hscroll(pg) and not errs, errs; ctx.close()


@story("US-22", "ATS-Passung zur Stelle: live, gewichtet, im Gesamtwert")
def t22(b):
    with Site() as site, MockClaude() as mock, server(env=ai_env(mock)) as (base, _):
        ctx, pg, errs = open_app(b, base); import_seed(pg)
        g = pg.evaluate("calcATS().score")
        pg.click("#nb-job"); pg.fill("#jb-url", site.url("/job-static")); pg.click("#jb-analyze"); pg.wait_for_selector(".jb-title")
        assert pg.inner_text(".jb-score b") == "45 %", pg.inner_text(".jb-score b")      # Gewicht × min(1, Anzahl/3): Abschluss 2/2·13,3 + Muss 0/3·45 + Sprachen 2/2·10 + Nice 5/6·20
        assert pg.inner_text("#ats-sub") == f"Allgemein {g} % · Stelle 45 %"
        assert pg.inner_text("#ats-badge") == f"{to_int(g * 0.4 + 45 * 0.6)}%"
        assert "Kubernetes" in pg.inner_text(".jb-tips") and "Hebe deine Erfahrung" in pg.inner_text(".jb-tips")
        pg.click("#nb-skills"); pg.fill("#sk-name", "Kubernetes"); pg.click(".inline-editor .add-btn")
        pg.click("#nb-job")
        assert pg.inner_text(".jb-score b") == "62 %", "Live-Update nach neuer Fähigkeit"            # Muss 1/3
        assert pg.locator(".chip.ok").count() == 10
        pg.click("text=Vollständige Analyse"); pg.wait_for_selector("#ats-modal", state="visible")
        assert "Passung zur Stelle" in pg.inner_text("#ats-job") and pg.locator("#ats-job .chip").count() == N_PLAIN
        assert pg.locator(".ats-check-item").count() == 12
        assert not errs, errs; ctx.close()


@story("US-23", "Einfache Analyse ohne API-Key (Text einfügen)")
def t23(b):
    with server(env={}) as (base, _):
        ctx, pg, errs = open_app(b, base); pg.wait_for_function("typeof JOB_STATUS !== 'undefined'")
        pg.click("#nb-job"); assert "Einfache Analyse" in pg.inner_text("#ed-body")
        pg.click("summary"); pg.fill("#jb-text", JOB_PLAIN); pg.click("#jb-analyze-text"); pg.wait_for_selector(".jb-title")
        assert "Einfache Analyse (ohne KI)" in pg.inner_text(".jb-card")
        chips = pg.locator(".chip").all_inner_texts()
        for need in ("Python", "Docker", "Kubernetes", "Scrum", "Englisch", "Informatik"):
            assert any(need in c for c in chips), f"{need} nicht erkannt: {chips}"
        assert not errs, errs; ctx.close()
        st, d = job_post(base, text=JOB_PLAIN)
        assert st == 200 and d["ai"] is False and d["aiError"] == "" and d["via"] == "text"
        req = {r["term"]: r for r in d["job"]["requirements"]}
        assert req["Docker"]["importance"] == "must" and req["Kubernetes"]["importance"] == "must"
        assert req["Scrum"]["importance"] == "nice" and req["Python"]["importance"] == "nice"     # Python steht unter „Aufgaben“
        assert req["Englisch"]["category"] == "language" and req["Teamfähigkeit"]["category"] == "soft"


@story("US-24", "Anzeigen abrufen: HTML, JSON-LD, JavaScript-Seiten, Weiterleitungen")
def t24(b):
    with Site() as site, MockClaude() as mock, server(env=ai_env(mock)) as (base, _):
        st, d = job_post(base, url=site.url("/job-static")); assert st == 200 and d["via"] == "static" and d["ai"] is True
        assert "Docker und Kubernetes" in mock.last_text
        st, d = job_post(base, url=site.url("/redir")); assert st == 200 and d["via"] == "static" and "Docker und Kubernetes" in mock.last_text
        st, d = job_post(base, url=site.url("/job-ld")); assert st == 200 and d["via"] == "static"
        for need in ("Backend Entwickler", "LD GmbH", "Berlin", "Django", "PostgreSQL"):
            assert need in mock.last_text, f"JSON-LD: {need} fehlt"
        assert "<p>" not in mock.last_text
        st, d = job_post(base, url=site.url("/job-js")); assert st == 200 and d["via"] == "browser", d
        for need in ("Systemadministrator", "Ansible", "Terraform"):
            assert need in mock.last_text, f"JS-Seite: {need} fehlt"


@story("US-25", "Sicherheit: SSRF-Schutz, Sanitizing der KI-Antwort, XSS")
def t25(b):
    with server(env={"JOB_RATE_LIMIT": "100"}) as (base, _):          # echter Betrieb: private Ziele gesperrt
        port = base.rsplit(":", 1)[1]
        bad = [f"http://127.0.0.1:{port}/api/cv", "http://localhost/", "http://[::1]/", "http://169.254.169.254/latest/meta-data/",
               "http://10.0.0.1/", "http://192.168.1.1/", "http://0.0.0.0/", "http://2130706433/", "http://127.1/", "file:///etc/passwd",
               "ftp://example.com/x", "http://user:pw@example.com/", "http://example.com:22/", "javascript:alert(1)", "//example.com"]
        for u in bad:
            st, d = job_post(base, url=u)
            assert st in (400, 422) and d.get("code") in ("blocked", "bad_url", "dns"), f"{u} → {st} {d}"
            assert "personal" not in json.dumps(d) and "root:" not in json.dumps(d)
    import importlib
    sys.path.insert(0, str(ROOT)); jobs = importlib.import_module("jobs")
    with Site() as site:                                               # Weiterleitung auf private Adresse wird erkannt
        old, old_env = jobs.check_public, os.environ.get("ALLOW_PRIVATE_FETCH")
        def fake(host, port):
            if host == "public.test": return "127.0.0.1"
            raise jobs.JobError("blocked", "gesperrt", 400)
        jobs.check_public = fake; os.environ["ALLOW_PRIVATE_FETCH"] = "1"
        try:
            try:
                jobs.fetch_html(f"http://public.test:{site.port}/to-private"); raise AssertionError("Weiterleitung nicht blockiert")
            except jobs.JobError as e:
                assert e.code == "blocked"
            assert site.hits.get("/secret", 0) == 0, "Privates Ziel wurde abgerufen"
        finally:
            jobs.check_public = old
            if old_env is None: os.environ.pop("ALLOW_PRIVATE_FETCH", None)
            else: os.environ["ALLOW_PRIVATE_FETCH"] = old_env
    evil = {"title": "<b>Hack</b><script>alert(1)</script>Titel", "company": "X" * 500, "summary": "<img src=x onerror=window.__pwn=1>Kurz",
            "requirements": [{"term": '<img src=x onerror="window.__pwn=1">Python', "variants": ["<i>py</i>"], "category": "hacker", "importance": "weird"}] +
                            [{"term": f"Begriff{i} " + "y" * 100, "category": "skill", "importance": "must"} for i in range(60)], "tips": ["<a href=javascript:1>klick</a>"]}
    with Site() as site, MockClaude() as mock:
        mock.analysis = evil
        with server(env=ai_env(mock)) as (base, _):
            st, d = job_post(base, url=site.url("/job-static")); j = d["job"]
            terms = {r["term"]: r for r in j["requirements"]}
            assert st == 200 and len(j["requirements"]) <= 40 and not any(t.startswith("Begriff") for t in terms), "Ohne Beleg im Text → verworfen"
            assert terms["Python"]["category"] == "skill" and terms["Python"]["importance"] == "nice"
            assert all(len(r["term"]) <= 60 for r in j["requirements"]) and len(j["company"]) <= 80
            assert not re.search(r"[<>]", json.dumps(j, ensure_ascii=False)), "HTML-Reste in der Antwort"
            ctx, pg, errs = open_app(b, base); pg.wait_for_function("typeof JOB_STATUS !== 'undefined'")
            pg.click("#nb-job"); pg.fill("#jb-url", site.url("/job-static")); pg.click("#jb-analyze"); pg.wait_for_selector(".jb-title")
            assert pg.evaluate("window.__pwn") is None and pg.locator('#ed-body img[src="x"]').count() == 0
            pg.evaluate("() => { CV.job.url = 'javascript:alert(1)'; renderEditor(); }")      # präparierte Import-Datei
            assert pg.locator('#ed-body a[href^="javascript"]').count() == 0 and pg.locator("#ed-body a").count() == 0
            assert not errs, errs; ctx.close()


@story("US-26", "Fehlerfälle: klare Meldungen, Fallback, Limits")
def t26(b):
    with Site() as site, MockClaude() as mock, server(env=ai_env(mock, JOB_RATE_LIMIT="40")) as (base, _):
        st, d = job_post(base, url=site.url("/403")); assert st == 422 and d["code"] == "fetch_failed" and "Anzeigentext" in d["hint"] and "403" in d["error"]
        st, d = job_post(base, url="http://127.0.0.1:9/x"); assert st == 422 and d["code"] == "fetch_failed"
        st, d = job_post(base, url=site.url("/empty")); assert st == 422 and d["code"] == "too_little_text"
        st, d = job_post(base, text="zu kurz"); assert st == 422 and d["code"] == "too_little_text"
        st, d = job_post(base, text="x" * 30001); assert st == 413 and d["code"] == "too_large"
        st, d = job_post(base); assert st == 400
        assert http("POST", base + "/api/job", b"{kaputt", {"Content-Type": "application/json"})[0] == 400
        assert http("POST", base + "/api/job", json.dumps({"url": 5}).encode(), {"Content-Type": "application/json"})[0] == 400
        for mode, needle in (("e500", "500"), ("e401", "API-Key"), ("empty", "keine Anforderungen")):
            mock.mode = mode
            st, d = job_post(base, text=JOB_PLAIN)
            assert st == 200 and d["ai"] is False and needle in d["aiError"] and len(d["job"]["requirements"]) >= 5, (mode, d)
        mock.mode = "ok"
        ctx, pg, errs = open_app(b, base); pg.wait_for_function("typeof JOB_STATUS !== 'undefined'")
        pg.click("#nb-job"); pg.fill("#jb-url", site.url("/403")); pg.click("#jb-analyze")
        pg.wait_for_selector("#jb-msg.err"); assert "HTTP 403" in pg.inner_text("#jb-msg") and "Anzeigentext einfügen" in pg.inner_text("#jb-msg")
        assert pg.is_visible("#jb-text"), "Textfeld sollte nach Fehler offen sein"
        mock.mode = "e500"; pg.fill("#jb-text", JOB_PLAIN); pg.click("#jb-analyze-text"); pg.wait_for_selector(".jb-title")
        assert "Einfache Analyse (ohne KI)" in pg.inner_text(".jb-card") and "500" in pg.inner_text(".jb-card")
        assert not errs, errs; ctx.close()
    with MockClaude() as mock, server(env=ai_env(mock, JOB_RATE_LIMIT="3")) as (base, _):
        codes = [job_post(base, text=JOB_PLAIN)[0] for _ in range(4)]
        assert codes == [200, 200, 200, 429], codes
    with server(env={}) as (base, _):                                   # Server ohne Anzeigen-API/offline: UI bleibt bedienbar
        ctx, pg, errs = open_app(b, base, block_api=False)
        ctx.route("**/api/job", lambda r: r.abort())
        pg.click("#nb-job"); pg.fill("#jb-url", "https://example.com/job"); pg.click("#jb-analyze")
        pg.wait_for_selector("#jb-msg.err"); assert "Server" in pg.inner_text("#jb-msg"); assert not errs; ctx.close()


@story("US-27", "Analyse bleibt erhalten, synchronisiert und lässt sich entfernen")
def t27(b):
    with Site() as site, MockClaude() as mock, server(env=ai_env(mock)) as (base, _):
        ca, pa, ea = open_app(b, base); import_seed(pa)
        g = pa.evaluate("calcATS().score")
        pa.click("#nb-job"); pa.fill("#jb-url", site.url("/job-static")); pa.click("#jb-analyze"); pa.wait_for_selector(".jb-title")
        assert pa.evaluate("document.getElementById('ck-job').style.display") == "inline"
        poll(lambda: b"Werkstudent IT-Support" in http("GET", base + "/api/cv")[2])
        cb, pb, eb = open_app(b, base); pb.wait_for_selector(".cvh-name"); pb.click("#nb-job")           # zweites Gerät
        pb.wait_for_selector(".jb-title"); assert pb.inner_text(".jb-score b") == "45 %"
        pa.reload(wait_until="domcontentloaded"); pa.wait_for_selector(".cvh-name"); pa.click("#nb-job"); pa.wait_for_selector(".jb-title")
        pa.click("#jb-remove"); assert pa.inner_text("#jb-remove") == "Sicher?" and pa.locator(".jb-title").count() == 1
        pa.click("#jb-remove"); assert pa.locator(".jb-title").count() == 0
        assert pa.inner_text("#ats-sub") == "" and pa.inner_text("#ats-badge") == f"{g}%" and pa.evaluate("document.getElementById('ck-job').style.display") == "none"
        poll(lambda: json.loads(http("GET", base + "/api/cv")[2]).get("job") is None)
        assert not ea and not eb; ca.close(); cb.close()


@story("US-28", "API-Key bleibt geheim (nur auf dem Server)")
def t28(b):
    with Site() as site, MockClaude() as mock, server(env=ai_env(mock)) as (base, _):
        mock.mode = "e401"
        st, d = job_post(base, url=site.url("/job-static")); assert st == 200 and d["ai"] is False
        put_cv(base, SEED_CV)
        for path in ("/", "/api/status", "/api/cv", "/manifest.webmanifest", "/healthz"):
            st, h, body = http("GET", base + path)
            assert KEY.encode() not in body and KEY not in json.dumps(h), f"Key in {path}"
        assert KEY not in json.dumps(d)
        status = json.loads(http("GET", base + "/api/status")[2]); assert status["ai"] is True and status["model"] == "claude-sonnet-5-5" and status["byok"] is True
        assert KEY not in json.dumps(status)
        ctx, pg, errs = open_app(b, base); assert KEY not in pg.content() and KEY not in pg.evaluate("JSON.stringify(localStorage)"); ctx.close()
    with server(env={}) as (base, _):
        st = json.loads(http("GET", base + "/api/status")[2]); assert st["ai"] is False and st["model"] is None



# ───────── BYOK + PDF-Import ─────────
UKEY = "sk-user-abcdef123456"
def api(base, path, body, hdrs=None):
    st, h, raw = http("POST", base + path, json.dumps(body).encode(), {"Content-Type": "application/json", **(hdrs or {})})
    try:
        return st, json.loads(raw or b"{}")
    except ValueError:
        return st, {}
def user_hdrs(provider="anthropic", key=UKEY, **extra):
    h = {"X-AI-Key": key, "X-AI-Provider": provider}
    h.update({"X-AI-" + k.replace("_", "-").title().replace("Url", "URL"): v for k, v in extra.items()})
    return h
def ai_settings_script(**v):
    d = {"provider": "anthropic", "key": UKEY, "model": "", "baseUrl": ""}; d.update(v)
    return "localStorage.setItem('cv-ai-settings', %s)" % json.dumps(json.dumps(d))
_PDF_CACHE = {}
def cv_pdf(base):
    if "cv" not in _PDF_CACHE:
        st, _, body = http("POST", base + "/api/pdf", json.dumps(SEED_CV).encode(), {"Content-Type": "application/json"})
        assert st == 200 and body[:4] == b"%PDF"
        f = Path(tempfile.mkdtemp()) / "alter_lebenslauf.pdf"; f.write_bytes(body); _PDF_CACHE["cv"] = f
    return _PDF_CACHE["cv"]
def scan_pdf():
    from PIL import Image
    f = Path(tempfile.mkdtemp()) / "scan.pdf"; Image.new("RGB", (600, 800), (255, 255, 255)).save(f); return f
def b64(path):
    import base64
    return "data:application/pdf;base64," + base64.b64encode(Path(path).read_bytes()).decode()
def mock_env(mock, **extra):
    extra.setdefault("JOB_RATE_LIMIT", "100")
    extra.setdefault("AI_RETRY_DELAYS", "0.05,0.05")
    return dict(ANTHROPIC_BASE_URL=mock.url, OPENAI_BASE_URL=mock.url + "/v1", GEMINI_BASE_URL=mock.url, ALLOW_PRIVATE_FETCH="1", **extra)


@story("US-29", "BYOK: eigenen API-Key speichern, testen, löschen (bleibt im Browser)")
def t29(b):
    with MockClaude() as mock, server(env=mock_env(mock)) as (base, _):
        ctx, pg, errs = open_app(b, base); import_seed(pg)
        pg.wait_for_function("typeof JOB_STATUS !== 'undefined'"); pg.click("#nb-ai")
        assert "Noch kein API-Key" in pg.inner_text("#ai-state")
        pg.click("#ai-test"); assert "Bitte einen API-Key" in pg.inner_text("#ai-msg")
        pg.fill("#ai-key", UKEY); pg.click("#ai-test")
        pg.wait_for_selector("#ai-msg.ok"); assert "Verbindung funktioniert" in pg.inner_text("#ai-msg") and "claude-sonnet-5-5" in pg.inner_text("#ai-msg")
        r = mock.last; assert r["headers"]["x-api-key"] == UKEY and r["body"]["tools"][0]["name"] == "connection_test"
        st_txt = pg.inner_text("#ai-state"); assert "sk-use" in st_txt and UKEY not in st_txt, st_txt
        assert pg.input_value("#ai-key") == "" and pg.get_attribute("#ai-key", "type") == "password"
        assert pg.evaluate("document.getElementById('ck-ai').style.display") == "inline"
        assert UKEY in pg.evaluate("localStorage.getItem('cv-ai-settings')")
        assert UKEY not in pg.evaluate("localStorage.getItem('cv-builder-v2')"), "Key im Lebenslauf-Speicher"
        poll(lambda: b"Mustermann" in http("GET", base + "/api/cv")[2]); assert UKEY.encode() not in http("GET", base + "/api/cv")[2]
        with pg.expect_download() as d:
            pg.locator(".preview-bar .tb-btn", has_text="Speichern").click()
        assert UKEY not in Path(d.value.path()).read_text(encoding="utf-8"), "Key im Export"
        pg.reload(wait_until="domcontentloaded"); pg.wait_for_selector(".cvh-name"); pg.click("#nb-ai")
        assert "Dein Key ist aktiv" in pg.inner_text("#ai-state")
        pg.uncheck("#ai-remember"); pg.click(".editor-footer .save-btn")                   # unterer Button speichert hier auch
        assert pg.evaluate("localStorage.getItem('cv-ai-settings')") is None and UKEY in pg.evaluate("sessionStorage.getItem('cv-ai-settings')")
        pg.click("#ai-del"); assert pg.inner_text("#ai-del") == "Sicher?"
        pg.click("#ai-del"); assert "gelöscht" in pg.inner_text("#ai-msg")
        assert pg.evaluate("localStorage.getItem('cv-ai-settings') === null && sessionStorage.getItem('cv-ai-settings') === null")
        assert "Noch kein API-Key" in pg.inner_text("#ai-state")
        assert not errs, errs; ctx.close()
        ctx, pg, errs = open_app(b, base, 390, 844, mobile=True); pg.tap('.mobile-bar [data-v="nav"]'); pg.tap("#nb-ai")
        pg.wait_for_selector("#ai-key"); assert no_hscroll(pg) and not errs, errs; ctx.close()


@story("US-30", "BYOK: Anbieter Claude, OpenAI und eigene URL; eigener Key vor Server-Key")
def t30(b):
    SKEY = "sk-server-999888777"
    with MockClaude() as mock, server(env=mock_env(mock, ANTHROPIC_API_KEY=SKEY, AI_ALLOW_LOCAL="1")) as (base, _):
        st, d = api(base, "/api/job", {"text": JOB_PLAIN}); assert st == 200 and d["ai"] and mock.last["headers"]["x-api-key"] == SKEY
        assert d["aiInfo"]["source"] == "server"
        st, d = api(base, "/api/job", {"text": JOB_PLAIN}, user_hdrs()); assert st == 200 and mock.last["headers"]["x-api-key"] == UKEY and d["aiInfo"]["source"] == "user"
        st, d = api(base, "/api/job", {"text": JOB_PLAIN}, user_hdrs("openai")); r = mock.last
        assert st == 200 and d["ai"] and len(d["job"]["requirements"]) == N_PLAIN and d["aiInfo"]["provider"] == "openai", d
        assert r["path"] == "/v1/chat/completions" and r["headers"]["authorization"] == "Bearer " + UKEY and "x-api-key" not in r["headers"]
        assert r["body"]["model"] == "gpt-5.6" and r["body"]["tool_choice"] == {"type": "function", "function": {"name": "job_analysis"}}
        assert r["body"]["messages"][0]["role"] == "system" and r["body"]["tools"][0]["type"] == "function"
        st, d = api(base, "/api/job", {"text": JOB_PLAIN}, user_hdrs("custom", Model="meta/llama-4", Base_Url=mock.url + "/api/v1"))
        assert st == 200 and d["ai"] and mock.last["path"] == "/api/v1/chat/completions" and mock.last["body"]["model"] == "meta/llama-4"
        assert api(base, "/api/job", {"text": JOB_PLAIN}, user_hdrs("custom", Base_Url=mock.url + "/v1"))[1]["code"] == "ai_config"   # Modell fehlt
        assert api(base, "/api/job", {"text": JOB_PLAIN}, user_hdrs("custom", Model="x"))[1]["code"] == "ai_config"                  # URL fehlt
        ctx, pg, errs = open_app(b, base); pg.wait_for_function("typeof JOB_STATUS !== 'undefined'")
        pg.click("#nb-ai"); assert "Server nutzt seinen hinterlegten Key" in pg.inner_text("#ai-state")
        pg.select_option("#ai-provider", "openai"); assert pg.get_attribute("#ai-model", "placeholder") == "gpt-5.6"
        pg.fill("#ai-key", UKEY); pg.click("#ai-test"); pg.wait_for_selector("#ai-msg.ok")
        assert mock.last["path"] == "/v1/chat/completions" and "OpenAI · gpt-5.6" in pg.inner_text("#ai-msg")
        pg.select_option("#ai-provider", "custom"); pg.click("#ai-test")
        assert "API-URL" in pg.inner_text("#ai-msg")
        pg.fill("#ai-base", mock.url + "/api/v1"); pg.fill("#ai-model", "meta/llama-4"); pg.click("#ai-test"); pg.wait_for_selector("#ai-msg.ok")
        assert mock.last["path"] == "/api/v1/chat/completions" and mock.last["headers"]["authorization"] == "Bearer " + UKEY
        assert not errs, errs; ctx.close()


@story("US-31", "BYOK-Sicherheit: eigene URLs geprüft, Key nie in Antworten")
def t31(b):
    with MockClaude() as mock, server(env=dict(ANTHROPIC_BASE_URL=mock.url, JOB_RATE_LIMIT="100")) as (base, _):
        n0 = len(mock.requests)
        for url, code in ((f"{mock.url}/v1", 400), ("http://example.com/v1", 400), ("https://user:pw@example.com/v1", 400), ("ftp://example.com", 400),
                          ("https://127.0.0.1/v1", 502), ("https://169.254.169.254/latest", 502), ("https://[::1]/v1", 502), ("https://localhost/v1", 502)):
            st, d = api(base, "/api/ai/test", {}, user_hdrs("custom", Model="m", Base_Url=url))
            assert st == code, (url, st, d)
            assert UKEY not in json.dumps(d)
        assert len(mock.requests) == n0, "Private Ziele wurden kontaktiert"
        for h, why in ((user_hdrs("evil"), "Anbieter"), (user_hdrs(Model="a b"), "Modell"), (user_hdrs(key="kurz"), "Key"), (user_hdrs(Model="x" * 200), "Modell")):
            st, d = api(base, "/api/ai/test", {}, h); assert st == 400 and d["code"] == "ai_config", (why, d)
        mock.mode = "e401key"
        st, d = api(base, "/api/ai/test", {}, user_hdrs()); assert st == 502 and "abgelehnt" in d["error"] and UKEY not in json.dumps(d), d
        st, d = api(base, "/api/job", {"text": JOB_PLAIN}, user_hdrs()); assert st == 200 and not d["ai"] and UKEY not in json.dumps(d)
        mock.mode = "ok"
        st, d = api(base, "/api/ai/test", {}, {}); assert st == 400 and d["code"] == "no_ai"


@story("US-32", "ATS-Prüfung nach Anzeige mit eigenem Key")
def t32(b):
    with Site() as site, MockClaude() as mock, server(env=mock_env(mock)) as (base, _):
        ctx, pg, errs = open_app(b, base); import_seed(pg); pg.wait_for_function("typeof JOB_STATUS !== 'undefined'")
        g = pg.evaluate("calcATS().score")
        pg.click("#nb-job"); assert "Einfache Analyse ohne KI" in pg.inner_text("#jb-ai-state")
        pg.click("#jb-ai-state a"); assert pg.inner_text("#ed-title") == "KI & Import"
        pg.fill("#ai-key", UKEY); pg.click("#ai-save")
        pg.click("#nb-job"); assert "dein Key · Anthropic Claude · claude-sonnet-5-5" in pg.inner_text("#jb-ai-state")
        pg.fill("#jb-url", site.url("/job-static")); pg.click("#jb-analyze"); pg.wait_for_selector(".jb-title")
        assert mock.last["headers"]["x-api-key"] == UKEY and "Docker und Kubernetes" in mock.last_text
        assert pg.inner_text(".jb-score b") == "45 %" and pg.inner_text("#ats-badge") == f"{to_int(g * 0.4 + 45 * 0.6)}%"
        assert "Einfache Analyse (ohne KI)" not in pg.inner_text(".jb-card")
        assert not errs, errs; ctx.close()


@story("US-33", "Alten Lebenslauf (PDF) per KI importieren: Vorschau, Übernehmen, Rückgängig")
def t33(b):
    with MockClaude() as mock, server(env=mock_env(mock)) as (base, _):
        pdf = cv_pdf(base)
        ctx, pg, errs = open_app(b, base, init_script=ai_settings_script()); import_seed(pg)
        pg.click("#nb-design"); pg.click('.color-dot[title="#2563eb"]')
        pg.set_input_files("#file-input", str(pdf))                       # „Laden“ akzeptiert auch PDF
        pg.wait_for_selector("#imp-preview", timeout=60000)
        assert pg.inner_text("#ed-title") == "KI & Import"
        pg.wait_for_function("(() => { const r = document.getElementById('imp-preview').getBoundingClientRect(); return r.top < innerHeight && r.bottom > 0; })()")
        prev = pg.inner_text("#imp-preview")
        assert "Max Import" in prev and "2 Stationen Berufserfahrung" in prev and "3 Fähigkeiten" in prev and "Seite" in prev, prev
        assert "Max Mustermann" in txt(pg), "Vorschau darf noch nichts ersetzen"
        r = mock.last["body"]; doc = r["messages"][0]["content"][0]
        import base64 as _b
        assert doc["type"] == "document" and doc["source"]["media_type"] == "application/pdf" and _b.b64decode(doc["source"]["data"])[:4] == b"%PDF"
        assert r["tool_choice"] == {"type": "auto"} and r["tools"][0]["name"] == "cv_import" and r["max_tokens"] == 16000 + 2048 and mock.last["headers"]["x-api-key"] == UKEY
        pg.click("#imp-apply"); assert pg.inner_text("#imp-apply") == "Sicher? Ersetzt Inhalt" and "Mustermann" in txt(pg)
        pg.click("#imp-apply"); pg.wait_for_function("document.querySelector('.cvh-name').textContent === 'Max Import'")
        assert pg.locator(".cvh-photo").count() == 1, "Foto muss erhalten bleiben"
        assert pg.evaluate("getComputedStyle(document.querySelector('.cvs-t')).color") == "rgb(37, 99, 235)", "Design muss erhalten bleiben"
        assert pg.evaluate("CV.skills.map(s => s.level).join(',')") == "4,5,3", "Level werden auf 1–5 begrenzt"
        assert section(pg, "Berufserfahrung")["li"] == 2 and "Fußball" in txt(pg) and "Mustermann" not in txt(pg)
        poll(lambda: b"Max Import" in http("GET", base + "/api/cv")[2])
        pg.click("#imp-undo"); pg.wait_for_function("document.querySelector('.cvh-name').textContent === 'Max Mustermann'")
        assert pg.locator("#imp-undo").count() == 0
        pg.set_input_files("#pdf-input", str(pdf)); pg.wait_for_selector("#imp-preview", timeout=60000)
        pg.click("#imp-discard"); assert pg.locator("#imp-preview").count() == 0 and "Max Mustermann" in txt(pg)
        assert not errs, errs; ctx.close()
        put_cv(base, blank_cv())                                                                            # Handy, leerer Lebenslauf: 1 Klick
        ctx, pg, errs = open_app(b, base, 390, 844, mobile=True, init_script=ai_settings_script())
        assert pg.evaluate("isBlankCV(CV)")
        pg.set_input_files("#file-input", str(pdf)); pg.wait_for_selector("#imp-preview", timeout=60000)
        assert pg.locator(".editor").is_visible() and no_hscroll(pg)
        pg.tap("#imp-apply"); pg.tap('.mobile-bar [data-v="prev"]'); pg.wait_for_selector(".cvh-name")
        assert pg.inner_text(".cvh-name") == "Max Import" and no_hscroll(pg) and not errs, errs; ctx.close()


@story("US-34", "PDF-Import mit OpenAI-kompatiblen Modellen (Textauszug) und Scans")
def t34(b):
    with MockClaude() as mock, server(env=mock_env(mock, AI_ALLOW_LOCAL="1")) as (base, _):
        pdf = cv_pdf(base)
        st, d = api(base, "/api/import", {"data": b64(pdf)}, user_hdrs("openai")); r = mock.last
        assert st == 200 and d["cv"]["personal"]["name"] == "Max Import" and d["pages"] >= 1 and d["ai"]["provider"] == "openai", d
        assert r["path"] == "/v1/chat/completions" and r["body"]["tool_choice"]["function"]["name"] == "cv_import"
        t = mock.last_text; assert t.startswith("<lebenslauf>") and "Max Mustermann" in t and "IT-Werkstudent" in t
        st, d = api(base, "/api/import", {"data": b64(scan_pdf())}, user_hdrs("openai")); assert st == 422 and d["code"] == "no_text" and "Claude" in d["error"]
        st, d = api(base, "/api/import", {"data": b64(scan_pdf())}, user_hdrs("anthropic"))
        assert st == 200 and mock.last["body"]["messages"][0]["content"][0]["type"] == "document", "Scans gehen bei Claude als Dokument"
        ctx, pg, errs = open_app(b, base, init_script=ai_settings_script(provider="custom", baseUrl=mock.url + "/x/v1", model="mistral-large"))
        pg.set_input_files("#file-input", str(pdf)); pg.wait_for_selector("#imp-preview", timeout=60000)
        assert mock.last["path"] == "/x/v1/chat/completions" and mock.last["body"]["model"] == "mistral-large"
        pg.click("#imp-apply"); pg.wait_for_function("document.querySelector('.cvh-name') && document.querySelector('.cvh-name').textContent === 'Max Import'")
        assert not errs, errs; ctx.close()


@story("US-35", "Import: Fehlerfälle, Limits und gesäuberte KI-Ausgabe")
def t35(b):
    with MockClaude() as mock, server(env=mock_env(mock, JOB_RATE_LIMIT="100")) as (base, _):
        pdf = cv_pdf(base)
        st, d = api(base, "/api/import", {"data": b64(pdf)}); assert st == 400 and d["code"] == "no_ai" and "API-Key" in d["error"]
        import base64 as _b
        assert api(base, "/api/import", {"data": "data:application/pdf;base64," + _b.b64encode(b"hallo welt").decode()}, user_hdrs())[1]["code"] == "not_pdf"
        assert api(base, "/api/import", {"data": "@@@kein base64@@@"}, user_hdrs())[0] == 400
        assert api(base, "/api/import", {}, user_hdrs())[0] == 400
        st, d = api(base, "/api/import", {"data": _b.b64encode(b"%PDF-1.4\n" + b"0" * (10 * 1024 * 1024 + 10)).decode()}, user_hdrs())
        assert st == 413 and d["code"] == "too_large", (st, d)
        host, port = base.replace("http://", "").split(":")
        c = hc.HTTPConnection(host, int(port)); c.putrequest("POST", "/api/import"); c.putheader("Content-Length", str(16 * 1024 * 1024)); c.endheaders()
        assert c.getresponse().status == 413
        st, d = api(base, "/api/import", {"data": _b.b64encode(b"%PDF-1.4 kaputt").decode()}, user_hdrs("openai")); assert st == 422, (st, d)
        mock.import_cv = {"personal": {}, "experience": [], "education": []}
        st, d = api(base, "/api/import", {"data": b64(pdf)}, user_hdrs()); assert st == 502 and "keinen Lebenslauf" in d["error"]
        mock.mode = "e500"; mock.import_cv = IMPORT_CV
        st, d = api(base, "/api/import", {"data": b64(pdf)}, user_hdrs()); assert st == 502 and "HTTP 500" in d["error"]
        mock.mode = "ok"
        evil = {"personal": {"name": "<img src=x onerror=window.__pwn=1>Eve", "email": "x" * 500},
                "summary": "<script>window.__pwn=1</script>Zeile 1\nZeile 2",
                "experience": [{"jobtitle": f"<b>Job {i}</b>", "company": "C", "desc": "- <i>a</i>\n- b"} for i in range(80)],
                "education": [{"degree": "D"}], "skills": [{"name": "<svg onload=window.__pwn=1></svg>", "level": 2}, {"name": "<b>Go</b>", "level": "viel"}],
                "languages": "kein array", "hobbies": {"x": 1}}
        mock.import_cv = evil
        st, d = api(base, "/api/import", {"data": b64(pdf)}, user_hdrs()); c = d["cv"]
        assert st == 200 and len(c["experience"]) == 30 and c["personal"]["name"] == "Eve" and len(c["personal"]["email"]) <= 120
        assert c["summary"] == "Zeile 1\nZeile 2", c["summary"]
        assert c["experience"][0]["desc"] == "- a\n- b" and c["languages"] == [] and c["hobbies"] == ""
        assert c["skills"] == [{"name": "Go", "level": 3}], c["skills"]
        assert not re.search(r"[<>]", json.dumps(c, ensure_ascii=False))
        ctx, pg, errs = open_app(b, base, init_script=ai_settings_script())
        pg.set_input_files("#file-input", str(pdf)); pg.wait_for_selector("#imp-preview", timeout=60000)
        pg.click("#imp-apply"); pg.wait_for_selector(".cvh-name")
        assert pg.evaluate("window.__pwn") is None and pg.locator("#cv-page img[src='x'], #cv-page svg[onload]").count() == 0
        assert not errs, errs; ctx.close()
        mock.import_cv = IMPORT_CV
        ctx, pg, errs = open_app(b, base)                                                    # ohne Key: verständliche Meldung
        pg.set_input_files("#file-input", str(pdf)); pg.wait_for_selector("#imp-msg.err", timeout=30000)
        assert "API-Key" in pg.inner_text("#imp-msg") and pg.is_enabled("#imp-pick")
        bad = Path(tempfile.mkdtemp()) / "kaputt.json"; bad.write_text('{"foo": 1}', encoding="utf-8")
        pg.set_input_files("#file-input", str(bad)); pg.wait_for_timeout(300)
        assert pg.evaluate("CV.personal && Array.isArray(CV.experience)"), "Ungültige JSON-Datei darf den Lebenslauf nicht zerstören"
        assert not errs, errs; ctx.close()



# ───────── Browser-Modus (GitHub Pages, ohne Server) ─────────
from urllib.parse import urlsplit as _us
WEB_FILES = {"/": "index.html", "/index.html": "index.html", "/manifest.webmanifest": "manifest.webmanifest", "/icon.svg": "icon.svg"}
CORS = {"access-control-allow-origin": "*", "access-control-allow-headers": "*", "access-control-allow-methods": "POST, OPTIONS"}


class Pages:
    """Statischer Webserver wie GitHub Pages: nur die App-Dateien, alles andere 404."""
    def __init__(self):
        class H(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_GET(self):
                f = WEB_FILES.get(self.path.split("?")[0])
                if not f:
                    b = b"<h1>404</h1>"; self.send_response(404); self.send_header("Content-Type", "text/html"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b); return
                b = (ROOT / f).read_bytes(); self.send_response(200)
                self.send_header("Content-Type", {"index.html": "text/html; charset=utf-8", "icon.svg": "image/svg+xml"}.get(f, "application/manifest+json"))
                self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
            def do_POST(self):
                self.send_response(405); self.send_header("Content-Length", "0"); self.end_headers()
            do_PUT = do_POST
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}/"
    def __enter__(self): threading.Thread(target=self.httpd.serve_forever, daemon=True).start(); return self
    def __exit__(self, *a): self.httpd.shutdown(); self.httpd.server_close()


def bridge_ai(ctx, mock, hosts=("api.anthropic.com", "api.openai.com", "llm.example.com", "generativelanguage.googleapis.com")):
    """Leitet Browser-Aufrufe an die echten KI-Adressen auf den Mock um (inkl. CORS)."""
    def h(route):
        req = route.request
        if req.method == "OPTIONS":
            return route.fulfill(status=204, headers=CORS)
        u = _us(req.url)
        resp = route.fetch(url=mock.url + u.path)
        route.fulfill(response=resp, headers={**resp.headers, **CORS})
    for host in hosts:
        ctx.route(f"https://{host}/**", h)


def open_web(b, pages, mock=None, w=1440, h=900, mobile=False, init_script=None):
    ctx = b.new_context(viewport={"width": w, "height": h}, accept_downloads=True, is_mobile=mobile, has_touch=mobile,
                        device_scale_factor=2 if mobile else 1)
    if mock:
        bridge_ai(ctx, mock)
    ctx.add_init_script("window.__AI_RETRY = [50, 50];")              # Wiederholungen im Test ohne lange Wartezeit
    if init_script:
        ctx.add_init_script(init_script)
    pg = ctx.new_page(); errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(pages.url, wait_until="domcontentloaded")
    pg.wait_for_function("MODE === 'web'")
    return ctx, pg, errs


@story("US-36", "Browser-Modus ohne Server (GitHub Pages): erkennt Modus, speichert lokal, PDF per Druck")
def t36(b):
    with Pages() as pages:
        ctx, pg, errs = open_web(b, pages, init_script="window.__p = 0; window.print = () => { window.__p++; };")
        assert pg.inner_text("#sync-state") == "Lokal gespeichert"
        reqs = []; pg.on("request", lambda r: reqs.append(r.url))
        import_seed(pg); pg.wait_for_timeout(800)
        assert not any("/api/cv" in u for u in reqs), "Im Browser-Modus darf nichts synchronisiert werden"
        assert pg.inner_text("#sync-state") == "Lokal gespeichert"
        pg.reload(wait_until="domcontentloaded"); pg.wait_for_selector(".cvh-name"); assert "Max Mustermann" in txt(pg)
        pg.click("#pdf-btn"); poll(lambda: pg.evaluate("window.__p") == 1)
        assert not any("/api/pdf" in u for u in reqs)
        pg.click("#nb-job")
        assert pg.is_visible("#jb-text") and pg.locator("#jb-analyze").count() == 0 and "Einfache Analyse ohne KI" in pg.inner_text("#jb-ai-state")
        pg.click("#nb-ai"); assert "direkt an den Anbieter" in pg.inner_text("#ed-body") and "nur mit Claude" in pg.inner_text("#ed-body")
        assert not errs, errs; ctx.close()
        ctx = b.new_context(); pg = ctx.new_page(); errs = []; pg.on("pageerror", lambda e: errs.append(str(e)))   # Datei direkt angeklickt (file://)
        pg.goto((ROOT / "index.html").as_uri()); pg.wait_for_function("MODE === 'web'")
        pg.fill("#pf-name", "Lokal Test"); pg.click(".save-btn"); assert pg.inner_text(".cvh-name") == "Lokal Test"
        assert not errs, errs; ctx.close()


@story("US-37", "KI direkt aus dem Browser mit Claude: Test, Stellenanalyse, PDF-Import")
def t37(b):
    with Pages() as pages, MockClaude() as mock:
        ctx, pg, errs = open_web(b, pages, mock); import_seed(pg)
        g = pg.evaluate("calcATS().score")
        pg.click("#nb-ai"); pg.fill("#ai-key", UKEY); pg.click("#ai-test"); pg.wait_for_selector("#ai-msg.ok")
        r = mock.last; hd = r["headers"]
        assert r["path"] == "/v1/messages" and hd["x-api-key"] == UKEY and hd["anthropic-dangerous-direct-browser-access"] == "true" and hd["anthropic-version"] == "2023-06-01"
        assert r["body"]["tool_choice"] == {"type": "auto"} and r["body"]["tools"][0]["name"] == "connection_test"
        pg.click("#nb-job"); assert "dein Key · Anthropic Claude" in pg.inner_text("#jb-ai-state")
        pg.fill("#jb-text", JOB_PLAIN); pg.fill("#jb-url", "https://jobs.example.com/123"); pg.click("#jb-analyze-text"); pg.wait_for_selector(".jb-title")
        assert mock.last_text.startswith("<stellenanzeige>") and "Docker und Kubernetes" in mock.last_text
        assert mock.last["body"]["system"] == json.loads(subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, r'%s'); import jobs, ai, json; print(json.dumps(jobs.SYSTEM + ai.TOOL_HINT.format(name='job_analysis')))" % ROOT], capture_output=True, text=True).stdout)
        assert pg.inner_text(".jb-score b") == "45 %" and pg.inner_text("#ats-badge") == f"{to_int(g * 0.4 + 45 * 0.6)}%"
        assert pg.get_attribute(".jb-sub a", "href") == "https://jobs.example.com/123"
        with Server_pdf() as pdf:
            pg.set_input_files("#file-input", str(pdf)); pg.wait_for_selector("#imp-preview", timeout=60000)
        doc = mock.last["body"]["messages"][0]["content"][0]
        import base64 as _b
        assert doc["type"] == "document" and _b.b64decode(doc["source"]["data"])[:4] == b"%PDF" and mock.last["body"]["max_tokens"] == 16000 + 2048
        assert "Seite" not in pg.inner_text("#imp-preview")
        pg.click("#imp-apply"); pg.click("#imp-apply"); pg.wait_for_function("document.querySelector('.cvh-name').textContent === 'Max Import'")
        assert pg.locator(".cvh-photo").count() == 1
        assert not errs, errs; ctx.close()


@contextlib.contextmanager
def Server_pdf():
    with server() as (base, _):
        yield cv_pdf(base)


@story("US-38", "Browser-Modus mit OpenAI und eigener URL; Import nur mit Claude")
def t38(b):
    with Pages() as pages, MockClaude() as mock:
        ctx, pg, errs = open_web(b, pages, mock, init_script=ai_settings_script(provider="openai"))
        pg.click("#nb-ai"); pg.click("#ai-test"); pg.wait_for_selector("#ai-msg.ok")
        r = mock.last; assert r["path"] == "/v1/chat/completions" and r["headers"]["authorization"] == "Bearer " + UKEY and r["body"]["model"] == "gpt-5.6"
        assert r["body"]["tool_choice"] == {"type": "function", "function": {"name": "connection_test"}}
        pg.click("#nb-job"); pg.fill("#jb-text", JOB_PLAIN); pg.click("#jb-analyze-text"); pg.wait_for_selector(".jb-title")
        assert mock.last["path"] == "/v1/chat/completions" and pg.locator(".chip").count() == N_PLAIN
        with Server_pdf() as pdf:
            pg.set_input_files("#file-input", str(pdf)); pg.wait_for_selector("#imp-msg.err")
        assert "nur Claude" in pg.inner_text("#imp-msg") and "Docker" in pg.inner_text("#imp-msg")
        pg.click("#nb-ai"); pg.select_option("#ai-provider", "custom"); pg.fill("#ai-base", "https://llm.example.com/x/v1"); pg.fill("#ai-model", "mistral-large")
        pg.click("#ai-test"); pg.wait_for_selector("#ai-msg.ok")
        assert mock.last["path"] == "/x/v1/chat/completions" and mock.last["body"]["model"] == "mistral-large"
        mock.mode = "e401key"; pg.click("#ai-test"); pg.wait_for_selector("#ai-msg.err")
        assert "abgelehnt" in pg.inner_text("#ai-msg") and UKEY not in pg.inner_text("#ai-msg")
        mock.mode = "e500"; pg.click("#nb-job"); pg.click("#jb-analyze-text"); pg.wait_for_function("CV.job && CV.job.ai === false")
        assert "Einfache Analyse (ohne KI)" in pg.inner_text(".jb-card") and "HTTP 500" in pg.inner_text(".jb-card")
        assert not errs, errs; ctx.close()
        ctx, pg, errs = open_web(b, pages, None, init_script=ai_settings_script())                         # offline / KI nicht erreichbar
        ctx.route("https://api.anthropic.com/**", lambda r: r.abort())
        pg.click("#nb-ai"); pg.click("#ai-test"); pg.wait_for_selector("#ai-msg.err")
        assert "nicht erreichbar" in pg.inner_text("#ai-msg"); assert not errs, errs; ctx.close()


@story("US-39", "Browser-Modus ohne Key: gleiche einfache Analyse wie der Server")
def t39(b):
    with server() as (base, _):
        st, d = api(base, "/api/job", {"text": JOB_PLAIN}); assert st == 200 and not d["ai"]
        py_job = d["job"]
    with Pages() as pages:
        ctx, pg, errs = open_web(b, pages)
        js = pg.evaluate("t => webAnalyzeJob(t)", JOB_PLAIN)
        assert js["job"] == py_job, (js["job"], py_job)
        for t in (JOB_PLAIN.replace("Docker", "Docker-Erfahrung"), "Senior Python Entwickler\n" + "Wir suchen C++, C#, .NET, Node.js und CI/CD Profis mit Englischkenntnissen. " * 3):
            with server() as (base, _):
                py = api(base, "/api/job", {"text": t})[1]["job"]
            assert pg.evaluate("t => webAnalyzeJob(t)", t)["job"] == py, t[:40]
        pg.click("#nb-job"); pg.fill("#jb-text", "zu kurz"); pg.click("#jb-analyze-text"); assert "zu kurz" in pg.inner_text("#jb-msg")
        pg.fill("#jb-text", JOB_PLAIN); pg.click("#jb-analyze-text"); pg.wait_for_selector(".jb-title")
        assert "Einfache Analyse (ohne KI)" in pg.inner_text(".jb-card")
        with Server_pdf() as pdf:
            pg.set_input_files("#file-input", str(pdf)); pg.wait_for_selector("#imp-msg.err")
        assert "API-Key" in pg.inner_text("#imp-msg")
        assert not errs, errs; ctx.close()


@story("US-40", "Browser und Server säubern KI-Antworten identisch")
def t40(b):
    assert subprocess.run([sys.executable, str(ROOT / "tools" / "sync_shared.py"), "--check"]).returncode == 0, "index.html nicht synchron: python tools/sync_shared.py"
    sys.path.insert(0, str(ROOT))
    import importlib
    ai_mod, jobs_mod = importlib.import_module("ai"), importlib.import_module("jobs")
    evil_cv = {"personal": {"name": "<img src=x onerror=a()>Eve", "email": "x" * 500, "title": 42, "phone": True, "location": ["x"]},
               "summary": "<script>bad()</script>Zeile 1\r\nZeile   2\n\n", "experience": [{"jobtitle": f"<b>Job {i}</b>", "desc": "- <i>a</i>\n- b"} for i in range(40)] + ["kaputt"],
               "education": [{"degree": "D", "grade": 1.7}], "skills": [{"name": "<svg onload=x()></svg>"}, {"name": "Go", "level": "4"}, {"name": "Rust", "level": 4.9},
               {"name": "C", "level": "viel"}, {"name": "Z", "level": 0}, {"name": "Y", "level": -3}, {"name": "Q", "level": " 7 "}],
               "languages": [{"name": "Deutsch", "level": {"x": 1}}, {"name": ""}, "x"], "projects": "nein", "certifications": [{"name": "AWS", "org": None, "date": 2024}], "hobbies": {"x": 1}}
    evil_job = {"title": "<b>T</b>", "company": None, "requirements": [{"term": "<i>Python</i>", "variants": ["py", "<b>PY</b>", 5, None], "category": "x", "importance": "must"},
                {"term": "python", "category": "skill"}, {"term": "  ", "category": "skill"}, "kaputt"] + [{"term": f"T{i}", "category": "tool", "importance": "nice"} for i in range(50)],
                "tips": ["<a href=javascript:1>x</a>", 3, None, "a", "b", "c", "d"], "summary": "x" * 999}
    with Pages() as pages:
        ctx, pg, errs = open_web(b, pages)
        assert pg.evaluate("c => cleanCV(c)", evil_cv) == ai_mod.clean_cv(evil_cv)
        assert pg.evaluate("c => cleanAnalysis(c)", evil_job) == jobs_mod.clean_analysis(evil_job)
        assert pg.evaluate("c => cleanCV(c)", IMPORT_CV) == ai_mod.clean_cv(IMPORT_CV)
        for t in (ai_mod.IMPORT_TOOL, jobs_mod.TOOL, ai_mod.PING_TOOL):
            assert pg.evaluate("s => geminiSchema(s)", t["input_schema"]) == ai_mod.gemini_schema(t["input_schema"])
        assert "minimum" not in json.dumps(ai_mod.gemini_schema(ai_mod.IMPORT_TOOL["input_schema"]))
        assert pg.evaluate("t => cleanText(t)", " a \t b \n\n a  b\nc\r\nc ") == jobs_mod._clean_text(" a \t b \n\n a  b\nc\r\nc ")
        assert pg.evaluate("SH.providers") == {k: {"label": v["label"], "model": v["model"]} for k, v in ai_mod.PROVIDERS.items()}
        assert pg.evaluate("Object.fromEntries(Object.entries(AI_PROVIDERS).map(([k, v]) => [k, v.model]))") == {k: v["model"] for k, v in ai_mod.PROVIDERS.items()}
        assert not errs, errs; ctx.close()


@story("US-41", "Teilen per Link: keine persönlichen Daten, Handy-tauglich")
def t41(b):
    html = (ROOT / "index.html").read_text(encoding="utf-8")
    for v in (SEED_CV["personal"]["name"], SEED_CV["personal"]["email"], SEED_CV["personal"]["phone"]):
        assert v not in html, ("Beispieldaten in index.html", v)
    m = re.search(r"const DEFAULT_CV = (\{.*?\n\});", html, re.S); d = json.loads(m.group(1))
    assert d["personal"]["name"] == "" and d["personal"]["photo"] == "" and d["experience"] == []
    gi = (ROOT / ".gitignore").read_text(); assert "data/" in gi and ".env" in gi
    assert "App öffnen" in (ROOT / "README.md").read_text(encoding="utf-8")
    with Pages() as pages, MockClaude() as mock:
        ctx, pg, errs = open_web(b, pages, mock, 390, 844, mobile=True)
        assert "Fang an" in txt(pg)
        pg.tap('.mobile-bar [data-v="nav"]'); pg.tap("#nb-ai"); pg.fill("#ai-key", UKEY); pg.tap("#ai-test"); pg.wait_for_selector("#ai-msg.ok")
        pg.tap('.mobile-bar [data-v="nav"]'); pg.tap("#nb-personal"); pg.fill("#pf-name", "Freundin Test"); pg.fill("#pf-email", "f@example.com"); pg.tap(".save-btn")
        pg.tap('.mobile-bar [data-v="nav"]'); pg.tap("#nb-job"); pg.fill("#jb-text", JOB_PLAIN); pg.tap("#jb-analyze-text"); pg.wait_for_selector(".jb-title")
        assert no_hscroll(pg) and pg.locator(".chip").count() == N_PLAIN
        pg.tap('.mobile-bar [data-v="prev"]'); assert pg.inner_text(".cvh-name") == "Freundin Test" and no_hscroll(pg)
        pb = pg.locator("#pdf-btn").bounding_box(); assert 0 <= pb["x"] and pb["x"] + pb["width"] <= 391
        assert not errs, errs; ctx.close()



@story("US-42", "Einzeldatei zum Teilen: läuft allein per Doppelklick, inkl. KI, Speichern und PDF")
def t42(b):
    assert subprocess.run([sys.executable, str(ROOT / "tools" / "build_standalone.py"), "--check"]).returncode == 0, "Lebenslauf-Builder.html veraltet: python tools/build_standalone.py"
    html = (ROOT / "Lebenslauf-Builder.html").read_text(encoding="utf-8")
    assert SEED_CV["personal"]["name"] not in html and "manifest.webmanifest" not in html and 'href="icon.svg"' not in html
    alone = Path(tempfile.mkdtemp()) / "Lebenslauf-Builder.html"; shutil.copy(ROOT / "Lebenslauf-Builder.html", alone)
    with MockClaude() as mock:
        for w, h, mobile in ((1440, 900, False), (390, 844, True)):
            ctx = b.new_context(viewport={"width": w, "height": h}, is_mobile=mobile, has_touch=mobile, accept_downloads=True)
            bridge_ai(ctx, mock)
            ctx.add_init_script("window.__p = 0; window.print = () => { window.__p++; };")
            pg = ctx.new_page(); errs = []; local = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.on("requestfailed", lambda r: local.append(r.url) if r.url.startswith("file:") and not r.url.endswith("/api/status") else None)
            pg.goto(alone.as_uri()); pg.wait_for_function("MODE === 'web'")
            assert pg.evaluate("document.querySelector('link[rel=icon]').href.startsWith('data:image/svg+xml')")
            tap = pg.tap if mobile else pg.click
            go = (lambda sel: (pg.tap('.mobile-bar [data-v="nav"]'), pg.tap(sel))) if mobile else (lambda sel: pg.click(sel))
            go("#nb-personal"); pg.fill("#pf-name", "Freund Test"); pg.fill("#pf-email", "f@example.com"); tap(".save-btn")
            go("#nb-ai"); pg.fill("#ai-key", UKEY); tap("#ai-test"); pg.wait_for_selector("#ai-msg.ok")
            assert mock.last["headers"]["anthropic-dangerous-direct-browser-access"] == "true"
            go("#nb-job"); pg.fill("#jb-text", JOB_PLAIN); tap("#jb-analyze-text"); pg.wait_for_selector(".jb-title")
            assert pg.locator(".chip").count() == N_PLAIN
            if mobile:
                pg.tap('.mobile-bar [data-v="prev"]')
            with pg.expect_download() as d:
                tap(".preview-bar .tb-btn >> text=Speichern")
            saved = json.loads(Path(d.value.path()).read_text(encoding="utf-8"))
            assert saved["personal"]["name"] == "Freund Test" and UKEY not in json.dumps(saved)
            tap("#pdf-btn"); poll(lambda: pg.evaluate("window.__p") == 1)
            pg.reload(); pg.wait_for_selector(".cvh-name"); assert pg.inner_text(".cvh-name") == "Freund Test"
            assert no_hscroll(pg) and not errs and not local, (errs, local)
            ctx.close()



def pdf_pages(body):
    f = Path(tempfile.mkdtemp()) / "x.pdf"; f.write_bytes(body)
    out = subprocess.run(["pdfinfo", str(f)], capture_output=True, text=True).stdout
    n = int(re.search(r"Pages:\s+(\d+)", out).group(1))
    top2 = None
    if n > 1:
        bb = subprocess.run(["pdftotext", "-bbox", "-f", "2", "-l", "2", str(f), "-"], capture_output=True, text=True).stdout
        ys = [float(y) for y in re.findall(r'yMin="([\d.]+)"', bb)]; top2 = min(ys) if ys else None
    return n, top2


@story("US-43", "Alle Abschnitte gemeinsam formatieren: Gesamtgröße, Abstände, alle gleich groß")
def t43(b):
    with server() as (base, _):
        ctx, pg, errs = open_app(b, base); import_seed(pg)
        sizes = lambda: pg.evaluate("[...document.querySelectorAll('#cv-page .cvs-t')].map(t => parseFloat(getComputedStyle(t).fontSize))")
        s100 = sizes(); assert len(set(s100)) == 1
        pg.click("#nb-design"); assert pg.is_visible("#cv-scale-range") and "Seite" in pg.inner_text("#ed-body")
        pg.locator("#cv-scale-range").evaluate("e => { e.value = 110; e.dispatchEvent(new Event('input')); }")
        s110 = sizes(); assert all(abs(a / b0 - 1.1) < 0.01 for a, b0 in zip(s110, s100)), (s100, s110)
        assert pg.input_value("#cv-scale-num") == "110" and pg.evaluate("CV.design.scale") == 110
        name0 = pg.evaluate("parseFloat(getComputedStyle(document.querySelector('.cvh-name')).fontSize)")
        assert abs(name0 / (10.93 * 1.1 * 1.95) - 1) < 0.02, "Kopfbereich skaliert mit"
        h_normal = pg.evaluate("contentHeight()")
        pg.click("#sp-compact"); h_compact = pg.evaluate("contentHeight()"); pg.click("#sp-tight"); h_tight = pg.evaluate("contentHeight()")
        assert h_normal > h_compact > h_tight and pg.evaluate("document.getElementById('cv-page').dataset.spacing") == "tight"
        assert "sel" in pg.get_attribute("#sp-tight", "class")
        pg.click("#nb-sections")                                                                     # Einzelgrößen verstellen …
        pg.locator("input[oninput*=\"setSectionSize('experience'\"]").evaluate("e => { e.value = 130; e.dispatchEvent(new Event('input')); }")
        pg.evaluate("CV.summary.fontSize = 14; CV.summary.text = 'Kurzprofil mit genug Text.'; renderCV()")
        assert len(set(sizes())) > 1
        assert "Seite &" in pg.inner_html(".info-box") or "Seite" in pg.inner_text(".info-box")
        pg.click("#nb-design"); pg.click("#eq-btn")                                                  # … und mit einem Klick angleichen
        assert len(set(sizes())) == 1 and pg.evaluate("JSON.stringify(CV.design.sectionSizes) === '{}' && CV.summary.fontSize === 11 && CV.hobbies.fontSize === 11")
        assert "gleiche Größe" in pg.inner_text("#fit-msg")
        pg.reload(wait_until="domcontentloaded"); pg.wait_for_selector(".cvh-name")
        assert pg.evaluate("CV.design.scale === 110 && CV.design.spacing === 'tight'"), "Einstellungen bleiben gespeichert"
        assert pg.evaluate("getComputedStyle(document.getElementById('cv-page')).getPropertyValue('--cv-scale').trim()") == "1.1"
        assert not errs, errs; ctx.close()


@story("US-44", "Seitenzähler wie im PDF, Seitenlinie in der Vorschau, „Auf 1 Seite einpassen“")
def t44(b):
    big = copy.deepcopy(SEED_CV); big["experience"] = big["experience"] * 8; big["projects"] = big["projects"] * 3
    with server() as (base, _):
        ctx, pg, errs = open_app(b, base); import_seed(pg)
        assert pg.inner_text("#page-count") == "2 Seiten" and "warn" in pg.get_attribute("#page-count", "class"), pg.inner_text("#page-count")
        assert pg.locator(".pg-guide").count() == 1 and pg.inner_text(".pg-guide") == "Seite 2"
        n, top2 = pdf_pages(http("POST", base + "/api/pdf", json.dumps(pg.evaluate("CV")).encode(), {"Content-Type": "application/json"})[2])
        assert n == 2 and top2 > 25, ("Seite 2 braucht oberen Rand", top2)
        pg.evaluate("CV.design.onePage = false; renderCV()")                                         # Automatik aus: PDF bleibt zweiseitig
        with pg.expect_download() as d:
            pg.click("#pdf-btn")
        assert pdf_pages(Path(d.value.path()).read_bytes())[0] == 2
        assert "Seite 2" not in subprocess.run(["pdftotext", d.value.path(), "-"], capture_output=True, text=True).stdout, "Seitenlinie darf nicht gedruckt werden"
        pg.click("#page-count"); assert pg.inner_text("#ed-title") == "Design & Layout" and "2 Seiten" in pg.inner_text("#page-msg")
        pg.click("#fit-btn")
        assert "Eingepasst" in pg.inner_text("#fit-msg") and pg.inner_text("#page-count") == "1 Seite" and pg.locator(".pg-guide").count() == 0, (pg.inner_text("#fit-msg"), pg.inner_text("#page-count"))
        sc, sp = pg.evaluate("[CV.design.scale, CV.design.spacing]"); assert sc >= 85 and sp in ("normal", "compact", "tight")
        assert "Passt auf 1 Seite" in pg.inner_text("#page-msg")
        body = http("POST", base + "/api/pdf", json.dumps(pg.evaluate("CV")).encode(), {"Content-Type": "application/json"})[2]
        assert pdf_pages(body)[0] == 1, "PDF muss nach dem Einpassen 1 Seite haben"
        pg.click("#fit-btn"); assert "bereits" in pg.inner_text("#fit-msg")
        pg.evaluate("c => { CV = normalizeCV(c); renderCV(); renderEditor(); }", big)                   # zu viel Inhalt
        before = pg.evaluate("[CV.design.scale, CV.design.spacing]"); n_big = pg.evaluate("pageCount()")
        pg.click("#fit-btn")
        msg = pg.inner_text("#fit-msg"); assert "Passt auch bei kleinster" in msg and "Berufserfahrung" in msg, msg
        assert pg.evaluate("[CV.design.scale, CV.design.spacing]") == before and pg.evaluate("pageCount()") == n_big, "Einstellungen müssen unverändert bleiben"
        for sc, sp in ((100, "normal"), (92.5, "compact"), (85, "tight")):                             # Vorschau zählt wie das PDF
            c = copy.deepcopy(big); c["design"] = {**c["design"], "scale": sc, "spacing": sp}
            pg.evaluate("c => { CV = normalizeCV(c); renderCV(); }", c)
            pdf_n = pdf_pages(http("POST", base + "/api/pdf", json.dumps(c).encode(), {"Content-Type": "application/json"})[2])[0]
            assert pg.evaluate("pageCount()") == pdf_n == pg.locator(".pg-guide").count() + 1, (sc, sp, pdf_n)
        assert not errs, errs; ctx.close()
        put_cv(base, SEED_CV)
        ctx, pg, errs = open_app(b, base, 390, 844, mobile=True); pg.wait_for_selector(".cvh-name")
        assert pg.locator("#page-count").is_visible() and no_hscroll(pg), "mobil sichtbar"
        pg.tap("#page-count"); assert pg.evaluate("document.getElementById('app').dataset.view") == "edit" and "2 Seiten" in pg.inner_text("#page-msg")
        pg.tap("#fit-btn"); assert "Eingepasst" in pg.inner_text("#fit-msg"), pg.inner_text("#fit-msg")
        assert pg.inner_text("#page-count") == "1 Seite" and no_hscroll(pg), pg.inner_text("#page-count")
        pg.tap('.mobile-bar [data-v="prev"]'); assert pg.locator(".pg-guide").count() == 0 and pg.evaluate("pageCount()") == 1
        assert not errs, errs; ctx.close()



@story("US-45", "Verkaufsfertige Oberfläche: eindeutige IDs, Werkzeugleiste ohne Umbruch, ATS-Instrument")
def t45(b):
    with server() as (base, _):
        put_cv(base, SEED_CV)
        for w, h, mobile in ((1024, 768, True), (1280, 800, False), (1440, 900, False), (1920, 1080, False)):
            ctx, pg, errs = open_app(b, base, w, h, mobile=mobile, icons=True); pg.wait_for_selector(".cvh-name")
            bar = pg.locator(".preview-bar").bounding_box()
            for btn in pg.locator(".preview-bar .tb-btn, #page-count").all():
                bb = btn.bounding_box()
                lines = btn.evaluate("e => { const r = document.createRange(); r.selectNodeContents(e); return new Set([...r.getClientRects()].filter(x => x.width > 4).map(x => Math.round(x.top))).size; }")
                assert lines <= 1, (w, btn.inner_text(), "Button bricht um")
                assert bb["x"] >= bar["x"] - 1 and bb["x"] + bb["width"] <= bar["x"] + bar["width"] + 1, (w, btn.inner_text(), "Button abgeschnitten")
            assert pg.evaluate("getComputedStyle(document.body).fontFamily").startswith('"Plus Jakarta Sans"')
            ctx.close()
        ctx, pg, errs = open_app(b, base); pg.wait_for_selector(".cvh-name")
        dup = "() => { const c = {}; document.querySelectorAll('[id]').forEach(e => c[e.id] = (c[e.id] || 0) + 1); return Object.keys(c).filter(k => c[k] > 1); }"
        for nav_id in ("#nb-personal", "#nb-experience", "#nb-skills", "#nb-languages", "#nb-job", "#nb-ai", "#nb-design", "#nb-sections"):
            pg.click(nav_id); assert pg.evaluate(dup) == [], (nav_id, pg.evaluate(dup))
        score = int(pg.inner_text("#ats-badge").rstrip("%"))
        off = float(pg.evaluate("document.getElementById('ats-gauge-ring').style.strokeDashoffset").replace("px", ""))
        assert abs(off - 119.38 * (1 - score / 100)) < 0.5, (off, score)
        ring_col = pg.evaluate("getComputedStyle(document.getElementById('ats-gauge-ring')).stroke")
        assert ring_col == ("rgb(74, 222, 128)" if score >= 75 else "rgb(251, 191, 36)" if score >= 50 else "rgb(248, 113, 113)"), ring_col
        pg.click("text=Vollständige Analyse"); pg.wait_for_selector("#ats-modal", state="visible")
        assert pg.evaluate(dup) == []
        modal_score = int(pg.inner_text("#ats-ring-score").rstrip("%"))
        exp = "rgb(22, 163, 74)" if modal_score >= 75 else "rgb(217, 119, 6)" if modal_score >= 50 else "rgb(220, 38, 38)"
        assert pg.evaluate("getComputedStyle(document.getElementById('ats-ring')).borderTopColor") == exp, "Dialog-Ring ohne Farbe"
        assert not errs, errs; ctx.close()



@story("US-46", "PDF ohne Browser-Extras: kein Datum/Uhrzeit/Adresse, Dateiname = Name")
def t46(b):
    js_rules = """() => { const out = []; for (const s of document.styleSheets) { let r; try { r = s.cssRules; } catch (e) { continue; }
      for (const x of r) if (x instanceof CSSPageRule) out.push([x.selectorText || '', x.style.marginTop, x.style.marginBottom]); } return out; }"""
    with Pages() as pages:
        ctx, pg, errs = open_web(b, pages, init_script="window.__t = []; window.print = () => { window.__t.push(document.title); };")
        rules = pg.evaluate(js_rules)
        assert rules and all(r[1] in ("0px", "0") and r[2] in ("0px", "0") for r in rules), ("Browser-Rand → Kopf-/Fußzeilen möglich", rules)
        import_seed(pg); title0 = pg.evaluate("document.title")
        pg.click("#pdf-btn"); poll(lambda: pg.evaluate("window.__t.length") == 1)
        assert pg.evaluate("window.__t[0]") == "Max_Mustermann_Lebenslauf", pg.evaluate("window.__t")
        assert "Kopf- und Fußzeilen" in pg.inner_text("body"), "Hinweis für Browser, die trotzdem Kopfzeilen drucken"
        poll(lambda: pg.evaluate("document.title") == title0)
        pg.evaluate("CV.personal.name = ''; renderCV()"); pg.click("#pdf-btn"); poll(lambda: pg.evaluate("window.__t.length") == 2)
        assert pg.evaluate("window.__t[1]") == "Lebenslauf"
        assert not errs, errs; ctx.close()
    with server() as (base, _):                                        # Server-PDF: gleiche Abstände ohne Browser-Rand
        big = copy.deepcopy(SEED_CV); big["experience"] = big["experience"] * 3
        for sp in ("normal", "compact", "tight"):
            c = copy.deepcopy(big); c["design"] = {**c["design"], "spacing": sp}
            body = http("POST", base + "/api/pdf", json.dumps(c).encode(), {"Content-Type": "application/json"})[2]
            f = Path(tempfile.mkdtemp()) / "x.pdf"; f.write_bytes(body)
            n = int(re.search(r"Pages:\s+(\d+)", subprocess.run(["pdfinfo", str(f)], capture_output=True, text=True).stdout).group(1))
            assert n >= 2
            for k in range(1, n + 1):
                bb = subprocess.run(["pdftotext", "-bbox", "-f", str(k), "-l", str(k), str(f), "-"], capture_output=True, text=True).stdout
                top = min(float(y) for y in re.findall(r'yMin="([\d.]+)"', bb)); bottom = max(float(y) for y in re.findall(r'yMax="([\d.]+)"', bb))
                assert top >= 25 and bottom <= 842 - 25, (sp, k, top, bottom)




@story("US-47", "Kostenloser Gemini-Key: eigener Anbieter (auch neue AQ.-Keys), Browser und Server, PDF-Import")
def t47(b):
    GKEY = "AQ.Ab8testKey_1234567890"
    with Site() as site, MockClaude() as mock, server(env=mock_env(mock, JOB_RATE_LIMIT="100")) as (base, _):
        st, d = api(base, "/api/job", {"text": JOB_PLAIN}, user_hdrs("gemini", key=GKEY)); r = mock.last
        assert st == 200 and d["ai"] and len(d["job"]["requirements"]) == N_PLAIN and d["aiInfo"]["provider"] == "gemini", d
        assert r["path"] == "/v1beta/models/gemini-3.8-flash:generateContent" and r["headers"]["x-goog-api-key"] == GKEY
        assert "authorization" not in r["headers"] and "key=" not in r["path"], "Key genau einmal senden (Header), nicht doppelt"
        bd = r["body"]
        assert bd["toolConfig"] == {"functionCallingConfig": {"mode": "ANY", "allowedFunctionNames": ["job_analysis"]}}
        assert bd["tools"][0]["functionDeclarations"][0]["name"] == "job_analysis" and bd["systemInstruction"]["parts"][0]["text"].startswith("Du bist")
        assert "<stellenanzeige>" in mock.last_text
        st, d = api(base, "/api/import", {"data": b64(cv_pdf(base))}, user_hdrs("gemini", key=GKEY))
        part = mock.last["body"]["contents"][0]["parts"][0]
        assert st == 200 and d["cv"]["personal"]["name"] == "Max Import" and part["inline_data"]["mime_type"] == "application/pdf"
        assert "minimum" not in json.dumps(mock.last["body"]["tools"]), "Gemini kennt minimum/maximum nicht"
        assert api(base, "/api/ai/test", {}, user_hdrs("gemini", key=GKEY, Model="../../v1/x"))[1]["code"] == "ai_config"
        st, d = api(base, "/api/ai/test", {}, user_hdrs("custom", key=GKEY, Model="gemini-3.8-flash", Base_Url="https://aistudio.google.com"))
        assert st == 400 and "Google Gemini" in d["error"], d
        mock.mode = "e401key"
        st, d = api(base, "/api/ai/test", {}, user_hdrs("gemini", key=GKEY)); assert st == 502 and GKEY not in json.dumps(d)
        mock.mode = "ok"
    with Pages() as pages, MockClaude() as mock:                                 # Browser-Modus (Link / Datei), so wie im Screenshot
        ctx, pg, errs = open_web(b, pages, mock, 390, 844, mobile=True,
                                 init_script=ai_settings_script(provider="custom", key=GKEY, baseUrl="https://aistudio.google.com", model="gemini-3.8-flash"))
        pg.tap('.mobile-bar [data-v="nav"]'); pg.tap("#nb-ai"); pg.tap("#ai-test")
        assert "Google Gemini" in pg.inner_text("#ai-msg") and len(mock.requests) == 0, "Falsche URL muss erklärt werden, ohne Anfrage"
        pg.select_option("#ai-provider", "gemini")
        assert pg.is_visible("#ai-gemini-note") and pg.locator("#ai-base").count() == 0 and pg.get_attribute("#ai-model", "placeholder") == "gemini-3.8-flash"
        for name in ("Gemini-3.5-Flash-Lite", "gemini 3.5 flash lite", "Gemini 3,5 Flash‑Lite", "Flash Lite", "models/gemini-3.5-flash-lite"):
            assert pg.evaluate("n => normModel('gemini', n)", name) == "gemini-3.5-flash-lite", name
        pg.fill("#ai-model", "Gemini 3.5 Flash Lite"); pg.tap("#ai-test"); pg.wait_for_selector("#ai-msg.ok")
        assert mock.last["path"] == "/v1beta/models/gemini-3.5-flash-lite:generateContent" and pg.input_value("#ai-model") == "gemini-3.5-flash-lite"
        pg.fill("#ai-model", ""); pg.tap("#ai-test"); pg.wait_for_function("document.querySelector('#ai-msg.ok')?.innerText.includes('gemini-3.8-flash')")
        assert "Google Gemini · gemini-3.8-flash" in pg.inner_text("#ai-msg")
        r = mock.last; assert r["path"] == "/v1beta/models/gemini-3.8-flash:generateContent" and r["headers"]["x-goog-api-key"] == GKEY
        pg.tap('.mobile-bar [data-v="nav"]'); pg.tap("#nb-job"); pg.fill("#jb-text", JOB_PLAIN); pg.tap("#jb-analyze-text"); pg.wait_for_selector(".jb-title")
        assert pg.locator(".chip").count() == N_PLAIN and "Einfache Analyse" not in pg.inner_text(".jb-card")
        with Server_pdf() as pdf:
            pg.set_input_files("#file-input", str(pdf)); pg.wait_for_selector("#imp-preview", timeout=60000)
        assert mock.last["body"]["contents"][0]["parts"][0]["inline_data"]["mime_type"] == "application/pdf"
        assert no_hscroll(pg) and not errs, errs; ctx.close()


@story("US-48", "KI überlastet (HTTP 503): automatisch erneut versuchen, verständliche Meldung, Button „Erneut versuchen“")
def t48(b):
    GKEY = "AQ.Ab8testKey_1234567890"
    with MockClaude() as mock, server(env=mock_env(mock, JOB_RATE_LIMIT="100")) as (base, _):
        mock.busy_left = 2                                          # 2× überlastet, 3. Versuch klappt → Nutzer merkt nichts
        st, d = api(base, "/api/ai/test", {}, user_hdrs("gemini", key=GKEY))
        assert st == 200 and len(mock.requests) == 3, (st, d, len(mock.requests))
        mock.mode = "busy"; n = len(mock.requests)
        st, d = api(base, "/api/ai/test", {}, user_hdrs("gemini", key=GKEY))
        assert st == 502 and d["retry"] is True and d["code"] == "ai_busy" and len(mock.requests) - n == 3, d
        assert "überlastet" in d["error"] and "API-Key ist in Ordnung" in d["error"] and "high demand" not in d["error"] and "gemini-3.5-flash-lite" in d["error"], d
        st, d = api(base, "/api/job", {"text": JOB_PLAIN}, user_hdrs("gemini", key=GKEY))
        assert st == 200 and d["ai"] is False and d["aiRetry"] is True and d["job"]["requirements"], "Fallback: einfache Analyse + Retry-Hinweis"
        mock.mode = "e401"; st, d = api(base, "/api/ai/test", {}, user_hdrs("gemini", key=GKEY))
        assert st == 502 and d["retry"] is False and "abgelehnt" in d["error"], "Falscher Key: kein Retry-Button"
        mock.mode = "e404"; st, d = api(base, "/api/ai/test", {}, user_hdrs("gemini", key=GKEY))
        assert st == 502 and d["retry"] is False and "Gültig sind z. B. gemini-3.8-flash oder gemini-3.5-flash-lite" in d["error"], d
        mock.mode = "ok"
        ctx, pg, errs = open_app(b, base, init_script=ai_settings_script(provider="gemini", key=GKEY))
        mock.mode = "busy"; pg.click("#nb-ai"); pg.click("#ai-test"); pg.wait_for_selector("#ai-retry")
        assert "überlastet" in pg.inner_text("#ai-msg")
        mock.mode = "ok"; pg.click("#ai-retry"); pg.wait_for_selector("#ai-msg.ok")
        assert pg.locator("#ai-retry").count() == 0; ctx.close()
    with Pages() as pages, MockClaude() as mock:                     # Browser-Modus (Link / Datei)
        ctx, pg, errs = open_web(b, pages, mock, 390, 844, mobile=True, init_script=ai_settings_script(provider="gemini", key=GKEY))
        mock.busy_left = 1; pg.tap('.mobile-bar [data-v="nav"]'); pg.tap("#nb-ai"); pg.tap("#ai-test"); pg.wait_for_selector("#ai-msg.ok")
        assert len(mock.requests) == 2, "Ein 503 wird automatisch wiederholt"
        mock.mode = "e404"; pg.tap("#ai-test"); pg.wait_for_selector("#ai-msg.err")
        assert "gemini-3.5-flash-lite" in pg.inner_text("#ai-msg") and pg.locator("#ai-retry").count() == 0
        mock.mode = "busy"; pg.tap("#ai-test"); pg.wait_for_selector("#ai-retry")
        t = pg.inner_text("#ai-msg"); assert "überlastet" in t and "HTTP 503" in t and "high demand" not in t, t
        pg.tap('.mobile-bar [data-v="nav"]'); pg.tap("#nb-job"); pg.fill("#jb-text", JOB_PLAIN); pg.tap("#jb-analyze-text"); pg.wait_for_selector("#jb-retry")
        assert "Einfache Analyse" in pg.inner_text("#jb-simple")
        mock.mode = "ok"; pg.tap("#jb-retry"); pg.wait_for_function("CV.job && CV.job.ai === true")
        assert pg.locator("#jb-retry").count() == 0 and pg.locator(".chip").count() == N_PLAIN
        mock.mode = "busy"
        with Server_pdf() as pdf:
            pg.set_input_files("#file-input", str(pdf)); pg.wait_for_selector("#imp-retry", timeout=60000)
            mock.mode = "ok"; pg.tap("#imp-retry"); pg.wait_for_selector("#imp-preview", timeout=60000)
        assert no_hscroll(pg) and not errs, errs; ctx.close()


ANALYSIS_DRIFT = {**ANALYSIS, "requirements": [                      # zweite, stark abweichende Analyse derselben Anzeige
    {"term": "Python", "variants": [], "category": "skill", "importance": "must"},
    {"term": "Docker", "variants": [], "category": "tool", "importance": "must"},
    {"term": "English", "variants": ["Englisch"], "category": "language", "importance": "must"},
    {"term": "Teamfähigkeit", "variants": [], "category": "soft", "importance": "must"},
    {"term": "Scrum", "variants": [], "category": "skill", "importance": "must"},          # war nice
    {"term": "Skywise", "variants": [], "category": "tool", "importance": "must"}]}       # neu, steht nicht in der Anzeige
ANALYSIS_EXTRA = {**ANALYSIS, "requirements": ANALYSIS["requirements"] + [   # KI liefert zusätzliche, im Text belegte Begriffe
    {"term": "Homeoffice", "variants": [], "category": "domain", "importance": "must"},
    {"term": "Arbeitszeiten", "variants": [], "category": "domain", "importance": "must"},
    {"term": "Hamburg", "variants": [], "category": "domain", "importance": "must"},
    {"term": "IT-Team", "variants": [], "category": "domain", "importance": "nice"}]}
VERIFY = {"items": [{"term": "Homeoffice", "keep": False, "importance": "nice", "evidence": "Wir bieten Homeoffice"},
                    {"term": "Arbeitszeiten", "keep": False, "importance": "nice", "evidence": ""},
                    {"term": "Hamburg", "keep": False, "importance": "must", "evidence": ""},
                    {"term": "IT-Team", "keep": True, "importance": "must", "evidence": "Verstärkung für das IT-Team"}]}
def _tool_name(req):
    b = req["body"]
    return (b.get("tools") or [{}])[0].get("name") or (b["tools"][0].get("functionDeclarations") or [{}])[0].get("name")


@story("US-49", "Stabile Stellenanalyse: feste Regeln, bei starker Abweichung werden nur die strittigen Punkte nachgeprüft")
def t49(b):
    sys.path.insert(0, str(ROOT)); import jobs
    GK = "AQ.Ab8testKey_1234567890"
    expect = {r["term"]: r["importance"] for r in jobs.anchor_requirements(
        jobs.clean_analysis({"requirements": ANALYSIS["requirements"] + ANALYSIS_EXTRA["requirements"][-1:]})["requirements"], JOB_PLAIN, {})[0]}
    with MockClaude() as mock, server(env=mock_env(mock, JOB_RATE_LIMIT="100")) as (base, _):
        st, d1 = api(base, "/api/job", {"text": JOB_PLAIN}, user_hdrs("gemini", key=GK))
        assert st == 200 and d1["textSig"] and d1["reconciled"] is None and mock.last["body"]["generationConfig"]["temperature"] == 0
        api(base, "/api/job", {"text": JOB_PLAIN}, user_hdrs()); assert "temperature" not in mock.last["body"], "Claude 5.5: keine Temperatur"
        prev = {"sig": d1["textSig"], "requirements": d1["job"]["requirements"]}
        mock.analysis = ANALYSIS_DRIFT                                  # andere Gewichtung + erfundenes „Skywise“: Regeln gleichen das aus
        n = len(mock.requests); st, d = api(base, "/api/job", {"text": JOB_PLAIN, "prev": prev}, user_hdrs("gemini", key=GK))
        assert len(mock.requests) - n == 1 and d["reconciled"] is None and d["anchor"]["dropped"] == 1, d
        mock.analysis, mock.verify = ANALYSIS_EXTRA, VERIFY             # 4 zusätzliche Begriffe von 19 → Nachprüfung
        n = len(mock.requests); st, d = api(base, "/api/job", {"text": JOB_PLAIN, "prev": prev}, user_hdrs("gemini", key=GK))
        assert st == 200 and len(mock.requests) - n == 2 and _tool_name(mock.last) == "job_verify", d
        t = mock.last_text; pr = t[t.index("<pruefen>"):]
        assert all(f"- {x}" in pr for x in ("Homeoffice", "Arbeitszeiten", "Hamburg", "IT-Team")) and "Python" not in pr and "<stellenanzeige>" in t
        assert {r["term"]: r["importance"] for r in d["job"]["requirements"]} == expect, d["job"]["requirements"]
        assert d["reconciled"] == {"checked": 4, "kept": 1, "removed": 3}, d["reconciled"]
        n = len(mock.requests); api(base, "/api/job", {"text": JOB_PLAIN + " Neu.", "prev": prev}, user_hdrs("gemini", key=GK))
        assert len(mock.requests) - n == 1, "Andere Anzeige: keine Nachprüfung"
    with Pages() as pages, MockClaude() as mock:                     # Browser-Modus: gleiche Logik wie der Server
        ctx, pg, errs = open_web(b, pages, mock, init_script=ai_settings_script(provider="gemini", key=GK))
        for txt in (JOB_PLAIN, "Ärger  mit\nC++ & C#"):
            assert pg.evaluate("t => textSig(t)", txt) == jobs.text_sig(txt), "Fingerabdruck wie auf dem Server"
        P, C = jobs.clean_analysis(ANALYSIS)["requirements"], jobs.clean_analysis(ANALYSIS_DRIFT)["requirements"]
        st_, dis, share = jobs.diff_requirements(P, C); py = jobs.merge_verified(st_, dis, VERIFY)
        js = pg.evaluate("([p, c, v]) => { const x = diffReqs(p, c); const m = mergeVerified(x.stable, x.disputed, v); return [x.share, m.requirements, m.info]; }", [P, C, VERIFY])
        assert abs(js[0] - share) < 1e-9 and js[1] == py[0] and js[2] == py[1], (js, py)
        pg.click("#nb-job"); pg.fill("#jb-text", JOB_PLAIN); pg.click("#jb-analyze-text"); pg.wait_for_function("CV.job && CV.job.ai === true")
        assert mock.last["body"]["generationConfig"]["temperature"] == 0
        mock.analysis, mock.verify = ANALYSIS_EXTRA, VERIFY
        pg.click("#jb-analyze-text"); pg.wait_for_function("CV.job && CV.job.reconciled")
        assert _tool_name(mock.last) == "job_verify" and "nachgeprüft" in pg.inner_text("#jb-msg")
        got = pg.evaluate("Object.fromEntries(CV.job.requirements.map(r => [r.term, r.importance]))")
        assert got == expect and pg.locator(".chip").count() == N_PLAIN + 1, got
        assert not errs, errs; ctx.close()


JOB_EN = """Working Student Data & Automation (d/f/m)
Your tasks
• Automate reporting with Python and SQL
• Build dashboards in Power BI
Your profile
• Enrolled in Computer Science or Business Informatics
• Good knowledge of Python (preferably Pandas)
• Fluent English, German is a plus
• Experience with Docker or Kubernetes is an advantage
• Team player with good communication skills
What we offer
Flexible hours and a modern office."""
ANALYSIS_FLIP = {**ANALYSIS, "requirements": [{**r, "importance": "nice" if r["importance"] == "must" else "must"} for r in ANALYSIS["requirements"]]
                 + [{"term": "SAP", "variants": [], "category": "tool", "importance": "must"},
                    {"term": "Projektmanagement", "variants": [], "category": "skill", "importance": "must"}]}


@story("US-50", "Stabiler ATS-Score: unterschiedliche KI-Antworten zur selben Anzeige ergeben denselben Score")
def t50(b):
    sys.path.insert(0, str(ROOT)); import jobs
    for txt, raw in ((JOB_PLAIN, ANALYSIS), (JOB_EN, ANALYSIS_FLIP)):    # Regeln: Beleg im Text, Gerüst, Must/Nice nach Abschnitt
        reqs, info = jobs.anchor_requirements(jobs.clean_analysis(raw)["requirements"], txt, {})
        assert reqs and all(any(jobs._form_re(f, r["category"] in jobs._RELAX).search(txt) for f in [r["term"]] + r["variants"]) for r in reqs)
    en = {r["term"]: r["importance"] for r in jobs.anchor_requirements([], JOB_EN, {})[0]}
    assert en.get("Python") == "must" and en.get("Pandas") == "nice" and en.get("Deutsch") == "nice" and en.get("Englisch") == "must", en
    assert en.get("Docker") == "nice" and en.get("SQL") == "nice", "Aufgaben und „is an advantage“ → nice"
    with Pages() as pages, MockClaude() as mock:
        ctx, pg, errs = open_web(b, pages, mock, init_script=ai_settings_script(provider="gemini", key="AQ.Ab8testKey_1234567890"))
        for txt in (JOB_PLAIN, JOB_EN):                               # Browser rechnet exakt wie der Server
            for raw in (ANALYSIS, ANALYSIS_DRIFT, ANALYSIS_FLIP):
                P = jobs.clean_analysis(raw)["requirements"]; py = jobs.anchor_requirements(P, txt, {})
                js = pg.evaluate("([r, t]) => { const a = anchorReqs(r, t, {}); return [a.requirements, a.info]; }", [P, txt])
                assert js[0] == py[0] and js[1] == py[1], (txt[:20], raw is ANALYSIS_FLIP)
        pg.click("#nb-job"); scores, lists = [], []
        for raw in (ANALYSIS, ANALYSIS_FLIP, ANALYSIS_DRIFT, ANALYSIS):
            mock.analysis = raw
            pg.evaluate("CV.job = null"); pg.fill("#jb-text", JOB_PLAIN); pg.click("#jb-analyze-text")
            pg.wait_for_function("CV.job && CV.job.ai === true")
            scores.append(pg.evaluate("calcOverall().job"))
            lists.append(pg.evaluate("CV.job.requirements.map(r => r.importance + ':' + r.category).join(',')"))
        assert len(set(scores)) == 1 and len(set(lists)) == 1, (scores, lists)
        assert not errs, errs; ctx.close()


JOB_LANG = """Werkstudent Data Analytics (m/w/d)
Deine Aufgaben
• Auswertungen mit Python und SQL
Dein Profil
• Studium der Informatik
• Deutsch C1, Englisch fließend
• Französisch ist ein Plus"""


@story("US-51", "Sprachen mit Niveau: „Deutsch C1“ wird einheitlich erkannt und mit dem Niveau im Lebenslauf verglichen")
def t51(b):
    sys.path.insert(0, str(ROOT)); import jobs
    variants = [("Deutsch C1", "language"), ("Deutschkenntnisse (C1)", "skill"), ("German", "language"), ("Deutsch", "language")]
    results = []
    for term, cat in variants:                                        # jede Schreibweise der KI → dasselbe Ergebnis
        raw = {"requirements": [{"term": term, "category": cat, "importance": "nice"}, {"term": "English C1", "category": "language", "importance": "nice"}]}
        reqs = jobs.anchor_requirements(jobs.clean_analysis(raw)["requirements"], JOB_LANG, {})[0]
        results.append(reqs)
        langs = {r["term"]: (r["importance"], r.get("level")) for r in reqs if r["category"] == "language"}
        assert langs == {"Deutsch": ("must", "C1"), "Englisch": ("must", "C1"), "Französisch": ("nice", None)}, (term, langs)
    assert all(r == results[0] for r in results)
    assert jobs.level_of("German: basic") == "A2" and jobs.level_of("verhandlungssicheres Englisch") == "C1" and jobs.level_of("Deutsch (B2)") == "B2"
    with Pages() as pages, MockClaude() as mock:
        mock.analysis = {**ANALYSIS, "requirements": [{"term": "Deutsch C1", "variants": [], "category": "language", "importance": "must"},
                                                      {"term": "Englischkenntnisse", "variants": ["English"], "category": "skill", "importance": "nice"}]}
        ctx, pg, errs = open_web(b, pages, mock, init_script=ai_settings_script(provider="gemini", key="AQ.Ab8testKey_1234567890"))
        raw = jobs.clean_analysis(mock.analysis)["requirements"]
        assert pg.evaluate("([r, t]) => anchorReqs(r, t, {}).requirements", [raw, JOB_LANG]) == jobs.anchor_requirements(raw, JOB_LANG, {})[0]
        pg.evaluate("""() => { CV.languages = [{ name: 'Deutsch', level: 'Muttersprache' }, { name: 'Englisch', level: 'B2 – gut' }]; persist(); }""")
        pg.click("#nb-job"); pg.fill("#jb-text", JOB_LANG); pg.click("#jb-analyze-text"); pg.wait_for_function("CV.job && CV.job.ai === true")
        items = {i["term"]: i for i in pg.evaluate("jobMatch().items")}
        assert items["Deutsch"]["found"] and items["Deutsch"]["level"] == "C1", "Muttersprache erfüllt C1"
        assert not items["Englisch"]["found"] and items["Englisch"]["low"] and items["Englisch"]["have"] == "B2", "B2 erfüllt C1 nicht"
        assert pg.locator(".chip", has_text="Deutsch · C1").count() == 1 and pg.locator(".chip.miss", has_text="Englisch · C1").count() == 1
        assert "gefordert C1, in deinem Lebenslauf B2" in pg.inner_text(".jb-tips")
        pg.evaluate("() => { CV.languages[1].level = 'C2 – verhandlungssicher'; persist(); }"); pg.click("#nb-skills"); pg.click("#nb-job")
        assert pg.evaluate("jobMatch().items.find(i => i.term === 'Englisch').found"), "C2 erfüllt C1"
        assert not errs, errs; ctx.close()


@story("US-52", "Doppelte Schlüsselwörter werden zusammengefasst, dieselbe Anzeige wird auch am Link wiedererkannt")
def t52(b):
    sys.path.insert(0, str(ROOT)); import jobs
    raw = {"requirements": [{"term": "Python", "category": "skill"}, {"term": "Python-Kenntnisse", "category": "skill"},
                            {"term": "Python 3", "category": "skill"}, {"term": "Kenntnisse in Docker", "category": "tool"}, {"term": "Docker", "category": "tool"}]}
    reqs = jobs.anchor_requirements(jobs.clean_analysis(raw)["requirements"], JOB_PLAIN, {})[0]
    assert [r["term"] for r in reqs].count("Python") == 1 and not any(r["term"] in ("Python-Kenntnisse", "Python 3", "Docker") and r["term"] != "Python" and r["term"] != "Docker" for r in reqs)
    py = next(r for r in reqs if r["term"] == "Python"); assert {"Python-Kenntnisse", "Python 3"} <= set(py["variants"]), py
    assert sum(1 for r in reqs if "docker" in jobs._keys(r)) == 1, "Kenntnisse in Docker + Docker → ein Begriff"
    with Pages() as pages:
        ctx, pg, errs = open_web(b, pages)
        P = jobs.clean_analysis(raw)["requirements"]
        assert pg.evaluate("([r, t]) => anchorReqs(r, t, {}).requirements", [P, JOB_PLAIN]) == reqs, "Browser fasst identisch zusammen"
        for t in ("Python-Kenntnisse", "Kenntnisse in SQL", "Python 3.12", "Erfahrung mit Docker", "Erfahrung"):
            assert pg.evaluate("t => stem(t)", t) == jobs.stem(t), t
        ctx.close()
    with Site() as site, MockClaude() as mock, server(env=ai_env(mock)) as (base, _):
        url = site.url("/job-static")
        st, d1 = job_post(base, url=url)
        prev = {"sig": "anderer-stand", "url": url, "requirements": d1["job"]["requirements"]}   # Seite leicht verändert, Link gleich
        mock.analysis, mock.verify = ANALYSIS_EXTRA, VERIFY
        n = len(mock.requests); st, d = job_post(base, url=url, prev=prev)
        assert st == 200 and len(mock.requests) - n == 2 and _tool_name(mock.last) == "job_verify" and d["reconciled"], d
        n = len(mock.requests); st, d = job_post(base, url=site.url("/job-ld"), prev=prev)
        assert st == 200 and len(mock.requests) - n == 1 and d["reconciled"] is None, "Anderer Link und anderer Text: keine Nachprüfung"


@story("US-53", "KI-Kontextabgleich mit dem Lebenslauf: ohne Kontaktdaten, Zitat wird geprüft, Regeln bleiben die Basis")
def t53(b):
    sys.path.insert(0, str(ROOT)); import jobs
    with Site() as site, MockClaude() as mock, server(env=ai_env(mock)) as (base, _):
        mock.match = {"items": [
            {"term": "IT-Support", "verdict": "context", "quote": "1&2 Level Support + Dokumentation", "reason": "Support-Tätigkeit"},
            {"term": "Kubernetes", "verdict": "context", "quote": "Kubernetes-Cluster betrieben", "reason": "erfunden"},   # Zitat existiert nicht
            {"term": "Python", "verdict": "doubt", "reason": "Nur als Skill-Liste ohne Projektbezug"},
            {"term": "<b>x</b>", "verdict": "context", "quote": "ab", "reason": "zu kurz"}]}
        ctx, pg, errs = open_app(b, base); import_seed(pg); pg.wait_for_function("typeof JOB_STATUS !== 'undefined'")
        pg.click("#nb-job"); pg.fill("#jb-url", site.url("/job-static")); pg.click("#jb-analyze")
        pg.wait_for_selector("#jb-ctx-msg.ok")
        assert len(mock.match_requests) == 1, "Kontextabgleich startet nach der Analyse automatisch"
        sent = json.dumps(mock.match_requests[0]["body"], ensure_ascii=False)
        for secret in ("Mustermann", "max.mustermann@example.com", "0000000", "linkedin", "base64"):
            assert secret not in sent, f"{secret} darf nicht an die KI gehen"
        assert "1&2 Level Support" in sent and "IT-Support" in sent and "[fehlt]" in sent and "[gefunden]" in sent
        items = {i["term"]: i for i in pg.evaluate("jobMatch().items")}
        assert items["IT-Support"]["found"] and items["IT-Support"]["ctx"]["quote"].startswith("1&2"), "Kontext-Treffer mit echtem Zitat zählt"
        assert not items["Kubernetes"]["found"], "Erfundenes Zitat wird verworfen"
        assert items["Python"]["found"] and items["Python"]["doubt"], "Zweifel ändert den Score nicht, gibt aber einen Hinweis"
        assert pg.locator(".chip.ctx", has_text="IT-Support").count() == 1 and pg.locator(".chip", has_text="Python ⚠").count() == 1
        assert "1 Anforderung zusätzlich belegt, 1 Hinweis" in pg.inner_text("#jb-ctx-msg")
        before = pg.evaluate("jobMatch().score")
        assert (before, pg.evaluate("jobMatch(true).score")) == (62, 45), "IT-Support (Muss) zählt zusätzlich: Muss-Skills 1/3 statt 0/3"
        pg.evaluate("() => { CV.experience[0].desc = 'Systemadministration'; persist(); }"); pg.click("#nb-skills"); pg.click("#nb-job")
        assert not pg.evaluate("jobMatch().items.find(i => i.term === 'IT-Support').found"), "Zitat nicht mehr im Lebenslauf → zählt nicht mehr"
        mock.mode = "busy"; pg.click("#jb-ctx"); pg.wait_for_selector("#jb-ctx-retry")
        mock.mode = "ok"; pg.click("#jb-ctx-retry"); pg.wait_for_selector("#jb-ctx-msg.ok")
        assert not errs, errs; ctx.close()
    with Pages() as pages, MockClaude() as mock:                     # Browser-Modus: direkt zur KI, gleiche Bereinigung wie der Server
        ctx, pg, errs = open_web(b, pages, mock, init_script=ai_settings_script(provider="gemini", key="AQ.Ab8testKey_1234567890"))
        t = "Mail max@ex.com, Tel +49 170 0000000, 0170 1234567, www.x.de, 01/2023 - 06/2024, 2023 - 2026"
        assert pg.evaluate("t => stripContact(t)", t) == jobs.strip_contact(t)
        raw = {"items": [{"term": "A", "verdict": "context", "quote": "abcd"}, {"term": "a", "verdict": "doubt"}, {"term": "B", "verdict": "x"}, {"term": "C", "verdict": "doubt", "quote": "q", "reason": 5}]}
        assert pg.evaluate("r => cleanMatch(r)", raw) == jobs.clean_match(raw)
        reqs = [{"term": "Python", "variants": ["Py"], "found": True}, {"term": "SQL", "variants": [], "found": False}]
        assert pg.evaluate("([c, r]) => matchPrompt(c, r)", ["CV", reqs]) == jobs.match_prompt("CV", reqs)
        pg.set_input_files("#file-input", str(SEED)); pg.wait_for_selector(".cvh-name")
        mock.match = {"items": [{"term": "IT-Support", "verdict": "context", "quote": "1&2 Level Support", "reason": "x"}]}
        pg.click("#nb-job"); pg.fill("#jb-text", JOB_PLAIN); pg.click("#jb-analyze-text"); pg.wait_for_selector("#jb-ctx-msg.ok")
        assert len(mock.match_requests) == 1 and "Mustermann" not in json.dumps(mock.match_requests[0]["body"], ensure_ascii=False)
        assert pg.evaluate("jobMatch().items.find(i => i.term === 'IT-Support').ctx") is not None
        assert not errs, errs; ctx.close()


@story("US-54", "ATS-Quote wie echte ATS: Studienrichtungen als Gruppe, feste Gewichte pro Bereich, stabil über verschiedene KI-Antworten")
def t54(b):
    sys.path.insert(0, str(ROOT)); import jobs
    E = json.loads((ROOT / "tests" / "fixtures" / "eval" / "eval.json").read_text(encoding="utf-8"))
    with Pages() as pages:
        ctx, pg, errs = open_web(b, pages)
        for adk, ad in E["ads"].items():                                  # Browser rechnet identisch
            for v in E["variants"][adk]:
                raw = jobs.clean_analysis({"requirements": v})["requirements"]
                assert pg.evaluate("([r, t]) => anchorReqs(r, t, {}).requirements", [raw, ad]) == jobs.anchor_requirements(raw, ad, {})[0], adk
        bad = []
        for cvk, cvd in E["cvs"].items():                                 # Testsammlung: Quote im erwarteten Bereich, Schwankung klein
            for adk, ad in E["ads"].items():
                scores = []
                for v in E["variants"][adk]:
                    reqs = jobs.anchor_requirements(jobs.clean_analysis({"requirements": v})["requirements"], ad, {})[0]
                    scores.append(pg.evaluate("([c, r]) => { CV = normalizeCV(c); CV.job = { title: 'x', requirements: r }; return jobMatch().score; }", [cvd, reqs]))
                lo, hi = E["expect"][f"{cvk}|{adk}"]
                if not all(lo <= x <= hi for x in scores) or max(scores) - min(scores) > E["maxSpread"]:
                    bad.append((cvk, adk, scores, (lo, hi)))
        assert not bad, bad
        ad = E["ads"]["data-ai-werkstudent"]                              # Gruppe: eine Studienrichtung reicht
        reqs = jobs.anchor_requirements(jobs.clean_analysis({"requirements": E["variants"]["data-ai-werkstudent"][0]})["requirements"], ad, {})[0]
        grp = [r for r in reqs if r.get("group")]
        assert len(grp) >= 3 and len({r["group"] for r in grp}) == 1 and all(r["category"] == "degree" for r in grp)
        assert not any(r["term"] == "Master Computer Science" for r in jobs.anchor_requirements(
            jobs.clean_analysis({"requirements": E["variants"]["data-ai-werkstudent"][1]})["requirements"], ad, {})[0])
        soft = {r["term"]: r["category"] for r in jobs.anchor_requirements(jobs.clean_analysis({"requirements": [
            {"term": "Data quality", "category": "skill"}, {"term": "Python", "category": "skill"}]})["requirements"], ad, {})[0]}
        assert soft["Data quality"] == "soft" and soft["Python"] == "skill", "Nur im Soft-Skill-Abschnitt → nicht bewertet"
        cv = E["cvs"]["it-mittel"]
        pg.evaluate("([c, r]) => { CV = normalizeCV(c); CV.job = { title: 'Data', requirements: r }; persist(); }", [cv, reqs])
        pg.click("#nb-job")
        assert pg.locator(".chip.grp", has_text="eine reicht").count() == 1 and pg.locator(".chip.grp.ok").count() == 1, "Wirtschaftsinformatik erfüllt die Gruppe"
        assert "Abschluss 1/1" in pg.inner_text("#jb-buckets") and "Sprachen" in pg.inner_text("#jb-buckets")
        assert not errs, errs; ctx.close()


@story("US-55", "Begriffs-Katalog für DevOps, Softwareentwicklung und KI: fachlich korrekte Synonyme")
def t55(b):
    sys.path.insert(0, str(ROOT)); import jobs
    ad = """Junior DevOps Engineer (m/w/d)
Dein Profil
• Erfahrung mit CI/CD und Testautomatisierung
• Kenntnisse in Infrastructure as Code (Terraform) und Monitoring
• Objektorientierte Programmierung und Code Reviews
• Erste Erfahrung mit KI-Agenten ist ein Plus"""
    found = {r["term"]: r["importance"] for r in jobs.analyze_simple(ad, {})["requirements"]}
    for t in ("CI/CD", "Testing", "Infrastructure as Code", "Terraform", "Monitoring", "Objektorientierte Programmierung", "Code Reviews", "KI-Agenten"):
        assert t in found, (t, found)
    with Pages() as pages:
        ctx, pg, errs = open_web(b, pages)
        reqs = jobs.anchor_requirements([], ad, {})[0]
        def hit(cv_text, term):
            return pg.evaluate("""([cv, r, term]) => { CV = normalizeCV({ summary: { text: cv } }); CV.job = { title: 'x', requirements: r };
                return jobMatch().items.find(i => i.term === term).found; }""", [cv_text, reqs, term])
        assert hit("54 automatisierte User-Story-Tests", "Testing"), "User-Story-Tests sind Testautomatisierung"
        assert not hit("54 automatisierte User-Story-Tests", "CI/CD"), "User-Story-Tests allein sind kein CI/CD"
        assert hit("Pipeline mit GitHub Actions", "CI/CD") and hit("Continuous Integration mit Jenkins", "CI/CD")
        assert hit("OOP in Java", "Objektorientierte Programmierung") and hit("Erfahrung mit AI Agents", "KI-Agenten")
        assert not errs, errs; ctx.close()


@story("US-56", "Stabile Quote bei wechselnder KI-Einordnung: Katalog entscheidet Kategorie, Oberbegriffe zählen, kleine Bereiche wiegen weniger")
def t56(b):
    sys.path.insert(0, str(ROOT)); import jobs
    E = json.loads((ROOT / "tests" / "fixtures" / "eval" / "eval.json").read_text(encoding="utf-8"))
    ad, cv = E["ads"]["devops-werkstudent"], E["cvs"]["devops-mittel"]
    for t, cat, want in (("Cloud-Technologien", "skill", ("Cloud", "domain")), ("Immatrikulierter IT-Student", "degree", ("Informatik", "degree")),
                         ("Erfahrung im Bereich DevOps", "soft", ("DevOps", "skill")), ("CI/CD-Pipelines", "skill", ("CI/CD", "tool"))):
        r = jobs.to_catalog(jobs.clean_analysis({"requirements": [{"term": t, "category": cat}]})["requirements"][0])
        assert (r["term"], r["category"]) == want, (t, r)
    ci = jobs.to_catalog(jobs.clean_analysis({"requirements": [{"term": "CI/CD", "category": "tool", "variants": [f"V{i}" for i in range(8)]}]})["requirements"][0])
    assert "GitHub Actions" in ci["variants"], "Katalog-Synonyme werden nicht mehr abgeschnitten"
    with Pages() as pages:
        ctx, pg, errs = open_web(b, pages)
        for v in E["variants"]["devops-werkstudent"]:
            raw = jobs.clean_analysis({"requirements": v})["requirements"]
            assert pg.evaluate("([r, t]) => anchorReqs(r, t, {}).requirements", [raw, ad]) == jobs.anchor_requirements(raw, ad, {})[0]
        scores = []
        for v in E["variants"]["devops-werkstudent"]:                    # die drei Läufe aus dem Praxistest (vorher 62 / 78 / 27 %)
            reqs = jobs.anchor_requirements(jobs.clean_analysis({"requirements": v})["requirements"], ad, {})[0]
            scores.append(pg.evaluate("([c, r]) => { CV = normalizeCV(c); CV.job = { title: 'x', requirements: r }; return jobMatch().score; }", [cv, reqs]))
        assert max(scores) - min(scores) <= 3, scores
        items = {i["term"]: i for i in pg.evaluate("jobMatch().items")}
        assert items["Containerisierung"]["found"] and items["Containerisierung"]["via"] == "Docker", "Docker erfüllt Containerisierung"
        assert items["CI/CD"]["found"], "GitHub Actions erfüllt CI/CD"
        assert not items["Cloud"]["found"] and not items["DevOps"]["found"]
        w = pg.evaluate("""() => { CV.job = { title: 'x', requirements: [{ term: 'Rust', variants: [], category: 'skill', importance: 'must' },
            { term: 'Deutsch', variants: [], category: 'language', importance: 'must' }, { term: 'Englisch', variants: [], category: 'language', importance: 'must' }] };
            return jobMatch().buckets.find(b => b.key === 'must').weight; }""")
        assert w == 15, "Ein einzelner Muss-Begriff bekommt nur ein Drittel des Bereichsgewichts"
        assert not errs, errs; ctx.close()


@story("US-57", "Rechtschreibung automatisch mit LanguageTool beim Speichern: ohne KI, ohne Kontaktdaten, Fachbegriffe bleiben, jede Änderung bestätigt")
def t57(b):
    from urllib.parse import parse_qs
    ERR = {"Datenstrukture": ("Datenstrukturen", "TYPOS", "GERMAN_SPELLER_RULE"), "PyTorch": ("Pytorch", "TYPOS", "GERMAN_SPELLER_RULE"),
           "Duve": ("Dufe", "TYPOS", "GERMAN_SPELLER_RULE"), "Teamleitng": ("Teamleitung", "TYPOS", "GERMAN_SPELLER_RULE"),
           "software Entwicklung": ("Softwareentwicklung", "COMPOUNDING", "ZUSAMMENSCHREIBUNG"), "„": ("\"", "TYPOGRAPHY", "TYPOGRAFISCHE_ANFUEHRUNGSZEICHEN"),
           "Kundenn": ("Kunden", "TYPOS", "GERMAN_SPELLER_RULE")}
    sent = []
    def lt(route):
        text = parse_qs(route.request.post_data)["text"][0]; sent.append(text)
        hit = lambda w: re.search(r"(?<!\w)" + re.escape(w) + r"(?!\w)", text)
        m = [{"offset": hit(w).start(), "length": len(w), "message": "Möglicher Fehler", "replacements": [{"value": r}],
              "rule": {"id": rid, "category": {"id": cat}}} for w, (r, cat, rid) in ERR.items() if hit(w)]
        route.fulfill(status=200, content_type="application/json", headers={"Access-Control-Allow-Origin": "*"}, body=json.dumps({"matches": m}))
    with Pages() as pages, MockClaude() as mock:
        ctx, pg, errs = open_web(b, pages, mock, init_script=ai_settings_script(provider="gemini", key="AQ.Ab8testKey_1234567890"))
        pg.route("https://api.languagetool.org/v2/check", lt)
        assert pg.get_attribute("section.editor", "spellcheck") == "true" and pg.get_attribute("section.editor", "lang") == "de", "Browser-Prüfung an"
        pg.set_input_files("#file-input", str(SEED)); pg.wait_for_selector(".cvh-name")
        pg.click("#nb-personal"); assert pg.get_attribute("#pf-name", "spellcheck") == "false" and pg.get_attribute("#pf-email", "spellcheck") == "false"
        pg.click("#nb-summary")
        pg.fill("#sf-text", "Kenntnisse in Datenstrukture, PyTorch und software Entwicklung „gut“. Kontakt: max@example.com")
        pg.click(".save-btn")
        pg.wait_for_selector("#lt-box .lt-item", timeout=10000)
        assert sent and "Mustermann" not in sent[-1] and "max@example.com" not in sent[-1] and "@" not in sent[-1], "kein Name, keine Kontaktdaten"
        assert not mock.requests, "keine KI, keine Tokens"
        txt = pg.inner_text("#lt-box")
        assert "Datenstrukturen" in txt and "Softwareentwicklung" in txt, txt
        assert "Pytorch" not in txt, "Fachbegriff aus dem Katalog bleibt"
        assert pg.locator("#lt-box .lt-item").count() == 2, "Anführungszeichen sind keine Fehler"
        pg.click("#lt-item-0 .lt-ok") if "Datenstrukture" in pg.inner_text("#lt-item-0") else pg.click("#lt-item-1 .lt-ok")
        assert "Datenstrukturen" in pg.evaluate("CV.summary.text") and "Datenstrukturen" in pg.inner_text("#cv-page")
        pg.click("#undo-btn"); assert "Datenstrukture," in pg.evaluate("CV.summary.text"), "Korrektur ist rückgängig machbar"
        pg.click("#redo-btn")
        n = len(sent); pg.wait_for_timeout(3500)
        assert len(sent) == n + 1 and pg.locator("#lt-box .lt-item").count() == 1, ("geänderter Text wird neu geprüft", len(sent), n, pg.locator("#lt-box .lt-item").count(), sent[-1][:200])
        pg.click("#lt-item-0 .lt-no"); assert pg.locator("#lt-box .lt-item").count() == 0 and "software Entwicklung" in pg.evaluate("CV.summary.text")
        # Eigenes Wörterbuch, Hinweise anderer Abschnitte, Cache nach Neuladen
        pg.evaluate("""() => { CV.experience[0].desc = '- Teamleitng im Projekt mit Duve und Kundenn'; renderCV(); }""")
        pg.wait_for_selector("#lt-other", timeout=10000); assert "Berufserfahrung (3)" in pg.inner_text("#lt-other"), pg.inner_text("#lt-other")
        pg.click("#lt-other a"); assert pg.locator("#lt-box .lt-item").count() == 3
        i = [j for j in range(3) if "Duve" in pg.inner_text(f"#lt-item-{j}")][0]
        pg.click(f"#lt-item-{i} .lt-dict"); assert pg.locator("#lt-box .lt-item").count() == 2
        pg.click("#lt-all"); assert pg.evaluate("CV.experience[0].desc") == "- Teamleitung im Projekt mit Duve und Kunden"
        pg.wait_for_timeout(3500); n = len(sent)
        pg.reload(); pg.wait_for_selector(".cvh-name"); pg.wait_for_timeout(3000)
        assert len(sent) == n, "nach Neuladen keine erneute Anfrage (Zwischenspeicher)"
        # Ausschalten: keine Anfragen mehr; Fehler der API stört nicht
        pg.click("#nb-ai"); assert pg.is_checked("#lt-on") and not pg.locator("#sp-run").count(), "kein Prüf-Button mehr"
        with pg.expect_file_chooser() as fc: pg.click("#json-pick")                 # JSON auch unter KI & Import
        fc.value.set_files(str(SEED)); pg.wait_for_timeout(300)
        assert pg.inner_text(".cvh-name") == SEED_CV["personal"]["name"]; pg.click("#nb-ai")
        pg.uncheck("#lt-on"); pg.evaluate("() => { CV.summary.text = 'Neuer Text mit Fehlr.'; renderCV(); }"); pg.wait_for_timeout(3500)
        assert len(sent) == n, "ausgeschaltet: nichts wird gesendet"
        pg.unroute("https://api.languagetool.org/v2/check"); pg.route("https://api.languagetool.org/v2/check", lambda r: r.abort())
        pg.check("#lt-on"); pg.click("#nb-summary"); pg.wait_for_selector("#lt-err", timeout=10000)
        assert not errs, errs; ctx.close()
    with server() as (base, _):
        assert api(base, "/api/spell", {"cv": "Text"})[0] == 404, "KI-Rechtschreibung entfernt"


@story("US-58", "Rückgängig und Wiederholen für den ganzen Lebenslauf: Pfeile, Strg+Z/Strg+Y, auch nach Neuladen und in der Einzeldatei")
def t58(b):
    def check(pg):
        pg.set_input_files("#file-input", str(SEED)); pg.wait_for_selector(".cvh-name")
        name = pg.inner_text(".cvh-name"); n_exp = pg.evaluate("CV.experience.length")
        assert not pg.is_disabled("#undo-btn") and pg.is_disabled("#redo-btn"), "Laden ist ein rückgängig machbarer Schritt"
        pg.click("#nb-personal"); pg.fill("#pf-name", "Erika Neu"); pg.click(".save-btn")
        assert pg.inner_text(".cvh-name") == "Erika Neu"
        pg.click("#undo-btn"); assert pg.inner_text(".cvh-name") == name, "Pfeil zurück stellt den Namen wieder her"
        assert not pg.is_disabled("#redo-btn")
        pg.click("#redo-btn"); assert pg.inner_text(".cvh-name") == "Erika Neu", "Pfeil vor wiederholt"
        pg.evaluate("() => { CV.experience.splice(0, 1); renderCV(); }")              # Eintrag gelöscht (direkt danach: eigener Schritt)
        assert pg.evaluate("CV.experience.length") == n_exp - 1
        pg.locator("body").click(position={"x": 5, "y": 5}); pg.keyboard.press("Control+z")
        assert pg.evaluate("CV.experience.length") == n_exp, "Strg+Z holt den gelöschten Eintrag zurück"
        pg.keyboard.press("Control+y"); assert pg.evaluate("CV.experience.length") == n_exp - 1, "Strg+Y wiederholt"
        pg.keyboard.press("Control+z")
        pg.click("#nb-personal"); pg.focus("#pf-name"); pg.keyboard.press("Control+z")
        assert pg.evaluate("CV.experience.length") == n_exp, "Strg+Z im Eingabefeld bleibt beim Browser"
        before = pg.evaluate("HIST.undo.length")
        pg.evaluate("() => { for (let i = 0; i < 5; i++) { CV.design.scale = 95 + i; renderCV(); } }")   # Regler ziehen
        assert pg.evaluate("HIST.undo.length") == before + 1, "Schnelle Folgeänderungen = ein Schritt"
        photo = pg.evaluate("CV.personal.photo")
        pg.wait_for_timeout(800); pg.reload(); pg.wait_for_selector(".cvh-name")
        assert not pg.is_disabled("#undo-btn"), "Verlauf bleibt nach Neuladen erhalten"
        pg.click("#undo-btn"); assert pg.evaluate("CV.design.scale") != 99 and pg.evaluate("CV.personal.photo") == photo, "Foto bleibt erhalten"
    with Pages() as pages:
        ctx, pg, errs = open_web(b, pages); check(pg)
        assert not errs, errs; ctx.close()
        ctx, pg, errs = open_web(b, pages, 390, 844, mobile=True)
        pg.tap('.mobile-bar [data-v="prev"]'); assert pg.is_visible("#undo-btn") and no_hscroll(pg), "Pfeile passen aufs Handy"
        ctx.close()
    ctx = b.new_context(viewport={"width": 1280, "height": 900}); errs = []
    ctx.route("**/tabler-icons.min.css", lambda r: r.abort())
    pg = ctx.new_page(); pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto((ROOT / "Lebenslauf-Builder.html").as_uri()); pg.wait_for_selector("#undo-btn")   # heruntergeladene Einzeldatei
    check(pg); assert not errs, errs; ctx.close()


@story("US-59", "Seitenränder frei einstellbar (oben, unten, seitlich), freie Größe, Einpassen nutzt zuerst den unteren Rand")
def t59(b):
    big = copy.deepcopy(SEED_CV); big["experience"] = big["experience"] * 8; big["projects"] = big["projects"] * 3
    def bbox(body, page=1):
        f = Path(tempfile.mkdtemp()) / "x.pdf"; f.write_bytes(body)
        bb = subprocess.run(["pdftotext", "-bbox", "-f", str(page), "-l", str(page), str(f), "-"], capture_output=True, text=True).stdout
        xs = [float(x) for x in re.findall(r'xMin="([\d.]+)"', bb)]; ys = [float(y) for y in re.findall(r'yMin="([\d.]+)"', bb)]
        ye = [float(y) for y in re.findall(r'yMax="([\d.]+)"', bb)]
        return min(xs), min(ys), max(ye)
    pdf = lambda base, c: http("POST", base + "/api/pdf", json.dumps(c).encode(), {"Content-Type": "application/json"})[2]
    with server() as (base, _):
        ctx, pg, errs = open_app(b, base); import_seed(pg)
        pg.click("#nb-design")
        for k in ("top", "bottom", "side"): assert pg.is_visible(f"#m-{k}")
        assert "Standard (12 mm)" in pg.inner_text("#m-bottom-out") and "Auto" in pg.inner_text("#m-side-out")
        pg.fill("#cv-scale-num", "60"); assert pg.evaluate("CV.design.scale") == 60, "Größe frei, auch per Zahl"
        pg.fill("#cv-scale-num", "140"); assert pg.evaluate("CV.design.scale") == 140
        pg.fill("#cv-scale-num", "100")
        pg.locator("#m-side").evaluate("e => { e.value = 20; e.dispatchEvent(new Event('input')); }")
        assert pg.inner_text("#m-side-out") == "20 mm"
        left = pg.evaluate("parseFloat(getComputedStyle(document.getElementById('cv-page')).paddingLeft) / MM")
        assert abs(left - 20) < 0.3, left
        x0 = bbox(pdf(base, pg.evaluate("CV")))[0]; assert abs(x0 / 2.835 - 20) < 1.5, ("PDF-Seitenrand", x0 / 2.835)
        # Vorschau zählt bei beliebigen Rändern wie das PDF, Seite 2 hält den oberen Rand ein
        for m in ({"bottom": 0}, {"top": 5, "bottom": 5, "side": 8}, {"top": 20, "bottom": 20}, {"top": 0, "bottom": 30, "side": 30}):
            c = copy.deepcopy(big); c["design"] = {**c["design"], "margins": m}
            pg.evaluate("c => { CV = normalizeCV(c); renderCV(); }", c)
            body = pdf(base, c); n = pdf_pages(body)[0]
            assert pg.evaluate("pageCount()") == n == pg.locator(".pg-guide").count() + 1, (m, n, pg.evaluate("pageCount()"))
            top2 = bbox(body, 2)[1] / 2.835
            assert top2 >= m.get("top", 12) - 0.5, ("oberer Rand Seite 2", m, top2)
            assert bbox(body, 1)[2] / 2.835 <= 297 - m.get("bottom", 12) + 0.5, ("unterer Rand Seite 1", m)
        # Knapp zu lang: Einpassen verkleinert erst den unteren Rand, Text bleibt gleich
        c = copy.deepcopy(SEED_CV); c["design"] = {**c["design"], "margins": {}}
        pg.evaluate("c => { CV = normalizeCV(c); renderCV(); }", c)
        over = pg.evaluate("() => { for (let s = 100; s >= 60; s -= 0.5) { CV.design.scale = s; renderCV(); if (pageCount() === 1) { CV.design.scale = s + 0.5; renderCV(); return s + 0.5; } } }")
        sc = pg.evaluate("CV.design.scale"); assert over and pg.evaluate("pageCount()") == 2
        pg.click("#nb-design"); pg.click("#fit-btn")
        msg = pg.inner_text("#fit-msg"); assert "unterer Rand" in msg and "Text unverändert" in msg, msg
        assert pg.evaluate("CV.design.scale") == sc and pg.evaluate("pageCount()") == 1
        assert pdf_pages(pdf(base, pg.evaluate("CV")))[0] == 1
        pg.click("#m-reset"); assert pg.evaluate("JSON.stringify(CV.design.margins)") == "{}" and pg.evaluate("pageCount()") == 2
        pg.click("#nb-sections")
        assert pg.get_attribute("input[oninput*=\"setSectionSize('experience'\"]", "min") == "50"
        assert not errs, errs; ctx.close()


@story("US-60", "Niveau per Dropdown, jede Fähigkeit und Sprache bearbeitbar, aus dem ATS-Check direkt zum fehlenden Eintrag")
def t60(b):
    with Site() as site, MockClaude() as mock, server(env=ai_env(mock)) as (base, _):
        ctx, pg, errs = open_app(b, base); import_seed(pg)
        pg.click("#nb-skills")
        assert pg.locator("#sk-level").evaluate("e => e.tagName") == "SELECT" and pg.locator(".level-btn").count() == 0, "Dropdown statt Knöpfen"
        pg.fill("#sk-name", "Rust"); pg.select_option("#sk-level", "5"); pg.click(".inline-editor .add-btn")
        assert pg.evaluate("CV.skills.at(-1)") == {"name": "Rust", "level": 5}
        n = pg.evaluate("CV.skills.length")
        assert pg.locator("#ed-body .entry-card button[title=Bearbeiten]").count() == n, "jede Fähigkeit hat einen Bearbeiten-Knopf"
        pg.locator("#ed-body .entry-card button[title=Bearbeiten]").last.click()
        assert pg.input_value("#ske-name") == "Rust" and pg.input_value("#ske-level") == "5"
        pg.wait_for_timeout(1100)                                    # eigener Rückgängig-Schritt
        pg.fill("#ske-name", "Rust (Grundlagen)"); pg.select_option("#ske-level", "2"); pg.click("#sk-edit .add-btn")
        assert pg.evaluate("CV.skills.at(-1)") == {"name": "Rust (Grundlagen)", "level": 2} and pg.evaluate("CV.skills.length") == n
        assert "Rust (Grundlagen)" in pg.inner_text("#cv-page")
        w = pg.evaluate("[...document.querySelectorAll('#cv-page .cve-t')].map(e => getComputedStyle(e).fontWeight)")
        assert set(w) == {"600"}, ("alle Eintragstitel fett, auch Projekte", w)
        pg.click("#undo-btn"); assert pg.evaluate("CV.skills.at(-1).name") == "Rust"; pg.click("#redo-btn")
        pg.click("#nb-languages"); pg.locator("#ed-body .entry-card button[title=Bearbeiten]").first.click()
        lang = pg.evaluate("CV.languages[0].name")
        pg.select_option("#lfe-level", "C1 – Fließend"); pg.click("#lf-edit .add-btn")
        assert pg.evaluate("CV.languages[0]") == {"name": lang, "level": "C1 – Fließend"}
        # ATS: fehlender Begriff → Fähigkeiten mit Begriff vorausgefüllt
        pg.click("#nb-job"); pg.fill("#jb-url", site.url("/job-static")); pg.click("#jb-analyze"); pg.wait_for_selector(".jb-title")
        pg.click("text=Vollständige Analyse"); pg.wait_for_selector("#ats-modal", state="visible")
        pg.locator("#ats-job .chip.fix", has_text="Kubernetes").click()
        assert not pg.is_visible("#ats-modal") and pg.evaluate("currentNav") == "skills" and pg.input_value("#sk-name") == "Kubernetes"
        pg.select_option("#sk-level", "3"); pg.click(".inline-editor .add-btn")
        pg.click("text=Vollständige Analyse") if pg.locator("text=Vollständige Analyse").count() else pg.click("#nb-job")
        pg.evaluate("showATS()"); assert pg.locator("#ats-job .chip.ok", has_text="Kubernetes").count() == 1
        # Vorhandener Eintrag wird bearbeitet statt doppelt angelegt
        pg.evaluate("fixTerm('kubernetes', 'skill')")
        assert pg.locator("#sk-edit").count() == 1 and pg.input_value("#ske-name") == "Kubernetes"
        # Allgemeine Prüfung: Bearbeiten springt zum Abschnitt
        pg.evaluate("() => { CV.personal.linkedin = ''; renderCV(); showATS(); }")
        pg.click("#fix-linkedin"); assert pg.evaluate("currentNav") == "personal" and not pg.is_visible("#ats-modal")
        assert not errs, errs; ctx.close()


@story("US-61", "ATS erkennt Anforderungen an den Aufbau: eigene Projekte, Open Source, Programmier- und Praxiserfahrung")
def t61(b):
    with Pages() as pages:
        ctx, pg, errs = open_web(b, pages)
        pg.set_input_files("#file-input", str(SEED)); pg.wait_for_selector(".cvh-name")
        req = lambda *ts: [{"term": x, "category": "skill", "importance": "nice"} for x in ts]
        run = """r => { CV.job = { title: 'T', requirements: r }; const m = jobMatch(true); return m.items.map(i => [i.term, i.found, i.via || '']); }"""
        pg.evaluate("() => { CV.projects = [{ name: 'Lebenslauf Builder', tech: 'Python, Docker', link: 'github.com/x/y', desc: '- Open-Source Web-App' }]; CV.experience = CV.experience.slice(0, 1); }")
        got = pg.evaluate(run, req("Eigene Projekte", "Open-Source-Beiträge", "Programmiererfahrung", "Praxiserfahrung", "Kubernetes"))
        found = {t: f for t, f, _ in got}
        assert found == {"Eigene Projekte": True, "Open-Source-Beiträge": True, "Programmiererfahrung": True, "Praxiserfahrung": True, "Kubernetes": False}, got
        assert "Projekte (1)" in got[0][2] and "python" in got[2][2].lower(), got
        pg.evaluate("() => { CV.projects = []; CV.experience = []; CV.skills = [{ name: 'Teamfähigkeit', level: 3 }]; CV.summary.text = ''; CV.personal.website = ''; }")
        got = pg.evaluate(run, req("Eigene Projekte", "Open-Source-Beiträge", "Programmiererfahrung", "Praxiserfahrung"))
        assert not any(f for _, f, _ in got), ("ohne Belege nichts erfüllt", got)
        assert not errs, errs; ctx.close()


@story("US-62", "Aktuelle Claude-Modelle: kein temperature, kein erzwungenes Werkzeug, Reserve für Denk-Tokens")
def t62(b):
    sys.path.insert(0, str(ROOT)); import ai
    tool = {"name": "t", "description": "d", "input_schema": {"type": "object", "properties": {}}}
    cases = [("claude-sonnet-5-5", True), ("claude-haiku-5-5", True), ("claude-opus-5-5", True), ("claude-haiku-4-5", False), ("claude-sonnet-4-6", False)]
    for model, new in cases:
        body = ai.anthropic_body(model, "S", [{"type": "text", "text": "x"}], tool, 1000)
        assert "temperature" not in body and body["tool_choice"] == {"type": "auto"} and body["system"].startswith("S") and "„t“" in body["system"]
        assert (body.get("output_config") == {"effort": "low"} and body["max_tokens"] == 1000 + ai.THINK_RESERVE) if new else \
               ("output_config" not in body and body["max_tokens"] == 1000), (model, body)
    with MockClaude() as mock, server(env=ai_env(mock)) as (base, _):
        st, d = job_post(base, text=JOB_PLAIN)                       # strenger Mock lehnt alte Anfragen mit 400 ab
        assert st == 200 and d["job"]["requirements"], d
        mock.mode = "refusal"
        st, d = job_post(base, text=JOB_PLAIN); assert st == 200 and d["ai"] is False and "abgelehnt" in d["aiError"], d   # Fallback: Analyse ohne KI
    with Pages() as pages, MockClaude() as mock:
        ctx, pg, errs = open_web(b, pages, mock, init_script=ai_settings_script(provider="anthropic", key=UKEY))
        for model, _ in cases:
            js = pg.evaluate("([m, t]) => anthropicBody(m, 'S', [{type: 'text', text: 'x'}], t, 1000)", [model, tool])
            assert js == ai.anthropic_body(model, "S", [{"type": "text", "text": "x"}], tool, 1000), (model, js)
        pg.click("#nb-job"); pg.fill("#jb-text", JOB_PLAIN); pg.click("#jb-analyze-text"); pg.wait_for_function("CV.job && CV.job.ai === true")
        assert "temperature" not in mock.last["body"] and mock.last["body"]["tool_choice"] == {"type": "auto"}
        mock.mode = "refusal"; pg.click("#jb-analyze-text"); pg.wait_for_function("CV.job && CV.job.ai === false && CV.job.aiError.includes('abgelehnt')")
        assert "abgelehnt" in pg.inner_text("#jb-simple")
        assert not errs, errs; ctx.close()


@story("US-63", "Job-Feed: Suchprofil speichern, Stellen suchen, nach Relevanz sehen und mit 👍/👎 bewerten")
def t63(b):
    sys.path.insert(0, str(ROOT / "tests")); import test_auto as ta
    with ta.MockBA(ta.BA_OFFERS, ta.BA_DETAILS) as ba, server(env={**ba.env, "AUTO_EMBEDDER": "hash"}) as (base, data):
        ctx, pg, errs = open_app(b, base)
        pg.wait_for_function("document.getElementById('ng-auto').style.display === ''")
        pg.click("#nb-feed"); pg.wait_for_selector("#af-run")
        assert "Noch keine Suche" in pg.inner_text("#af-run") and "Wunschprofil" in pg.inner_text("#ed-body")
        pg.click("#nb-autoset"); pg.wait_for_selector("#as-text")
        pg.fill("#as-text", "Softwareentwicklung mit Python, Docker, Kubernetes, IT-Support")
        pg.fill("#as-keywords", "Python"); pg.fill("#as-locations", "Hamburg"); pg.fill("#as-exclude", "Senior")
        pg.fill("#as-age", "100"); pg.fill("#as-threshold", "10")
        pg.click("#as-save"); pg.wait_for_selector("#as-msg.ok")
        st, _, raw = http("GET", base + "/api/auto/settings"); cfg = json.loads(raw)["settings"]
        assert cfg["profile"]["keywords"] == ["Python"] and cfg["profile"]["exclude"] == ["Senior"] and abs(cfg["relevance_threshold"] - 0.1) < 1e-9
        pg.fill("#as-age", "500"); pg.click("#as-save"); pg.wait_for_selector("#as-msg.err")
        assert "Alter der Anzeige" in pg.inner_text("#as-msg")
        pg.click("#nb-feed"); pg.wait_for_selector("#af-search"); pg.click("#af-search")
        pg.wait_for_selector("#af-list .af-item", timeout=20000)
        titles = pg.locator(".af-title").all_inner_texts()
        assert titles[0] == "Python-Entwickler (m/w/d)" and len(titles) == 3, titles
        assert "3 neu" in pg.inner_text("#af-run") and "1 aussortiert" in pg.inner_text("#af-run")
        assert pg.get_attribute(".af-title a", "href") == "https://www.arbeitsagentur.de/jobsuche/jobdetail/10001-1"
        assert "55.000–65.000 €" in pg.inner_text("#af-list")
        last = pg.locator(".af-item").last; jid = last.get_attribute("data-id")
        last.locator(".af-vote").first.click()
        pg.wait_for_function(f"document.querySelector('.af-item[data-id=\"{jid}\"] .af-vote.on')")
        pg.select_option("#af-filter", "filtered"); pg.wait_for_selector("#af-list")
        assert "Aussortiert: Ausschlusswort" in pg.inner_text("#af-list")
        for w in (390, 820, 1024, 1440):
            pg.set_viewport_size({"width": w, "height": 900})
            if w <= 900: pg.evaluate("setView('edit')")
            assert no_hscroll(pg), f"horizontales Scrollen bei {w}px"
        assert not errs, errs; ctx.close()
    with Pages() as pages:                                            # Browser-Modus ohne Server: nichts davon sichtbar
        ctx, pg, errs = open_web(b, pages)
        assert not pg.is_visible("#nb-feed") and not errs; ctx.close()


@story("US-64", "KI-Prüfung: relevante Stellen verifizieren und Anforderungen erkennen (Batch API)")
def t64(b):
    sys.path.insert(0, str(ROOT / "tests")); import test_auto as ta
    with ta.MockBA(ta.BA_OFFERS, ta.BA_DETAILS) as ba, ta.MockAnthropic() as claude, \
            server(env={**ba.env, "AUTO_EMBEDDER": "hash",
                        "ANTHROPIC_BASE_URL": claude.url, "AUTO_BATCH_POLL": "0.3"}) as (base, data):
        claude.reply = ta.check_reply
        ctx, pg, errs = open_app(b, base)
        pg.wait_for_function("document.getElementById('ng-auto').style.display === ''")
        pg.click("#nb-autoset"); pg.wait_for_selector("#as-key")
        assert pg.is_checked("#as-batch") and pg.get_attribute("#as-key", "type") == "password"
        pg.fill("#as-text", "Softwareentwicklung mit Python, Docker, Kubernetes, IT-Support")
        pg.fill("#as-keywords", "Python"); pg.fill("#as-locations", "Hamburg"); pg.fill("#as-exclude", "Senior")
        pg.fill("#as-age", "100"); pg.fill("#as-threshold", "0")
        pg.fill("#as-key", "falsch"); pg.click("#as-save"); pg.wait_for_selector("#as-msg.err")
        assert "ungültiges Format" in pg.inner_text("#as-msg")
        assert pg.input_value("#as-text").startswith("Softwareentwicklung") and pg.input_value("#as-threshold") == "0", "Eingaben bleiben nach Fehler stehen"
        pg.fill("#as-key", "sk-ant-api03-TESTKEY12345678"); pg.click("#as-save"); pg.wait_for_selector("#as-msg.ok")
        assert "•••5678" in pg.get_attribute("#as-key", "placeholder") and pg.input_value("#as-key") == ""
        assert "TESTKEY" not in http("GET", base + "/api/auto/settings")[2].decode()
        pg.click("#nb-feed"); pg.wait_for_selector("#af-search"); pg.click("#af-search")
        pg.wait_for_selector("#af-checks", timeout=20000)
        pg.wait_for_function("document.getElementById('af-checks') && document.getElementById('af-checks').textContent.includes('in Bearbeitung')", timeout=20000)
        sent = claude.requests[0]
        assert sent["path"] == "/v1/messages/batches" and sent["headers"]["authorization"] == "Bearer sk-ant-api03-TESTKEY12345678"
        for _ in range(120):                                          # Batches „fertig“ melden, bis alles durch ist
            for x in list(claude.batches.values()):
                x["status"] = "ended"
            if pg.locator(".af-req").count() == 2:
                break
            time.sleep(0.25)
        assert pg.locator(".af-req").count() == 2, pg.inner_text("#ed-body")
        assert len(pg.locator(".af-item").all()) == 2, "Verworfene verschwinden aus „Aktuell“"
        txt = pg.inner_text("#af-list")
        assert "passt laut KI" in txt and "Muss: Studium der Informatik, Python, Docker, Deutsch fließend" in txt and "Kann: Kubernetes" in txt, txt
        pg.wait_for_function("document.getElementById('af-checks').textContent.includes('2 passend mit Anforderungen') && document.getElementById('af-checks').textContent.includes('1 verworfen')")
        pg.select_option("#af-filter", "rejected"); pg.wait_for_selector("#af-list")
        assert "Bäcker" in pg.inner_text("#af-list") and "KI: Fachfremd." in pg.inner_text("#af-list")
        pg.select_option("#af-filter", "active"); pg.wait_for_selector(".af-req")
        for w in (390, 820, 1024, 1440):
            pg.set_viewport_size({"width": w, "height": 900})
            if w <= 900: pg.evaluate("setView('edit')")
            assert no_hscroll(pg), f"horizontales Scrollen bei {w}px"
        assert not errs, errs; ctx.close()
    with server(env={"AUTO_EMBEDDER": "hash"}) as (base, data):                         # leere Datenbank: nichts zu prüfen
        st, _, _ = http("POST", base + "/api/auto/checks", b"{}", {"Content-Type": "application/json"})
        assert st == 202
        for _ in range(50):
            d = json.loads(http("GET", base + "/api/auto/checks")[2])
            if d["last"]: break
            time.sleep(0.1)
        assert d["last"]["errors"] == [], d          # keine relevanten Stellen → nichts zu prüfen, kein Fehler


@story("US-65", "Gemini statt Claude, Review-Queue: Lücken sehen, Skill-Fragen beantworten, Skill-Datenbank pflegen")
def t65(b):
    sys.path.insert(0, str(ROOT / "tests")); import test_auto as ta
    with ta.MockBA(ta.BA_OFFERS, ta.BA_DETAILS) as ba, ta.MockGemini() as gem, \
            server(env={**ba.env, "AUTO_EMBEDDER": "hash", "GEMINI_BASE_URL": gem.url}) as (base, data):
        full = json.loads((ROOT / "tests/fixtures/beispiel-lebenslauf.json").read_text(encoding="utf-8"))
        full.update({k: v for k, v in ta.CV.items() if k not in ("personal", "hobbies")})
        full["personal"].update(title=ta.CV["personal"]["title"])
        http("PUT", base + "/api/cv", json.dumps(full).encode(), {"Content-Type": "application/json"})
        ctx, pg, errs = open_app(b, base)
        pg.wait_for_function("document.getElementById('ng-auto').style.display === ''")
        pg.click("#nb-review"); pg.wait_for_selector("#rq-nojobs")
        assert "Keine offenen Fragen" in pg.inner_text("#rq-questions")
        pg.click("#nb-autoset"); pg.wait_for_selector("#as-provider")
        pg.fill("#as-text", "Softwareentwicklung mit Python, Docker, Kubernetes, IT-Support")
        pg.fill("#as-keywords", "Python"); pg.fill("#as-locations", "Hamburg"); pg.fill("#as-exclude", "Senior")
        pg.fill("#as-age", "100"); pg.fill("#as-threshold", "0")
        pg.select_option("#as-provider", "gemini")
        assert pg.input_value("#as-aimodel") == "gemini-3.8-flash" and not pg.is_visible("#as-batch")
        assert pg.input_value("#as-text").startswith("Softwareentwicklung"), "Anbieterwechsel lässt Eingaben stehen"
        pg.fill("#as-key", "AIza-test-gemini-1234"); pg.click("#as-save"); pg.wait_for_selector("#as-msg.ok")
        cfg = json.loads(http("GET", base + "/api/auto/settings")[2])
        assert all(v == {"provider": "gemini", "model": "gemini-3.8-flash"} for v in cfg["settings"]["providers"].values())
        assert cfg["keys"] == {"gemini": "•••1234"} and pg.input_value("#as-provider") == "gemini"
        pg.select_option("#as-provider", "custom")
        assert pg.is_visible("#as-baseurl") and pg.get_attribute("#as-key", "placeholder") == "optional"
        pg.select_option("#as-provider", "gemini")
        assert "•••1234" in pg.get_attribute("#as-key", "placeholder")
        pg.click("#nb-feed"); pg.wait_for_selector("#af-search"); pg.click("#af-search")
        pg.wait_for_function("document.querySelectorAll('.af-req').length === 2", timeout=30000)
        assert all("gemini-3.8-flash:generateContent" in q["path"] and q["key"] == "AIza-test-gemini-1234" for q in gem.requests)
        assert "in Bearbeitung" not in pg.inner_text("#af-checks"), "ohne Batch API"
        pg.click("#nb-review"); pg.wait_for_selector("#rq-list .rq-job")
        assert len(pg.locator(".rq-job").all()) == 2
        job = pg.locator(".rq-job").first
        assert "100 % der Muss-Anforderungen erfüllt · 1 offene Frage" in job.inner_text(), job.inner_text()
        assert "✓ Python" in job.inner_text() and "? Kubernetes" in job.inner_text()
        q = pg.locator(".rq-q"); assert q.count() == 1 and "Kubernetes" in q.inner_text() and "Docker (Container)" in q.inner_text()
        q.locator(".rq-ev").fill("Kurs an der Uni"); q.locator(".rq-has").click()
        pg.wait_for_selector("#rq-noq")
        assert "✓ Kubernetes" in pg.inner_text("#rq-list") and "Kurs an der Uni" in pg.inner_text("#rq-skills")
        pg.fill("#rq-skill-name", "SAP"); pg.select_option("#rq-skill-status", "has_not"); pg.click("#rq-skill-add")
        pg.wait_for_function("document.querySelectorAll('.rq-skill').length === 2")
        pg.locator(".rq-skill", has_text="SAP").locator(".rq-del").click()
        pg.wait_for_function("document.querySelectorAll('.rq-skill').length === 1")
        pg.locator(".rq-job").last.locator(".rq-archive").click()
        pg.wait_for_function("document.querySelectorAll('.rq-job').length === 1")
        for w in (390, 820, 1024, 1440):
            pg.set_viewport_size({"width": w, "height": 900})
            if w <= 900: pg.evaluate("setView('edit')")
            assert no_hscroll(pg), f"horizontales Scrollen bei {w}px"
        assert not errs, errs; ctx.close()


@story("US-66", "Lebenslauf pro Stelle anpassen (geprüfte Änderungen), Anschreiben, Freigabe, PDF der angepassten Version")
def t66(b):
    sys.path.insert(0, str(ROOT / "tests")); import test_auto as ta
    with ta.MockBA(ta.BA_OFFERS, ta.BA_DETAILS) as ba, ta.MockGemini() as gem, \
            server(env={**ba.env, "AUTO_EMBEDDER": "hash", "GEMINI_BASE_URL": gem.url}) as (base, data):
        H = {"Content-Type": "application/json"}
        full = json.loads((ROOT / "tests/fixtures/beispiel-lebenslauf.json").read_text(encoding="utf-8"))
        full.update({k: v for k, v in ta.CV.items() if k not in ("personal", "hobbies")})
        http("PUT", base + "/api/cv", json.dumps(full).encode(), H)
        http("PUT", base + "/api/auto/keys", json.dumps({"gemini": "AIza-test-gemini-1234"}).encode(), H)
        prov = {st: {"provider": "gemini", "model": "gemini-3.8-flash"} for st in ("search", "verify", "extract", "gaps", "tailor", "letter", "audit")}
        http("PUT", base + "/api/auto/settings", json.dumps({"profile": {**ta.PROFILE, "max_age_days": 100}, "relevance_threshold": 0.1, "providers": prov}).encode(), H)
        http("POST", base + "/api/auto/search", b"{}", H)
        for _ in range(100):
            if len(json.loads(http("GET", base + "/api/auto/review")[2])["jobs"]) == 2: break
            time.sleep(0.1)
        ctx, pg, errs = open_app(b, base)
        pg.wait_for_function("document.getElementById('ng-auto').style.display === ''")
        pg.click("#nb-review"); pg.wait_for_selector(".rq-job .rq-tailor")
        job = pg.locator(".rq-job").first
        job.locator(".rq-tailor").click(); job.locator(".rq-app").wait_for()
        diff = job.locator(".rq-diff").all_inner_texts()
        assert len(diff) == 1 and "- Python-Tools" in diff[0] and "- Entwicklung von Python-Tools mit Docker" in diff[0], diff
        assert "3 Vorschläge nicht übernommen" in job.inner_text()
        job.locator(".rq-rejected summary").click()
        assert "nicht belegt: Kubernetes" in job.locator(".rq-rejected").inner_text()
        master = json.loads(http("GET", base + "/api/cv")[2])
        assert "mit Docker" not in master["experience"][0]["desc"], "Master-Lebenslauf bleibt unverändert"
        assert "mit Docker" not in pg.evaluate("CV.experience[0].desc")
        job.locator(".rq-drop").click(); pg.wait_for_function("document.querySelector('.rq-job .rq-app') && document.querySelector('.rq-job').innerText.includes('Keine Änderungen nötig')")
        job = pg.locator(".rq-job").first
        job.locator(".rq-tailor").last.click(); pg.wait_for_function("document.querySelectorAll('.rq-job')[0].querySelectorAll('.rq-diff').length === 1")
        job.locator(".rq-letter").click(); job.locator(".rq-letter-text").wait_for()
        assert job.locator(".rq-letter-text").input_value().startswith("Sehr geehrte") and "Nicht belegt: Jenkins" in job.locator(".rq-warn").inner_text()
        job.locator(".rq-letter-text").fill("Sehr geehrte Damen und Herren,\n\nmit Python und Docker arbeite ich täglich.\n\nMit freundlichen Grüßen")
        job.locator(".rq-letter-save").click(); pg.wait_for_function("!document.querySelector('.rq-job .rq-warn') && !document.querySelector('.rq-job .rq-letter-save').disabled")
        job.locator(".rq-approve").click(); job.locator(".rq-approved").wait_for()
        app = json.loads(http("GET", base + "/api/auto/review")[2])["jobs"][0]["application"]
        assert app["status"] == "approved" and "täglich." in app["coverLetter"] and app["letterWarnings"] == []
        with pg.expect_download() as dl:
            job.locator(".rq-pdf").click()
        path = dl.value.path(); assert dl.value.suggested_filename == "Lebenslauf_Alpha_GmbH.pdf", dl.value.suggested_filename
        assert open(path, "rb").read(5) == b"%PDF-"
        job.locator(".rq-unapprove").click(); job.locator(".rq-approve").wait_for()
        for w in (390, 820, 1024, 1440):
            pg.set_viewport_size({"width": w, "height": 900})
            if w <= 900: pg.evaluate("setView('edit')")
            assert no_hscroll(pg), f"horizontales Scrollen bei {w}px"
        job.locator(".rq-letter-layout").click(); pg.locator(".cvl-body").wait_for(state="attached")             # Text im Anschreiben-Layout
        l = pg.evaluate("CV.letter"); assert (l["company"], l["intro"]) == ("Alpha GmbH", "mit Python und Docker arbeite ich täglich."), l
        assert txt(pg).count("Sehr geehrte") == 1 and pg.evaluate("letterMissing()") == [] and pg.evaluate("currentNav") == "letter"
        assert not errs, errs; ctx.close()


@story("US-67", "Bewerbung per E-Mail über das eigene Postfach senden, Portal manuell, Tracker mit Status")
def t67(b):
    sys.path.insert(0, str(ROOT / "tests")); import test_auto as ta
    with ta.MockBA(ta.BA_OFFERS, ta.BA_DETAILS) as ba, ta.MockGemini() as gem, ta.MockSMTP() as smtp, \
            server(env={**ba.env, "AUTO_EMBEDDER": "hash", "GEMINI_BASE_URL": gem.url}) as (base, data):
        H = {"Content-Type": "application/json"}
        full = json.loads((ROOT / "tests/fixtures/beispiel-lebenslauf.json").read_text(encoding="utf-8"))
        full.update({k: v for k, v in ta.CV.items() if k not in ("personal", "hobbies")})
        http("PUT", base + "/api/cv", json.dumps(full).encode(), H)
        http("PUT", base + "/api/auto/keys", json.dumps({"gemini": "AIza-test-gemini-1234"}).encode(), H)
        prov = {st: {"provider": "gemini", "model": "gemini-3.8-flash"} for st in ("search", "verify", "extract", "gaps", "tailor", "letter", "audit")}
        http("PUT", base + "/api/auto/settings", json.dumps({"profile": {**ta.PROFILE, "max_age_days": 100}, "relevance_threshold": 0.1, "providers": prov}).encode(), H)
        http("POST", base + "/api/auto/search", b"{}", H)
        for _ in range(100):
            if len(json.loads(http("GET", base + "/api/auto/review")[2])["jobs"]) == 2: break
            time.sleep(0.1)
        ctx, pg, errs = open_app(b, base)
        pg.on("dialog", lambda d: d.accept())
        pg.wait_for_function("document.getElementById('ng-auto').style.display === ''")
        pg.click("#nb-autoset"); pg.wait_for_selector("#as-text")
        assert pg.locator("#as-smtp-host").count() == 0, "E-Mail-Versand hat einen eigenen Tab"
        pg.click("#nb-mail"); pg.wait_for_selector("#as-smtp-host")
        assert not pg.is_checked("#as-autosend"), "Auto-Versand ist standardmäßig aus"
        pg.fill("#as-smtp-host", "127.0.0.1"); pg.fill("#as-smtp-port", str(smtp.port)); pg.fill("#as-smtp-user", "max")
        pg.fill("#as-smtp-pass", "geheim pw"); pg.fill("#as-smtp-from", "max@example.org"); pg.uncheck("#as-smtp-tls")
        pg.click("#mail-save"); pg.wait_for_selector("#mail-msg.ok")
        assert "Passwort gespeichert" in pg.get_attribute("#as-smtp-pass", "placeholder")
        assert "geheim" not in http("GET", base + "/api/auto/settings")[2].decode()
        pg.click("#nb-review"); pg.wait_for_selector(".rq-job .rq-tailor")
        job = pg.locator(".rq-job").first
        job.locator(".rq-tailor").click(); job.locator(".rq-app").wait_for()
        assert job.locator(".rq-subject").input_value().startswith("Bewerbung als ")
        assert job.locator(".rq-send").count() == 0, "Senden erst nach Freigabe"
        job.locator(".rq-approve").click(); job.locator(".rq-approved").wait_for()
        assert job.locator(".rq-send").count() == 0 and job.locator(".rq-manual").count() == 1, "ohne Empfänger nur manuell"
        job.locator(".rq-to").fill("kein mail"); job.locator(".rq-mail-save").click()
        pg.wait_for_selector("#rq-msg.err")
        job = pg.locator(".rq-job").first
        job.locator(".rq-to").fill("jobs@alpha.example"); job.locator(".rq-mail-save").click()
        job.locator(".rq-send").wait_for(); assert job.locator(".rq-approved").count() == 1, "Empfänger ändert die Freigabe nicht"
        title = job.locator(".af-title").first.inner_text()
        job.locator(".rq-send").click()
        pg.wait_for_function("document.querySelectorAll('.rq-job').length === 1")
        assert len(smtp.messages) == 1 and smtp.parsed()["To"] == "jobs@alpha.example"
        assert next(smtp.parsed().iter_attachments()).get_content()[:5] == b"%PDF-"
        job = pg.locator(".rq-job").first
        job.locator(".rq-tailor").click(); job.locator(".rq-app").wait_for()
        job.locator(".rq-approve").click(); job.locator(".rq-manual").wait_for()
        job.locator(".rq-manual").click(); pg.wait_for_selector("#rq-nojobs")
        pg.click("#nb-tracker"); pg.wait_for_selector(".tr-col")
        sent = pg.locator('.tr-col[data-status="sent"]')
        assert sent.locator(".tr-card").count() == 2 and title in sent.inner_text(), sent.inner_text()
        assert "per E-Mail" in sent.inner_text() and "manuell" in sent.inner_text()
        assert "1 von 10 E-Mails" in pg.inner_text("#tr-week")
        sent.locator(".tr-card .tr-stage").first.select_option("interview")
        pg.wait_for_function("document.querySelectorAll('.tr-col[data-status=\"interview\"] .tr-card').length === 1")
        for w in (390, 820, 1024, 1440):
            pg.set_viewport_size({"width": w, "height": 900})
            if w <= 900: pg.evaluate("setView('edit')")
            assert no_hscroll(pg), f"horizontales Scrollen bei {w}px"
        assert not errs, errs; ctx.close()


@story("US-68", "Gleiche KI wie unter „KI & Import“ für die Automatik übernehmen")
def t68(b):
    with server() as (base, data):
        ctx, pg, errs = open_app(b, base)
        pg.wait_for_function("document.getElementById('ng-auto').style.display === ''")
        pg.click("#nb-autoset"); pg.wait_for_selector("#as-provider")
        assert pg.locator("#as-sameai").count() == 0, "ohne Key in „KI & Import“ kein Haken"
        pg.evaluate("AI.provider = 'gemini'; AI.key = 'AIza-test-gemini-1234'; AI.model = 'gemini-3.8-flash'; saveAiSettings()")
        pg.click("#nb-ai"); pg.click("#nb-autoset"); pg.wait_for_selector("#as-sameai")
        assert "Google Gemini" in pg.inner_text("label:has(#as-sameai)")
        pg.check("#as-sameai"); assert not pg.is_visible("#as-provider")
        pg.click("#as-save"); pg.wait_for_selector("#as-msg.ok")
        st = json.loads(http("GET", base + "/api/auto/settings")[2])
        assert st["settings"]["providers"]["verify"] == {"provider": "gemini", "model": "gemini-3.8-flash"}, st["settings"]["providers"]
        assert st["keys"].get("gemini") and st["keys"]["gemini"] != "AIza-test-gemini-1234", "Key gespeichert, nur maskiert sichtbar"
        pg.reload(); pg.wait_for_function("document.getElementById('ng-auto').style.display === ''")
        pg.evaluate("AI.provider = 'gemini'; AI.key = 'AIza-test-gemini-1234'")
        pg.click("#nb-autoset"); pg.wait_for_selector("#as-sameai")
        assert pg.is_checked("#as-sameai"), "Haken bleibt gespeichert"
        pg.uncheck("#as-sameai"); assert pg.is_visible("#as-provider")
        assert not errs, errs; ctx.close()


@story("US-69", "Weitere Jobbörsen: Adzuna (eigener Key), Arbeitnow, Such-Knöpfe für StepStone, LinkedIn, Indeed & Co.")
def t69(b):
    sys.path.insert(0, str(ROOT / "tests")); import test_auto as ta
    with ta.MockBA([], {}) as ba, server(env={**ba.env, "AUTO_EMBEDDER": "hash"}) as (base, data):
        ba.adzuna = [{"id": "4711", "title": "Werkstudent DevOps (m/w/d)", "company": {"display_name": "Delta GmbH"},
                      "location": {"display_name": "Hamburg"}, "redirect_url": "https://www.adzuna.de/land/ad/4711",
                      "created": time.strftime("%Y-%m-%dT08:00:00Z"), "description": "Python, Docker und Linux im DevOps-Team"}]
        ba.arbeitnow = [{"slug": "python-dev-hh", "title": "Python Developer", "company_name": "Epsilon", "location": "Hamburg",
                         "remote": False, "url": "https://www.arbeitnow.com/jobs/python-dev-hh", "tags": ["Python"],
                         "description": "<p>Backend mit Python</p>", "created_at": int(time.time())}]
        ctx, pg, errs = open_app(b, base)
        pg.wait_for_function("document.getElementById('ng-auto').style.display === ''")
        pg.click("#nb-autoset"); pg.wait_for_selector("#as-adzuna")
        assert pg.is_checked("#as-arbeitnow") and not pg.is_checked("#as-adzuna"), "Arbeitnow an, Adzuna aus (braucht Key)"
        pg.fill("#as-text", "Werkstudent DevOps, Python, Docker, Linux"); pg.fill("#as-keywords", "Python")
        pg.fill("#as-locations", "Hamburg"); pg.fill("#as-threshold", "0")
        pg.check("#as-adzuna"); pg.fill("#as-adz-id", "adzid1"); pg.fill("#as-adz-key", "adz-key-123456")
        pg.click("#as-save"); pg.wait_for_selector("#as-msg.ok")
        assert "gespeichert" in pg.get_attribute("#as-adz-key", "placeholder")
        assert "adz-key-123456" not in http("GET", base + "/api/auto/settings")[2].decode()
        pg.click("#nb-feed"); pg.wait_for_selector("#af-search"); pg.click("#af-search")
        pg.wait_for_function("document.querySelectorAll('#af-list .af-item').length === 2", timeout=20000)
        txt = pg.inner_text("#af-list")
        assert "Adzuna" in txt and "Arbeitnow" in txt and "Delta GmbH" in txt, txt
        pg.click("#af-links summary")
        assert pg.locator("#af-links .af-board").count() == 5
        pg.fill("#af-linkq", "Werkstudent Informatik")
        hrefs = pg.eval_on_selector_all("#af-links .af-board", "els => els.map(a => a.href)")
        assert hrefs[0].startswith("https://www.stepstone.de/jobs/werkstudent-informatik/in-hamburg"), hrefs[0]
        assert "keywords=Werkstudent%20Informatik&location=Hamburg" in hrefs[1] and "de.indeed.com/jobs?q=Werkstudent%20Informatik&l=Hamburg" in hrefs[2], hrefs
        assert hrefs[4] == "https://www.stellenwerk.de/hamburg"
        assert all(pg.get_attribute(f"#af-links .af-board >> nth={i}", "rel") == "noopener noreferrer" for i in range(5))
        for w in (390, 820, 1024, 1440):
            pg.set_viewport_size({"width": w, "height": 900})
            if w <= 900: pg.evaluate("setView('edit')")
            assert no_hscroll(pg), f"horizontales Scrollen bei {w}px"
        assert not errs, errs; ctx.close()


@story("US-70", "Art der Stelle: nur Werkstudentenstellen im Feed, Vollzeit wird aussortiert (auch nachträglich)")
def t70(b):
    sys.path.insert(0, str(ROOT / "tests")); import test_auto as ta
    today = time.strftime("%Y-%m-%d")
    offers = [{"referenznummer": "10001-1", "stellenangebotsTitel": "Python-Entwickler (m/w/d)", "firma": "Alpha GmbH",
               "arbeitszeitVollzeit": True, "stellenlokationen": [{"adresse": {"ort": "Hamburg"}}], "veroeffentlichungszeitraum": {"von": today}},
              {"referenznummer": "10001-2", "stellenangebotsTitel": "Werkstudent Python (m/w/d)", "firma": "Beta AG",
               "arbeitszeitVollzeit": True, "stellenlokationen": [{"adresse": {"ort": "Hamburg"}}], "veroeffentlichungszeitraum": {"von": today}}]
    details = {"10001-1": {"stellenangebotsBeschreibung": "Python und Docker in Vollzeit"},
               "10001-2": {"stellenangebotsBeschreibung": "Python, 20 Stunden pro Woche neben dem Studium"}}
    with ta.MockBA(offers, details) as ba, server(env={**ba.env, "AUTO_EMBEDDER": "hash"}) as (base, data):
        ctx, pg, errs = open_app(b, base)
        pg.wait_for_function("document.getElementById('ng-auto').style.display === ''")
        pg.click("#nb-autoset"); pg.wait_for_selector("#as-emp")
        pg.fill("#as-text", "Werkstudent Python"); pg.fill("#as-keywords", "Python"); pg.fill("#as-locations", "Hamburg")
        pg.fill("#as-threshold", "0"); pg.uncheck("#as-arbeitnow")
        pg.click("#as-save"); pg.wait_for_selector("#as-msg.ok")
        pg.click("#nb-feed"); pg.click("#af-search")
        pg.wait_for_function("document.querySelectorAll('#af-list .af-item').length === 2", timeout=20000)
        pg.click("#nb-autoset"); pg.wait_for_selector("#as-emp")
        assert pg.inner_text("#as-emp-sum") == "Egal (alle Arten)"
        assert not pg.locator("#as-offer").count(), "nur noch ein Feld für die Art der Stelle"
        pg.click("#as-emp-sum"); pg.check('.as-emp[value="werkstudent"]')
        assert pg.inner_text("#as-emp-sum") == "Werkstudent"
        pg.click("#as-text"); assert not pg.is_visible('.as-emp[value="werkstudent"]'), "Klick daneben schließt das Menü"
        pg.click("#as-save"); pg.wait_for_selector("#as-msg.ok")
        assert "1 gefundene Stelle wegen Art der Stelle aussortiert" in pg.inner_text("#as-msg"), pg.inner_text("#as-msg")
        pg.click("#nb-feed"); pg.wait_for_function("document.querySelectorAll('#af-list .af-item').length === 1")
        assert "Werkstudent Python" in pg.inner_text("#af-list")
        pg.select_option("#af-filter", "filtered"); pg.wait_for_selector("#af-list")
        assert "Aussortiert: Anstellungsart: Vollzeit" in pg.inner_text("#af-list"), pg.inner_text("#af-list")
        q = [r["path"] for r in ba.requests if r["path"].startswith("/pc/v6/jobs?")]
        assert not any("arbeitszeit" in x for x in q), "erste Suche ohne Anstellungsart"
        runs_before = json.loads(http("GET", base + "/api/auto/runs/latest")[2])["run"]["id"]
        pg.select_option("#af-filter", "active"); pg.click("#af-search")
        for _ in range(200):                                    # auf das Ende des zweiten Suchlaufs warten (nicht den alten Text)
            r = json.loads(http("GET", base + "/api/auto/runs/latest")[2])["run"]
            if r["id"] != runs_before and r["status"] != "running": break
            time.sleep(0.1)
        pg.wait_for_function("(() => { const b = document.getElementById('af-search'); return b && !b.disabled && document.getElementById('af-list'); })()", timeout=20000)
        q = [r["path"] for r in ba.requests if r["path"].startswith("/pc/v6/jobs?")]
        assert any("was=Werkstudent" in x for x in q) and any("arbeitszeit=tz" in x for x in q), q
        assert "Werkstudent Python" in pg.inner_text("#af-list") and "Python-Entwickler" not in pg.inner_text("#af-list")
        pg.click("#nb-autoset"); pg.wait_for_selector("#as-emp")
        assert pg.is_checked('.as-emp[value="werkstudent"]')
        pg.click("#as-emp-sum"); pg.uncheck('.as-emp[value="werkstudent"]'); pg.click("#as-save"); pg.wait_for_selector("#as-msg.ok")
        assert "1 Stelle wieder im Feed" in pg.inner_text("#as-msg"), pg.inner_text("#as-msg")
        assert not errs, errs; ctx.close()


@story("US-71", "Übersicht: Funnel, Kosten, Zeitplan und Prüflauf (mit KI-Zusammenfassung)")
def t71(b):
    sys.path.insert(0, str(ROOT / "tests")); import test_auto as ta
    J = {"Content-Type": "application/json"}
    offers = [{**o, "veroeffentlichungszeitraum": {"von": time.strftime("%Y-%m-%d")}} for o in ta.BA_OFFERS]    # sonst nach 14 Tagen als zu alt gefiltert
    with ta.MockBA(offers, ta.BA_DETAILS) as ba, ta.MockGemini() as g, \
            server(env={**ba.env, "AUTO_EMBEDDER": "hash", "GEMINI_BASE_URL": g.url}) as (base, data):
        http("PUT", base + "/api/auto/keys", json.dumps({"gemini": "AIza-test-gemini-1234"}).encode(), J)
        prov = {"audit": {"provider": "gemini", "model": "gemini-3.8-flash"}}
        assert http("PUT", base + "/api/auto/settings", json.dumps({"providers": prov}).encode(), J)[0] == 200
        ctx, pg, errs = open_app(b, base)
        pg.wait_for_function("document.getElementById('ng-auto').style.display === ''")
        pg.click("#nb-dash"); pg.wait_for_selector("#db-funnel")
        assert pg.locator("#db-funnel .db-row").count() == 8
        assert pg.inner_text('.db-row[data-key="found"] .db-n') == "0"
        assert "noch keine" in pg.inner_text("#db-schedule")
        pg.click("#db-audit-run"); pg.wait_for_selector('.db-find[data-kind="no_run"]')
        assert "Noch keine Suche gelaufen" in pg.inner_text("#db-audit")
        assert not g.requests, "ohne KI-Knopf kein KI-Aufruf"
        pg.click("#db-audit-ai"); pg.wait_for_selector("#db-summary")
        assert pg.inner_text("#db-summary") == "Versandfehler prüfen, dann nachfassen.", pg.inner_text("#db-summary")
        assert len(g.requests) == 1 and "no_run" in g.requests[0]["body"]["contents"][0]["parts"][-1]["text"]
        pg.click("#nb-autoset"); pg.wait_for_selector("#as-schedule")
        assert pg.input_value("#as-schedule") == "24"
        pg.fill("#as-text", "Python-Entwickler"); pg.fill("#as-keywords", "Python"); pg.fill("#as-locations", "Hamburg")
        pg.fill("#as-threshold", "0"); pg.uncheck("#as-arbeitnow")
        pg.select_option("#as-schedule", "6"); pg.click("#as-save"); pg.wait_for_selector("#as-msg.ok")
        assert json.loads(http("GET", base + "/api/auto/settings")[2])["settings"]["schedule_hours"] == 6
        pg.click("#nb-feed"); pg.click("#af-search")
        pg.wait_for_function("document.querySelectorAll('#af-list .af-item').length > 0", timeout=20000)
        for _ in range(100):                                    # Prüflauf läuft nach der Suche im Hintergrund
            if (json.loads(http("GET", base + "/api/auto/dashboard")[2])["audit"] or {}).get("summary") is None: break
            time.sleep(0.1)
        pg.click("#nb-dash"); pg.wait_for_selector("#db-funnel")
        assert int(pg.inner_text('.db-row[data-key="found"] .db-n')) > 0
        assert "alle 6 Stunden" in pg.inner_text("#db-next"), pg.inner_text("#db-next")
        assert "noch keine" not in pg.inner_text("#db-schedule")
        assert not pg.locator('.db-find[data-kind="no_run"]').count(), "Prüflauf nach der Suche aktualisiert"
        assert "Gesamt" in pg.inner_text("#db-costs")
        pg.set_viewport_size({"width": 390, "height": 800}); pg.evaluate("setView('edit')")
        assert no_hscroll(pg), "horizontales Scrollen auf dem Handy"
        assert not errs, errs; ctx.close()


@story("US-72", "Test-Postfach: Bewerbungen gefahrlos proben, alle E-Mails landen in Mailpit statt beim Empfänger")
def t72(b):
    sys.path.insert(0, str(ROOT / "tests")); import test_auto as ta
    with ta.MockBA(ta.BA_OFFERS, ta.BA_DETAILS) as ba, ta.MockGemini() as gem, ta.MockSMTP() as inbox, \
            server(env={**ba.env, "AUTO_EMBEDDER": "hash", "GEMINI_BASE_URL": gem.url}) as (base, data):
        H = {"Content-Type": "application/json"}
        full = json.loads((ROOT / "tests/fixtures/beispiel-lebenslauf.json").read_text(encoding="utf-8"))
        full.update({k: v for k, v in ta.CV.items() if k not in ("personal", "hobbies")})
        http("PUT", base + "/api/cv", json.dumps(full).encode(), H)
        http("PUT", base + "/api/auto/keys", json.dumps({"gemini": "AIza-test-gemini-1234"}).encode(), H)
        prov = {st: {"provider": "gemini", "model": "gemini-3.8-flash"} for st in ("search", "verify", "extract", "gaps", "tailor", "letter", "audit")}
        http("PUT", base + "/api/auto/settings", json.dumps({"profile": {**ta.PROFILE, "max_age_days": 100}, "relevance_threshold": 0.1, "providers": prov}).encode(), H)
        http("POST", base + "/api/auto/search", b"{}", H)
        for _ in range(100):
            if len(json.loads(http("GET", base + "/api/auto/review")[2])["jobs"]) == 2: break
            time.sleep(0.1)
        ctx, pg, errs = open_app(b, base)
        dialogs = []
        pg.on("dialog", lambda d: (dialogs.append(d.message), d.accept()))
        pg.wait_for_function("document.getElementById('ng-auto').style.display === ''")
        pg.click("#nb-mail"); pg.wait_for_selector("#as-test-on")
        assert not pg.is_checked("#as-test-on") and pg.is_disabled("#mail-test"), "Test-Modus standardmäßig aus"
        assert pg.input_value("#as-test-host") == "mailpit" and pg.input_value("#as-test-port") == "1025"
        assert pg.get_attribute("#as-test .tm-open", "href") == "http://localhost:8025"
        pg.check("#as-test-on"); pg.fill("#as-test-host", "127.0.0.1"); pg.fill("#as-test-port", str(inbox.port))
        pg.fill("#as-test-web", "http://localhost:18025")
        pg.click("#mail-save"); pg.wait_for_selector("#mail-msg.ok")
        assert pg.locator(".tm-banner").count() == 1 and pg.is_enabled("#mail-test")
        pg.click("#mail-test"); pg.wait_for_selector("#mail-msg.ok .tm-open")
        assert pg.get_attribute("#mail-msg .tm-open", "href") == "http://localhost:18025"
        assert pg.get_attribute("#mail-msg .tm-open", "target") == "_blank"
        assert len(inbox.messages) == 1 and inbox.parsed()["X-Lebenslauf-Test"] == "1"
        assert next(inbox.parsed().iter_attachments()).get_content()[:5] == b"%PDF-"
        pg.click("#nb-review"); pg.wait_for_selector(".rq-job .rq-tailor")
        assert pg.locator(".tm-banner").count() == 1, "Hinweis auch in der Review-Queue"
        job = pg.locator(".rq-job").first
        job.locator(".rq-tailor").click(); job.locator(".rq-app").wait_for()
        job.locator(".rq-approve").click(); job.locator(".rq-approved").wait_for()
        assert "Test-Postfach" in job.locator(".rq-send").inner_text(), "im Test-Modus auch ohne Empfänger probieren"
        job.locator(".rq-to").fill("jobs@alpha.example"); job.locator(".rq-send").click()
        pg.wait_for_selector("#rq-msg.ok .tm-open")
        assert "jobs@alpha.example" in pg.inner_text("#rq-msg") and not dialogs, "keine Rückfrage, geht ja nirgends hin"
        m = inbox.parsed()
        assert len(inbox.messages) == 2 and m["To"] == "jobs@alpha.example" and m["Subject"].startswith("Bewerbung als ")
        assert pg.locator(".rq-job").count() == 2 and pg.locator(".rq-approved").count() == 1, "Bewerbung bleibt freigegeben"
        pg.click("#nb-tracker"); pg.wait_for_selector(".tr-col")
        assert pg.locator(".tm-banner").count() == 1 and "0 von 10 E-Mails" in pg.inner_text("#tr-week"), "Proben zählen nicht"
        assert pg.locator('.tr-col[data-status="sent"] .tr-card').count() == 0
        pg.click("#nb-mail"); pg.wait_for_selector("#as-test-on")
        pg.uncheck("#as-test-on"); pg.click("#mail-save"); pg.wait_for_selector("#mail-msg.ok")
        assert pg.locator(".tm-banner").count() == 0
        # Bewerbungs-PDF bevorzugt 1 Seite: einpassen nur bis zur lesbaren Mindestgröße, sonst 2 Seiten
        import io, pypdf
        pages = lambda cv, q="": len(pypdf.PdfReader(io.BytesIO(http("POST", base + "/api/pdf" + q, json.dumps(cv).encode(), H)[2])).pages)
        fx = json.loads((ROOT / "tests/fixtures/beispiel-lebenslauf.json").read_text(encoding="utf-8"))
        assert (pages(fx), pages(fx, "?fit=1")) == (2, 1), "knapp zu lang: wird eingepasst"
        huge = {**fx, "projects": fx["projects"] * 2}
        assert pages(huge, "?fit=1") == 2, "viel zu lang: nicht unter die Mindestgröße verkleinern"
        for w in (390, 820, 1024, 1440):
            pg.set_viewport_size({"width": w, "height": 900})
            if w <= 900: pg.evaluate("setView('edit')")
            assert no_hscroll(pg), f"horizontales Scrollen bei {w}px"
        assert not errs, errs; ctx.close()


# ───────── Gesamtprüfung Dezember 2026 ─────────
@story("US-73", "Kein Datenverlust beim Sync: offline geändert, zwei Geräte, Neuladen direkt nach dem Tippen")
def t73(b):
    name = lambda base: json.loads(http("GET", base + "/api/cv")[2])["personal"]["name"]
    with server() as (base, _):
        put_cv(base, SEED_CV)
        ctx, pg, errs = open_app(b, base); pg.wait_for_selector(".cvh-name")
        pg.route("**/api/cv", lambda r: r.abort() if r.request.method == "PUT" else r.continue_())          # Server weg
        pg.fill("#pf-name", "Offline Geändert"); pg.click(".save-btn")
        pg.wait_for_function("document.getElementById('sync-state').classList.contains('bad')")
        assert "nur in diesem Browser" in pg.inner_text(".toast")
        pg.set_viewport_size({"width": 1100, "height": 900}); assert pg.is_visible("#sync-state"), "Fehler ist auch auf kleinen Bildschirmen sichtbar"
        assert name(base) == "Max Mustermann"
        pg.unroute("**/api/cv"); pg.reload(wait_until="domcontentloaded")
        poll(lambda: name(base) == "Offline Geändert"); assert "Offline Geändert" in txt(pg), "lokale Änderung gewinnt"
        pg.fill("#pf-name", "Schnell Getippt"); pg.reload(wait_until="domcontentloaded")                    # ohne Speichern, ohne Pause
        pg.wait_for_function("document.querySelector('.cvh-name') && document.querySelector('.cvh-name').textContent === 'Schnell Getippt'")
        poll(lambda: name(base) == "Schnell Getippt"); assert pg.locator("#sync-conflict").count() == 0, "eigener Stand ist kein Konflikt"
        # zwei Geräte ändern gleichzeitig: niemand wird still überschrieben
        pg.wait_for_function("!SYNC.dirty")
        other = json.loads(http("GET", base + "/api/cv")[2]); other["personal"]["name"] = "Anderes Gerät"; put_cv(base, other)
        pg.fill("#pf-title", "Mein Titel"); pg.click(".save-btn"); pg.wait_for_selector("#sync-conflict")
        assert name(base) == "Anderes Gerät"
        pg.click("#sync-theirs"); assert pg.inner_text(".cvh-name") == "Anderes Gerät" and "Mein Titel" not in txt(pg)
        pg.click(".toast button"); assert "Mein Titel" in txt(pg), "Entscheidung lässt sich zurücknehmen"
        poll(lambda: name(base) == "Schnell Getippt")
        pg.wait_for_function("!SYNC.dirty")
        put_cv(base, other); pg.fill("#pf-title", "Noch ein Titel"); pg.click(".save-btn"); pg.click("#sync-mine")
        poll(lambda: json.loads(http("GET", base + "/api/cv")[2])["personal"]["title"] == "Noch ein Titel")
        assert not errs, errs; ctx.close()


@story("US-74", "Eingaben gehen nicht verloren: sofort übernehmen, offene Formulare, Löschen, Reihenfolge")
def t74(b):
    with server() as (base, _):
        ctx, pg, errs = open_app(b, base)
        pg.fill("#pf-email", "a@example.com"); pg.wait_for_function("document.getElementById('cv-page').textContent.includes('a@example.com')")
        assert pg.evaluate("document.activeElement.id") == "pf-email", "Tippen wird nicht unterbrochen"
        pg.click("#nb-experience"); pg.click("text=Stelle hinzufügen")
        assert pg.evaluate("document.activeElement.id") == "ef-jobtitle"
        pg.click(".inline-editor .add-btn"); assert "mindestens ein Feld" in pg.inner_text(".toast") and pg.evaluate("CV.experience.length") == 0
        pg.fill("#ef-jobtitle", "Alt"); pg.fill("#ef-start", "01/2019"); pg.fill("#ef-end", "12/2020"); pg.click("#nb-skills")          # einfach weggeklickt
        assert "Alt" in txt(pg), "offenes Formular wird gesichert"
        add_entry(pg, "#nb-experience", "Stelle hinzufügen", {"jobtitle": "Neu", "start": "01/2021", "end": "aktuell"})
        assert pg.evaluate("CV.experience.map(e => e.jobtitle)") == ["Neu", "Alt"], "neueste zuerst"
        pg.locator('.entry-card [aria-label="Nach unten"]').first.click()
        assert pg.evaluate("CV.experience.map(e => e.jobtitle)") == ["Alt", "Neu"]
        pg.evaluate("startEdit('experience', 1)"); pg.fill("#ef-company", "Getippt GmbH")
        pg.locator(".entry-card .icon-btn.danger").first.click(); assert pg.input_value("#ef-company") == "Getippt GmbH"
        pg.wait_for_function("pendingDelete === null", timeout=6000); assert pg.input_value("#ef-company") == "Getippt GmbH", "Timer löscht keine Eingabe"
        pg.locator(".entry-card .icon-btn.danger").first.click(); pg.locator(".entry-card .icon-btn.danger").first.click()
        assert pg.input_value("#ef-company") == "Getippt GmbH"; pg.press("#ef-company", "Enter")
        assert pg.evaluate("CV.experience.map(e => [e.jobtitle, e.company])") == [["Neu", "Getippt GmbH"]], "richtiger Eintrag trotz Löschen davor"
        add_entry(pg, "#nb-references", "Referenz hinzufügen", {"name": "Erika Beispiel"})
        assert "Erika Beispiel" in txt(pg), "Abschnitt wird mit dem ersten Eintrag sichtbar"
        add_entry(pg, "#nb-certifications", "Zertifikat hinzufügen", {"name": "AWS", "url": "https://cert.example/1"}); assert "cert.example/1" in txt(pg)
        pg.click("#nb-skills"); pg.fill("#sk-name", "Python"); pg.press("#sk-name", "Enter"); pg.fill("#sk-name", "python"); pg.press("#sk-name", "Enter")
        assert pg.evaluate("CV.skills.length") == 1 and "schon in deiner Liste" in pg.inner_text(".toast")
        pg.click("#reset-btn"); pg.click("#reset-btn"); assert pg.evaluate("isBlankCV(CV)")
        pg.click(".toast button"); assert "Getippt GmbH" in txt(pg), "Zurücksetzen lässt sich rückgängig machen"
        assert not errs, errs; ctx.close()


@story("US-75", "Dateien von außen: kein eingeschleuster Code, kaputte Daten zerstören nichts")
def t75(b):
    bad = {"personal": {"name": "Eva", "email": 5, "photo": "x\" onerror=\"window.pwned=1"}, "summary": "Nur Text", "skills": [None, "x", {"name": "Go", "level": 99}, {"name": "SQL", "level": "2"}],
           "experience": [{"jobtitle": "<img src=x onerror=window.pwned=1>", "desc": None}, 7], "languages": {"a": 1}, "hobbies": None,
           "design": {"accent": "red\"><script>window.pwned=1</script>", "font": "x';}", "scale": "abc", "sectionSizes": {"summary": "1em;x"}, "margins": {"top": "<b>"}},
           "job": {"title": "T", "url": "javascript:window.pwned=1", "requirements": [{"term": "Go", "category": "\"><img src=x onerror=window.pwned=1>"}, None], "tips": "x"}}
    d = Path(tempfile.mkdtemp()); (d / "bad.json").write_text(json.dumps(bad)); (d / "kaputt.json").write_text('{"personal": ')
    with server() as (base, _):
        ctx, pg, errs = open_app(b, base)
        pg.set_input_files("#file-input", str(d / "bad.json")); pg.wait_for_function("document.querySelector('.cvh-name') && document.querySelector('.cvh-name').textContent === 'Eva'")
        for n in ("personal", "experience", "skills", "languages", "hobbies", "design", "sections", "job"): pg.click(f"#nb-{n}")
        pg.evaluate("showATS()"); pg.wait_for_timeout(200)
        assert pg.evaluate("window.pwned") is None and pg.locator("#cv-page img").count() == 0
        cv = pg.evaluate("CV")
        assert cv["skills"] == [{"name": "Go", "level": 5}, {"name": "SQL", "level": 2}] and cv["summary"]["text"] == "Nur Text" and cv["personal"]["email"] == "5"
        assert (cv["design"]["accent"], cv["design"]["font"], cv["design"]["scale"], cv["job"]["url"]) == ("#1a1a1a", "Roboto", 100, "")
        pg.keyboard.press("Escape"); pg.set_input_files("#file-input", str(d / "kaputt.json")); pg.wait_for_selector(".toast >> text=keine gültige")
        assert pg.inner_text(".cvh-name") == "Eva"
        assert pg.evaluate("c => JSON.stringify(normalizeCV(normalizeCV(c))) === JSON.stringify(normalizeCV(c))", SEED_CV)
        assert not errs, errs; ctx.close()
        ctx, pg, errs = open_app(b, base, init_script="localStorage.setItem('cv-builder-v2', '{\"personal\":{\"name\":\"Lokal\"},\"skills\":5,\"design\":null}')")     # alter/beschädigter Browser-Speicher
        assert pg.locator("#ed-body input").count() > 3 and not errs, errs; ctx.close()


@story("US-76", "Review-Queue: Freigeben nimmt Getipptes mit, Verwerfen rückgängig, Ausfälle ohne Anfrageflut")
def t76(b):
    sys.path.insert(0, str(ROOT / "tests")); import test_auto as ta
    with ta.MockBA(ta.BA_OFFERS, ta.BA_DETAILS) as ba, ta.MockGemini() as gem, \
            server(env={**ba.env, "AUTO_EMBEDDER": "hash", "GEMINI_BASE_URL": gem.url}) as (base, data):
        H = {"Content-Type": "application/json"}
        put_cv(base, {**SEED_CV, **{k: v for k, v in ta.CV.items() if k not in ("personal", "hobbies")}})
        http("PUT", base + "/api/auto/keys", json.dumps({"gemini": "AIza-test-gemini-1234"}).encode(), H)
        prov = {st: {"provider": "gemini", "model": "gemini-3.8-flash"} for st in ("search", "verify", "extract", "gaps", "tailor", "letter", "audit")}
        http("PUT", base + "/api/auto/settings", json.dumps({"profile": {**ta.PROFILE, "max_age_days": 100}, "relevance_threshold": 0.1, "providers": prov}).encode(), H)
        http("POST", base + "/api/auto/search", b"{}", H)
        review = lambda: json.loads(http("GET", base + "/api/auto/review")[2])["jobs"]
        poll(lambda: len(review()) == 2, 15)
        ctx, pg, errs = open_app(b, base); answers = []
        pg.on("dialog", lambda d: d.accept() if answers and answers.pop() else d.dismiss())
        pg.wait_for_function("document.getElementById('ng-auto').style.display === ''")
        pg.click("#nb-review"); pg.wait_for_selector(".rq-job .rq-tailor"); job = pg.locator(".rq-job").first
        job.locator(".rq-tailor").click(); job.locator(".rq-letter").click(); job.locator(".rq-letter-text").wait_for()
        mine = "Sehr geehrte Damen und Herren,\n\nselbst geschrieben."
        job.locator(".rq-letter-text").fill(mine); job.locator(".rq-to").fill("jobs@alpha.example")
        n = len(gem.requests); job.locator(".rq-letter").click(); assert len(gem.requests) == n, "Neu schreiben fragt vorher"
        pg.evaluate("autoRerender('review')"); assert job.locator(".rq-letter-text").input_value() == mine
        pg.click("#nb-dash"); pg.click("#nb-review"); job.locator(".rq-letter-text").wait_for()
        assert job.locator(".rq-letter-text").input_value() == mine, "Entwurf überlebt den Wechsel der Ansicht"
        job.locator(".rq-approve").click(); job.locator(".rq-approved").wait_for()
        app = next(j for j in review() if j["application"])["application"]
        assert (app["status"], app["coverLetter"], app["recipient"]) == ("approved", mine, "jobs@alpha.example"), app
        title = pg.locator(".rq-job").last.locator(".af-title").first.inner_text()
        pg.locator(".rq-job").last.locator(".rq-archive").click(); pg.wait_for_function("document.querySelectorAll('.rq-job').length === 1")
        pg.click(".toast button"); pg.wait_for_function("document.querySelectorAll('.rq-job').length === 2"); assert title in pg.inner_text("#rq-list")
        pg.fill("#rq-skill-name", "SAP"); pg.press("#rq-skill-name", "Enter"); pg.locator(".rq-skill", has_text="SAP").wait_for()
        assert pg.input_value("#rq-skill-name") == ""
        pg.locator(".rq-skill", has_text="SAP").locator(".rq-del").click(); pg.locator(".rq-skill", has_text="SAP").wait_for(state="detached")
        pg.click(".toast button"); pg.locator(".rq-skill", has_text="SAP").wait_for()
        # Server fällt aus: eine Meldung mit Knopf statt Endlosschleife
        hits = []
        pg.route("**/api/auto/settings", lambda r: (hits.append(1), r.abort()))
        pg.evaluate("AUTO.settings = null"); pg.click("#nb-autoset"); pg.wait_for_selector("#as-loaderr"); pg.wait_for_timeout(400)
        assert len(hits) == 1 and "nicht erreichbar" in pg.inner_text("#as-loaderr"), hits
        pg.unroute("**/api/auto/settings"); pg.click("#as-retry"); pg.wait_for_selector("#as-text")
        pg.fill("#as-text", "Nur unten gespeichert"); pg.click(".editor-footer .save-btn"); pg.wait_for_selector("#as-msg.ok")
        assert json.loads(http("GET", base + "/api/auto/settings")[2])["settings"]["profile"]["text"] == "Nur unten gespeichert"
        assert pg.evaluate("['dash','feed','review','tracker','job','design','sections'].every(k => { nav(k); return document.querySelector('.editor-footer').hidden; })")
        assert not errs, errs; ctx.close()


@story("US-77", "Stellenanalyse ohne KI: Python und Browser erkennen dasselbe, auch bei Verneinung, Niveau und Überschriften")
def t77(b):
    ads = ["Ihr Profil:\n- Python und Docker\n- SAP ist kein Muss\n- Deutsch C1 und Englisch B2\nWünschenswert:\n- Kubernetes\nWir bieten:\n- Java-Schulungen",
           "Anforderungen\n• Keine SAP-Kenntnisse nötig; Linux zwingend erforderlich\n• Sehr gute Deutsch- und Englischkenntnisse\n• Docker von Vorteil",
           "What you bring\n* TypeScript (must have)\n* AWS is not required\nNice to have:\n* Go\nthe rest is up to you",
           "Aufgaben:\nEntwicklung mit C++ und C#\nQualifikation:\nabgeschlossenes Studium der Informatik\nFließend Deutsch"]
    with server() as (base, _):
        ctx, pg, errs = open_app(b, base)
        for ad in ads:
            out = subprocess.run([sys.executable, "-c", "import sys, json; sys.path.insert(0, %r); import jobs; t = jobs._clean_text(sys.stdin.read()); print(json.dumps(jobs.analyze_simple(t, {})))" % str(ROOT)],
                                 input=ad, capture_output=True, text=True, encoding="utf-8", env={**os.environ, "PYTHONIOENCODING": "utf-8"})
            assert out.returncode == 0, out.stderr[-300:]
            key = lambda d: [(r["term"], r["importance"], r["category"], r.get("level")) for r in d["requirements"]]
            py, js = key(json.loads(out.stdout)), key(pg.evaluate("t => analyzeSimple(cleanText(t), {})", ad))
            assert py == js and py, f"{ad[:40]}: {py} / {js}"
            assert not any(t in ("SAP", "AWS") and imp == "must" for t, imp, *_ in py), py
        assert not errs, errs; ctx.close()


@story("US-78", "Seitenzahl stimmt mit dem PDF überein, Bedienung per Tastatur")
def t78(b):
    import io, pypdf
    with server() as (base, _):
        ctx, pg, errs = open_app(b, base)
        for n, lines in ((3, 14), (5, 9), (7, 7)):                       # Einträge, die nicht zerteilt werden, brauchen mehr Platz
            cv = {**SEED_CV, "experience": [dict(jobtitle=f"Stelle {i}", company="X", start="01/2020", end="02/2021", desc="\n".join(["- Aufgabe im Betrieb"] * lines)) for i in range(n)]}
            shown = pg.evaluate("c => { CV = normalizeCV(c); renderCV(); return pageCount(); }", cv)
            pdf = http("POST", base + "/api/pdf", json.dumps(cv).encode(), {"Content-Type": "application/json"})[2]
            assert shown == len(pypdf.PdfReader(io.BytesIO(pdf)).pages) == pg.locator(".pg-guide").count() + 1, (n, shown)
        pg.focus(".ats-btn"); pg.keyboard.press("Enter")
        assert pg.evaluate("document.activeElement.getAttribute('role')") == "dialog"
        pg.keyboard.press("Shift+Tab"); assert pg.evaluate("document.activeElement.className") == "modal-close"
        pg.keyboard.press("Tab"); assert pg.evaluate("document.querySelector('.modal-box').contains(document.activeElement)"), "Fokus bleibt im Dialog"
        pg.keyboard.press("Escape"); assert not pg.is_visible("#ats-modal") and "ats-btn" in pg.evaluate("document.activeElement.className")
        pg.click("#nb-sections"); t = pg.locator(".tog").nth(1); assert t.get_attribute("aria-checked") == "true"
        t.focus(); pg.keyboard.press("Space"); assert t.get_attribute("aria-checked") == "false" and "Stelle 1" not in txt(pg)
        assert pg.evaluate("document.activeElement.classList.contains('tog')"), "Fokus bleibt nach dem Umschalten"
        pg.click("#nb-personal"); assert pg.get_by_label("Vollständiger Name").count() == 1 and pg.get_attribute("#nb-personal", "aria-current") == "page"
        before = pg.evaluate("JSON.stringify(CV.design)")
        pg.evaluate("CV.sections.experience = true; CV.experience = CV.experience.concat(CV.experience); nav('design'); fitOnePage()")
        assert "nicht auf 1 Seite" in pg.inner_text("#fit-msg") and pg.evaluate("JSON.stringify(CV.design)") == before, "Misslungenes Einpassen ändert nichts"
        assert not errs, errs; ctx.close()


@story("US-79", "Abschnitte frei anordnen: Pfeile, Ziehen (Maus und Touch), PDF, Rückgängig, alte Lebensläufe")
def t79(b):
    heads = "[...document.querySelectorAll('#cv-page .cvs-t')].map(e => e.textContent)"
    default = ["Profil", "Berufserfahrung", "Bildungsweg", "Fähigkeiten", "Sprachen", "Projekte", "Zertifikate", "Interessen"]

    def full_cv():
        c = copy.deepcopy(SEED_CV)
        c["summary"]["text"] = "Kurzes Profil."; c["hobbies"]["text"] = "Lesen"
        c["certifications"] = c["certifications"] or [{"name": "Testzertifikat", "org": "Test", "date": "2025"}]
        c["sections"] = {k: k != "references" for k in c["sections"]}
        return c

    def pdf(base, c):
        return http("POST", base + "/api/pdf", json.dumps(c).encode(), {"Content-Type": "application/json"})[2]

    def grip(pg, key):
        g = pg.locator(f'.so-card[data-key="{key}"] .so-grip'); g.scroll_into_view_if_needed(); bb = g.bounding_box()
        return bb["x"] + bb["width"] / 2, bb["y"] + bb["height"] / 2

    with server() as (base, _):
        cv = full_cv(); assert "sectionOrder" not in cv["design"]
        put_cv(base, cv)
        ctx, pg, errs = open_app(b, base); pg.wait_for_selector(".cvh-name")
        assert pg.evaluate(heads) == default, "alter Lebenslauf bleibt unverändert"
        pg.click("#nb-sections")
        assert pg.locator("#so-reset").count() == 0
        assert pg.locator('.so-card[data-key="summary"] .so-move[data-dir="-1"]').is_disabled()
        pg.click('.so-card[data-key="education"] .so-move[data-dir="1"]')                      # Ausbildung nach Fähigkeiten
        moved = ["Profil", "Berufserfahrung", "Fähigkeiten", "Bildungsweg"] + default[4:]
        assert pg.evaluate(heads) == moved, pg.evaluate(heads)
        assert pg.evaluate("document.activeElement.closest('.so-card')?.dataset.key") == "education", "Fokus bleibt am Abschnitt"
        pdf_file = Path(tempfile.mkdtemp()) / "cv.pdf"; pdf_file.write_bytes(pdf(base, pg.evaluate("CV")))
        text = subprocess.run(["pdftotext", "-layout", str(pdf_file), "-"], capture_output=True, text=True).stdout.upper()
        assert 0 < text.index("FÄHIGKEITEN") < text.index("BILDUNGSWEG") < text.index("SPRACHEN"), "PDF übernimmt die Reihenfolge"
        pg.evaluate("undo()"); assert pg.evaluate(heads) == default
        pg.evaluate("redo()"); assert pg.evaluate(heads) == moved
        pg.wait_for_timeout(1200)                                                                # Sync abwarten
        pg.reload(); pg.wait_for_selector(".cvh-name"); assert pg.evaluate(heads) == moved, "nach Neuladen erhalten"

        pg.click("#nb-sections")                                                                 # Ziehen mit der Maus, mit Scrollen am Rand
        x, y = grip(pg, "summary"); bottom = pg.evaluate("document.getElementById('ed-body').getBoundingClientRect().bottom")
        pg.mouse.move(x, y); pg.mouse.down(); pg.mouse.move(x, y + 40, steps=3); pg.mouse.move(x, bottom - 5, steps=8)
        pg.wait_for_function("document.querySelector('#so-list').lastElementChild.dataset.key === 'summary'", timeout=8000)
        pg.mouse.up()
        assert pg.evaluate(heads)[-1] == "Profil" and pg.locator(".so-card.dragging").count() == 0
        pg.click("#so-reset"); assert pg.evaluate(heads) == default and pg.locator("#so-reset").count() == 0

        pg.evaluate("CV.design.sectionOrder = ['skills', 'quatsch', 'skills']; renderCV()")      # kaputte Angaben: nichts doppelt, nichts fehlt
        assert pg.evaluate(heads) == ["Fähigkeiten"] + [h for h in default if h != "Fähigkeiten"]
        assert not errs, errs; ctx.close()

        put_cv(base, full_cv())
        ctx, pg, errs = open_app(b, base, w=390, h=844, mobile=True); pg.wait_for_selector(".cvh-name", state="attached")
        pg.evaluate("nav('sections'); setView('edit')")
        x, y = grip(pg, "education"); target = pg.locator('.so-card[data-key="experience"]').bounding_box()["y"] + 10
        cdp = ctx.new_cdp_session(pg)
        touch = lambda t, yy: cdp.send("Input.dispatchTouchEvent", {"type": t, "touchPoints": [] if t == "touchEnd" else [{"x": x, "y": yy}]})
        touch("touchStart", y)
        for k in range(1, 7): touch("touchMove", y + (target - y) * k / 6)
        touch("touchEnd", target)
        assert pg.evaluate(heads)[:3] == ["Profil", "Bildungsweg", "Berufserfahrung"], pg.evaluate(heads)
        assert no_hscroll(pg) and not errs, errs; ctx.close()


@story("US-80", "PDF-Export bleibt auf 1 Seite: Server und Druckdialog, minimal verkleinert, abschaltbar")
def t80(b):
    def export(pg):
        with pg.expect_download() as d:
            pg.click("#pdf-btn")
        return pdf_pages(Path(d.value.path()).read_bytes())[0]
    knapp = copy.deepcopy(SEED_CV); knapp["design"] = {**knapp["design"], "spacing": "tight"}
    load = "c => { CV = normalizeCV(c); renderCV(); renderEditor(); }"
    # Inhalt so weit auffüllen, dass genau eine Kleinigkeit übersteht
    grow = "() => { while (pageCount() === 1) { CV.projects[0].desc += '\\n- Weitere Aufgabe'; renderCV(); } return CV; }"
    with server() as (base, _):
        ctx, pg, errs = open_app(b, base); pg.evaluate(load, knapp); knapp = pg.evaluate(grow)
        assert pg.inner_text("#page-count") == "2 Seiten"
        assert export(pg) == 1 and pg.inner_text("#page-count") == "1 Seite"
        sc, sp = pg.evaluate("[CV.design.scale, CV.design.spacing]"); assert 90 <= sc <= 100 and sp == "tight", (sc, sp)
        assert "1 Seite eingepasst" in pg.inner_text(".toast")
        pg.click(".toast button"); assert pg.inner_text("#page-count") == "2 Seiten" and pg.evaluate("CV.design.scale") == 100
        assert export(pg) == 2, "Automatik abgeschaltet"
        pg.click("#nb-design"); assert pg.get_attribute("#one-page", "aria-checked") == "false"
        pg.click("#one-page"); assert pg.get_attribute("#one-page", "aria-checked") == "true" and export(pg) == 1
        big = {**knapp, "experience": knapp["experience"] * 8}
        pg.evaluate(load, big); before = pg.evaluate("JSON.stringify(CV.design)")
        assert export(pg) > 1 and pg.evaluate("JSON.stringify(CV.design)") == before, "Zu viel Inhalt: Layout unverändert"
        assert not errs, errs; ctx.close()
    with Pages() as pages:
        ctx, pg, errs = open_web(b, pages, init_script="window.__p = 0; window.print = () => { window.__p = pageCount(); };")
        pg.evaluate(load, knapp); pg.click("#pdf-btn"); poll(lambda: pg.evaluate("window.__p") == 1)
        assert pg.locator(".toast").is_visible()
        body = pg.pdf(prefer_css_page_size=True, print_background=True); assert pdf_pages(body)[0] == 1
        f = Path(tempfile.mkdtemp()) / "druck.pdf"; f.write_bytes(body)
        assert "eingepasst" not in subprocess.run(["pdftotext", str(f), "-"], capture_output=True, text=True).stdout, "Meldung darf nicht gedruckt werden"
        assert not errs, errs; ctx.close()


@story("US-81", "Safari ohne Server: PDF direkt aus der Vorschau, echter Text, sonst Druckdialog")
def t81(b):
    import base64, io, pypdf
    from PIL import Image
    def photo():
        f = io.BytesIO(); Image.new("RGB", (300, 400), (180, 60, 60)).save(f, "JPEG")
        return "data:image/jpeg;base64," + base64.b64encode(f.getvalue()).decode()
    safari = "Object.defineProperty(navigator, 'vendor', { get: () => 'Apple Computer, Inc.' }); window.__p = 0; window.print = () => { window.__p++; };"
    def export(pg, click=lambda pg: pg.click("#pdf-btn")):
        with pg.expect_download() as d:
            click(pg)
        assert d.value.suggested_filename == "Max_Mustermann_Lebenslauf.pdf", d.value.suggested_filename
        return pypdf.PdfReader(d.value.path(), strict=True)
    load = "c => { CV = normalizeCV(c); renderCV(); renderEditor(); }"
    cv = copy.deepcopy(SEED_CV); cv["personal"]["photo"] = photo(); cv["personal"]["title"] = "Prüfer – „Größe“ & (Maß) 5 €"
    with Pages() as pages:
        ctx, pg, errs = open_web(b, pages, init_script=safari); pg.evaluate(load, cv)
        pdf = export(pg); text = "\n".join(p.extract_text() for p in pdf.pages)
        assert len(pdf.pages) == pg.evaluate("pageCount()") and pg.evaluate("window.__p") == 0
        assert [round(float(x)) for x in pdf.pages[0].mediabox[2:]] == [595, 842]
        for need in ("Max Mustermann", cv["personal"]["title"], "BERUFSERFAHRUNG", "FÄHIGKEITEN", cv["skills"][0]["name"]):
            assert need in text, (need, text[:600])
        assert any(i.image.size == (480, 480) for i in pdf.pages[0].images), "Foto im PDF"
        big = {**cv, "experience": cv["experience"] * 8}; pg.evaluate(load, big)                     # mehrseitig: wie die Vorschau
        pdf = export(pg); assert len(pdf.pages) == pg.evaluate("pageCount()") > 1 and all(p.extract_text().strip() for p in pdf.pages)
        pg.evaluate(load, {**cv, "personal": {**cv["personal"], "location": "Beşiktaş"}})             # Zeichen fehlt: Druckdialog
        pg.click("#pdf-btn"); poll(lambda: pg.evaluate("window.__p") == 1); assert "Druckdialog" in pg.inner_text(".toast")
        assert not errs, errs; ctx.close()
        ctx, pg, errs = open_web(b, pages, w=390, h=844, mobile=True, init_script=safari); pg.evaluate(load, cv)
        pg.evaluate("setView('edit')"); assert len(export(pg, lambda pg: pg.evaluate("downloadPDF()")).pages) == pg.evaluate("pageCount()")
        assert pg.evaluate("window.__p") == 0 and not errs, errs; ctx.close()


@story("US-82", "Anschreiben im klaren Stil: Anschrift, Anrede, Textbausteine, eigenes PDF mit und ohne Server")
def t82(b):
    load = "c => { CV = normalizeCV(c); renderCV(); renderEditor(); }"
    def words(body):
        f = Path(tempfile.mkdtemp()) / "a.pdf"; f.write_bytes(body)
        run = lambda *a: subprocess.run(["pdftotext", *a, str(f), "-"], capture_output=True, text=True).stdout
        mm = 25.4 / 72
        return " ".join(run().split()), [(w, float(x) * mm, float(y) * mm) for x, y, w in re.findall(r'xMin="([\d.]+)" yMin="([\d.]+)"[^>]*>([^<]+)<', run("-bbox"))]
    def fill(pg):
        pg.click("#nb-letter")
        for k, v in {"company": "Beispiel & Söhne GmbH", "contactTitle": "Dr.", "contactFirst": "Erik", "contactLast": "Zimmermann",
                     "street": "Musterstraße 100", "city": "80331 München", "job": "Business Analyst"}.items():
            pg.fill(f"#cl-{k}", v)
        pg.select_option("#cl-salutation", "Herr")
        pg.wait_for_function("document.querySelector('#cv-page').textContent.includes('Sehr geehrter Herr Dr. Zimmermann,')")
    def check(body):
        text, pos = words(body)
        assert pdf_pages(body)[0] == 1
        for need in ("Max Mustermann", "Herrn Dr. Erik Zimmermann", "Musterstraße 100", "80331 München", "Bewerbung als Business Analyst",
                     "Sehr geehrter Herr Dr. Zimmermann,", "als Business Analyst bei Beispiel & Söhne GmbH bewerben", "Freundliche Grüße"):
            assert need in text, (need, text)
        assert "BERUFSERFAHRUNG" not in text.upper().split("SEHR GEEHRTER")[0] and "{" not in text and "[" not in text, text
        x, y = next((x, y) for w, x, y in pos if w == "Herrn")                                    # Sichtfenster DIN lang: 20–105 mm / 45–90 mm
        assert 24 <= x <= 27 and 62 <= y <= 90, (x, y)
        assert all(y < 90 for w, _, y in pos if w == "80331")
    with server() as (base, _):
        put_cv(base, SEED_CV)
        ctx, pg, errs = open_app(b, base); pg.wait_for_selector(".cvh-name")
        assert pg.evaluate("CV.letter") is None, "alte Lebensläufe bleiben unverändert"
        pg.click("#nb-letter"); assert pg.inner_text("#prev-title") == "Anschreiben" and pg.evaluate("CV.letter") is None
        assert "[Firma]" in txt(pg) and "Sehr geehrte Damen und Herren," in txt(pg)
        pg.click("#pdf-btn"); assert "fehlt noch: Stelle, Firma" in pg.inner_text(".toast"), pg.inner_text(".toast")
        fill(pg)
        with pg.expect_download() as d: pg.click("#pdf-btn")
        assert d.value.suggested_filename == "Max_Mustermann_Anschreiben_Beispiel_Söhne_GmbH.pdf", d.value.suggested_filename
        check(Path(d.value.path()).read_bytes())
        pg.select_option("#clb-intro", "Initiativbewerbung"); assert "initiativ als Business Analyst" in txt(pg)
        pg.evaluate("undo()"); assert "mit großem Interesse" in txt(pg) and "Zimmermann" in txt(pg)
        pg.click("#clt-showDate"); assert pg.locator(".cvl-date").count() == 0
        pg.fill("#cl-main", "Absatz eins <b>.\n\nAbsatz zwei."); pg.wait_for_function("document.querySelectorAll('.cvl-b').length === 8")
        pg.fill("#cl-main", "Ein längerer Satz über meine Arbeit und meine Ergebnisse im Team. " * 32); pg.click("#cl-street"); pg.wait_for_timeout(600)
        assert pg.evaluate("pageCount()") == 1 and float(pg.evaluate("document.querySelector('#cv-page').style.getPropertyValue('--cl-scale')")) < 1
        with pg.expect_download() as d: pg.click("#pdf-btn")
        assert pdf_pages(Path(d.value.path()).read_bytes())[0] == 1, "langer Brief bleibt auf 1 Seite"
        design = pg.evaluate("JSON.stringify(CV.design)")
        pg.click("#nb-personal"); assert pg.locator(".cvh-name").count() == 1 and pg.inner_text("#prev-title") == "Vorschau", "Lebenslauf ist zurück"
        assert pg.evaluate("JSON.stringify(CV.design)") == design == json.dumps(pg.evaluate("normalizeCV(CV).design"), ensure_ascii=False, separators=(",", ":"))
        pg.wait_for_timeout(1200); pg.reload(); pg.wait_for_selector(".cvh-name"); pg.click("#nb-letter")
        assert pg.input_value("#cl-company") == "Beispiel & Söhne GmbH", "gespeichert"
        pg.evaluate("CV.job = normalizeJob({ title: 'Data Engineer (m/w/d)', company: 'Neu AG', location: 'Kiel', requirements: [] }); renderEditor()")
        pg.click("#cl-from-job"); t = txt(pg)
        assert "Neu AG" in t and "Bewerbung als Data Engineer" in t and "(m/w/d)" not in t and "Zimmermann" not in t and "Musterstraße" not in t, t
        s = pg.evaluate("splitLetter('Sehr geehrte Frau Dr. Meier,\\n\\nerstens.\\n\\nzweitens.\\n\\ndrittens.\\n\\nviertens.\\n\\nMit freundlichen Grüßen\\nMax')")
        assert s == {"salutation": "Frau", "contactTitle": "Dr.", "contactLast": "Meier", "intro": "erstens.", "main": "zweitens.\n\ndrittens.", "motivation": "", "closing": "viertens."}, s
        assert not errs, errs; ctx.close()
    safari = "Object.defineProperty(navigator, 'vendor', { get: () => 'Apple Computer, Inc.' });"
    with Pages() as pages:
        ctx, pg, errs = open_web(b, pages, init_script="window.__p = 0; window.print = () => { window.__p++; };")
        pg.evaluate(load, SEED_CV); fill(pg); pg.click("#pdf-btn"); poll(lambda: pg.evaluate("window.__p") == 1)
        check(pg.pdf(prefer_css_page_size=True, print_background=True)); assert not errs, errs; ctx.close()
        ctx, pg, errs = open_web(b, pages, init_script=safari); pg.evaluate(load, SEED_CV); fill(pg)
        with pg.expect_download() as d: pg.click("#pdf-btn")
        check(Path(d.value.path()).read_bytes()); assert not errs, errs; ctx.close()
        ctx, pg, errs = open_web(b, pages, w=390, h=844, mobile=True); pg.evaluate(load, SEED_CV)
        pg.evaluate("nav('letter')"); assert no_hscroll(pg); pg.evaluate("setView('prev')"); assert no_hscroll(pg) and pg.locator(".cvl-name").is_visible()
        assert not errs, errs; ctx.close()


@story("US-83", "KI-Einrichtung beim ersten Start: ohne KI, Gemini mit Link, andere Anbieter")
def t83(b):
    def first(mock, url, w=1440, h=900, mobile=False, bridge=True):
        ctx = b.new_context(first_start=True, viewport={"width": w, "height": h}, is_mobile=mobile, has_touch=mobile)
        if bridge: bridge_ai(ctx, mock)
        ctx.add_init_script("window.__AI_RETRY = [50, 50];")
        pg = ctx.new_page(); errs = []; pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(url, wait_until="domcontentloaded"); pg.wait_for_function("MODE !== 'unknown'")
        return ctx, pg, errs
    stored = "localStorage.getItem('cv-ai-settings') || sessionStorage.getItem('cv-ai-settings')"
    gkey = "AQ.Ab8-test_key-1234567890"
    with Pages() as pages, MockClaude() as mock:
        ctx, pg, errs = first(mock, pages.url); pg.wait_for_selector("#ob-modal .ob-opt")               # ohne KI
        assert pg.locator(".ob-opt").count() == 3 and "Empfohlen" in pg.inner_text("#ob-gemini")
        for _ in range(5): pg.keyboard.press("Tab")
        assert pg.evaluate("document.getElementById('ob-box').contains(document.activeElement)"), "Tab bleibt im Fenster"
        pg.click("#ob-none"); assert not pg.is_visible("#ob-modal") and pg.evaluate(stored) is None
        pg.reload(); pg.wait_for_function("MODE === 'web'"); pg.wait_for_timeout(200)
        assert not pg.is_visible("#ob-modal"), "fragt nur beim ersten Mal"
        pg.click("#nb-ai"); pg.click("#ai-setup"); pg.click("#ob-gemini")                               # später doch mit Gemini
        assert pg.get_attribute("#ob-link", "href") == "https://aistudio.google.com/apikey" and pg.get_attribute("#ob-link", "target") == "_blank"
        pg.click("#ob-test"); assert "API-Key eingeben" in pg.inner_text("#ob-msg")
        mock.mode = "e401"; pg.fill("#ob-key", gkey); pg.click("#ob-test"); pg.wait_for_selector("#ob-msg.err")
        assert "nicht angenommen" in pg.inner_text("#ob-msg") and pg.input_value("#ob-key") == gkey and pg.evaluate(stored) is None and pg.evaluate("AI.key") == ""
        assert pg.locator("#ob-anyway").count() == 0
        mock.mode = "ok"; pg.press("#ob-key", "Enter"); pg.wait_for_selector("#ob-finish")
        assert json.loads(pg.evaluate("localStorage.getItem('cv-ai-settings')"))["provider"] == "gemini" and "Google Gemini" in pg.inner_text("#ob-msg")
        pg.click("#ob-finish"); assert "Dein Key ist aktiv" in pg.inner_text("#ai-state") and pg.locator("#ai-setup").count() == 0
        assert not errs, errs; ctx.close()

        ctx, pg, errs = first(mock, pages.url, w=390, h=844, mobile=True); pg.wait_for_selector("#ob-other")   # andere KI, Handy
        pg.click("#ob-other"); assert no_hscroll(pg) and "platform.claude.com" in pg.get_attribute("#ob-link", "href")
        pg.select_option("#ob-provider", "custom"); assert pg.locator("#ob-link").count() == 0 and pg.is_visible("#ob-base") and pg.is_visible("#ob-model")
        pg.select_option("#ob-provider", "openai"); assert "platform.openai.com" in pg.get_attribute("#ob-link", "href")
        n = len(mock.requests); pg.fill("#ob-key", "sk-ant-test-1234567890"); pg.uncheck("#ob-remember"); pg.click("#ob-test"); pg.wait_for_selector("#ob-finish")
        assert [r["path"] for r in mock.requests[n:]] == ["/v1/messages"], "Claude-Key geht nur an Claude"
        assert pg.evaluate("localStorage.getItem('cv-ai-settings')") is None and json.loads(pg.evaluate(stored))["provider"] == "anthropic"
        assert not errs, errs; ctx.close()

        ctx, pg, errs = first(mock, pages.url); pg.click("#ob-gemini"); mock.mode = "e500"               # überlastet: trotzdem speichern
        pg.fill("#ob-key", gkey); pg.click("#ob-test"); pg.click("#ob-anyway"); assert "noch nicht getestet" in pg.inner_text("#ob-msg") and gkey in pg.evaluate(stored)
        mock.mode = "ok"; assert not errs, errs; ctx.close()

        ctx, pg, errs = first(mock, pages.url); held = []                                                # Schließen während des Tests
        ctx.route("https://generativelanguage.googleapis.com/**", lambda r: held.append(r)); pg.click("#ob-gemini")
        pg.fill("#ob-key", gkey); pg.click("#ob-test"); pg.wait_for_function("OB.busy"); pg.wait_for_timeout(200); pg.keyboard.press("Escape")
        for r in held: r.abort()
        pg.wait_for_function("AI.key === ''"); assert not pg.is_visible("#ob-modal") and pg.evaluate(stored) is None
        assert not errs, errs; ctx.close()

        with server(env=mock_env(mock)) as (base, _):                                                      # Docker ohne Server-Key
            ctx, pg, errs = first(mock, base, bridge=False); pg.click("#ob-gemini"); pg.fill("#ob-key", gkey); pg.click("#ob-test"); pg.wait_for_selector("#ob-finish")
            assert mock.last["path"].endswith(":generateContent"); pg.click("#ob-finish"); assert not errs, errs; ctx.close()
        with server(env=mock_env(mock, ANTHROPIC_API_KEY="sk-server-key-123456")) as (base, _):             # Server hat schon einen Key
            ctx, pg, errs = first(mock, base, bridge=False); pg.wait_for_timeout(300)
            assert not pg.is_visible("#ob-modal"); assert not errs, errs; ctx.close()


# ───────── Runner ─────────
if __name__ == "__main__":
    only = set(sys.argv[1:])
    failed = 0
    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--no-sandbox"])
        for sid, title, fn in sorted(STORIES, key=lambda s: s[0]):
            if only and sid not in only:
                continue
            try:
                fn(browser); print(f"✓ {sid}  {title}", flush=True)
            except Exception as e:  # noqa: BLE001
                failed += 1; print(f"✗ {sid}  {title}\n     → {type(e).__name__}: {str(e)[:400]}", flush=True)
        browser.close()
    total = len([s for s in STORIES if not only or s[0] in only])
    print(f"\n{total - failed}/{total} User Stories bestanden")
    sys.exit(1 if failed else 0)
