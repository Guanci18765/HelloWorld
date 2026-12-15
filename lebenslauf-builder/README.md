# Lebenslauf Builder

[![Web-App](https://img.shields.io/badge/Web--App-online-3346D3)](https://guanci18765.github.io/HelloWorld/lebenslauf-builder/)
[![Docker](https://img.shields.io/badge/Docker-ghcr.io-12141A?logo=docker)](https://github.com/Guanci18765/HelloWorld/pkgs/container/lebenslauf-builder)

### ▶ [App öffnen](https://guanci18765.github.io/HelloWorld/lebenslauf-builder/)
Läuft im Browser, auch auf dem Handy. Keine Installation, kein Konto. Dein Lebenslauf bleibt auf deinem Gerät.
Alternativ: [`Lebenslauf-Builder.html`](Lebenslauf-Builder.html) herunterladen und doppelklicken.

**Neue Version einspielen:** siehe [Updates installieren](#updates-installieren).

ATS-optimierter Lebenslauf-Builder: Abschnitte auswählen und ausfüllen, ATS-Prüfung passend zur Stellenanzeige, Import alter Lebensläufe per KI, PDF-Export.

## So geht’s (Handy oder PC)
1. Link oben öffnen.
2. Als App ablegen: **iPhone (Safari)** Teilen → „Zum Home-Bildschirm“ · **Android (Chrome)** ⋮ → „Zum Startbildschirm hinzufügen“.
3. Ausfüllen: Am Handy unten **Bereiche** antippen, Abschnitt wählen, Daten eintragen, **Speichern**.
4. **PDF**: Druckdialog öffnet sich → „Als PDF speichern“ (iPhone: im Druckdialog „Sichern“ bzw. Teilen → „In Dateien sichern“). Erscheinen Datum oder Adresse im PDF: im Druckdialog „Kopf- und Fußzeilen“ abwählen.
5. **Sichern**: Ab und zu **Speichern** tippen (lädt eine JSON-Datei). Mit **Laden** holst du sie auf ein anderes Gerät oder nach einem Browser-Reset zurück.
6. **KI (optional)**: Unter **KI & Import** einen eigenen API-Key eintragen, siehe [KI mit eigenem API-Key](#ki-mit-eigenem-api-key). Damit gehen Stellenanalyse per KI und Import alter PDF-Lebensläufe. Ohne Key gibt es eine einfache Stellenanalyse.

Gut zu wissen: Der Lebenslauf wird nur im Browser gespeichert. Wer die Browserdaten löscht oder im privaten Modus arbeitet, verliert ihn, deshalb regelmäßig **Speichern**. Bei KI-Funktionen gehen Anzeigentext bzw. PDF direkt an den gewählten KI-Anbieter.

| | Link / HTML-Datei | Docker im Heimnetz |
|---|---|---|
| Stellenanzeige | Text einfügen | Link oder Text |
| PDF-Export | Druckdialog | echte PDF-Datei per Klick |
| PDF-Import | mit Claude oder Gemini | alle Anbieter |
| Handy ↔ PC | über Speichern/Laden | automatisch synchronisiert |

## Auf eine Seite bringen
Unter **Design & Layout → Seite & Größe** (oder Klick auf den Seitenzähler oben in der Vorschau):
- **Gesamtgröße** (85–115 %) ändert alle Abschnitte gleichzeitig.
- **Abstände**: Normal, Kompakt oder Eng.
- **Auf 1 Seite einpassen** sucht die größte Einstellung, mit der alles auf eine A4-Seite passt. Klappt das nicht, zeigt die App die längsten Abschnitte an und lässt deine Einstellungen unverändert.
- **Alle gleich groß** setzt die Einzelgrößen der Abschnitte zurück.
- Die gestrichelte Linie in der Vorschau zeigt, wo Seite 2 beginnt. Sie wird nicht gedruckt.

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

## KI mit eigenem API-Key
Unter **KI & Import** den Key eintragen und „Speichern & testen“ klicken.

| Anbieter | Key erstellen | Kosten |
|---|---|---|
| **Google Gemini** | https://aistudio.google.com/app/apikey | kostenlos möglich (im Gratis-Tarif darf Google die Eingaben zur Verbesserung nutzen) |
| Anthropic Claude | https://console.anthropic.com | meist wenige Cent pro Vorgang |
| OpenAI | https://platform.openai.com/api-keys | meist wenige Cent pro Vorgang |
| OpenAI-kompatibel | z. B. OpenRouter, Mistral, Ollama (eigene URL) | je nach Anbieter |

- Der Key bleibt in deinem Browser und wird nie gespeichert, exportiert oder synchronisiert. Jedes Gerät braucht ihn einmal.
- Im Heimnetz den Key nur im eigenen WLAN nutzen, nicht in fremden Netzen.
- **„KI-Anbieter überlastet“ (HTTP 503):** Das liegt am Anbieter, nicht an deinem Key. Die App versucht es automatisch erneut. Klappt es nicht, „Erneut versuchen“ tippen oder später nochmal. Bei Gemini hilft oft ein kleineres Modell (z. B. eine „flash-lite“-Variante).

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
