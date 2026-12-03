"""Prüft die KI-Rechtschreibprüfung mit einem echten Modell gegen einen Testsatz mit bekannten Fehlern und Fallen.

Aufruf (der Key wird nur aus der Umgebung gelesen, nie gespeichert):
    Windows PowerShell:  $env:AI_KEY="dein-key"; python tools/eval_spellcheck.py --provider gemini
    Linux/macOS:         AI_KEY=dein-key python tools/eval_spellcheck.py --provider gemini
Optional: --model gemini-3.8-flash   --pause 4   (Sekunden zwischen Anfragen, wegen der Limits im Gratis-Tarif)
"""
import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import ai  # noqa: E402
import jobs  # noqa: E402


def found(items, err):
    return any(err["key"].lower() in it["wrong"].lower() and err["fix"].lower() in it["right"].lower() for it in items)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--provider", default="gemini", choices=sorted(ai.PROVIDERS))
    ap.add_argument("--model", default="")
    ap.add_argument("--pause", type=float, default=4.0)
    a = ap.parse_args()
    key = os.environ.get("AI_KEY", "").strip()
    if not key:
        sys.exit("Bitte den Key in der Umgebungsvariable AI_KEY setzen (siehe Hilfe: --help).")
    cfg = ai.resolve({"X-AI-Key": key, "X-AI-Provider": a.provider, "X-AI-Model": a.model})
    cases = json.loads((ROOT / "tests" / "fixtures" / "eval" / "spelling.json").read_text(encoding="utf-8"))["cases"]
    hit = total = fp = 0
    print(f"Modell: {cfg['provider']} · {cfg['model']}\n")
    for n, c in enumerate(cases, 1):
        if n > 1:
            time.sleep(a.pause)
        try:
            items = jobs.spell_cv(cfg, c["text"])["items"]
        except ai.AiError as e:
            print(f"[{n}] Fehler: {e}")
            continue
        ok = [e for e in c["errors"] if found(items, e)]
        extra = [it for it in items if not any(e["key"].lower() in it["wrong"].lower() for e in c["errors"])]
        hit, total, fp = hit + len(ok), total + len(c["errors"]), fp + len(extra)
        print(f"[{n}] {len(ok)}/{len(c['errors'])} gefunden" + (f", {len(extra)} falsche Korrektur(en)" if extra else ""))
        for e in c["errors"]:
            if e not in ok:
                print(f"     übersehen: {e['key']} → {e['fix']}")
        for it in extra:
            print(f"     falsch: {it['wrong']} → {it['right']}")
    rate = hit / total * 100 if total else 0
    good = rate >= 80 and fp <= 2
    print(f"\nGefunden: {hit}/{total} ({rate:.0f} %) · falsche Korrekturen: {fp}")
    print("Ergebnis: gut einsetzbar" if good else "Ergebnis: nicht zuverlässig genug (Ziel: mindestens 80 % gefunden, höchstens 2 falsche Korrekturen)")
    sys.exit(0 if good else 1)


if __name__ == "__main__":
    main()
