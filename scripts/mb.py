"""MOBABench launcher. Run from anywhere:  python scripts/mb.py <command> [args]

Commands dispatch to module entry points so there is exactly one implementation
of each task. `python scripts/mb.py` with no arguments lists them.
"""
from __future__ import annotations

import importlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

COMMANDS = {
    "play": ("mobabench.server.app", "start the local server and open the client"),
    "demo": ("mobabench.sim.demo", "run one scripted encounter and write a replay"),
    "verify": ("mobabench.eval.verify", "re-simulate saved replays and check hashes and results"),
    "screen": ("mobabench.eval.screen", "generate and screen candidate scenario pairs"),
    "batch": ("mobabench.eval.batch", "run a scripted policy matrix over a scenario set"),
    "score": ("mobabench.eval.score", "recompute scores from saved run artifacts"),
    "shortcuts": ("mobabench.eval.shortcuts", "score simple dev-fit rules against the saved test outcomes"),
    "match": ("mobabench.match.cli", "run a scripted lane match (3v3 or 5v5)"),
    "behaviors": ("mobabench.eval.behaviors", "find freezing, zoning, pushes etc. and farming skill in a match"),
    "endings": ("mobabench.eval.endings", "why scripted matches end when they do, one suspected cause at a time"),
    "defences": ("mobabench.eval.defences", "what each part of the layered defences does to scripted matches"),
    "economy": ("mobabench.eval.economy", "income, items and match length with scripted players"),
    "duels": ("mobabench.eval.duels", "what each item changes for each hero, in duels"),
    "ascensions": ("mobabench.eval.ascensions", "what each Ascension effect is worth in 5v5 fights"),
    "kits": ("mobabench.eval.kit_studies", "what the hero kits of rules m4 do in small scripted scenes"),
    "model-match": ("mobabench.agents.model_match", "language models play full lane matches (paid)"),
    "message-probe": ("mobabench.agents.message_probe", "re-ask saved turns without teammate messages"),
    "series": ("mobabench.agents.series", "run a multi-match series with agent memory"),
    "probe": ("mobabench.agents.probe", "model probe: forecast cost, export inputs, or run"),
}


def main() -> int:
    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help", "help"):
        print(__doc__)
        for name, (_module, text) in COMMANDS.items():
            print(f"  {name:12s} {text}")
        return 0
    name = sys.argv[1]
    if name not in COMMANDS:
        print(f"unknown command {name!r}; run with no arguments for the list")
        return 2
    try:
        module = importlib.import_module(COMMANDS[name][0])
    except ModuleNotFoundError as err:
        print(f"command {name!r} is not available yet ({err})")
        return 2
    result = module.main(sys.argv[2:])
    return int(result or 0)


if __name__ == "__main__":
    sys.exit(main())
