#!/usr/bin/env python3
"""Überträgt Prompts, Werkzeug-Schemas und Begriffslisten aus jobs.py/ai.py in index.html,
damit Browser-Modus (GitHub Pages) und Server exakt gleich arbeiten.
Aufruf nach Änderungen an jobs.py/ai.py:  python tools/sync_shared.py   (Test: --check)"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import ai  # noqa: E402
import jobs  # noqa: E402
from auto import settings as auto_settings  # noqa: E402

START, END = "/*SHARED-START*/", "/*SHARED-END*/"


def shared():
    return {
        "categories": sorted(jobs.CATEGORIES),
        "categoriesOrder": jobs.CATEGORIES_ORDER,
        "maxReq": jobs.MAX_REQ,
        "maxText": jobs.MAX_TEXT,
        "relax": sorted(jobs._RELAX),
        "known": [[t, c, v] for t, c, v in jobs.KNOWN],
        "langs": [list(x) for x in jobs.LANGS],
        "mustH": jobs._MUST_H.pattern, "niceH": jobs._NICE_H.pattern,
        "otherH": jobs._OTHER_H.pattern, "mustW": jobs._MUST_W.pattern,
        "notMust": jobs._NOT_MUST.pattern, "neg": jobs._NEG.pattern, "seg": jobs._SEG.pattern, "levelSep": jobs.LEVEL_SEP, "bullet": jobs.BULLET,
        "langTail": jobs.LANG_TAIL, "cased": jobs.CASED, "maxField": jobs.MAX_FIELD,
        "nicePost": jobs._NICE_POST.pattern, "nicePre": jobs._NICE_PRE.pattern,
        "levelWords": [list(x) for x in jobs.LEVEL_WORDS],
        "studyLine": jobs.STUDY_LINE.pattern, "degreeLevel": jobs.DEGREE_LEVEL, "softH": jobs.SOFT_H.pattern, "implies": jobs.IMPLIES, "maxVar": jobs.MAX_VAR,
        "stem": jobs.STEM, "matchSystem": jobs.MATCH_SYSTEM, "matchTool": jobs.MATCH_TOOL,
        "contactPats": [jobs._EMAIL, jobs._URL, jobs._PHONE],
        "jobSystem": jobs.SYSTEM, "jobTool": jobs.TOOL,
        "verifySystem": jobs.VERIFY_SYSTEM, "verifyTool": jobs.VERIFY_TOOL, "reconcileMin": jobs.RECONCILE_MIN,
        "truncated": ai.TRUNCATED, "importTokens": ai.IMPORT_TOKENS, "importTimeout": ai.IMPORT_TIMEOUT, "timeout": ai.TIMEOUT,
        "importSystem": ai.IMPORT_SYSTEM, "importTool": ai.IMPORT_TOOL, "pingTool": ai.PING_TOOL,
        "providers": {k: {"label": v["label"], "model": v["model"]} for k, v in ai.PROVIDERS.items()},
        "maxPdf": ai.MAX_PDF, "toolHint": ai.TOOL_HINT, "thinkReserve": ai.THINK_RESERVE,
        "autoClaude": auto_settings.DEFAULTS["providers"],
    }


def render():
    return START + json.dumps(shared(), ensure_ascii=False, separators=(",", ":")) + END


def main():
    p = ROOT / "index.html"
    s = p.read_text(encoding="utf-8")
    a, b = s.index(START), s.index(END) + len(END)
    new = s[:a] + render() + s[b:]
    if "--check" in sys.argv:
        sys.exit(0 if new == s else 1)
    p.write_text(new, encoding="utf-8")
    print("index.html aktualisiert")


if __name__ == "__main__":
    main()
