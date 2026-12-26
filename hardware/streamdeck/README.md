# Streamdeck

Kabelloses Streamdeck mit 8 mechanischen Tasten. Ein ESP32-S3 schickt die Tastendrücke per Bluetooth (BLE) an den PC, Strom kommt aus einer USB-Powerbank.

![Streamdeck ohne Tastenkappen](visualisierung/ansicht.png)

## Inhalt

| Ordner | Was drin ist |
| --- | --- |
| [`schaltplan/`](schaltplan) | Schaltplan als [SVG](schaltplan/schaltplan.svg) und [PNG](schaltplan/schaltplan.png) |
| [`visualisierung/`](visualisierung) | [Drehbares 3D-Modell](visualisierung/streamdeck_zusammenbau.stl), Bilder und das Skript dazu |
| [`druckdateien/`](druckdateien) | [3MF mit allen Teilen](druckdateien/streamdeck_gehaeuse_v3.3mf) und einzelne STLs |
| [`firmware/`](firmware/StreamDeck_ESP32S3) | [Arduino-Sketch](firmware/StreamDeck_ESP32S3/StreamDeck_ESP32S3.ino) für den ESP32-S3 |
| [`pc/`](pc) | [Python-Skript](pc/streamdeck_bridge.py) für Windows mit [Einstellungen](pc/config.json) und Startdateien |

Tastenkappen sind nicht enthalten, es passen die mit MX-Aufnahme.

**Reihenfolge:** [drucken](#drucken), [zusammenbauen](#zusammenbauen) und verdrahten, [Sketch hochladen](#1-sketch-hochladen), [PC einrichten](#2-pc-einrichten).

## Teileliste

| Anzahl | Teil | Hinweis |
| --- | --- | --- |
| 1 | ESP32-S3-DevKitC-1 oder baugleich | 47 bis 70 mm lang, bis 29 mm breit |
| 8 | MX-kompatible Schalter | Ausschnitt 14,1 × 14,1 mm |
| 4 | Schraube M3×16, Zylinderkopf | Gehäuse, von oben |
| 1 | Schraube M3×8, Kopf höchstens 2,4 mm hoch | Platinen-Anschlag, von unten |
| 4 | Gummifuß, 10 mm Durchmesser | selbstklebend, etwa 2,8 mm hoch |
| 1 | USB-C-Kabel | Stecker höchstens 7 mm dick |
| 1 | USB-Powerbank, 5 V | |
| ca. 2 m | Litze 0,14 mm² | am besten zwei Farben |

Werkzeug: Lötkolben, Innensechskant 2 und 2,5 mm, Messschieber.

## Schaltplan

![Schaltplan](schaltplan/schaltplan.png)

| Taste | GPIO | Pin an J1 | Funktion |
| --- | --- | --- | --- |
| 1 | 4 | 4 | Mikrofon stumm |
| 2 | 5 | 5 | Ton stumm |
| 3 | 6 | 6 | Leiser |
| 4 | 7 | 7 | Lauter |
| 5 | 9 | 15 | Stud.IP |
| 6 | 11 | 17 | YouTube |
| 7 | 10 | 16 | Monitor 2 |
| 8 | 12 | 18 | Monitor 1 |
| alle | GND | 22 | gemeinsame Masse |

- Jeder Taster verbindet seinen GPIO mit GND. Der Sketch nutzt `INPUT_PULLUP`, externe Widerstände sind nicht nötig.
- Die Pinnummern gelten für das [DevKitC-1 von Espressif](https://docs.espressif.com/projects/esp-dev-kits/en/latest/esp32s3/esp32-s3-devkitc-1/user_guide_v1.1.html). Bei Nachbauten zählt der Aufdruck auf der Platine.
- **Achtung:** Neben GND liegt der 5-V-Pin. Vor dem ersten Einschalten mit dem Multimeter prüfen, dass zwischen 5 V und GND und zwischen 3V3 und GND kein Kurzschluss ist. Wird ein Kabel warm, sofort USB abziehen.

## Drucken

![Explosionsansicht](visualisierung/explosion.png)

| Teil | Datei | Maße in Drucklage | Wände | Füllung |
| --- | --- | --- | --- | --- |
| Gehäuse | [`gehaeuse.stl`](druckdateien/gehaeuse.stl) | 104 × 89,8 × 34,4 mm | 3 | 20 % |
| Bodenplatte | [`bodenplatte.stl`](druckdateien/bodenplatte.stl) | 104 × 86 × 29,8 mm | 3 | 20 % |
| Platinen-Anschlag | [`anschlag.stl`](druckdateien/anschlag.stl) | 28 × 7,8 × 10,1 mm | 4 | 40 % |

- Material PLA oder PETG, Schichthöhe 0,2 mm, keine Stützen.
- Alle Teile liegen schon richtig herum. Beim Gehäuse zeigt die schräge Oberseite nach unten aufs Druckbett.
- Zuerst nur einen Schalter-Ausschnitt drucken und einen Schalter zur Probe einrasten.

## Zusammenbauen

![Bodenplatte mit eingesetzter Platine](visualisierung/innenleben.png)

1. Die acht Schalter von oben ins Gehäuse drücken, bis sie einrasten. Die Beinchen zeigen nach hinten.
2. Den Anschlag über das Langloch der Bodenplatte stellen, mit der Nase nach hinten.
3. Die Platine kopfüber einlegen: Stiftleisten nach oben, USB-Buchsen nach hinten.
4. Den Anschlag an die Platine schieben und von unten mit der M3×8 festschrauben.
5. Je ein Beinchen aller Schalter miteinander verbinden und an GND löten.
6. Das andere Beinchen jedes Schalters nach der Tabelle oben an seinen GPIO löten. Dupont-Stecker sind unter den Tasten zu hoch.
7. Alle acht Tasten testen, bevor das Gehäuse zugeht.
8. Das Gehäuse aufsetzen, ohne Kabel einzuklemmen, und die vier M3×16 von oben handfest eindrehen. Sie schneiden ihr Gewinde selbst in den Kunststoff.
9. Die Gummifüße in die Mulden an der Unterseite kleben.

## Einrichten

### 1. Sketch hochladen

1. In der Arduino IDE im Boardverwalter **esp32** von Espressif installieren (geprüft mit Version 3.3.13). Weitere Bibliotheken sind nicht nötig.
2. [`StreamDeck_ESP32S3.ino`](firmware/StreamDeck_ESP32S3/StreamDeck_ESP32S3.ino) öffnen.
3. Unter *Werkzeuge* das Board **ESP32S3 Dev Module** und den COM-Port wählen, dann hochladen.
4. Zum Testen den seriellen Monitor mit 115200 Baud öffnen. Jeder Tastendruck erscheint dort als Befehl, zum Beispiel `CMD_MUTE`.

### 2. PC einrichten

Voraussetzung: Windows 10 oder 11 mit Bluetooth und [Python](https://www.python.org/downloads/) ab 3.12 (bei der Installation „Add python.exe to PATH“ anhaken).

```bat
cd pc
pip install -r requirements.txt
python streamdeck_bridge.py
```

Sobald „Verbunden“ erscheint, funktionieren die Tasten. Das Streamdeck muss nicht in den Windows-Einstellungen gekoppelt werden.

- **Ohne Fenster starten oder beenden:** `streamdeck_toggle.vbs` doppelklicken.
- **Mit Windows starten:** `Win + R`, `shell:startup` eingeben und dort eine Verknüpfung zu `start_silent.vbs` ablegen.

### 3. Tasten anpassen

[`pc/config.json`](pc/config.json):

- `LINKS`: Webseite je Befehl. Bei `CMD_STUDIP` die Adresse der eigenen Hochschule eintragen.
- `SCREENS`: Zeigen die Monitor-Tasten den jeweils falschen Bildschirm, `internal` und `external` tauschen.

Welche Taste welchen Befehl schickt, steht oben im Sketch unter `buttonCommands`. Für eine weitere Webseite dort zum Beispiel `CMD_GITHUB` eintragen und denselben Namen unter `LINKS` ergänzen. `CMD_PLAY` (Play/Pause) ist im PC-Skript schon vorbereitet.

## 3D-Ansichten

Das [3D-Modell](visualisierung/streamdeck_zusammenbau.stl) lässt sich direkt auf GitHub drehen und zoomen. Es ist nur zum Ansehen, nicht zum Drucken. Platine, Schalter und Schrauben sind darin vereinfacht.

| Rückseite mit USB-Öffnung | Schnitt von der Seite |
| --- | --- |
| ![Rückseite](visualisierung/rueckseite.png) | ![Schnitt](visualisierung/schnitt.png) |

Bilder, STLs und 3D-Modell neu erzeugen:

```bash
pip install -r visualisierung/requirements.txt pyvista
python visualisierung/build.py
```
