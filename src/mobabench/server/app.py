"""Local HTTP server: static client + JSON API (contract section 9). Stdlib only.

Binds to 127.0.0.1. All simulation logic stays in mobabench.sim.
"""
from __future__ import annotations

import argparse
import gzip
import json
import mimetypes
import os
import re
import threading
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from .explain import explain, first_divergence, markers, explain_match, match_markers
from .growing import Shelf, Text
from .live import FRAME_TICKS, LiveStore
from .sessions import SessionManager, policy_names
from .store import CLIENT_DIR, ROOT, ReplayStore, ScenarioStore

MAX_BODY = 1_000_000
SCENARIOS = ScenarioStore()
REPLAYS = ReplayStore()
LIVE = LiveStore()
GROWING = Shelf()
SESSIONS = SessionManager(REPLAYS)
_FRAME_CACHE: dict[tuple, list] = {}
_FRAME_LOCK = threading.Lock()


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def frame_step(replay: dict, every: int | None = None) -> int:
    """Ticks between served frames: every tick for encounters, coarser for long
    lane matches so a whole match stays a few hundred frames."""
    if every:
        return max(1, min(50, int(every)))
    if "match" not in replay["header"]["scenario"]:
        return 1
    return 5 if (replay.get("final_tick") or 0) <= 1800 else 10


def replay_frames(replay_id: str, view: str, every: int | None = None) -> list[dict]:
    from mobabench.sim import frames_from_replay
    if view not in ("spectator", "west", "east"):
        raise ApiError(400, "view must be spectator, west or east")
    replay = REPLAYS.load(replay_id)
    step = frame_step(replay, every)
    key = (replay_id, view, step)
    with _FRAME_LOCK:
        if key in _FRAME_CACHE:
            return _FRAME_CACHE[key]
    frames = frames_from_replay(replay, view=view, every=step)
    with _FRAME_LOCK:
        if len(_FRAME_CACHE) > 24:
            _FRAME_CACHE.clear()
        _FRAME_CACHE[key] = frames
    return frames


def viewer_static(hdr: dict) -> dict:
    """The static block without anything that belongs to one player."""
    from mobabench.sim import Sim
    scenario = hdr["scenario"]
    sim = Sim(scenario, hdr.get("ruleset"))
    static = dict(sim.static_for(sim.unit_ids()[0]))
    static.pop("your_unit", None)
    static.pop("your_team", None)
    static["opening_assignments"] = {}
    static["deadline_tick"] = scenario.get("max_ticks")
    lanes = (scenario.get("match") or {}).get("lane_of")
    if lanes:                         # a player is told only its own team's lanes
        static["match"] = {**static["match"], "lane_of": dict(lanes)}
    return static


def live_payload(live_id: str, view: str, start: int) -> dict:
    """Frames from number `start` on, plus the summary of everything so far."""
    try:
        got = LIVE.read(live_id, view, max(0, start))
    except ValueError as exc:
        raise ApiError(400, str(exc))
    hdr, end = got["header"], got["end"] or {}
    scenario, result = hdr["scenario"], end.get("result")
    out = {
        "id": live_id, "view": view, "from": max(0, start), "frames": got["frames"],
        "status": got["status"], "age_s": got["age_s"], "replay": end.get("replay"), "result": result,
        "markers": match_markers(got["spectator"]), "explanation": explain_match(got["spectator"], result),
    }
    if start <= 0:
        out["static"] = viewer_static(hdr)
        out["header"] = {
            "scenario_id": scenario.get("id"), "public_id": scenario.get("public_id"), "title": live_id,
            "family": "lane_match", "mode": "match", "frame_interval_ticks": FRAME_TICKS,
            "controllers": hdr.get("controllers", {}), "seats": [], "ruleset": hdr.get("ruleset_hash"),
            "decision_interval_ticks": scenario.get("decision_interval_ticks", 10),
            "max_ticks": scenario.get("max_ticks"), "extra": hdr.get("extra", {})}
    return out


def replay_header(replay: dict, every: int | None = None) -> dict:
    hdr = replay["header"]
    scenario = hdr["scenario"]
    meta, is_match = scenario.get("meta", {}), "match" in scenario
    return {"scenario_id": scenario.get("id"), "public_id": scenario.get("public_id"),
            "title": scenario.get("title") or scenario.get("id"),
            "family": scenario.get("family") or ("lane_match" if is_match else ""),
            "mode": "match" if is_match else "encounter",
            "frame_interval_ticks": frame_step(replay, every),
            "summary": replay.get("summary"),
            "controllers": hdr.get("controllers", {}), "seats": scenario.get("seats") or [],
            "pair": meta.get("pair"), "variant": meta.get("variant"),
            "blind": bool(meta.get("blind", False)),
            "ruleset": hdr.get("ruleset_hash") or hdr.get("ruleset"),
            "decision_interval_ticks": scenario.get("decision_interval_ticks", 10),
            "max_ticks": scenario.get("max_ticks"), "extra": hdr.get("extra", {})}


def growing_payload(replay_id: str, view: str, start: int, every: int | None = None):
    """A lane match from frame `start` on, as far as it is rebuilt; ask again until `complete`."""
    replay = REPLAYS.load(replay_id)
    if "match" not in replay["header"]["scenario"]:
        return replay_payload(replay_id, view, every)
    try:
        frames, last, story = GROWING.get(replay_id, replay, frame_step(replay, every)).read(view, start)
    except ValueError as exc:
        raise ApiError(400, str(exc))
    result = replay.get("result")
    head = {"id": replay_id, "view": view, "from": start, "complete": last, "result": result,
            "final_tick": replay.get("final_tick"), "markers": match_markers(story),
            "explanation": explain_match(story, result if last else None)}
    if start == 0:
        head.update(static=viewer_static(replay["header"]), header=replay_header(replay, every))
    return Text(head, frames)


def replay_payload(replay_id: str, view: str, every: int | None = None) -> dict:
    replay = REPLAYS.load(replay_id)
    hdr = replay["header"]
    seats = hdr["scenario"].get("seats") or []
    frames = replay_frames(replay_id, view, every)
    spectator = frames if view == "spectator" else replay_frames(replay_id, "spectator", every)
    is_match = "match" in hdr["scenario"]
    return {
        "id": replay_id,
        "view": view,
        "header": replay_header(replay, every),
        "static": viewer_static(hdr),
        "frames": frames,
        "markers": match_markers(spectator) if is_match else markers(spectator, seats),
        "result": replay.get("result"),
        "explanation": (explain_match(spectator, replay.get("result")) if is_match
                        else explain(spectator, replay.get("result"), seats)),
    }


def pairs_payload() -> list[dict]:
    out = []
    for pair in REPLAYS.pairs():
        try:
            pair["diverge_tick"] = first_divergence(replay_frames(pair["a"], "spectator"),
                                                    replay_frames(pair["b"], "spectator"))
        except Exception:
            pair["diverge_tick"] = None
        out.append(pair)
    return out


def match_meta() -> dict:
    """What the client needs to offer lane matches: maps, bot styles, hero seats."""
    try:
        from mobabench.match import build_match
        from mobabench.match.bots import STYLES
        from mobabench.match.setup import five_map
        first = (five_map(), "splitfork", "threereach")
        maps = []
        for path in sorted((ROOT / "config" / "maps").glob("*.json"),
                           key=lambda p: (first.index(p.stem) if p.stem in first else len(first), p.stem)):
            scenario, _ = build_match(path.stem)
            heroes = [{"id": u["id"], "team": u["team"], "kit": u["kit"]}
                      for u in scenario["units"] if u.get("kind", "hero") == "hero"]
            rows = scenario["map"]["rows"]
            maps.append({"id": path.stem, "size": [len(rows[0]), len(rows)],
                         "heroes": heroes, "lanes": [l["id"] for l in scenario["match"]["lanes"]],
                         "time_cap_ticks": scenario.get("max_ticks")})
        return {"maps": maps, "styles": sorted(STYLES)}
    except Exception as exc:  # lane matches are optional for the encounter client
        return {"maps": [], "styles": [], "error": str(exc)[:200]}


PARTICIPANT = False     # --participant: a human tester must not be able to browse blind material


def _is_blind(replay: dict) -> bool:
    return bool(replay.get("header", {}).get("scenario", {}).get("meta", {}).get("blind"))


def _guard_blind_replay(replay_id: str) -> None:
    if PARTICIPANT and _is_blind(REPLAYS.load(replay_id)):
        raise ApiError(403, "replays of blind scenarios are not available in participant mode")


def replay_listing() -> list:
    rows = REPLAYS.listing()
    if not PARTICIPANT:
        return rows
    return [r for r in rows if not r.get("blind")]


def meta_payload() -> dict:
    from mobabench.sim import load_ruleset
    SCENARIOS.reload()
    ruleset = load_ruleset()
    names = policy_names()
    return {"ruleset": {k: v for k, v in ruleset.items() if k != "kits"},
            "kits": ruleset.get("kits", {}),
            "scenarios": SCENARIOS.listing(),
            "opponents": names["opponents"], "allies": names["allies"], "seat_policies": names["seat"],
            "match": match_meta()}


class Handler(BaseHTTPRequestHandler):
    server_version = "MOBABench/0.1"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # keep the console quiet
        pass

    # -- plumbing --------------------------------------------------------
    def _send(self, status: int, body: bytes, ctype: str):
        packed = len(body) > 100_000 and "gzip" in (self.headers.get("Accept-Encoding") or "")
        if packed:
            body = gzip.compress(body, 1)
        self.send_response(status)
        if packed:
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, payload):
        body = payload.encode() if isinstance(payload, Text) else \
            json.dumps(payload, separators=(",", ":")).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8")

    def _body(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            raise ApiError(413, "body too large")
        if not length:
            return {}
        try:
            data = json.loads(self.rfile.read(length).decode("utf-8"))
        except ValueError:
            raise ApiError(400, "body is not valid JSON")
        if not isinstance(data, dict):
            raise ApiError(400, "body must be a JSON object")
        return data

    def _static(self, path: str):
        rel = "index.html" if path in ("", "/") else path.lstrip("/")
        target = (CLIENT_DIR / rel).resolve()
        if not target.is_relative_to(CLIENT_DIR.resolve()) or not target.is_file():
            return self._send(404, b"not found", "text/plain")
        ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        if target.suffix in (".js", ".mjs"):
            ctype = "text/javascript"
        self._send(200, target.read_bytes(), ctype + ("; charset=utf-8" if ctype.startswith("text") else ""))

    def _handle(self, method: str):
        url = urlparse(self.path)
        path, query = url.path, parse_qs(url.query)
        try:
            if not path.startswith("/api/"):
                if method != "GET":
                    raise ApiError(405, "method not allowed")
                return self._static(path)
            self._json(200, self._route(method, path, query))
        except ApiError as err:
            self._json(err.status, {"error": str(err)})
        except KeyError as err:
            self._json(404, {"error": str(err).strip("'\"")})
        except Exception as err:  # never take the server down on one bad request
            traceback.print_exc()
            self._json(500, {"error": f"{type(err).__name__}: {err}"})

    def do_GET(self):
        self._handle("GET")

    def do_POST(self):
        self._handle("POST")

    # -- routes ----------------------------------------------------------
    def _route(self, method: str, path: str, query: dict):
        if method == "GET":
            if path == "/api/meta":
                return meta_payload()
            if path == "/api/replays":
                return replay_listing()
            if path == "/api/pairs":
                pairs = pairs_payload()
                return [p for p in pairs if not p.get("blind")] if PARTICIPANT else pairs
            if path == "/api/live":
                return LIVE.listing()
            m = re.fullmatch(r"/api/live/([A-Za-z0-9_.-]+)", path)
            if m:
                start = (query.get("from") or ["0"])[0]
                return live_payload(m.group(1), (query.get("view") or ["spectator"])[0],
                                    int(start) if start.isdigit() else 0)
            m = re.fullmatch(r"/api/replays/([A-Za-z0-9_.-]+)", path)
            if m:
                _guard_blind_replay(m.group(1))
                every = (query.get("every") or [None])[0]
                every = int(every) if every and every.isdigit() else None
                view, start = (query.get("view") or ["spectator"])[0], (query.get("from") or [""])[0]
                if start.isdigit():
                    return growing_payload(m.group(1), view, int(start), every)
                return replay_payload(m.group(1), view, every)
            raise ApiError(404, "unknown endpoint")
        body = self._body()
        if path == "/api/session":
            if body.get("match"):
                try:
                    session = SESSIONS.create_match(dict(body["match"]), body.get("seat"))
                except (KeyError, ValueError, FileNotFoundError) as exc:
                    raise ApiError(400, str(exc))
                return session.start_payload()
            scenario_id = str(body.get("scenario_id"))
            scenario = SCENARIOS.get(scenario_id)
            blind = bool(scenario.get("meta", {}).get("blind"))
            if PARTICIPANT and blind and not scenario_id.startswith("random:"):
                raise ApiError(403, "blind scenarios can only be drawn at random in participant mode")
            seat = body.get("seat")
            if PARTICIPANT and blind:
                seat = "auto"                        # only the designated seat, never a spectator view
            if seat == "auto":                       # blind scenarios: the designated seat
                seat = (scenario.get("seats") or [None])[0]
            session = SESSIONS.create(scenario, seat, body.get("opponent"),
                                      body.get("ally"), body.get("seat_policy"))
            return session.start_payload()
        if path == "/api/fork":
            rid = str(body.get("replay_id"))
            _guard_blind_replay(rid)
            session = SESSIONS.fork(REPLAYS.load(rid), rid, int(body.get("tick") or 0),
                                    str(body.get("seat")))
            return session.start_payload()
        m = re.fullmatch(r"/api/session/([0-9a-f]+)/(act|preview)", path)
        if m:
            session = SESSIONS.get(m.group(1))
            if m.group(2) == "preview":
                return session.preview(body.get("path") or [])
            action = {"orders": body.get("orders") or [], "message": body.get("message")}
            return session.act(action, REPLAYS)
        raise ApiError(404, "unknown endpoint")


class Server(ThreadingHTTPServer):
    # on Windows address reuse would let two servers share a port, the older one answering
    allow_reuse_address = os.name != "nt"


def main(argv=None):
    parser = argparse.ArgumentParser(description="MOBABench local server")
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT") or 8765))
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--participant", action="store_true",
                        help="for a human tester: blind scenarios only at random, their replays and "
                             "all blind pairs hidden")
    args = parser.parse_args(argv)
    global PARTICIPANT
    PARTICIPANT = args.participant
    try:
        server = Server(("127.0.0.1", args.port), Handler)
    except OSError as exc:
        raise SystemExit(f"port {args.port} is in use, perhaps by an earlier MOBABench server: stop that one "
                         f"or add --port {args.port + 1}  ({exc})")
    url = f"http://127.0.0.1:{args.port}/"
    print(f"MOBABench server at {url}  (Ctrl+C to stop)", flush=True)
    if not args.no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
