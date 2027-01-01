# Lebenslauf Builder

[![Web-App](https://img.shields.io/badge/Web--App-online-3346D3)](https://guanci18765.github.io/HelloWorld/lebenslauf-builder/)
[![Docker](https://img.shields.io/badge/Docker-ghcr.io-12141A?logo=docker)](https://github.com/Guanci18765/HelloWorld/pkgs/container/lebenslauf-builder)

### ▶ [App öffnen](https://guanci18765.github.io/HelloWorld/lebenslauf-builder/)
Läuft im Browser, auch auf dem Handy. Keine Installation, kein Konto. Dein Lebenslauf bleibt auf deinem Gerät.
Alternativ: [`Lebenslauf-Builder.html`](Lebenslauf-Builder.html) herunterladen und doppelklicken.

**Neue Version einspielen:** siehe [Updates installieren](#updates-installieren).

ATS-optimierter Lebenslauf-Builder: Abschnitte auswählen und ausfüllen, ATS-Prüfung passend zur Stellenanzeige, Anschreiben aus Textbausteinen, Import alter Lebensläufe per KI, PDF-Export.

## So geht’s (Handy oder PC)
1. Link oben öffnen.
2. Als App ablegen: **iPhone (Safari)** Teilen → „Zum Home-Bildschirm“ · **Android (Chrome)** ⋮ → „Zum Startbildschirm hinzufügen“.
3. Ausfüllen: Am Handy unten **Bereiche** antippen, Abschnitt wählen, Daten eintragen, **Speichern**.
4. **PDF**: Druckdialog öffnet sich → „Als PDF speichern“ (iPhone: im Druckdialog „Sichern“ bzw. Teilen → „In Dateien sichern“). Erscheinen Datum oder Adresse im PDF: im Druckdialog „Kopf- und Fußzeilen“ abwählen.
5. **Sichern**: Ab und zu **Speichern** tippen (lädt eine JSON-Datei). Mit **Laden** holst du sie auf ein anderes Gerät oder nach einem Browser-Reset zurück.
6. **KI (optional)**: Beim ersten Start fragt die App, ob du KI nutzen willst, und führt dich Schritt für Schritt durch die Einrichtung. Später geht das unter **KI & Import**, siehe [KI mit eigenem API-Key](#ki-mit-eigenem-api-key). Damit gehen Stellenanalyse per KI und Import alter PDF-Lebensläufe. Ohne Key gibt es eine einfache Stellenanalyse.

Gut zu wissen: Der Lebenslauf wird nur im Browser gespeichert. Wer die Browserdaten löscht oder im privaten Modus arbeitet, verliert ihn, deshalb regelmäßig **Speichern**. Bei KI-Funktionen gehen Anzeigentext bzw. PDF direkt an den gewählten KI-Anbieter.

| | Link / HTML-Datei | Docker im Heimnetz |
|---|---|---|
| Stellenanzeige | Text einfügen | Link oder Text |
| PDF-Export | Druckdialog | echte PDF-Datei per Klick |
| Anschreiben | mit Textbausteinen | Textbausteine, zusätzlich KI-Text aus der Review-Queue |
| PDF-Import | mit Claude oder Gemini | alle Anbieter |
| Handy ↔ PC | über Speichern/Laden | automatisch synchronisiert |

## Auf eine Seite bringen
Unter **Design & Layout → Seite & Größe** (oder Klick auf den Seitenzähler oben in der Vorschau):
- **Gesamtgröße** (50–150 %) ändert alle Abschnitte gleichzeitig.
- **Abstände**: Normal, Kompakt oder Eng.
- **Auf 1 Seite einpassen** sucht die größte Einstellung, mit der alles auf eine A4-Seite passt. Klappt das nicht, zeigt die App die längsten Abschnitte an und lässt deine Einstellungen unverändert.
- **PDF automatisch auf 1 Seite** (Standard: an) macht das beim Klick auf **PDF** von selbst und verkleinert dabei nur so weit wie nötig, höchstens bis 85 %. Für einen mehrseitigen Lebenslauf ausschalten.
- **Safari (Mac, iPhone, iPad)**: Ohne Server lädt der PDF-Knopf das PDF direkt herunter, statt den Druckdialog zu öffnen. Schriften werden dabei durch Helvetica bzw. Times ersetzt.
- **Alle gleich groß** setzt die Einzelgrößen der Abschnitte zurück.
- Die gestrichelte Linie in der Vorschau zeigt, wo Seite 2 beginnt. Sie wird nicht gedruckt.

## Reihenfolge der Abschnitte
Unter **Abschnitte verwalten** ziehst du Abschnitte am Griff an die gewünschte Stelle oder verschiebst sie mit den Pfeilen, z. B. Ausbildung hinter Fähigkeiten. Die Reihenfolge gilt für Vorschau und PDF und wird mit dem Lebenslauf gespeichert. **Standard-Reihenfolge** stellt den Ausgangszustand wieder her.

## Anschreiben
Unter **Zielstelle → Anschreiben** entsteht ein schlichter Brief: links Name und Beruf, rechts die Kontaktdaten, darunter Anschrift, Betreff, Anrede und Text. Solange der Bereich offen ist, zeigen Vorschau und **PDF**-Knopf das Anschreiben statt des Lebenslaufs. Das geht in der Web-App, in der HTML-Datei und mit Docker.
1. **Empfänger** ausfüllen. Ist eine Stellenanzeige analysiert, übernimmt ein Knopf Firma, Ort und Stelle.
2. **Anrede und Anschrift** passen automatisch zusammen: „Herr“ + „Dr.“ + „Zimmermann“ wird zu „Herrn Dr. … Zimmermann“ in der Anschrift und „Sehr geehrter Herr Dr. Zimmermann,“ im Brief. Ohne Ansprechperson steht dort „Sehr geehrte Damen und Herren,“, ohne Auswahl von Frau/Herr „Guten Tag Vorname Nachname,“.
3. **Text**: Für Einleitung, Erfahrung, Motivation und Schluss gibt es je mehrere Textbausteine zum Auswählen und freien Bearbeiten.
4. **PDF** klicken. Fehlt noch etwas, sagt die App vorher, was.

- **Platzhalter** wie `{Firma}`, `{Stelle}`, `{Position}`, `{Arbeitgeber}`, `{Kenntnisse}` und `{Abschluss}` füllt die App aus deinen Angaben. Für die nächste Bewerbung reicht es, Firma und Stelle zu ändern. Fehlende Angaben stehen rot in der Vorschau.
- **Betreff** und **Datum** lassen sich ausblenden. Leer gelassen steht dort „Bewerbung als …“ und das heutige Datum.
- **Absender**: Im Brief steht dein Standort, oder deine volle Anschrift, wenn du sie im Anschreiben einträgst.
- Die Anschrift liegt im Sichtfenster eines DIN-lang-Umschlags (DIN 5008, Form B). Etwas zu lange Briefe verkleinert die App auf eine Seite, höchstens bis 85 %.
- Die Schriftart kommt aus **Design & Layout**. Das Anschreiben wird mit dem Lebenslauf gespeichert, gesichert und synchronisiert.
- **Mit Docker**: In der Review-Queue überträgt **In Vorlage übernehmen** den KI-Text in dieses Layout. Beim E-Mail-Versand steht das Anschreiben weiterhin als Text in der E-Mail, das PDF davon wird nicht automatisch angehängt.

## Als Datei teilen
`Lebenslauf-Builder.html` ist die komplette App in einer Datei. Per Mail, Messenger, Cloud oder USB-Stick weitergeben und per Doppelklick im Browser öffnen.
- **Am PC** (Chrome, Edge, Firefox) sehr zuverlässig.
- **Am Handy** öffnen viele Apps HTML-Dateien nur als Vorschau (vor allem iPhone). Dort besser den Link verwenden.
- Jeder Browser hat eigene Daten. Den Lebenslauf holst du mit **Laden** zurück.

## Im Heimnetz speichern und von jedem Gerät bearbeiten (Docker)
Der Lebenslauf liegt dann auf deinem PC und ist von jedem Gerät im selben WLAN aufrufbar und bearbeitbar.

```bash
docker run -d --name lebenslauf -p 8080:8080 -v lebenslauf-data:/data --restart unless-stopped ghcr.io/guanci18765/lebenslauf-builder:latest
```
Oder selbst bauen: Repo herunterladen, dann `cd lebenslauf-builder` und `docker compose up -d --build`.

- **Am PC:** `http://localhost:8080` öffnen.
- **Handy oder Tablet:** Im selben WLAN `http://<IP-des-PCs>:8080` öffnen (IP mit `ipconfig` bzw. `ip a`). Klappt es nicht: Firewall für Port 8080 freigeben.
- Beim ersten Start ist der Lebenslauf leer. Einen gesicherten Stand holst du mit **Laden** zurück.
- Tägliche Sicherungen der letzten 7 Tage werden automatisch angelegt.
- Stoppen: `docker stop` bzw. `docker compose down`. Die Daten bleiben erhalten.

Ohne Docker, mit Python:
```bash
pip install -r requirements.txt && playwright install chromium
python server.py          # http://localhost:8080
```

## Updates installieren
Neue Versionen erscheinen automatisch, sobald eine Änderung in `main` landet (Docker-Image und Web-App). Dein Lebenslauf, Einstellungen, Keys und die Bewerbungsdatenbank liegen im Datenordner bzw. Docker-Volume und bleiben bei jedem Update erhalten.

**Web-App (Link oben):** Seite neu laden. Zeigt sie noch die alte Version: **Strg+F5** (Mac: **Cmd+Shift+R**). Als App auf dem Handy: App einmal ganz schließen und neu öffnen.

**HTML-Datei:** [`Lebenslauf-Builder.html`](Lebenslauf-Builder.html) neu herunterladen und die alte Datei ersetzen. Die Daten liegen im Browser und bleiben.

**Docker (`docker run`):**
```bash
docker pull ghcr.io/guanci18765/lebenslauf-builder:latest
docker rm -f lebenslauf
docker run -d --name lebenslauf -p 8080:8080 -v lebenslauf-data:/data --restart unless-stopped ghcr.io/guanci18765/lebenslauf-builder:latest
```
Läuft der alte Container ohne Namen: `docker ps` zeigt seine ID, dann `docker rm -f <ID>` statt `docker rm -f lebenslauf`. Wichtig ist nur dasselbe Volume (`-v lebenslauf-data:/data`), dann sind alle Daten wieder da.

**Docker Compose (selbst gebaut):** im Ordner `lebenslauf-builder`
```bash
git pull
docker compose up -d --build
```

**Ohne Docker (Python):** im Ordner `lebenslauf-builder` den laufenden Server mit Strg+C beenden, dann
```bash
git pull
pip install -r requirements.txt && playwright install chromium
python server.py
```

Danach im Browser **Strg+F5** (Mac: **Cmd+Shift+R**), damit die neue Oberfläche geladen wird.

**Nicht tun:** `docker volume rm lebenslauf-data`, `docker compose down -v` oder den Ordner `data/` löschen. Das löscht deine Daten.

Die Tabs „Übersicht“, „Job-Feed“, „Review-Queue“, „Tracker“, „Suche & Automatik“ und „E-Mail-Versand“ gibt es nur mit Docker bzw. `python server.py`, nicht in der Web-App oder der HTML-Datei. Die automatische Suche (unter „Suche & Automatik“, Standard täglich) läuft nur, solange der Server bzw. Container läuft.

## Bewerbungen proben: Test-Postfach (Mailpit)
Bevor eine echte Bewerbung rausgeht, kannst du prüfen, wie sie ankommt: Absender, Betreff, Anschreiben und PDF-Anhang. Dafür gibt es ein lokales Test-Postfach ([Mailpit](https://mailpit.axllent.org)). Es fängt jede E-Mail ab und stellt nichts zu, auch nicht an die Adresse im Feld „An“. Ein Konto bei einem Mail-Anbieter brauchst du nicht.

**Windows mit Docker Desktop** (Docker Desktop muss laufen, Wal-Symbol in der Taskleiste):
1. PowerShell im Ordner `lebenslauf-builder` öffnen (im Explorer in den Ordner gehen, in die Adressleiste `powershell` tippen, Enter).
2. App und Test-Postfach starten:
   ```
   docker compose --profile test up -d --build
   ```
   Ohne `--profile test` startet wie bisher nur die App.
3. Test-Postfach im Browser öffnen: http://localhost:8025
4. In der App (http://localhost:8080) unter **Bewerbungen → E-Mail-Versand → Test-Postfach** den Haken „Test-Modus“ setzen. Server `mailpit` und Port `1025` stehen schon drin. **Speichern**, dann **Testmail senden**. Die Mail mit deinem Lebenslauf als PDF erscheint im Test-Postfach.
5. In der Review-Queue heißt der Knopf jetzt „Ans Test-Postfach senden“. Damit probst du eine echte Bewerbung, so oft du willst. Sie bleibt freigegeben und zählt nicht als gesendet.
6. Fertig mit Proben: Haken „Test-Modus“ wieder raus und speichern. Erst dann gehen E-Mails über dein eigenes Postfach an die Firmen. Test-Postfach stoppen: `docker compose --profile test stop mailpit`.

Im Test-Modus gilt: Versand nur per Klick (Auto-Versand ist aus), kein Wochenlimit, kein Login. Ein grüner Hinweis in E-Mail-Versand, Review-Queue und Tracker zeigt, dass der Test-Modus an ist.

**App per `docker run` statt Compose:** Test-Postfach einzeln starten mit
`docker run -d --name mailpit -p 127.0.0.1:8025:8025 -p 1025:1025 ghcr.io/axllent/mailpit:v1.35`
und in der App als Server `host.docker.internal` eintragen (Port 1025). **Ohne Docker** (`python server.py`): Server `localhost`.

## KI mit eigenem API-Key
Beim ersten Start öffnet sich ein Fenster mit drei Möglichkeiten:
- **Google Gemini** (empfohlen, kostenlos möglich): Der Knopf öffnet die Google-Seite, auf der du den Key bekommst. Key kopieren, einfügen, **Testen und starten**.
- **Andere KI**: Claude, OpenAI oder ein eigener Anbieter, ebenfalls mit Link zur Key-Seite.
- **Ohne KI starten**: sofort loslegen.

Das Fenster erscheint nur einmal pro Browser und gar nicht, wenn schon ein Key eingerichtet ist. Später öffnest du es unter **KI & Import → Schritt für Schritt einrichten** oder trägst den Key dort direkt ein und klickst „Speichern & testen“.

| Anbieter | Key erstellen | Kosten |
|---|---|---|
| **Google Gemini** | https://aistudio.google.com/apikey | kostenlos möglich (im Gratis-Tarif darf Google die Eingaben zur Verbesserung nutzen) |
| Anthropic Claude | https://platform.claude.com/keys/api-keys | meist wenige Cent pro Vorgang |
| OpenAI | https://platform.openai.com/api-keys | meist wenige Cent pro Vorgang |
| OpenAI-kompatibel | z. B. OpenRouter, Mistral, Ollama (eigene URL) | je nach Anbieter |

- Der Key bleibt in deinem Browser und wird nie gespeichert, exportiert oder synchronisiert. Jedes Gerät braucht ihn einmal.
- Im Heimnetz den Key nur im eigenen WLAN nutzen, nicht in fremden Netzen.
- **„KI-Anbieter überlastet“ (HTTP 503):** Das liegt am Anbieter, nicht an deinem Key. Die App versucht es automatisch erneut. Klappt es nicht, „Erneut versuchen“ tippen oder später nochmal. Bei Gemini hilft oft ein kleineres Modell (z. B. `gemini-3.5-flash-lite`).
- **„Modell oder Adresse nicht gefunden“ (HTTP 404):** Den Modellnamen gibt es beim Anbieter nicht, bei Gemini z. B. `gemini-3.8-flash` oder `gemini-3.5-flash-lite` eintragen. Für Suche und KI-Prüfung unter **Suche & Automatik** ändern und dort speichern.

## Fehlende Begriffe ergänzen
Im **ATS-Check** kannst du rot markierte Begriffe anklicken: Gibt es die Fähigkeit oder Sprache schon, öffnet sie sich zum Bearbeiten, sonst ist sie zum Hinzufügen vorausgefüllt. Jede Fähigkeit und Sprache lässt sich über den Stift bearbeiten, das Niveau wählst du per Dropdown.

## Seitenränder und Größe
Unter **Design & Layout** stellst du Gesamtgröße (50–150 %), Abstände und die **Seitenränder** (oben, unten, seitlich, 0–40 mm) frei ein. Ragt der Lebenslauf nur knapp auf Seite 2, verkleinert **Auf 1 Seite einpassen** zuerst den unteren Rand und lässt die Schrift unverändert.

## Rückgängig und Wiederholen
Mit den Pfeilen ↶ ↷ über der Vorschau oder mit **Strg+Z** / **Strg+Y** nimmst du Änderungen zurück, z. B. einen gelöschten Eintrag. Bis zu 50 Schritte, auch nach dem Neuladen. Im Textfeld macht Strg+Z wie gewohnt nur die Eingabe rückgängig.

## Rechtschreibung
Dein Browser unterstreicht Tippfehler schon beim Schreiben. Nach dem Speichern prüft zusätzlich [LanguageTool](https://languagetool.org) Rechtschreibung, Grammatik und Zeichensetzung, kostenlos und ohne KI. Hinweise erscheinen oben im jeweiligen Abschnitt; du übernimmst, ignorierst oder nimmst ein Wort ins eigene Wörterbuch auf. Gesendet werden nur Textfelder ohne Name, Kontaktdaten und Foto. Abschalten unter **KI & Import → Rechtschreibung**.

## Stellenanzeige analysieren
Unter **Stellenanzeige** den Link oder Text einfügen. Die KI liest die Anforderungen heraus, die App gleicht sie mit deinem Lebenslauf ab: grün = vorhanden, rot = fehlt.
- **Wie die Quote entsteht:** wie bei echten ATS-Systemen pro Bereich mit festen Gewichten: Abschluss 20 %, Muss-Skills 45 %, Sprachen 15 %, Wünschenswert 20 %. Alternative Studienrichtungen zählen als eine Anforderung, eine davon reicht. Ein Bereich mit weniger als 3 Anforderungen zählt anteilig weniger. Werkzeuge erfüllen ihren Oberbegriff (z. B. Docker → Containerisierung).
- Stabiler Score: Die KI schlägt Begriffe nur vor. Gezählt wird nur, was wirklich in der Anzeige steht, und ob etwas Pflicht oder „nice to have“ ist, entscheiden feste Regeln. Dieselbe Anzeige ergibt so denselben Score.
- Nochmal analysieren lohnt sich: Weicht das Ergebnis stark vom vorherigen ab, prüft die KI nur die abweichenden Punkte gezielt am Anzeigentext nach und korrigiert sie.
- **Kontextabgleich:** Nach der Analyse prüft die KI zusätzlich, ob dein Lebenslauf Anforderungen sinngemäß belegt (z. B. „1st Level Support“ für „IT-Support“). Ein Treffer zählt nur, wenn die KI die passende Stelle aus deinem Lebenslauf zitiert.
- Für die Analyse geht nur der Anzeigentext an die KI. Für den Kontextabgleich zusätzlich dein Lebenslauf, aber ohne Name, Kontaktdaten, Links, Foto und Referenzen.
- Seiten mit Login (z. B. LinkedIn, Indeed, Xing): Text kopieren und unter „Anzeigentext einfügen“ einfügen.

## Alten Lebenslauf importieren (PDF)
**Laden** → PDF wählen. Die KI überträgt alles in die Struktur, du siehst eine Vorschau und klickst „Übernehmen“. „Import rückgängig machen“ stellt den vorherigen Stand wieder her.
- Das PDF wird dafür an den KI-Anbieter gesendet (max. 10 MB, 30 Seiten).
- Danach alles einmal prüfen: Die KI kann sich bei Daten oder Zuordnungen irren.
