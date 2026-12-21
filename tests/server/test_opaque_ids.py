"""Blind scenario ids handed to humans and models must not be invertible."""
import hashlib
import json

from mobabench import opaque
from mobabench.server.store import ROOT, ScenarioStore

ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def _plain(*parts) -> str:
    digest = hashlib.sha256("|".join(str(p) for p in parts).encode()).digest()
    return "S-" + "".join(ALPHABET[b % 32] for b in digest[:6])


def _generated(split):
    path = ROOT / "config" / "scenarios" / "generated" / f"{split}.json"
    return json.loads(path.read_text(encoding="utf-8"))["scenarios"]


def test_server_never_serves_the_generator_id_of_a_blind_scenario():
    store = ScenarioStore()
    raw = _generated("test")
    assert raw, "no generated test split"
    for sc in raw[:60]:
        served = store.get(sc["id"])
        meta = sc["meta"]
        assert served["public_id"] != sc["public_id"]
        assert served["public_id"] != _plain("public", meta["split"], meta["seed"], meta["variant"])
        assert sc["public_id"] not in json.dumps({k: v for k, v in served.items() if k != "meta"})
    ids = {store.get(sc["id"])["public_id"] for sc in raw}
    assert len(ids) == len(raw)                      # still unique


def test_mask_is_stable_and_leaves_open_scenarios_alone():
    blind = {"id": "x", "public_id": "S-ABCDEF", "title": "T S-ABCDEF", "meta": {"blind": True}}
    a, b = opaque.mask(blind), opaque.mask(blind)
    assert a["public_id"] == b["public_id"] != "S-ABCDEF" and a["title"] == "T " + a["public_id"]
    assert blind["public_id"] == "S-ABCDEF"          # input untouched
    open_sc = {"id": "y", "public_id": "S-4K7Q", "meta": {}}
    assert opaque.mask(open_sc) is open_sc


def test_random_blind_listing_names_no_scenario():
    listing = ScenarioStore().listing()
    assert not any(item.get("blind") for item in listing)
    assert {item["id"] for item in listing if item.get("random")} >= {"random:test"}
