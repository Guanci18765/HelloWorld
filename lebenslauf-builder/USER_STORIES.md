# User Stories – Lebenslauf Builder

Rollen: **Bewerber:in** (nutzt die App), **Mobilnutzer:in** (Handy/Tablet), **Betreiber:in** (hostet per Docker).
Jede Story hat eine automatisierte Prüfung in `tests/test_stories.py` (Aufruf: `python tests/test_stories.py`).

## A. Lebenslauf erstellen

**US-01 Abschnitte auswählen und befüllen**
Als Bewerber:in möchte ich aus Abschnitten (Berufserfahrung, Ausbildung, Fähigkeiten …) wählen und dort meine Angaben machen, damit mein Lebenslauf nur enthält, was für die Stelle relevant ist.
- Die Navigation zeigt alle 10 Inhaltsabschnitte plus Design und Abschnittsverwaltung.
- Ein neuer Eintrag erscheint sofort in der Vorschau.
- Ein ausgeblendeter Abschnitt verschwindet aus der Vorschau, die Daten bleiben erhalten.

**US-02 Einträge bearbeiten und löschen**
Als Bewerber:in möchte ich Einträge nachträglich ändern oder entfernen, damit ich Fehler schnell korrigieren kann.
- Bearbeiten übernimmt die Änderung in der Vorschau.
- Löschen braucht zwei Klicks („Sicher?“), damit nichts versehentlich verloren geht.

**US-03 Bullet-Points**
Als Bewerber:in möchte ich Aufgaben als Stichpunkte schreiben (eine Zeile pro Punkt, optional mit „-“), damit der Lebenslauf übersichtlich ist.
- Mehrere Zeilen werden zu Bullets, auch einzelne Zeilen mit „-“.
- Gilt in Berufserfahrung, Bildungsweg und Projekten.
- Eine einzelne Zeile ohne „-“ bleibt normaler Text.

**US-04 Größe pro Abschnitt einstellen**
Als Bewerber:in möchte ich die Größe jedes Abschnitts regeln (70–130 %), damit alles gut auf die Seite passt.
- Der Regler wirkt sofort auf genau diesen Abschnitt.

**US-05 Design wie Wozber**
Als Bewerber:in möchte ich ein fertiges, professionelles Layout (Foto, Kontakt rechts, Abschnittstitel mit gepunkteter Linie, Datum rechts), damit ich nur noch Inhalte eintragen muss.
- Akzentfarbe und Schriftart sind wählbar.

**US-06 Foto**
Als Bewerber:in möchte ich ein Foto hochladen und wieder entfernen können, damit der Lebenslauf persönlich wirkt.
- Das Foto wird quadratisch zugeschnitten und rund dargestellt.

## B. ATS-Kompatibilität

**US-07 ATS-Bewertung**
Als Bewerber:in möchte ich live sehen, wie gut mein Lebenslauf bei automatischen Bewerbersystemen abschneidet, damit ich ihn gezielt verbessern kann.
- Ein Prozentwert steht dauerhaft in der Seitenleiste.
- Die Analyse listet 12 Kriterien, nicht erfüllte mit konkretem Tipp.
- Mehr Inhalt erhöht den Wert.

**US-11 PDF mit echtem Text**
Als Bewerber:in möchte ich ein PDF mit auswählbarem Text bekommen (kein Bild), damit ATS-Systeme es lesen können.
- Ein Klick auf „PDF“ lädt eine A4-Datei mit Namen herunter, Text ist extrahierbar.

**US-12 PDF ohne Server**
Als Bewerber:in möchte ich auch ohne Docker ein PDF erzeugen können, damit die App überall nutzbar bleibt.
- Ohne Server öffnet „PDF“ den Druckdialog (Als PDF speichern), ohne Fehler.

## C. Daten

**US-08 Nichts geht verloren**
Als Bewerber:in möchte ich, dass meine Eingaben automatisch gespeichert werden, damit ein Neuladen oder Schließen nichts löscht.

**US-09 Export und Import**
Als Bewerber:in möchte ich meinen Stand als Datei sichern und wieder laden, damit ich ihn auf andere Geräte mitnehmen kann.

**US-10 Leerer Start und Zurücksetzen**
Als Bewerber:in möchte ich mit einem leeren Lebenslauf starten und bei Bedarf alles zurücksetzen können.
- Zurücksetzen braucht zwei Klicks.

**US-16 Gerätübergreifender Stand**
Als Bewerber:in möchte ich am Handy denselben Lebenslauf sehen wie am PC, damit ich überall weiterarbeiten kann.
- Änderungen werden automatisch zum Server synchronisiert.
- Ein leerer Server überschreibt nie vorhandene lokale Daten.

## D. Geräte

**US-13 Handy**
Als Mobilnutzer:in möchte ich den Lebenslauf bequem mit dem Daumen bearbeiten, damit ich unterwegs arbeiten kann.
- Unter 900 px: Tabs „Bereiche / Editor / Vorschau“, Auswahl eines Bereichs öffnet den Editor.
- Kein seitliches Scrollen, die Vorschau passt in die Bildschirmbreite.
- Touch-Ziele mindestens 44 px, Eingabefelder 16 px (kein Zoom auf iOS).
- Der Speichern-Button bleibt über der Tab-Leiste sichtbar.

**US-14 Tablet**
Als Mobilnutzer:in möchte ich auf dem Tablet Editor und Vorschau nebeneinander sehen.
- 901–1200 px: schmale Icon-Leiste, Editor und Vorschau gleichzeitig.
- Hochkant-Tablets (≤ 900 px) nutzen das Tab-Layout.

**US-15 Desktop**
Als Bewerber:in möchte ich am Desktop drei Spalten mit beschrifteter Navigation und großer Vorschau.

## E. Betrieb

**US-17 Docker-Betrieb**
Als Betreiber:in möchte ich die App mit `docker compose up -d` starten, damit sie dauerhaft im Heimnetz läuft.
- Healthcheck vorhanden, Daten liegen im Volume `./data` und überleben Neustarts.

**US-18 Sicherheit**
Als Betreiber:in möchte ich, dass nur die App-Dateien ausgeliefert werden und fehlerhafte Anfragen abgewiesen werden.
- Server-Code, Daten und Pfad-Tricks (`../`) liefern 404.
- Ungültiges JSON → 400, zu große Anfragen → 413.

**US-19 Als App installierbar**
Als Mobilnutzer:in möchte ich die App zum Homescreen hinzufügen.
- Manifest, Icon, Theme-Farbe und `viewport-fit=cover` sind vorhanden.

**US-20 Backups**
Als Betreiber:in möchte ich tägliche Sicherungen des Lebenslaufs, damit ein Fehler rückgängig zu machen ist.
- Die erste Änderung des Tages sichert den Stand davor (letzte 7 Tage).

## F. Zielstelle (Stellenanzeige + KI)

**US-21 Stellenanzeige per Link analysieren**
Als Bewerber:in möchte ich den Link zu einer Jobanzeige einfügen und von einer KI analysieren lassen, damit ich sehe, was die Stelle wirklich verlangt.
- Die KI liefert Titel, Firma, Ort und konkrete Anforderungen (Muss/Wünschenswert) mit Synonymen.
- Es wird nur der Anzeigentext an die KI gesendet, nie mein Lebenslauf.
- Funktioniert auch auf dem Handy ohne seitliches Scrollen.

**US-22 ATS-Passung zur Stelle**
Als Bewerber:in möchte ich sehen, welche Anforderungen mein Lebenslauf abdeckt und welche fehlen, damit ich ihn gezielt anpassen kann.
- Grün = gefunden, rot = fehlt, grau = Soft Skills/Erfahrung (nicht bewertet).
- Muss-Anforderungen zählen dreifach, Wünschenswertes einfach.
- Der Gesamtwert besteht zu 40 % aus den allgemeinen Prüfungen und zu 60 % aus der Stellenpassung.
- Änderungen am Lebenslauf aktualisieren die Passung sofort.
- Tipps nennen fehlende Muss-Begriffe, mit Hinweis, nur wirklich vorhandene Fähigkeiten zu ergänzen.

**US-23 Ohne API-Key arbeiten**
Als Bewerber:in möchte ich die Funktion auch ohne KI-Schlüssel nutzen, indem ich den Anzeigentext einfüge.
- Eine einfache Begriffserkennung findet bekannte Technologien, Sprachen, Abschlüsse und Soft Skills (auch in Komposita wie „Englischkenntnisse“).
- Die Oberfläche kennzeichnet diese Analyse als „ohne KI“.

**US-24 Verschiedene Anzeigenseiten**
Als Bewerber:in möchte ich möglichst viele Jobseiten per Link nutzen können.
- Normales HTML, strukturierte Daten (JSON-LD `JobPosting`), Weiterleitungen und Seiten, die per JavaScript laden (Chromium-Rendering).

**US-25 Sicherer Abruf**
Als Betreiber:in möchte ich, dass der Server nicht für Angriffe auf mein Netzwerk missbraucht werden kann.
- Private/lokale Adressen, `file://`, Zugangsdaten im Link und ungewöhnliche Ports werden abgelehnt, auch nach Weiterleitungen.
- Die KI-Antwort wird gesäubert (kein HTML, Längen- und Mengenlimits) und in der Oberfläche nur als Text angezeigt.

**US-26 Verständliche Fehler**
Als Bewerber:in möchte ich bei Problemen eine klare Meldung und einen Ausweg.
- Login/Bot-Schutz oder leere Seiten → Hinweis, den Text einzufügen.
- KI-Fehler (Key abgelehnt, Dienst down, leere Antwort) → automatische einfache Analyse mit Hinweis.
- Limits: 10 Analysen pro Minute, Text höchstens 30.000 Zeichen.

**US-27 Analyse bleibt erhalten**
Als Bewerber:in möchte ich, dass die Zielstelle mit dem Lebenslauf gespeichert und auf allen Geräten sichtbar ist, und dass ich sie wieder entfernen kann (2 Klicks).

**US-28 Schlüssel bleibt geheim**
Als Betreiber:in möchte ich, dass der API-Key nur auf dem Server liegt und nie an Browser, Antworten oder Fehlermeldungen gelangt.

## G. Eigener API-Key (BYOK) und Import

**US-29 Eigenen API-Key verwalten**
Als Bewerber:in möchte ich meinen eigenen KI-Key eintragen, testen und wieder löschen, damit ich die KI-Funktionen auf eigene Kosten nutze, ohne dass jemand anderes meinen Key sieht.
- „Speichern & testen“ prüft die Verbindung mit einer Mini-Anfrage.
- Der Key wird nur maskiert angezeigt („Anzeigen“ blendet ihn ein) und nur im Browser gespeichert: dauerhaft oder bis der Tab geschlossen wird.
- Er steht nie im Lebenslauf, im Export, in der Server-Synchronisation oder in Antworten.
- Löschen braucht zwei Klicks.

**US-30 Anbieter wählen**
Als Bewerber:in möchte ich zwischen Claude, OpenAI und jedem OpenAI-kompatiblen Dienst (eigene URL) wählen.
- Standardmodelle: `claude-sonnet-5-5`, `gpt-5.6`. Bei eigener URL sind URL und Modell Pflicht.
- Ein eigener Key hat Vorrang vor einem Server-Key.

**US-31 Sicherheit bei eigenen URLs**
Als Betreiber:in möchte ich, dass über eigene API-URLs keine internen Adressen erreicht werden.
- Nur https und öffentliche Adressen (lokal nur mit `AI_ALLOW_LOCAL=1`), keine Zugangsdaten in der URL.
- Fehlermeldungen des Anbieters werden ohne Key weitergegeben.

**US-32 ATS-Prüfung nach Anzeige mit eigenem Key**
Als Bewerber:in möchte ich einen Link zur Stellenanzeige geben und die ATS-Prüfung mit meinem eigenen Key daran ausrichten.
- Ohne Key führt ein Link direkt zu den KI-Einstellungen.

**US-33 Alten Lebenslauf importieren**
Als Bewerber:in möchte ich ein altes Lebenslauf-PDF hochladen, damit die KI den Inhalt in die Struktur überträgt und ich daran weiterarbeiten kann.
- Vorschau mit Name, Stationen, Fähigkeiten, vor dem Übernehmen.
- Übernehmen ersetzt nur Inhalte (mit Rückfrage, wenn schon etwas da ist). Foto, Design und Zielstelle bleiben.
- „Import rückgängig machen“ und „Verwerfen“ sind möglich, auch am Handy.

**US-34 Import mit allen Anbietern**
Als Bewerber:in möchte ich den Import auch mit OpenAI oder einem kompatiblen Dienst nutzen.
- Claude bekommt das PDF als Dokument (auch Scans), andere Anbieter den ausgelesenen Text.
- Scans ohne Text bei Nicht-Claude-Anbietern: klare Meldung mit Tipp.

**US-35 Robuster Import**
Als Bewerber:in möchte ich bei Problemen verständliche Meldungen, und die KI-Ausgabe darf meinen Lebenslauf nicht beschädigen.
- Kein Key, kein PDF, kaputte Datei, zu groß (10 MB), KI-Fehler: jeweils eine eigene Meldung.
- KI-Ausgabe wird gesäubert (kein HTML/Skript, Typen geprüft, Mengen- und Längenlimits, Level 1–5).
- Eine ungültige JSON-Datei beim Laden lässt den Lebenslauf unverändert.

## H. Teilen per Link (Browser-Modus, ohne Server)

**US-36 App per Link nutzen**
Als Freund:in möchte ich die App über einen Link (GitHub Pages) oder durch Anklicken der Datei nutzen, ohne etwas zu installieren.
- Die App erkennt, dass kein Server da ist, und speichert nur lokal („Lokal gespeichert“), ohne Sync-Fehler.
- PDF über den Druckdialog. Die Stellenanalyse nimmt eingefügten Text, der Link ist optional zum Wiederfinden.

**US-37 KI direkt aus dem Browser (Claude)**
Als Freund:in möchte ich mit meinem eigenen Claude-Key Stellen analysieren und alte PDFs importieren, auch ohne Server.
- Aufrufe gehen direkt an api.anthropic.com (`anthropic-dangerous-direct-browser-access`). Gleiche Prompts und Schemas wie der Server.

**US-38 OpenAI und eigene URL im Browser**
Als Freund:in möchte ich auch OpenAI oder einen kompatiblen Dienst nutzen.
- Verbindungstest und Stellenanalyse funktionieren. Der PDF-Import ohne Server erklärt, dass er nur mit Claude geht.
- Fehler (Key abgelehnt, Dienst down, offline) werden verständlich und ohne Key angezeigt. Bei KI-Fehlern greift die einfache Analyse.

**US-39 Ohne Key gleiche Ergebnisse**
Als Freund:in ohne API-Key bekomme ich dieselbe einfache Analyse wie mit Server.

**US-40 Gleiche Sicherheit wie der Server**
Als Betreiber:in möchte ich, dass der Browser KI-Antworten genauso säubert wie der Server.
- Gleiches Ergebnis für dieselben (auch bösartigen) Eingaben. Gemeinsame Konstanten werden per `tools/sync_shared.py` übertragen und geprüft.

**US-41 Teilen ohne persönliche Daten**
Als Betreiber:in möchte ich den Link teilen, ohne meine Daten preiszugeben.
- `index.html` enthält keine persönlichen Daten, `.gitignore` schließt `data/` und `.env` aus, README mit „App öffnen“-Link.
- Kompletter Ablauf am Handy (Key, Daten, Stellenanalyse, Vorschau, PDF-Button) ohne Seitwärts-Scrollen.

**US-42 Als einzelne Datei teilen**
Als Betreiber:in möchte ich die App als eine HTML-Datei verschicken können, die allein per Doppelklick läuft.
- Keine Zusatzdateien nötig (Icon eingebettet, kein Manifest), keine persönlichen Daten.
- Daten, KI-Test, Stellenanalyse, Speichern (JSON), PDF (Druckdialog) und Neuladen funktionieren am PC und am Handy.
- Wird aus `index.html` erzeugt (`tools/build_standalone.py`), ein Test prüft, dass sie aktuell ist.

## I. Seitenlayout

**US-43 Alle Abschnitte gemeinsam formatieren**
Als Bewerber:in möchte ich die Größe aller Abschnitte auf einmal ändern, damit alles einheitlich bleibt.
- Ein Regler „Gesamtgröße“ (85–115 %) skaliert alle Abschnitte und den Kopfbereich gleich.
- Drei Abstandsstufen (Normal, Kompakt, Eng). „Alle gleich groß“ setzt Einzelgrößen zurück.
- Die Einstellungen bleiben gespeichert und gelten auch im PDF.

**US-44 Auf eine Seite bringen**
Als Bewerber:in möchte ich sehen, wie viele Seiten mein Lebenslauf hat, und ihn mit einem Klick auf eine Seite bringen, damit er nicht auf zwei Seiten gestreckt wird.
- Seitenzähler in der Vorschau, gleiche Seitenzahl wie im PDF. Eine gestrichelte Linie zeigt den Seitenumbruch und wird nicht gedruckt.
- „Auf 1 Seite einpassen“ wählt die größte passende Einstellung (mindestens 85 %). Passt es nicht, bleiben die Einstellungen unverändert, und die App nennt die längsten Abschnitte.
- Ab Seite 2 hat das PDF oben einen Rand. Funktioniert auch am Handy im Editor-Tab.

## J. Erscheinungsbild

**US-45 Verkaufsfertige Oberfläche**
Als Käufer:in einer Lizenz erwarte ich eine aufgeräumte, hochwertige Oberfläche, die auf jedem Gerät sauber aussieht.
- Eigenes Erscheinungsbild: dunkle Navigation, heller Editor, Vorschau als Blatt auf dem Tisch, Schrift Plus Jakarta Sans.
- ATS-Bewertung als Ring-Instrument mit Farbe nach Wert (rot, gelb, grün) und Kurzurteil.
- Keine doppelten IDs auf allen Seiten. Werkzeugleiste ohne Umbruch und ohne abgeschnittene Buttons von 1024 bis 1920 px.
- Sichtbarer Tastaturfokus, reduzierte Bewegung respektiert. Das Lebenslauf-Blatt selbst bleibt im Wozber-Stil.

**US-46 PDF ohne Browser-Extras**
Als Bewerber:in möchte ich ein sauberes PDF ohne Datum, Uhrzeit, Seitentitel oder Internetadresse am Rand.
- Das Dokument fordert beim Drucken keinen Browser-Rand an (`@page margin: 0`), dadurch druckt Chrome/Edge keine Kopf- und Fußzeilen.
- Den Abstand von 12 mm oben und unten auf jeder Seite erzeugt die App selbst (wiederholter Tabellenkopf und -fuß).
- Der Dateiname beim „Als PDF speichern“ ist der eigene Name (`Vorname_Nachname_Lebenslauf`), ein Hinweis erklärt den Fall anderer Browser.

**US-47 Kostenloser Gemini-Key**
Als Freund:in ohne Budget möchte ich die KI kostenlos mit Google Gemini nutzen.
- Eigener Anbieter „Google Gemini“ (native Schnittstelle, Key im Header `x-goog-api-key`). Funktioniert auch mit den neuen `AQ.`-Keys, die an der OpenAI-kompatiblen Schnittstelle abgelehnt werden.
- Stellenanalyse und PDF-Import (Gemini liest PDFs direkt), im Browser-Modus und mit Server.
- Wer `aistudio.google.com` als eigene URL einträgt, bekommt einen klaren Hinweis statt „nicht erreichbar“.
- Hinweis zum Datenschutz im kostenlosen Tarif.
- Der Modellname darf beliebig geschrieben sein, z. B. „Gemini 3.5 Flash Lite“ oder nur „Flash Lite“ (= `gemini-3.5-flash-lite`).

**US-48 KI überlastet: erneut versuchen**
Als Nutzer:in möchte ich bei einer Überlastung des KI-Anbieters (z. B. Gemini „high demand“, HTTP 503) nicht ratlos vor einer englischen Fehlermeldung stehen.
- Bei 429, 500, 502, 503, 504 und 529 wiederholt die App die Anfrage automatisch zweimal (nach 2 und 5 Sekunden, `Retry-After` wird beachtet). Browser und Server verhalten sich gleich.
- Scheitert es trotzdem, erklärt die Meldung auf Deutsch, dass der Anbieter überlastet und der API-Key in Ordnung ist. Bei Gemini kommt der Tipp, ein kleineres Modell zu nutzen.
- Ein Button „Erneut versuchen“ erscheint beim Key-Test, bei der Stellenanalyse und beim PDF-Import. Die Eingabe (Anzeigentext, PDF) bleibt erhalten.
- Bei echten Key-Fehlern (401/403) gibt es keinen Retry-Button, sondern den Hinweis, den Key zu prüfen.

**US-49 Stabile Stellenanalyse**
Als Bewerber:in möchte ich bei mehrmaliger Analyse derselben Anzeige verlässliche Ergebnisse statt starker Schwankungen.
- Die KI arbeitet mit klaren Regeln (bei Gemini zusätzlich Temperatur 0; aktuelle Claude-Modelle erlauben keine Temperatur): „must“ nur bei ausdrücklich verlangten Punkten, „is a plus“ und Ähnliches immer „nice“, keine erfundenen Begriffe.
- Wird dieselbe Anzeige erneut analysiert (gleicher Fingerabdruck des Texts) und weichen mindestens 20 % der Punkte ab, prüft die KI in einem zweiten Aufruf nur diese strittigen Punkte direkt am Anzeigentext nach.
- Bestätigte Punkte bleiben, erfundene fallen weg, die Gewichtung wird korrigiert. Eine Fehlanalyse lässt sich so durch erneutes Analysieren ausbessern.
- Die Meldung nennt, wie viele Punkte nachgeprüft, bestätigt und entfernt wurden. Browser und Server arbeiten identisch.

**US-50 Stabiler ATS-Score**
Als Bewerber:in möchte ich, dass dieselbe Anzeige mit demselben Lebenslauf immer denselben Score ergibt, egal wie die KI gerade antwortet.
- Die KI schlägt Begriffe nur vor, feste Regeln entscheiden. Begriffe ohne Beleg im Anzeigentext (auch keine Variante) fallen weg.
- Alle bekannten Fachbegriffe, Sprachen und Abschlüsse aus der Anzeige sind immer dabei (festes Gerüst).
- Must/Nice ergibt sich aus dem Abschnitt (Profil/Requirements = must, Aufgaben/Benefits = nice) und aus Signalwörtern: „preferably X“ macht X zu nice, „… is a plus“ alles davor, außer Satzteile mit Muss-Wort („Fluent English, German is a plus“).
- Feste Reihenfolge nach Position in der Anzeige. Browser und Server rechnen identisch.

**US-51 Sprachen mit Niveau**
Als Bewerber:in möchte ich, dass „Deutsch C1“ nicht mal gefunden und mal nicht gefunden wird, je nachdem wie die KI es schreibt.
- „Deutsch C1“, „Deutschkenntnisse (C1)“, „German“ und „Deutsch“ werden zu einer Anforderung „Deutsch“ zusammengefasst.
- Das geforderte Niveau liest die App aus dem Anzeigentext (C1, „fließend“, „verhandlungssicher“, „Grundkenntnisse“ …) und zeigt es am Chip („Deutsch · C1“).
- Abgleich mit dem Niveau im Lebenslauf: Muttersprache > C2 > C1 > … > A1. Liegt das eigene Niveau darunter, ist der Punkt rot mit Hinweis. Ist kein Niveau angegeben, wird nicht abgewertet.

**US-52 Doppelte Schlüsselwörter und Wiedererkennung per Link**
- „Python“, „Python-Kenntnisse“, „Python 3“ oder „Kenntnisse in Docker“ und „Docker“ werden zu einem Begriff zusammengefasst. Die anderen Schreibweisen bleiben als Varianten für den Abgleich erhalten.
- Dieselbe Anzeige wird am gleichen Text oder am gleichen Link erkannt, auch wenn sich die Seite leicht geändert hat. Dann werden Abweichungen zur letzten Analyse gezielt nachgeprüft (US-49).

**US-53 KI-Kontextabgleich mit dem Lebenslauf**
Als Bewerber:in möchte ich, dass auch sinngemäße Treffer zählen, etwa „1&2 Level Support“ für „IT-Support“.
- Basis bleibt der wörtliche Abgleich per Regeln. Danach prüft die KI ergänzend: Was fehlt wörtlich, ist aber im Kontext belegt? Welcher Treffer meint eventuell etwas anderes?
- Der Lebenslauf geht dafür ohne Name, E-Mail, Telefon, Adresse, Links, Foto und Referenzen an den KI-Anbieter.
- Ein Kontext-Treffer zählt nur mit wörtlichem Zitat, das die App im Lebenslauf wiederfindet. Verschwindet die Stelle aus dem Lebenslauf, zählt der Treffer nicht mehr. Zweifel ändern den Score nicht, erscheinen aber als Hinweis (⚠).
- Startet automatisch nach jeder KI-Analyse, per Button „Lebenslauf mit KI abgleichen“ jederzeit erneut. Kontext-Treffer haben einen gestrichelten Rahmen.

**US-54 ATS-Quote wie echte ATS-Systeme**
Als Bewerber:in möchte ich, dass die Quote für dieselbe Anzeige nicht davon abhängt, wie fein die KI die Anforderungen zerlegt.
- Studienrichtungen, die in einer Zeile als Alternativen stehen („Informatik, Data Science, Wirtschaftsinformatik oder vergleichbar“), bilden eine Gruppe. Eine davon reicht. „Master Computer Science“ wird zu Stufe „Master“ und Fach „Computer Science“.
- Feste Gewichte pro Bereich: Abschluss 20 %, Muss-Skills 45 %, Sprachen 15 %, Wünschenswert 20 %. Innerhalb eines Bereichs zählt der Anteil, leere Bereiche werden ausgelassen. Die Aufschlüsselung steht unter der Quote.
- Abschlüsse werden im Bildungsweg gesucht (plus Titel und Profil). Was nur im Soft-Skill-Abschnitt der Anzeige steht, wird nicht bewertet. KI-Begriffe bekommen die Schreibweisen aus dem Katalog („Informatik“ ↔ „Computer Science“).
- Testsammlung (`tests/fixtures/eval/eval.json`): 3 erfundene Lebensläufe × 3 Anzeigen × 3 abweichende KI-Antworten. Die Quote liegt im vorher festgelegten Bereich und schwankt höchstens um 6 Punkte.

**US-55 Begriffs-Katalog für DevOps, Softwareentwicklung und KI**
Als Bewerber:in im IT-Bereich möchte ich, dass gängige Fachbegriffe und ihre Synonyme sicher erkannt werden.
- Neu oder erweitert: CI/CD (Continuous Integration/Delivery, GitHub Actions, GitLab CI, Jenkins-Pipelines …), Testautomatisierung (Unit-, Integrations-, End-to-End-, Akzeptanz- und User-Story-Tests), Infrastructure as Code, Helm, Argo CD, Prometheus, Grafana, Monitoring, SRE, OOP, Design Patterns, Clean Code, Code Reviews, TDD, UML, Versionskontrolle, Software-Architektur, Datenstrukturen, Algorithmen, Requirements Engineering, Projektmanagement, Prompt Engineering, KI-Agenten, RAG, LangChain, LangGraph.
- Synonyme sind fachlich korrekt: User-Story-Tests zählen als Testautomatisierung, aber nicht als CI/CD.

**US-56 Stabile Quote bei wechselnder KI-Einordnung**
Als Bewerber:in möchte ich, dass dieselbe Anzeige nicht 62 %, 78 % und 27 % ergibt, nur weil die KI Begriffe anders einordnet.
- Der Katalog entscheidet über Name und Kategorie: „DevOps“ ist immer ein Skill. KI-Begriffe, die genau einen Katalog-Begriff enthalten („Cloud-Technologien“, „Immatrikulierter IT-Student“, „Erfahrung im Bereich DevOps“), werden auf diesen abgebildet.
- Katalog-Synonyme haben Vorrang und werden nicht mehr abgeschnitten (bis 16 Schreibweisen), „GitHub Actions“ erfüllt also CI/CD.
- Oberbegriffe zählen beim Abgleich mit dem Lebenslauf: Docker/Kubernetes erfüllen Containerisierung, AWS/Azure/GCP Cloud, Git Versionskontrolle, SQL-Datenbanken Datenbanken, Terraform/Ansible IaC.
- Ein Bereich bekommt sein volles Gewicht erst ab 3 Anforderungen. So kann ein einzelner Begriff nicht 45 % der Quote bestimmen.
- Testfall aus dem Praxistest in der Testsammlung: Die drei KI-Antworten ergeben jetzt dieselbe Quote (Schwankung ≤ 3 Punkte).

**US-57 Rechtschreibung automatisch (LanguageTool)**
Als Bewerber:in möchte ich Tippfehler finden, bevor ein Recruiter sie sieht, ohne dafür KI-Tokens zu verbrauchen oder einen Button suchen zu müssen.
- Der Browser unterstreicht Tippfehler direkt beim Schreiben (`spellcheck`, `lang="de"`), nicht in Name, E-Mail, Telefon, Ort und Links.
- Nach dem Speichern prüft LanguageTool (öffentliche API, kostenlos, kein Key) die Textfelder. Name, Kontaktdaten, Foto, Firmen und Technik-Felder werden nicht gesendet, Kontaktdaten im Text werden unkenntlich gemacht.
- Hinweise erscheinen oben im jeweiligen Abschnitt mit Textstelle: Übernehmen, Ignorieren, Ins Wörterbuch, alle übernehmen. Hinweise in anderen Abschnitten werden verlinkt. Jede Übernahme ist rückgängig machbar.
- Fachbegriffe aus dem Katalog, eigene Fähigkeiten, Firmen und Wörter wie PyTorch, C++ oder B.Sc. gelten nicht als Tippfehler. Stilhinweise, Anführungszeichen und Gedankenstriche werden nicht gemeldet.
- Nur geänderte Felder werden geprüft, Ergebnisse bleiben nach Neuladen gespeichert, mindestens 3 s zwischen Anfragen. Abschaltbar unter KI & Import.
- Die frühere KI-Rechtschreibprüfung (Button, `/api/spell`, Prüfskript) ist entfernt.

**US-58 Rückgängig und Wiederholen**
Als Bewerber:in möchte ich eine Änderung zurücknehmen können, wenn ich mich vertan habe, z. B. einen Eintrag gelöscht oder eine KI-Korrektur übernommen.
- Pfeile ↶ und ↷ in der Vorschau-Leiste, außerdem Strg+Z und Strg+Y (bzw. Strg+Umschalt+Z, auf dem Mac Cmd). Gilt für den ganzen Lebenslauf: Texte, Einträge, Reihenfolge, Design, KI-Übernahmen, Laden und Zurücksetzen.
- Im Eingabefeld bleibt Strg+Z beim Browser (einzelne Buchstaben), außerhalb wirkt es auf den Lebenslauf.
- Schnelle Folgeänderungen am selben Bereich (z. B. Regler ziehen) zählen als ein Schritt. Bis zu 50 Schritte.
- Der Verlauf bleibt nach Neuladen erhalten (lokal im Browser, Foto nur einmal gespeichert). Funktioniert gleich im Link, in der heruntergeladenen Einzeldatei und in Docker.

**US-59 Seitenränder und freie Größen**
Als Bewerber:in möchte ich das Layout selbst bestimmen, z. B. den unteren Rand etwas kleiner machen, statt dass der Lebenslauf wegen weniger Millimeter auf Seite 2 rutscht.
- Design & Layout → Seitenränder: oben, unten und links/rechts von 0 bis 40 mm, „Ränder auf Standard“ setzt zurück. Vorschau, Seitenzähler und PDF halten dieselben Ränder ein.
- Gesamtgröße 50–150 % per Regler oder Zahl, Abschnittsgrößen 50–150 %, Schriftgröße von Profil und Interessen 6–20 px.
- „Auf 1 Seite einpassen“ verkleinert zuerst nur den unteren Rand (bis 8 mm, Text bleibt gleich), dann Größe und Abstände (nicht unter 85 %), zuletzt beides mit 8 mm Rand.

**US-60 Bearbeiten statt neu anlegen, Niveau als Dropdown**
Als Bewerber:in möchte ich eine Fähigkeit oder Sprache korrigieren, wenn der ATS-Check etwas als fehlend markiert, ohne sie zu löschen und neu anzulegen.
- Niveau von Fähigkeiten und Sprachen per Dropdown.
- Jede Fähigkeit und Sprache hat wie alle anderen Einträge einen Bearbeiten-Knopf (Name und Niveau).
- Im ATS-Check sind fehlende Begriffe und zu niedrige Sprachniveaus anklickbar: vorhandener Eintrag öffnet sich zum Bearbeiten, sonst ist das Hinzufügen-Feld mit dem Begriff vorausgefüllt. Nicht erfüllte allgemeine Prüfungen haben einen Knopf „Bearbeiten“, der zum passenden Abschnitt springt.

**US-61 ATS erkennt Anforderungen an den Aufbau**
Als Bewerber:in möchte ich, dass „eigene Projekte“ als erfüllt gilt, wenn mein Lebenslauf einen Projekte-Abschnitt hat, auch wenn die Worte nicht wörtlich vorkommen.
- Eigene Projekte / Portfolio / Projekterfahrung → Abschnitt Projekte vorhanden
- Open Source → „Open-Source“ im Text oder Link zu GitHub/GitLab/Codeberg
- Programmiererfahrung → Programmiersprache unter Fähigkeiten oder Projekt-Technologien
- Praxis-/Berufserfahrung → Abschnitt Berufserfahrung vorhanden
- Der Beleg steht im Tooltip („erfüllt durch Abschnitt Projekte (4)“). Ohne Beleg bleibt die Anforderung offen.

**US-62 Aktuelle Claude-Modelle**
Als Bewerber:in mit Claude-Key möchte ich, dass Analyse, Import und Kontextabgleich auch mit aktuellen Modellen (z. B. claude-sonnet-5-5) funktionieren.
- Anfragen an Claude enthalten keine Temperatur und erzwingen kein Werkzeug (beides lehnen aktuelle Modelle mit HTTP 400 ab). Das Werkzeug wird per Anweisung verlangt.
- Ab Generation 5 mit effort „low“ und 2048 Tokens Reserve für das Mitdenken, ältere Modelle unverändert.
- Lehnt die KI ab (stop_reason „refusal“), erscheint eine verständliche Meldung. Browser und Server bauen identische Anfragen.

## K. Automatische Jobsuche (nur Docker/Python-Server, siehe docs/AUTOMATION_SPEC.md)

**US-63 Job-Feed**
Als Bewerber:in möchte ich passende Stellen automatisch finden lassen und nach Relevanz sortiert sehen, damit ich nicht selbst alle Portale durchsuchen muss.
- Unter „Suche & Automatik“ lege ich Wunschprofil, Suchbegriffe, Orte, Umkreis, Remote, Mindestgehalt, Ausschlusswörter, Art und Alter der Anzeige, Quellen (Bundesagentur, RSS) und die Relevanz-Schwelle fest. Ungültige Werte werden mit Grund abgelehnt.
- „Jetzt suchen“ läuft im Hintergrund. Doppelte Anzeigen (gleiche URL oder gleiche Stelle auf anderem Portal) werden nur einmal gespeichert; Hard-Filter sortieren per Code aus und nennen den Grund.
- Die Relevanz entsteht lokal per Embedding (kein API-Key nötig). 👍/👎 verschiebt die Bewertung ähnlicher Stellen sofort.
- Im Browser-Modus ohne Server sind diese Bereiche ausgeblendet.

**US-64 KI-Prüfung**
Als Bewerber:in möchte ich, dass relevante Stellen von der KI geprüft und ihre Anforderungen erkannt werden, damit ich nur Stellen sehe, die wirklich passen, und weiß, was verlangt wird.
- Unter „Suche & Automatik“ hinterlege ich meinen Anthropic-Key (wird nur maskiert angezeigt, bleibt auf dem Server) und wähle, ob die Batch API genutzt wird (50 % günstiger, Ergebnis nach Minuten bis Stunden). Ungültige Eingaben werden mit Grund abgelehnt, meine Eingaben bleiben dabei stehen.
- Nach jeder Suche startet die Prüfung selbst, „KI-Prüfung“ startet sie von Hand. Nur Stellen über der Relevanz-Schwelle werden verifiziert (Sonnet: Fachrichtung, Seniorität, harte Ausschlussgründe, mit meinem Lebenslauf und Wunschprofil), nur passende danach extrahiert (Haiku: nur der Anforderungsteil der Anzeige → Muss, Kann, Keywords).
- Im Job-Feed sehe ich den Stand der Prüfung, je Stelle „passt laut KI“ mit Begründung und die erkannten Muss-/Kann-Anforderungen. Verworfene Stellen verschwinden aus „Aktuell“ und stehen mit Grund unter „Von der KI verworfen“.
- Fehler (kein Key, Key abgelehnt, ungültige Antwort) werden angezeigt; eine Stelle wird höchstens zweimal versucht. Kosten jedes Aufrufs werden protokolliert.

**US-65 Anbieterwahl und Review-Queue**
Als Bewerber:in möchte ich die KI-Schritte auch ohne Anthropic-Key nutzen und vor einer Bewerbung sehen, welche Anforderungen ich erfülle, damit ich Lücken ehrlich klären kann.
- Unter „Suche & Automatik“ wähle ich den KI-Anbieter: Anthropic Claude, Google Gemini, OpenAI oder Ollama/OpenAI-kompatibel (mit API-URL). Key und Modell gelten dann für alle Schritte, ohne Batch API. Ein Wechsel des Anbieters lässt meine anderen Eingaben stehen.
- Nach der Extraktion gleicht der Code die Anforderungen mit Lebenslauf und Skill-Datenbank ab. Nur was offen bleibt, ordnet die KI ein; Belege müssen wörtlich im Lebenslauf stehen.
- Die Review-Queue zeigt die bewerbungsreifen Stellen mit Muss-/Kann-Anforderungen (✓ erfüllt, ? offen, ✗ fehlt) und dem Anteil erfüllter Muss-Anforderungen. Ich kann eine Stelle verwerfen.
- Offene Fragen beantworte ich mit „Habe ich“ (optional mit Beleg), „Ähnliches reicht“, „Habe ich nicht“ oder „Überspringen“. Jede Antwort landet in der Skill-Datenbank, gefragt wird nie doppelt. Einträge der Skill-Datenbank kann ich hinzufügen und löschen.

**US-66 Anpassen, Anschreiben, Freigabe**
Als Bewerber:in möchte ich meinen Lebenslauf pro Stelle gezielt anpassen lassen, ohne dass etwas erfunden wird, und selbst entscheiden, was rausgeht.
- „Lebenslauf anpassen“ erzeugt wenige Änderungen als Vorher/Nachher. Der Code übernimmt nur Änderungen, deren alter Text wörtlich im Lebenslauf steht und die keine unbelegten Fachbegriffe einführen; die anderen sehe ich mit Grund. Mein Master-Lebenslauf bleibt unverändert, jede Anpassung ist eine eigene Version.
- Jede Änderung kann ich zurücknehmen oder neu anpassen lassen.
- Optional erstellt die KI ein Anschreiben, das ich bearbeiten kann. Unbelegte Fachbegriffe darin werden markiert.
- „Freigeben“ markiert die Bewerbung als fertig; jede spätere Änderung hebt die Freigabe auf. Das PDF der angepassten Version kann ich herunterladen.

**US-67 Versand und Tracker**
Als Bewerber:in möchte ich freigegebene Bewerbungen aus der App verschicken und sehen, wo jede Bewerbung steht.
- Im Tab „E-Mail-Versand“ trage ich mein eigenes Postfach ein (SMTP-Server, Port, Benutzer, Passwort, Absender, STARTTLS) und ein Wochenlimit. Das Passwort bleibt auf dem Server und wird nur maskiert angezeigt. Auto-Versand ist standardmäßig aus.
- In der Review-Queue trage ich Empfänger und Betreff ein (Adressen aus der Anzeige werden vorgeschlagen, der Betreff ist vorausgefüllt). Empfänger und Betreff ändern die Freigabe nicht.
- Erst nach der Freigabe erscheint „Per E-Mail senden“ (mit Rückfrage). Die E-Mail enthält das Anschreiben als Text und den angepassten Lebenslauf als PDF. Fehler (z. B. falsches Passwort, abgelehnter Empfänger, Wochenlimit) sehe ich an der Bewerbung; sie bleibt freigegeben.
- Für Bewerbungen über ein Portal lade ich das PDF herunter, bewerbe mich in der Anzeige und klicke „Manuell beworben“.
- Der Tab „Tracker“ zeigt Freigegeben, Gesendet, Antwort, Interview und Absage mit Datum und Weg (E-Mail oder manuell); den Status nach dem Versand ändere ich dort selbst.

**US-68 Gleiche KI wie bei „KI & Import“**
Als Bewerber:in möchte ich für die Automatik nicht noch einmal Anbieter und Key eintragen.
- Habe ich unter „KI & Import“ einen Key, zeigt „Suche & Automatik“ einen Haken „Gleiche KI wie unter KI & Import“. Mit Haken werden Anbieter, Modell und Key beim Speichern übernommen; die eigenen Felder sind ausgeblendet. Der Haken bleibt gespeichert.

**US-69 Weitere Jobbörsen**
Als Bewerber:in möchte ich mehr Stellen als nur die der Bundesagentur sehen, ohne gegen Regeln anderer Seiten zu verstoßen.
- Unter „Suche & Automatik“ schalte ich Arbeitnow (ohne Key, standardmäßig an) und Adzuna (sammelt Anzeigen vieler Jobbörsen; kostenlose App-ID und Key, nur maskiert angezeigt) ein.
- Im Job-Feed steht bei jeder Stelle die Quelle.
- StepStone, LinkedIn, Indeed, XING und Stellenwerk erlauben kein automatisches Auslesen. Im Job-Feed öffnen Knöpfe dort meine Suche (Suchbegriff änderbar, Ort und Umkreis aus dem Profil).

**US-70 Art der Stelle**
Als Werkstudent möchte ich keine Vollzeitstellen im Feed haben, damit ich nicht jede mit 👎 bewerten muss.
- Unter „Suche & Automatik“ wähle ich im Dropdown „Art der Stelle“ eine oder mehrere Arten (Vollzeit, Teilzeit, Werkstudent, Minijob, Praktikum/Trainee, Ausbildung/Duales Studium; nichts = egal). Das frühere Feld „Art der Stelle“ (Angebotsart der Bundesagentur) ist darin aufgegangen.
- Erkannt wird sie am Titel (hat Vorrang), an den Angaben der Jobbörse (Bundesagentur: Arbeitszeit, Adzuna: Vertragsart, Arbeitnow: Job-Typ) und am Text. Bei der Bundesagentur sucht die App zusätzlich direkt nach „Werkstudent“ und filtert die übrigen Abfragen nach Teilzeit/Minijob.
- Unpassende Stellen landen gar nicht erst im Feed, sondern unter „Aussortiert“ mit Grund. Schon gefundene Stellen werden beim Speichern nachsortiert; nehme ich den Haken weg, kommen sie zurück. Der Job-Feed zeigt, wie viele wegen der Anstellungsart aussortiert wurden.

**US-71 Übersicht und Prüflauf**
Als Nutzer möchte ich auf einen Blick sehen, wie viele Stellen gefunden und wie viele Bewerbungen raus sind, was es gekostet hat und ob irgendwo etwas hängt.
- Tab „Übersicht“: Funnel (Gefunden → Nach Filter → Relevant → Von der KI bestätigt → Bewerbungsreif → Gesendet → Antwort → Interview), KI-Kosten (gesamt, 30 Tage, pro Bewerbung), letzte und nächste automatische Suche.
- Prüflauf nach jeder Suche (nur Code, kostenlos) und per Knopf: offene KI-Batches, Versandfehler, Freigaben ohne Versand, Bewerbungen lange ohne Antwort, liegengebliebene Entwürfe/Stellen, offene Fragen, fehlgeschlagene Suche, überfälliger Zeitplan. Auf Wunsch fasst die KI (Schritt „Prüflauf“) die Befunde zusammen; sie bekommt nur die Befunde.
- Unter „Suche & Automatik“ wähle ich, wie oft automatisch gesucht wird (aus, 6/12 Stunden, täglich, 2 Tage, wöchentlich). Ohne Wunschprofil sucht der Zeitplan nicht.

**US-72 Test-Postfach**
Als Bewerber:in möchte ich ausprobieren, wie meine Bewerbungs-E-Mails ankommen, ohne dass etwas an eine Firma geht.
- Das Test-Postfach ist Mailpit, ein optionaler Docker-Dienst (`docker compose --profile test up -d`). Es fängt jede E-Mail ab, stellt nichts zu und zeigt sie unter http://localhost:8025 mit Anhang an.
- Im Tab „E-Mail-Versand“ schalte ich den Test-Modus ein (Server `mailpit`, Port 1025, Web-Adresse). Dann geht jede E-Mail nur ins Test-Postfach: ohne Login, ohne Wochenlimit, ohne Auto-Versand. Ein Hinweis mit Link zum Postfach steht im E-Mail-Versand, in der Review-Queue und im Tracker.
- „Testmail senden“ schickt meinen aktuellen Lebenslauf als PDF mit Beispieltext ins Test-Postfach.
- In der Review-Queue heißt der Knopf „Ans Test-Postfach senden“, auch ohne Empfänger. Danach steht ein Link zur Mail im Postfach da. Die Bewerbung bleibt freigegeben und zählt nicht als gesendet; versendet wird nur per Klick.
- Das PDF einer Bewerbung (Versand, Probe, Download in der Review-Queue) wird bevorzugt auf 1 Seite eingepasst wie mit „Auf 1 Seite einpassen“: erst unterer Rand, dann Größe bis 85 % und engere Abstände. Passt es auch dann nicht, bleibt es bei 2 Seiten in normaler Größe. Der Master-Lebenslauf und sein normaler PDF-Export bleiben unverändert.

**US-73 Kein Datenverlust beim Sync**
- Ist der Server nicht erreichbar, bleibt die Änderung im Browser, „Sync ✗“ erscheint auf jeder Bildschirmgröße, und die Übertragung wird wiederholt. Beim nächsten Öffnen gewinnt der noch nicht übertragene Stand.
- Wurde der Lebenslauf inzwischen auf einem anderen Gerät geändert, fragt die App, welche Version gelten soll. Nichts wird still überschrieben.

**US-74 Eingaben gehen nicht verloren**
- Persönliche Daten, Zusammenfassung und Interessen landen beim Tippen sofort im Lebenslauf. Offene Formulare werden gesichert, wenn man woanders hinklickt.
- Neue Einträge landen zeitlich passend (neueste zuerst), Pfeile ändern die Reihenfolge. Zurücksetzen und Laden lassen sich rückgängig machen.

**US-75 Dateien von außen**
- JSON-Dateien, Server-Stand und Browser-Speicher werden auf bekannte Felder und Typen geprüft. Eingeschleuster Code wird nicht ausgeführt, kaputte Dateien ändern nichts.

**US-76 Review-Queue ohne Überraschungen**
- „Freigeben“ und „Senden“ nehmen ungespeicherten Text, Empfänger und Betreff mit. „Neu schreiben“ fragt vorher nach. Verworfene Stellen und gelöschte Skills lassen sich zurückholen.
- Lassen sich die Einstellungen nicht laden, steht dort eine Meldung mit „Erneut versuchen“.

**US-77 Gleiche Analyse in Python und Browser**
- Überschriften, Verneinungen („keine SAP-Kenntnisse nötig“) und Sprachniveaus werden mit und ohne Server gleich erkannt.

**US-78 Seitenzahl und Tastatur**
- Die angezeigte Seitenzahl entspricht dem PDF, auch wenn Einträge als Ganzes auf die nächste Seite rutschen.
- Dialog, Schalter und Farben sind per Tastatur bedienbar, der Fokus bleibt nach Aktionen erhalten.

**US-79 Reihenfolge der Abschnitte**
Als Bewerber:in möchte ich die Abschnitte frei anordnen, damit das Wichtigste für die Stelle oben steht.
- Unter „Abschnitte verwalten“ verschiebe ich Abschnitte per Griff (Maus und Touch) oder mit Pfeilen (auch per Tastatur). Vorschau und PDF übernehmen die Reihenfolge sofort.
- Die Reihenfolge wird mit dem Lebenslauf gespeichert und synchronisiert; Rückgängig und „Standard-Reihenfolge“ stellen sie wieder her.
- Ältere Lebensläufe ohne gespeicherte Reihenfolge sehen aus wie bisher.

**US-80 PDF bleibt auf einer Seite**
Als Bewerber:in möchte ich, dass mein PDF nach späteren Änderungen nicht wieder auf eine zweite Seite rutscht.
- Der PDF-Export (Server und Druckdialog) verkleinert einen überstehenden Lebenslauf so weit wie nötig, höchstens bis 85 %, und meldet das. Vorschau und PDF stimmen danach überein.
- Passt es auch dann nicht, bleibt das Layout unverändert. Unter „Design & Layout“ oder direkt in der Meldung lässt sich die Automatik abschalten.
- Hinweise der App werden nicht mitgedruckt.

**US-81 PDF in Safari**
Als Bewerber:in mit Mac, iPhone oder iPad möchte ich ein sauberes PDF ohne zweite Seite und ohne Browser-Kopfzeilen.
- Ohne Server erzeugt die App das PDF in Safari direkt aus der Vorschau, ohne Druckdialog: echter Text, gleiche Seitenzahl, Umbrüche und Ränder.
- Enthält der Lebenslauf Zeichen, die den PDF-Standardschriften fehlen (z. B. ş oder Emojis), öffnet sich wie bisher der Druckdialog.

**US-82 Anschreiben im klaren Stil**
Als Bewerber:in möchte ich ein schlichtes Anschreiben, in dem Anschrift, Anrede und Text zur Stelle passen.
- Der Bereich „Anschreiben“ zeigt den Brief in der Vorschau und erzeugt ein eigenes PDF, mit Server, per Druckdialog und in Safari. Der Lebenslauf und sein Design bleiben unverändert.
- Anschrift und Anrede entstehen aus denselben Angaben. Textbausteine mit Platzhaltern übernehmen Firma, Stelle und Angaben aus dem Lebenslauf; Fehlendes ist rot und wird vor dem PDF gemeldet.
- Die Anschrift liegt im Sichtfenster (DIN 5008, Form B). Etwas zu lange Briefe werden auf eine Seite verkleinert.
- Firma und Stelle lassen sich aus der Stellenanzeige übernehmen, mit Docker auch der KI-Text aus der Review-Queue. Rückgängig ist möglich.

**US-83 KI-Einrichtung beim ersten Start**
Als Einsteiger:in möchte ich beim ersten Öffnen einfach auswählen, ob und mit welcher KI ich arbeite.
- Vor der ersten Nutzung fragt ein Fenster: Google Gemini (empfohlen), andere KI oder ohne KI. Es erscheint einmal pro Browser und nicht, wenn schon ein Key im Browser oder auf dem Server liegt.
- Gemini und die anderen Anbieter haben eine nummerierte Anleitung mit direktem Link zur Key-Seite. Der Key wird vor dem Speichern getestet; ein abgelehnter Key wird nicht gespeichert.
- Passt der Key erkennbar zu einem anderen Anbieter, nimmt die App diesen. Ist der Anbieter nur überlastet, lässt sich der Key trotzdem speichern.
- Unter „KI & Import“ lässt sich die Einrichtung jederzeit erneut öffnen, solange kein Key hinterlegt ist.

## Definition of Done
Alle Stories grün in `tests/test_stories.py`, keine JavaScript-Fehler in der Konsole, Layout ohne horizontales Scrollen bei 390, 820, 1024 und 1440 px.
