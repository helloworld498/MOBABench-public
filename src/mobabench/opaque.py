"""Scenario ids that a participant cannot invert.

A public id that is a plain hash of (split, seed, variant) can be brute-forced
in seconds, and the seed regenerates both branches of a pair. Ids are therefore
keyed with a secret that never enters the repository: the environment variable
MOBABENCH_ID_KEY, or the file config/private/id_key (created on first use and
git-ignored). Evaluator-side files keep their own ids; `mask` is applied at
every point where a scenario is handed to a human or a model.
"""
from __future__ import annotations

import copy
import hashlib
import hmac
import os
import secrets
from pathlib import Path

KEY_ENV = "MOBABENCH_ID_KEY"
KEY_FILE = Path(__file__).resolve().parents[2] / "config" / "private" / "id_key"
ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_key_cache: bytes | None = None


def _key() -> bytes:
    global _key_cache
    if _key_cache is None:
        value = os.environ.get(KEY_ENV)
        if not value:
            if not KEY_FILE.exists():
                KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
                KEY_FILE.write_text(secrets.token_hex(32), encoding="utf-8")
            value = KEY_FILE.read_text(encoding="utf-8").strip()
        _key_cache = value.encode("utf-8")
    return _key_cache


def token(*parts, length: int = 6) -> str:
    """Keyed token over `parts`, in the unambiguous 32-symbol alphabet."""
    message = "|".join(str(p) for p in parts).encode("utf-8")
    digest = hmac.new(_key(), message, hashlib.sha256).digest()
    return "".join(ALPHABET[b % 32] for b in digest[:length])


def mask(scenario: dict) -> dict:
    """Copy of a blind scenario with its public id (and any title built from it)
    replaced by a keyed one. Non-blind scenarios are returned unchanged."""
    if not scenario.get("meta", {}).get("blind") or "public_id" not in scenario:
        return scenario
    out = copy.deepcopy(scenario)
    old = scenario["public_id"]
    new = "S-" + token("mask", old, length=8)
    out["public_id"] = new
    if isinstance(out.get("title"), str):
        out["title"] = out["title"].replace(old, new)
    return out
