# Lebenslauf Builder

[![CI/CD](https://github.com/Guanci18765/HelloWorld/actions/workflows/lebenslauf.yml/badge.svg)](https://github.com/Guanci18765/HelloWorld/actions/workflows/lebenslauf.yml)
[![Web-App](https://img.shields.io/badge/Web--App-online-3346D3)](https://guanci18765.github.io/HelloWorld/lebenslauf-builder/)
[![Docker](https://img.shields.io/badge/Docker-ghcr.io-12141A?logo=docker)](https://github.com/Guanci18765/HelloWorld/pkgs/container/lebenslauf-builder)

### ▶ [App öffnen](https://guanci18765.github.io/HelloWorld/lebenslauf-builder/)
Läuft im Browser, auch auf dem Handy. Keine Installation, kein Konto. Dein Lebenslauf bleibt auf deinem Gerät.
Alternativ: [`Lebenslauf-Builder.html`](Lebenslauf-Builder.html) herunterladen und doppelklicken.

ATS-optimierter Lebenslauf-Builder im Wozber-Stil: Abschnitte auswählen und ausfüllen, ATS-Prüfung passend zur Stellenanzeige, Import alter Lebensläufe per KI, PDF-Export.

## Für Freunde: so geht’s (Handy oder PC)
1. Link oben öffnen.
2. Als App ablegen: **iPhone (Safari)** Teilen → „Zum Home-Bildschirm“ · **Android (Chrome)** ⋮ → „Zum Startbildschirm hinzufügen“.
3. Ausfüllen: Am Handy unten **Bereiche** antippen, Abschnitt wählen, Daten eintragen, **Speichern**.
4. **PDF**: Druckdialog öffnet sich → „Als PDF speichern“ (iPhone: im Druckdialog „Sichern“ bzw. Teilen → „In Dateien sichern“). Chrome und Edge drucken dabei kein Datum und keine Adresse. Zeigt ein anderer Browser sie trotzdem: im Druckdialog „Kopf- und Fußzeilen“ abwählen.
5. **Sichern**: Ab und zu **Speichern** tippen (lädt eine JSON-Datei). Mit **Laden** holst du sie auf ein anderes Gerät oder nach einem Browser-Reset zurück.
6. **KI (optional)**: Unter **KI & Import** einen eigenen API-Key eintragen. **Kostenlos:** Anbieter „Google Gemini“, Key in Google AI Studio erstellen (im Gratis-Tarif darf Google die Eingaben zur Verbesserung nutzen). Claude oder OpenAI kosten meist wenige Cent pro Vorgang. Damit gehen Stellenanalyse per KI und Import alter PDF-Lebensläufe. Ohne Key gibt es eine einfache Stellenanalyse.

Gut zu wissen: Der Lebenslauf wird nur im Browser gespeichert. Wer die Browserdaten löscht oder im privaten Modus arbeitet, verliert ihn, deshalb regelmäßig **Speichern**. Bei KI-Funktionen gehen Anzeigentext bzw. PDF direkt an den gewählten KI-Anbieter.

| | Link (Browser-Modus) | Docker auf eigenem PC |
|---|---|---|
| Stellenanzeige | Text einfügen | Link oder Text |
| PDF-Export | Druckdialog | echte PDF-Datei per Klick |
| PDF-Import | mit Claude | Claude, OpenAI, kompatible |
| Handy ↔ PC | über Speichern/Laden | automatisch synchronisiert |

## Auf eine Seite bringen
Unter **Design & Layout → Seite & Größe** (oder Klick auf den Seitenzähler oben in der Vorschau):
- **Gesamtgröße** (85–115 %) ändert alle Abschnitte gleichzeitig, auch den Kopfbereich.
- **Abstände**: Normal, Kompakt oder Eng.
- **Auf 1 Seite einpassen** sucht die größte Einstellung, mit der alles auf eine A4-Seite passt. Klappt das selbst bei 85 % nicht, sagt die App, welche Abschnitte am längsten sind, und lässt deine Einstellungen unverändert.
- **Alle gleich groß** setzt die Einzelgrößen aus „Abschnitte verwalten“ zurück.
- Die gestrichelte Linie in der Vorschau zeigt, wo Seite 2 beginnt. Sie wird nicht gedruckt. Ab Seite 2 hat das PDF oben 12 mm Rand.

## Als Datei teilen
`Lebenslauf-Builder.html` ist die komplette App in einer Datei. Per Mail, Messenger, Cloud oder USB-Stick weitergeben und per Doppelklick im Browser öffnen. Funktioniert wie der Link (Browser-Modus).
- **Am PC** (Chrome, Edge, Firefox) sehr zuverlässig.
- **Am Handy** öffnen viele Apps HTML-Dateien nur als Vorschau, ohne dass die App läuft (vor allem iPhone/Dateien-App). Dort besser den Link verwenden.
- Jeder Browser und jeder Speicherort der Datei hat eigene Daten. Wer die Datei verschiebt, holt seinen Lebenslauf mit **Laden** zurück.
- Nach Änderungen an `index.html` neu erzeugen: `python tools/build_standalone.py`.

## CI/CD
Bei jedem Push und Pull Request läuft [`.github/workflows/lebenslauf.yml`](../.github/workflows/lebenslauf.yml):

| Schritt | Was passiert |
|---|---|
| Statische Prüfungen | Python- und JavaScript-Syntax, Browser und Server synchron (`tools/sync_shared.py`), Einzeldatei aktuell (`tools/build_standalone.py`), keine persönlichen Daten (`data/`, `.env`, Fotos) im Repo |
| User-Story-Tests | alle Stories aus [`USER_STORIES.md`](USER_STORIES.md) mit Chromium (`python tests/test_stories.py`) |
| Docker | Image bauen, starten, Healthcheck, App, Status und PDF-Erzeugung prüfen |
| Veröffentlichen (nur `main`) | Web-App auf GitHub Pages, Docker-Image nach `ghcr.io/guanci18765/lebenslauf-builder` |

**Releases:** Ein Tag wie `lebenslauf-v1.0.0` pushen (`git tag lebenslauf-v1.0.0 && git push origin lebenslauf-v1.0.0`). Dann erzeugt [`lebenslauf-release.yml`](../.github/workflows/lebenslauf-release.yml) ein GitHub-Release mit `Lebenslauf-Builder.html` und Projekt-ZIP.
**Dependabot** hält Actions, Python-Pakete und das Docker-Basisimage aktuell.

## Veröffentlichen (GitHub Pages, kostenlos)
Einmalig im Repo **HelloWorld**: **Settings → Pages → Build and deployment → Source: „GitHub Actions“**. Danach veröffentlicht jeder Push auf `main` die App automatisch unter https://guanci18765.github.io/HelloWorld/lebenslauf-builder/.

## Starten (Docker)
```bash
cd lebenslauf-builder
docker compose up -d --build
```
Oder fertiges Image ohne Bauen: `docker run -d -p 8080:8080 -v lebenslauf-data:/data ghcr.io/guanci18765/lebenslauf-builder:latest`
Dann im Browser öffnen: `http://localhost:8080`

**Vom Handy oder Tablet:** Im selben WLAN `http://<IP-des-Rechners>:8080` öffnen (IP z. B. mit `ipconfig` bzw. `ip a`). Wenn es nicht klappt: Firewall für Port 8080 freigeben. Im Handy-Browser „Zum Startbildschirm hinzufügen“ macht daraus eine App.

- Der Lebenslauf liegt in `./data/cv.json` und wird zwischen allen Geräten automatisch synchronisiert.
- Beim ersten Start ist der Lebenslauf leer. Einen gesicherten Stand holst du mit **Laden** (JSON-Datei) zurück.
- Tägliche Sicherungen: `./data/cv-JJJJMMTT.json.bak` (letzte 7 Tage). Zurückspielen: Datei nach `cv.json` kopieren.
- Port ändern: in `docker-compose.yml` links bei `ports` (z. B. `"9000:8080"`).
- Stoppen: `docker compose down` (Daten bleiben erhalten).

## Ohne Docker
`index.html` doppelklicken: Die App läuft dann im Browser-Modus wie über den Link (siehe Tabelle oben). Oder mit Server, ohne Docker:
```bash
pip install -r requirements.txt && playwright install chromium
python server.py          # http://localhost:8080
```

## KI mit eigenem API-Key (BYOK)
Unter **KI & Import** trägst du deinen eigenen API-Key ein und klickst „Speichern & testen“.

| Anbieter | Key erstellen | Standard-Modell |
|---|---|---|
| Anthropic Claude | https://console.anthropic.com | `claude-sonnet-5-5` |
| OpenAI | https://platform.openai.com/api-keys | `gpt-5.6` |
| Google Gemini (kostenlos möglich) | https://aistudio.google.com/app/apikey | `gemini-3.8-flash` |
| OpenAI-kompatibel (eigene URL) | z. B. OpenRouter `https://openrouter.ai/api/v1`, Mistral, Ollama | Pflichtfeld |

- Der Key bleibt in deinem Browser. Er geht nur mit KI-Anfragen an deinen Server, der ihn direkt an den Anbieter weiterreicht, und wird dort nie gespeichert, exportiert oder synchronisiert. „Auf diesem Gerät merken“ abwählen heißt: Der Key wird beim Schließen des Tabs vergessen.
- Jedes Gerät braucht den Key einmal, er wird nicht synchronisiert.
- Eigene URLs müssen `https` und öffentlich sein. Für lokale KI (z. B. Ollama auf dem PC: `http://host.docker.internal:11434/v1`) in `.env` `AI_ALLOW_LOCAL=1` setzen.
- Optional ein Server-Key für alle (`cp .env.example .env`, `ANTHROPIC_API_KEY=` eintragen). Ein eigener Key in der App hat immer Vorrang.
- Im Heimnetz läuft die Verbindung zum Server über http. Den Key also nur im eigenen WLAN nutzen, nicht in fremden Netzen.

## Stellenanzeige analysieren (ATS nach Anzeige)
Unter **Stellenanzeige** den Link einfügen. Der Server lädt die Seite, die KI liest die Anforderungen heraus, und die App gleicht sie mit deinem Lebenslauf ab: grün = vorhanden, rot = fehlt. Die Stellenpassung macht 60 % der ATS-Bewertung aus.

- Ohne Key gibt es eine einfache Begriffs-Erkennung (am besten mit eingefügtem Anzeigentext).
- Gesendet wird nur der Anzeigentext, nie dein Lebenslauf.
- Seiten mit Login oder Bot-Schutz (z. B. LinkedIn, Indeed, Xing) lassen sich meist nicht abrufen: Text kopieren und unter „Anzeigentext einfügen“ einfügen.

## Alten Lebenslauf importieren (PDF)
**Laden** → PDF wählen (oder **KI & Import** → „PDF auswählen“). Die KI überträgt alles in die Struktur, du siehst eine Vorschau und klickst „Übernehmen“. Foto, Design und Zielstelle bleiben erhalten, „Import rückgängig machen“ stellt den vorherigen Stand wieder her.

- Claude liest das PDF direkt, auch Scans und zweispaltige Layouts. Bei OpenAI und kompatiblen Anbietern wird der Text ausgelesen, Scans gehen dort nicht.
- Für den Import wird das PDF an den KI-Anbieter gesendet. Max. 10 MB und 30 Seiten.
- Danach alles einmal prüfen: Die KI kann sich bei Daten oder Zuordnungen irren.

## PDF
Mit Server erzeugt „PDF“ eine A4-Datei mit echtem Text, die ATS-Systeme lesen können. Ohne Server öffnet sich der Druckdialog („Als PDF speichern“).

## Tests
Vorbereitung: `pip install -r requirements-dev.txt && playwright install --with-deps chromium` (für die PDF-Prüfungen zusätzlich `poppler-utils`).
Nach Änderungen an Prompts oder Begriffslisten in `jobs.py`/`ai.py`: `python tools/sync_shared.py` (überträgt sie in `index.html`).
```bash
python tests/test_stories.py          # alle 47 User Stories, siehe USER_STORIES.md
python tests/test_stories.py US-13    # einzelne Story
```

## Hinweise
- **Server ohne Login:** Den Docker-Server nur im Heimnetz betreiben und nicht ins Internet freigeben, er kennt nur einen gemeinsamen Lebenslauf. Zum Teilen mit anderen ist der Link (GitHub Pages) gedacht, dort hat jede Person ihre eigenen Daten im eigenen Browser.
- Icons und Schriften kommen von CDNs. Ohne Internet zeigt die App Text statt Icons, das PDF nutzt die im Container installierten Schriften.
- „Installieren“ als App (PWA) bietet der Browser nur bei `localhost` oder HTTPS an, sonst funktioniert „Zum Startbildschirm“.
