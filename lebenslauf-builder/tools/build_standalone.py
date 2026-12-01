#!/usr/bin/env python3
"""Baut Lebenslauf-Builder.html: eine einzelne Datei zum Teilen (Doppelklick, Mail, USB-Stick, beliebiger Webspace).
Gleiche App wie index.html, nur ohne Verweise auf Zusatzdateien (Icon eingebettet, kein Manifest).
Aufruf nach Änderungen an index.html:  python tools/build_standalone.py   (Test: --check)"""
import base64
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "Lebenslauf-Builder.html"


def build():
    s = (ROOT / "index.html").read_text(encoding="utf-8")
    icon = (ROOT / "icon.svg").read_bytes()
    icon = re.sub(rb"\s*xmlns:c2pa=\"[^\"]*\"", b"", icon)
    data = "data:image/svg+xml;base64," + base64.b64encode(icon).decode()
    s = s.replace('<link rel="manifest" href="manifest.webmanifest">\n', "")
    s = s.replace('<link rel="icon" href="icon.svg" type="image/svg+xml">',
                  f'<link rel="icon" href="{data}" type="image/svg+xml">\n<link rel="apple-touch-icon" href="{data}">')
    assert "manifest.webmanifest" not in s and 'href="icon.svg"' not in s
    return s


if __name__ == "__main__":
    s = build()
    if "--check" in sys.argv:
        sys.exit(0 if OUT.exists() and OUT.read_text(encoding="utf-8") == s else 1)
    OUT.write_text(s, encoding="utf-8")
    print(f"{OUT.name} erstellt ({len(s.encode()) // 1024} KB)")
