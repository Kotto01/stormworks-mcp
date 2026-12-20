"""HTTP bridge between the MCP server and the in-game environment mod.

Wire protocol (swbridge-1, see docs/ARCHITECTURE.md):

  The addon polls the bridge:
      GET /poll?n=<seq>[&r=<urlencoded JSON results>][&s=<urlencoded JSON state>]

  The bridge answers:
      200 {"cmds": [{"id": int, "fn": str, "args": object}, ...], "proto": 1, "seq": int}

  The addon executes each command and attaches the results on its NEXT poll
  via the ``r`` parameter: ``[{"id": int, "ok": bool, "result": any, "error": str}, ...]``.

  GET /health returns bridge status for diagnostics.

The game's addon Lua is rate-limited to 1 HTTP request per 2 ticks; the bridge
mod polls at ~6 Hz with an in-flight guard, so tool latency is typically
well under a second.
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

log = logging.getLogger(__name__)

PROTOCOL_VERSION = 1
DEFAULT_PORT = 8765
ONLINE_WINDOW_S = 5.0   # a poll within this window counts as online
MAX_PENDING = 256       # refuse new commands beyond this backlog
DEFAULT_TIMEOUT_S = 10.0


class BridgeError(Exception):
    """Base error for bridge interactions."""


class BridgeOffline(BridgeError):
    """No addon has been polling recently."""


class BridgeTimeout(BridgeError):
    """An in-flight game command did not receive a result in time."""


def format_status(health: dict, state: dict | None) -> dict:
    """Render a human/LLM-friendly status document from bridge health + state."""
    out = {
        "bridge_online": health.get("online", False),
        "bridge_port": health.get("port"),
        "protocol": health.get("proto"),
        "poll_count": health.get("poll_count", 0),
        "last_poll_age_s": round(health.get("last_poll_age_s") or -1, 2),
        "pending_commands": health.get("pending", 0),
    }
    if state:
        out["game"] = {
            "bridge_ms": state.get("ms"),
            "players": state.get("players"),
            "vehicles_tracked": state.get("vehicles"),
            "last_seen_age_s": round(time.time() - state.get("received_at", time.time()), 2),
        }
    else:
        out["game"] = None
    if not out["bridge_online"]:
        out["hint"] = (
            "No environment-mod poll received. Start Stormworks, load a save with the "
            "sw_bridge environment mod installed (tools/install_env_mod.py), and check "
            "that the bridge port matches."
        )
    return out


class _BridgeHandler(BaseHTTPRequestHandler):
    """Serves /poll and /health. ``self.server`` is the ThreadingHTTPServer."""

    def do_GET(self) -> None:  # noqa: N802 (http.server API)
        parsed = urlparse(self.path)
        if parsed.path == "/poll":
            body = json.dumps(self.server.bridge.handle_poll(parse_qs(parsed.query)))
        elif parsed.path == "/health":
            body = json.dumps(self.server.bridge.health())
        else:
            self.send_response(404)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"error":"not found"}')
            return
        payload = body.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, fmt: str, *args: object) -> None:
        log.debug("bridge http: " + fmt, *args)


class BridgeServer:
    """Runs the bridge HTTP server and correlates MCP tool calls with game results."""

    def __init__(self, port: int = DEFAULT_PORT, host: str = "127.0.0.1") -> None:
        self.host = host
        self.port = port
        self._lock = threading.Lock()
        self._pending: list[dict] = []
        self._futures: dict[int, asyncio.Future] = {}
        self._next_id = 0
        self.state: dict | None = None
        self.last_poll: float | None = None
        self.poll_count = 0
        self.loop: asyncio.AbstractEventLoop | None = None
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.started_at: float | None = None

    # ------------------------------------------------------------------ lifecycle

    def start(self, loop: asyncio.AbstractEventLoop | None = None) -> None:
        self.loop = loop or asyncio.get_event_loop()
        self._httpd = ThreadingHTTPServer((self.host, self.port), _BridgeHandler)
        self._httpd.bridge = self  # type: ignore[attr-defined]
        self.port = self._httpd.server_address[1]
        self._thread = threading.Thread(
            target=self._httpd.serve_forever, name="sw-bridge-http", daemon=True
        )
        self._thread.start()
        self.started_at = time.time()
        log.info("bridge listening on %s:%d", self.host, self.port)

    def stop(self) -> None:
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None

    # ------------------------------------------------------------------ http side

    def handle_poll(self, query: dict[str, list[str]]) -> dict:
        """Process one addon poll: ingest results + state, hand out pending commands."""
        try:
            seq = int(query.get("n", ["0"])[0] or 0)
        except ValueError:
            seq = 0

        if "r" in query:
            try:
                results = json.loads(query["r"][0])
                if isinstance(results, dict):
                    results = [results]
                for res in results:
                    if isinstance(res, dict):
                        self._resolve(res)
            except (ValueError, TypeError) as exc:
                log.warning("bad results payload: %s", exc)

        if "s" in query:
            try:
                state = json.loads(query["s"][0])
                if isinstance(state, dict):
                    state["received_at"] = time.time()
                    self.state = state
            except (ValueError, TypeError) as exc:
                log.warning("bad state payload: %s", exc)

        self.last_poll = time.monotonic()
        self.poll_count += 1

        with self._lock:
            cmds = [
                {"id": c["id"], "fn": c["fn"], "args": c["args"]} for c in self._pending
            ]
            self._pending.clear()
        return {"cmds": cmds, "proto": PROTOCOL_VERSION, "seq": seq}

    def _resolve(self, res: dict) -> None:
        cid = res.get("id")
        with self._lock:
            fut = self._futures.pop(cid, None)
        if fut is None or not isinstance(cid, int):
            return

        def settle() -> None:
            if fut.done():
                return
            if res.get("ok"):
                fut.set_result(res.get("result"))
            else:
                fut.set_exception(BridgeError(str(res.get("error", "game command failed"))))

        # Schedule on the future's own loop (it may differ from self.loop if the
        # caller awaits from a different event loop).
        try:
            fut.get_loop().call_soon_threadsafe(settle)
            return
        except RuntimeError:
            pass
        settle()

    def _cancel(self, cid: int) -> None:
        with self._lock:
            self._pending[:] = [c for c in self._pending if c["id"] != cid]
            fut = self._futures.pop(cid, None)
        if fut is not None and not fut.done():
            try:
                fut.cancel()
            except asyncio.InvalidStateError:
                pass

    # ------------------------------------------------------------------ mcp side

    def online(self) -> bool:
        return (
            self.last_poll is not None
            and (time.monotonic() - self.last_poll) < ONLINE_WINDOW_S
        )

    def health(self) -> dict:
        age = None if self.last_poll is None else time.monotonic() - self.last_poll
        with self._lock:
            pending = len(self._pending)
        return {
            "proto": PROTOCOL_VERSION,
            "port": self.port,
            "online": self.online(),
            "poll_count": self.poll_count,
            "last_poll_age_s": age,
            "pending": pending,
            "started_at": self.started_at,
        }

    async def call(
        self, fn: str, args: dict | None = None, timeout: float = DEFAULT_TIMEOUT_S
    ):
        """Queue a game command and wait for the addon's result."""
        if self.loop is None:
            raise BridgeOffline("bridge is not running")
        if self.last_poll is None:
            raise BridgeOffline(
                "bridge has never been polled — the environment mod is not talking to it. "
                "Start Stormworks, load a save with sw_bridge installed, and verify the port."
            )
        if not self.online():
            age = time.monotonic() - self.last_poll
            raise BridgeOffline(
                f"bridge offline (last poll {age:.1f}s ago) — is Stormworks running with "
                "the sw_bridge environment mod loaded?"
            )

        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = self.loop
        fut: asyncio.Future = running.create_future()
        with self._lock:
            if len(self._pending) >= MAX_PENDING:
                raise BridgeError("bridge command queue is full; retry shortly")
            self._next_id += 1
            cid = self._next_id
            self._pending.append({"id": cid, "fn": fn, "args": args or {}})
            self._futures[cid] = fut

        try:
            return await asyncio.wait_for(fut, timeout)
        except asyncio.TimeoutError:
            self._cancel(cid)
            raise BridgeTimeout(
                f"no result from the game for '{fn}' within {timeout:.1f}s"
            ) from None