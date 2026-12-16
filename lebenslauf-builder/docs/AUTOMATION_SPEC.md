# Automatisierte Jobsuche und Bewerbungen – Spezifikation

Stand: 15.12.2026 · Status: abgestimmt, Umsetzung in Etappen (siehe unten).
Dieses Dokument ist die verbindliche Referenz. Änderungen am Plan werden hier nachgetragen (Abschnitt „Änderungsprotokoll“).

## 1. Ziel und Rahmen

- **Lokale App pro Nutzer.** Freunde installieren sie selbst (Docker oder Python), jeder mit eigenen API-Keys.
  Kein Login, kein zentraler Server, kein Verkauf.
- **Datenschutz** ist laut Nutzer kein Thema: Lebenslauf und Anzeigentexte dürfen an LLM-Anbieter gehen.
- **Niemals Skills erfinden.** Die KI darf nur umformulieren, was belegt ist. Alles andere fragt die App nach.
- **Kostenziel:** ca. 4–5 Cent pro Bewerbung (ohne Anschreiben).

## 2. Ist-Stand des Repos (Grundlage)

| Teil | Technik |
|---|---|
| `lebenslauf-builder/index.html` | Komplette App in einer Datei, Vanilla JS, kein Build-Schritt. Läuft auch ohne Server (GitHub Pages). |
| `server.py` | Python-Standardbibliothek (`http.server`), Sync `/api/cv`, PDF per Playwright, `/api/job`, `/api/match`, `/api/import`. |
| `ai.py` | KI-Anbindung mit BYOK, rohes HTTP: Anthropic, OpenAI, Gemini, OpenAI-kompatibel (z. B. Ollama). |
| `jobs.py` | Anzeige laden (SSRF-geschützt), Text extrahieren, Anforderungen analysieren, ATS-Abgleich. |
| `tools/sync_shared.py` | Spiegelt Prompts/Listen aus Python in `index.html` (CI prüft). |
| `tests/test_stories.py` | User-Story-Tests (Playwright + Mock-Server), Definition of Done in `USER_STORIES.md`. |
| CI | Syntax, Sync-Check, Einzeldatei-Check, Story-Tests, Docker-Smoke-Test, Pages + GHCR. |

**Folgerung:** Die Automatisierung braucht Hintergrundläufe, eine Datenbank, lokale Embeddings und Playwright.
Sie läuft deshalb **nur im Server-Modus** (Docker oder `python server.py`). Im reinen Browser-Modus (Pages/Einzeldatei)
bleiben die neuen Tabs ausgeblendet; `/api/status` meldet `auto: true|false`.

### Gefundener Fehler im Ist-Stand (wird als Etappe 0 behoben)
`ai.py` und `index.html` senden an Claude `temperature: 0` und erzwingen das Werkzeug per `tool_choice: {type: "tool"}`.
Das Standardmodell `claude-sonnet-5-5` lehnt beides mit HTTP 400 ab (Sampling-Parameter ≠ Standard und erzwungenes
`tool_choice` werden nicht mehr unterstützt). Die Tests merken das nicht, weil sie einen Mock nutzen.
Fix: `temperature` für Anthropic weglassen, `tool_choice: {type: "auto"}` + `strict: true` am Werkzeug + klare Anweisung im Prompt.

## 3. Pipeline

Jeder Schritt schreibt sein Ergebnis in die lokale Datenbank. Ein Lauf kann jederzeit abbrechen und setzt beim nächsten Mal fort.

| # | Schritt | Wie | Modell |
|---|---|---|---|
| 1 | **Suche** | Primär Job-APIs/RSS: Bundesagentur-Jobsuche (`rest.arbeitsagentur.de/jobboerse/jobsuche-service/pc/v6/jobs`, Header `X-API-Key: jobboerse-jobsuche`, inoffiziell dokumentiert unter github.com/bundesAPI/jobsuche-api), frei konfigurierbare RSS-Feeds. Ergänzend: Haiku mit Web Search (`web_search_20260318`, `max_uses` begrenzt). **Dedupe** per normalisierter URL und Inhalts-Hash (Titel+Firma+Ort). | Haiku 5.5 (nur Ergänzung) |
| 2 | **Hard-Filter** | Per Code: Ort/Umkreis, Remote, Gehalt (falls angegeben), Ausschlusswörter, Angebotsart, Alter der Anzeige. | – |
| 3 | **Relevanz** | Lokale Embeddings (fastembed/ONNX). Score = Kosinus-Ähnlichkeit zum Wunschprofil. Lernen aus 👍/👎 (Rocchio: Profilvektor + Mittel der 👍 − Mittel der 👎, gewichtet). | lokal |
| 4 | **Verifizierung** | Nur Stellen über Schwelle. Prüft „passt die Stelle wirklich?“ (Seniorität, Fachrichtung, Ausschlussgründe), Ausgabe JSON. Batch API. | Sonnet 5.5 |
| 5 | **Extraktion** | Per Code den Profil-Abschnitt ausschneiden („Dein Profil“, „Was du mitbringst“, „Anforderungen“, „Your profile“ …, bestehende Regex aus `jobs.py`), nur diesen senden. Ausgabe JSON: `muss[]`, `kann[]`, `keywords[]`. Batch API. | Haiku 5.5 |
| 6 | **Gap-Check** | Per Code: Keyword-Abgleich (bestehende `KNOWN`/`IMPLIES`-Listen, Synonyme, Embeddings). Offene Lücken klassifiziert Sonnet: **anders benannt** → automatisch umformulieren; **ähnlich** → Vorschlag zur Bestätigung; **unbekannt** → Nutzer fragen. Antworten landen in der **Skill-DB**, nie doppelt fragen. Niemals Skills erfinden. | Sonnet 5.5 |
| 7 | **Tailoring** | Minimale Anpassungen. Nur betroffene Abschnitte gehen rein, **Patches als JSON** kommen raus (`{section, index, field, old, new, reason}`). Code prüft: `old` existiert, kein neuer Skill ohne Beleg in Skill-DB. Anschreiben optional pro Stelle. | Sonnet 5.5 |
| 8 | **Versand** | E-Mail automatisch (SMTP mit eigenem Konto, PDF + optional Anschreiben). Portale per Playwright; bei Captcha/Login/unbekanntem Formular **Fallback an Nutzer** („Manuell bewerben“ mit vorbereiteten Unterlagen). Auto-Versand an/aus in Einstellungen, Standard **aus**. Wochenlimit. | – |
| 9 | **Dokumentation** | Pro Bewerbung: Stelle (Snapshot), Lebenslauf-Version, Änderungen (Patches), Anschreiben, Zeitpunkte, Kanal, Status, Fehler. | – |
| 10 | **Prüflauf** | Code prüft Vollständigkeit (fehlende PDF, hängende Batches, Bewerbungen ohne Status > X Tage). Haiku fasst Plausibilität zusammen und meldet Hänger. | Haiku 5.5 |

## 4. Tokensparen und Kosten

- **Billige Filter vor LLM:** Dedupe → Hard-Filter → Embedding-Score → erst dann Sonnet.
- **Prompt Caching:** stabile Teile vorne (Systemprompt → Lebenslauf → Skill-DB), Variables (Anzeige) hinten, `cache_control` am Ende des stabilen Teils. Mindestlänge für Cache beachten, Treffer über `usage.cache_read_input_tokens` prüfen und loggen.
- **Batch API** (50 % Rabatt) für Verifizierung und Extraktion; Ergebnisse per `custom_id` zuordnen, nie per Reihenfolge. Caching in Batches ist nur „best effort“.
- **Kurze Ausgaben:** Structured Outputs (`output_config.format`, JSON Schema), knappe Felder, `effort: low`.
- **Jeder LLM-Aufruf wird protokolliert** (Modell, Tokens inkl. Cache, Kosten) → Dashboard zeigt Kosten pro Bewerbung.
- Grobe Schätzung pro Bewerbung (Preise Dez. 2026: Haiku 5.5 $0,10/$0,50, Sonnet 5.5 $2/$10 pro 1 Mio. Tokens):
  Extraktion < 0,1 ct, Verifizierung ≈ 0,4 ct (Batch), Gap-Check ≈ 1 ct, Tailoring ≈ 2 ct → **≈ 3,5–4 ct**, Anschreiben + ≈ 2–3 ct.
  Web Search kostet zusätzlich pro Suchanfrage, daher nur ergänzend und begrenzt.

## 5. Provider-Adapter

- Pro Schritt einstellbar: **Claude, Gemini, Ollama** (Ollama über die OpenAI-kompatible Schnittstelle, lokal mit `AI_ALLOW_LOCAL=1`).
- Einheitliche Schnittstelle: `complete_json(step, system, cached_context, text, schema) -> dict` und `submit_batch(step, items) / poll_batch()`.
  Anbieter ohne Batch laufen synchron (gleiche Ergebnisse, nur ohne Rabatt).
- **Claude-Adapter** nutzt das offizielle `anthropic`-Python-SDK (Batches, Caching, Web Search, typisierte Fehler, Retries).
  Gemini/Ollama nutzen den vorhandenen HTTP-Code aus `ai.py`.
- Modell-IDs: `claude-haiku-5-5`, `claude-sonnet-5-5` (ohne Datumssuffix). Kein `temperature`, kein erzwungenes `tool_choice`.
  Ablehnungen (`stop_reason: "refusal"`) werden erkannt und als Fehler des Schritts protokolliert.
- **Keys:** Für Hintergrundläufe muss der Server die Keys kennen. Sie liegen lokal in `DATA_DIR/secrets.json` (Dateirechte 600),
  getrennt vom Lebenslauf, nie in Sync, Export, Logs oder Antworten. Die bisherigen BYOK-Funktionen bleiben unverändert.

## 6. Datenmodell (SQLite, `DATA_DIR/auto.db`)

Schema mit Versionsnummer (`PRAGMA user_version`) und Migrationen. Embeddings als `float32`-BLOB; Suche per NumPy (bei einigen Tausend Stellen ausreichend; `sqlite-vec` später möglich).

| Tabelle | Inhalt |
|---|---|
| `settings` | Suchprofil (Text + Begriffe), Filter, Provider je Schritt, Schwellen, Wochenlimit, Auto-Versand, Zeitplan |
| `jobs` | Quelle, externe ID, URL, `url_key`, `content_hash` (eindeutig), Titel, Firma, Ort, Remote, Gehalt, Datum, Text, Profil-Abschnitt, Status (neu/gefiltert/bewertet/verifiziert/verworfen/…) |
| `job_vectors` | job_id, Modell, Vektor |
| `feedback` | job_id, 👍/👎, Zeitpunkt |
| `job_checks` | Verifizierung + Extraktion je Stelle (JSON, Modell, Kosten) |
| `skills` | Skill-DB: Name, Aliase, Status (`hat`/`hat_nicht`/`ähnlich_bestätigt`), Beleg, Quelle, Datum |
| `questions` | offene Skill-Fragen (job_id, Begriff, Vorschlag, Status) |
| `cv_versions` | Snapshot (JSON), Basis-Version, Patches, Erstellt |
| `applications` | job_id, cv_version_id, Anschreiben, Status (Entwurf/Freigegeben/Gesendet/Antwort/Interview/Absage/Fehler), Kanal, Zeitpunkte, Fehler |
| `runs` | Pipeline-Läufe: Start, Ende, Zähler je Schritt, Fehler |
| `batches` | Batch-ID, Schritt, Anbieter, Status, Anzahl |
| `llm_calls` | Schritt, Modell, Tokens (in/out/Cache), Kosten, Fehler |
| `events` | Audit-Log (wer/was/wann) |

## 7. UI (Tabs im Builder, gleicher Stack: Vanilla JS in `index.html`)

- **Dashboard:** Kennzahlen, Funnel (gefunden → gefiltert → relevant → verifiziert → bewerbungsreif → gesendet → Antwort), letzter Lauf, Kosten.
- **Job-Feed:** Liste mit Score, 👍/👎, Filter, Link zur Anzeige.
- **Review-Queue:** Anforderungen links, Lebenslauf-Diff rechts, Skill-Fragen, Knöpfe Freigeben / Bearbeiten / Verwerfen.
- **Tracker:** Kanban Entwurf / Gesendet / Antwort / Interview / Absage.
- **Prüfbericht:** Ergebnis des letzten Prüflaufs.
- **Einstellungen:** Suchprofil, Filter, Provider/Keys, Wochenlimit, Auto-Versand, SMTP.
- Definition of Done wie im Repo: keine JS-Fehler, kein horizontales Scrollen bei 390/820/1024/1440 px.

## 8. Umsetzung in Etappen (je ein PR mit Tests)

| Etappe | Inhalt |
|---|---|
| 0 | Fix: Claude-Aufrufe ohne `temperature`/erzwungenes `tool_choice` (Server + Browser), Test gegen strengeren Mock |
| 1 | Fundament: Paket `auto/`, SQLite-Schema + Migrationen, Einstellungen/Secrets, Provider-Adapter (Claude-SDK, Gemini, Ollama), Kostenprotokoll |
| 2 | Suche + Dedupe + Hard-Filter + Embeddings + Score + Feedback; API-Endpunkte; Tab Job-Feed |
| 3 | Verifizierung + Extraktion (Batch API) |
| 4 | Skill-DB + Gap-Check + Review-Queue |
| 5 | Tailoring (Patches), Lebenslauf-Versionen, Anschreiben |
| 6 | Versand (SMTP, Playwright-Portale, Fallback) + Tracker |
| 7 | Prüflauf + Dashboard + Zeitplan |

**Tests:** neue Backend-Tests in `tests/test_auto.py` (Standardbibliothek `unittest`, Mock-Server für Bundesagentur, RSS und Claude,
Fake-Embedder ohne Modell-Download), UI-Stories als neue `US-7x` in `USER_STORIES.md`/`test_stories.py`. CI bekommt einen Schritt dafür.

## 9. Entscheidungen

- Automatisierung nur im Server-Modus (siehe Abschnitt 2).
- Standard-Embedding-Modell: `jinaai/jina-embeddings-v2-base-de` (Deutsch/Englisch, ca. 0,64 GB, einmaliger Download). Alternativen in den Einstellungen:
  `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` (klein, 0,22 GB) und `intfloat/multilingual-e5-large` (genauer, 2,2 GB).
- Vektorsuche: SQLite + NumPy statt Chroma (keine zusätzliche Datenbank, ein File pro Nutzer).
- Auto-Versand standardmäßig aus; erste Bewerbungen immer über die Review-Queue.

## Änderungsprotokoll
- 15.12.2026: Erstfassung.
- 15.12.2026: Etappe 0 umgesetzt (PR 29, Story US-62).
- 15.12.2026: Etappe 1 umgesetzt: `auto/` (db, settings, keystore, pricing, providers), Endpunkte `GET/PUT /api/auto/settings`, `PUT /api/auto/keys`, `GET /api/auto/usage`, Tests `tests/test_auto.py`. Server-seitiger Fallback bei Ablehnung (`fallbacks: "default"`) für Sonnet/Opus bei synchronen Aufrufen (nicht in Batches möglich).
- 15.12.2026: Etappe 2 umgesetzt: `auto/sources.py` (Bundesagentur `/pc/v6/jobs` + `/pc/v4/jobdetails`, RSS/Atom), `auto/filters.py` (URL-/Inhalts-Dedupe, Remote/Gehalt erkennen, Hard-Filter mit Grund), `auto/embed.py` (fastembed lokal, Rocchio aus 👍/👎), `auto/pipeline.py` (Suchlauf, max. 150 Detailabrufe pro Lauf), Endpunkte `POST /api/auto/search`, `GET /api/auto/runs/latest`, `GET /api/auto/jobs`, `PUT /api/auto/jobs/{id}/feedback`, Tabs „Job-Feed“ und „Suche & Automatik“ (Story US-63). Das echte Embedding-Modell wird in CI geprüft (Download gecacht). Hinweis: Das Antwortformat der Bundesagentur-API ist inoffiziell; der Parser akzeptiert `refnr`/`referenznummer` und `titel`/`beruf`.
- 15.12.2026: Etappe 3 umgesetzt: `auto/checks.py`. Verifizierung (Sonnet 5.5) nur für Stellen mit Status „bewertet“ über der Schwelle, Kontext = Wunschprofil + Lebenslauf (ohne Kontaktdaten, gecacht), Ergebnis `passt | unklar | passt_nicht` mit Begründung; „passt_nicht“ → Status „verworfen“ mit Grund „KI: …“. Extraktion (Haiku 5.5) nur für verifizierte Stellen, nur der per Code ausgeschnittene Anforderungsteil (`jobs._scan`, Rückfall: ganze Anzeige gekürzt) → `muss[]`, `kann[]`, `keywords[]`, gespeichert in `job_checks`, Abschnitt in `jobs.profile_text`. Claude über die Batch API (Schalter `use_batch`, Standard an; `custom_id = job-<id>`), sonst synchron (Sonnet dann mit serverseitigem Fallback). Antworten werden zusätzlich per Code geprüft (andere Anbieter erzwingen das Schema nicht). Höchstens 2 Versuche pro Stelle und Schritt, Kosten jedes Ergebnisses in `llm_calls`. Der Server startet die Prüfung nach jeder Suche, fragt offene Batches regelmäßig ab (`AUTO_BATCH_POLL`, Standard 60 s) und setzt nach einem Neustart fort. Endpunkte `GET /api/auto/checks`, `POST /api/auto/checks`; Ansicht „Aktuell“ im Job-Feed = bewertet + verifiziert + extrahiert. Oberfläche: Anthropic-Key und Batch-Schalter unter „Suche & Automatik“, Prüfstand und Anforderungen im Job-Feed (Story US-64). Hinweis: Das Anthropic-SDK 2.21 sendet den API-Key als `Authorization: Bearer`.
- 15.12.2026: Etappe 4 umgesetzt: `auto/gaps.py`. Gap-Check nach der Extraktion, synchron: Code gleicht Muss/Kann mit Lebenslauf (Begriffe und Varianten aus `jobs.KNOWN`, Oberbegriffe aus `jobs.IMPLIES`, Sprachen, wörtliche Treffer) und Skill-DB ab; nur offene Punkte gehen an die KI (Standard Sonnet) mit Lebenslauf + Skill-DB als gecachtem Kontext. Ergebnis je Anforderung `cv | skill | renamed | similar | unknown | has_not`; `covered`/`renamed` nur mit wörtlichem Beleg aus dem Lebenslauf (per Code geprüft), sonst `unknown`. Fragen (höchstens 6 je Stelle, Muss zuerst) nur, wenn der Begriff weder in der Skill-DB noch offen oder übersprungen ist. Antworten `has | has_not | similar | skip` → Skill-DB; die Review-Queue rechnet den Stand bei jedem Abruf neu (kein neuer KI-Aufruf). Stellen danach mit Status `ready`. Endpunkte `GET /api/auto/review`, `GET/PUT /api/auto/skills`, `DELETE /api/auto/skills/{id}`, `PUT /api/auto/questions/{id}`, `PUT /api/auto/jobs/{id}/status` (Verwerfen). Tab „Review-Queue“. Embeddings im Gap-Check sind noch nicht drin (die KI übernimmt die unscharfen Fälle).
- 15.12.2026: Auf Wunsch des Nutzers (noch kein Anthropic-Key, erst mit Gemini testen): Anbieterwahl in „Suche & Automatik“ (Claude, Gemini, OpenAI, Ollama/OpenAI-kompatibel). Andere Anbieter laufen synchron ohne Batch API; die komplette Kette (Verifizierung → Extraktion → Gap-Check) ist mit Gemini getestet (Mock, Story US-65). Eine lokale API-URL (Ollama) wird schon beim Speichern geprüft und braucht `AI_ALLOW_LOCAL=1`.
- 15.12.2026: Etappe 5 umgesetzt: `auto/tailor.py`. „Lebenslauf anpassen“ in der Review-Queue (auf Knopfdruck, nicht automatisch, damit Kosten und Kontrolle beim Nutzer bleiben). Kontext: anpassbare Felder mit Index (`summary.text`, `personal.title`, `experience/projects/education[i].desc`, `skills[i].name`) + Skill-DB; Eingabe: Stelle, Keywords, Gap-Check-Hinweise (umbenennen / erwähnen erlaubt / nicht erwähnen). Ausgabe: Patches `{section, index, field, old, new, reason}`, höchstens 12. Code wendet nur Patches an, deren `old` wörtlich im Feld steht und deren `new` keine bekannten Fachbegriffe ohne Beleg (Lebenslauf oder Skill-DB `has`/`similar_confirmed`) einführt; abgelehnte Patches werden mit Grund gezeigt. Versionen in `cv_versions` (Basis-Snapshot + angepasste Version), Bewerbungsentwurf in `applications` (Status `draft`/`approved`; Änderungen heben die Freigabe auf). Anschreiben optional (Schritt `letter`), unbelegte Fachbegriffe darin werden als Warnung gezeigt. Endpunkte `POST /api/auto/jobs/{id}/tailor`, `POST /api/auto/jobs/{id}/letter`, `PUT /api/auto/applications/{id}` (`coverLetter`, `dropPatch`, `status`), `GET /api/auto/applications/{id}/cv` (für das PDF). Story US-66.
- 15.12.2026: Etappe 6 umgesetzt: `auto/send.py`. E-Mail über das eigene Postfach (SMTP; Port 465 = SSL, sonst optional STARTTLS; Passwort im Keystore als `smtp_password`), Anschreiben als Text (sonst kurzer Standardtext), angepasster Lebenslauf als PDF (`Lebenslauf_<Name>.pdf`, Server rendert mit Chromium). Nur freigegebene Bewerbungen mit Empfänger, höchstens `weekly_limit` E-Mails in 7 Tagen; nie doppelt (nach dem Versand Status `sent`, Stelle `applied`). Fehler bleiben an der Bewerbung stehen, die Freigabe bleibt. Auto-Versand (Standard aus) sendet direkt nach der Freigabe, wenn ein Empfänger eingetragen ist. Neue Spalten `applications.recipient`, `applications.subject` (Migration 2); Empfänger-Vorschläge aus der Anzeige, Betreff „Bewerbung als <Titel>“ (+ Referenznummer bei der Bundesagentur). **Abweichung von Abschnitt 3 (Portale per Playwright):** kein automatisches Ausfüllen fremder Bewerbungsportale. Formulare sind je Portal verschieden, oft mit Login/Captcha, und ein Fehler wäre nach außen sichtbar und nicht rückgängig zu machen. Stattdessen „Manuell beworben“: PDF herunterladen, in der Anzeige bewerben, danach markieren. Tracker-Tab mit Spalten Freigegeben/Gesendet/Antwort/Interview/Absage, Status nach dem Versand per Hand. Endpunkte `POST /api/auto/applications/{id}/send`, `POST /api/auto/applications/{id}/manual`, `PUT /api/auto/applications/{id}/stage`, `GET /api/auto/applications`; `PUT /api/auto/applications/{id}` nimmt zusätzlich `recipient`, `subject`. Story US-67.
- 15.12.2026: Bundesagentur-API: `/pc/v6/jobs` liefert inzwischen `ergebnisliste` statt `stellenangebote` (Felder `referenznummer`, `stellenangebotsTitel`, `firma`, `stellenlokationen[].adresse`, `veroeffentlichungszeitraum.von`, `externeURL`, `homeofficemoeglich`, `gehaltsspanneVon/Bis`). Parser kann beide Formate, gegen die echte API geprüft. Fehler eines Suchlaufs (z. B. RSS-Adresse ist eine Webseite) stehen jetzt im Job-Feed. Optionaler Live-Test: `BA_LIVE=1 python tests/test_auto.py`.
- 15.12.2026: Weitere Quellen (Wahl des Nutzers): Adzuna-API (`/v1/api/jobs/de/search/1`, `what`/`where`/`distance`/`max_days_old`, höchstens 10 Anfragen pro Lauf, Key im Keystore als `adzuna_id`/`adzuna_key`, nur Ausschnitt der Anzeige; geschätzte Gehälter werden nicht übernommen) und Arbeitnow (`/api/job-board-api`, ohne Key, 3 Seiten, Filter nach Suchbegriffen und Ort lokal). StepStone, LinkedIn, Indeed, XING und Stellenwerk werden nicht ausgelesen (Nutzungsbedingungen, Login/Captcha); stattdessen Such-Knöpfe im Job-Feed. Haken „Gleiche KI wie unter KI & Import“ und eigener Tab „E-Mail-Versand“. Story US-68, US-69.
- 15.12.2026: Filter „Anstellungsart“ (`profile.employment`): Erkennung in `filters.detect_employment` (Titel vor Quelle vor Text), Bundesagentur zusätzlich mit eigener Abfrage `was=Werkstudent` (dort sind Werkstudentenstellen oft als Vollzeit markiert, gegen echte API geprüft) und `arbeitszeit=tz;mj` für die übrigen Abfragen. `pipeline.refilter` sortiert schon gefundene Stellen beim Speichern der Einstellungen nach (Stellen mit Bewerbung bleiben). Story US-70.
- 15.12.2026: Etappe 7 umgesetzt: `auto/audit.py`. Prüflauf per Code (Batches > 24 h offen, Versandfehler, freigegeben > 3 Tage nicht gesendet, gesendet > 21 Tage ohne Antwort, Entwurf bzw. bewerbungsreife Stelle > 14 Tage liegen geblieben, offene Fragen, fehlgeschlagene/hängende Suche, Zeitplan überfällig, fehlgeschlagene KI-Aufrufe in 24 h) nach jeder Suche automatisch und per Knopf; KI-Zusammenfassung (Schritt `audit`) nur auf Knopfdruck und nur mit den Befunden als Eingabe. Ergebnis als Einstellung `audit_last`. Dashboard-Tab „Übersicht“ (Funnel, Kosten gesamt/30 Tage/pro Bewerbung, letzter und nächster Lauf, letzter Prüflauf). Zeitplan: Server-Thread prüft jede Minute (`AUTO_SCHEDULE_TICK`), ob die letzte Suche länger als `schedule_hours` her ist, und startet sie dann (nur mit Wunschprofil, nie parallel). Endpunkte `GET /api/auto/dashboard`, `POST /api/auto/audit` (`{"ai": bool}`). Story US-71.
- 16.12.2026: „Art der Stelle“ und „Anstellungsart“ zu einem Mehrfach-Dropdown zusammengeführt (`profile.employment`, neu `ausbildung`). Die Angebotsart der Bundesagentur wird daraus abgeleitet (`sources.ba_offer_types`: Vollzeit/Teilzeit/Werkstudent/Minijob → 1, Praktikum → 34, Ausbildung → 4); `offer_types` bleibt nur für ältere Einstellungen ohne Auswahl. Bundesagentur-Stellen mit `stellenangebotsart` AUSBILDUNG werden entsprechend erkannt.
