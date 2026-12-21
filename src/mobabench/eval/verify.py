"""Re-simulate saved replays from their accepted orders and report mismatches.

    python scripts/mb.py verify                  every file in runs/replays/
    python scripts/mb.py verify path1.json ...   the given files
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from mobabench.sim import verify_replay

REPLAY_DIR = Path(__file__).resolve().parents[3] / "runs" / "replays"


def verify_file(path: Path) -> dict:
    try:
        replay = json.loads(path.read_text(encoding="utf-8"))
        out = verify_replay(replay)
    except Exception as exc:       # unreadable or foreign file: report, do not stop
        return {"file": path.name, "ok": False, "error": "%s: %s" % (type(exc).__name__,
                                                                    str(exc)[:160])}
    bad = out.get("mismatches") or []
    return {"file": path.name, "ok": bool(out.get("ok", not bad)) and not bad,
            "windows": out.get("windows_checked", out.get("checked")), "mismatches": bad[:3]}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="mb.py verify", description=__doc__.split("\n")[0])
    ap.add_argument("paths", nargs="*")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)
    paths = [Path(p) for p in args.paths] or sorted(REPLAY_DIR.glob("*.json"))
    results = [verify_file(p) for p in paths]
    bad = [r for r in results if not r["ok"]]
    for r in results:
        if not args.quiet or not r["ok"]:
            print("%-4s %s%s" % ("ok" if r["ok"] else "FAIL", r["file"],
                                 "" if r["ok"] else "  " + json.dumps(
                                     r.get("mismatches") or r.get("error"))))
    print("%d replays verified, %d mismatching" % (len(results), len(bad)))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
