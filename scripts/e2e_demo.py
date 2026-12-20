#!/usr/bin/env python3
"""End-to-end demo for stormworks-mcp — no game required.

1. Starts the real MCP server (python -m stormworks_mcp) over stdio.
2. Performs the MCP handshake, lists tools, and calls sw_status (expect:
   bridge offline, with a setup hint).
3. Runs a simulated environment-mod addon in a background thread that polls
   the bridge over HTTP, answering commands (announce, world_info, ping...).
4. Calls sw_announce through MCP and verifies the round trip.

Exit code 0 = all checks passed.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PORT = int(os.environ.get("E2E_BRIDGE_PORT", "8799"))

PASSED = 0
FAILED = 0


def check(cond: bool, label: str) -> None:
    global PASSED, FAILED
    if cond:
        PASSED += 1
        print(f"  PASS  {label}")
    else:
        FAILED += 1
        print(f"  FAIL  {label}")


class McpStdio:
    """Minimal MCP stdio client (newline-delimited JSON-RPC)."""

    def __init__(self, proc: subprocess.Popen) -> None:
        self.proc = proc
        self._id = 0

    def _send(self, msg: dict) -> None:
        self.proc.stdin.write(json.dumps(msg) + "\n")
        self.proc.stdin.flush()

    def request(self, method: str, params: dict | None = None) -> dict:
        self._id += 1
        self._send({"jsonrpc": "2.0", "id": self._id, "method": method,
                    "params": params or {}})
        while True:
            line = self.proc.stdout.readline()
            if not line:
                raise RuntimeError("server closed stdout")
            msg = json.loads(line)
            if msg.get("id") == self._id:
                return msg

    def notify(self, method: str, params: dict | None = None) -> None:
        self._send({"jsonrpc": "2.0", "method": method, "params": params or {}})


def addon_simulator(stop: threading.Event, seen: list) -> None:
    """Fake environment mod: polls /poll, answers commands, sends state."""
    seq = 0
    pending_results: list = []
    while not stop.is_set():
        seq += 1
        url = f"http://127.0.0.1:{PORT}/poll?n={seq}"
        if pending_results:
            url += "&r=" + urllib.parse.quote(json.dumps(pending_results))
            pending_results = []
        url += "&s=" + urllib.parse.quote(
            json.dumps({"v": 1, "ms": int(time.time() * 1000), "players": 1, "vehicles": 0})
        )
        try:
            with urllib.request.urlopen(url, timeout=2) as resp:
                body = json.load(resp)
        except Exception:
            time.sleep(0.1)
            continue
        for cmd in body.get("cmds", []):
            seen.append(cmd["fn"])
            fn = cmd["fn"]
            if fn == "announce":
                res = {"ok": True}
            elif fn == "world_info":
                res = {"date": {"day": 1, "month": 1, "year": 2026},
                       "currency": 1000}
            elif fn == "ping":
                res = {"pong": True}
            else:
                res = {"ok": True, "demo": True}
            pending_results.append({"id": cmd["id"], "ok": True, "result": res})
        time.sleep(0.05)


def tool_result(res: dict):
    """Extract (parsed_data_or_None, raw_text, is_error) from a tools/call result."""
    r = res.get("result", {})
    if r.get("isError"):
        texts = [c.get("text", "") for c in r.get("content", [])]
        return None, "\n".join(texts), True
    sc = r.get("structuredContent")
    if sc is not None:
        return sc, json.dumps(sc), False
    raw = "\n".join(c.get("text", "") for c in r.get("content", []))
    try:
        return json.loads(raw), raw, False
    except ValueError:
        return None, raw, False


def main() -> int:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO_ROOT / "src")
    env["SW_MCP_BRIDGE_PORT"] = str(PORT)
    env["SW_MCP_LOG_LEVEL"] = env.get("SW_MCP_LOG_LEVEL", "WARNING")

    proc = subprocess.Popen(
        [sys.executable, "-m", "stormworks_mcp"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        text=True, env=env,
    )
    stop = threading.Event()
    seen: list = []
    addon = threading.Thread(target=addon_simulator, args=(stop, seen), daemon=True)

    try:
        mcp = McpStdio(proc)
        init = mcp.request("initialize", {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "stormworks-mcp-e2e", "version": "0.1.0"},
        })
        check("result" in init, "MCP initialize handshake")
        mcp.notify("notifications/initialized")

        tools = mcp.request("tools/list")
        tool_names = sorted(t["name"] for t in tools["result"]["tools"])
        check(len(tool_names) >= 25, f"tools/list exposes {len(tool_names)} tools")
        check("sw_status" in tool_names and "sw_announce" in tool_names,
              "core tools present (sw_status, sw_announce)")

        # bridge offline (addon not polling yet)
        status = mcp.request("tools/call", {"name": "sw_status", "arguments": {}})
        data, _, _ = tool_result(status)
        check(data is not None and "bridge_online" in data,
              "sw_status responds before addon attaches")

        # start the fake addon and wait for it to attach
        addon.start()
        deadline = time.time() + 10
        attached = False
        while time.time() < deadline:
            st = mcp.request("tools/call", {"name": "sw_status", "arguments": {}})
            data, _, _ = tool_result(st)
            if data and data.get("bridge_online"):
                attached = True
                break
            time.sleep(0.2)
        check(attached, "bridge reports online once the addon polls")

        # round trip: announce through MCP -> addon -> result back
        res = mcp.request("tools/call",
                          {"name": "sw_announce",
                           "arguments": {"message": "hello from e2e", "peer_id": -1}})
        data, raw, is_err = tool_result(res)
        check(not is_err and data is not None and data.get("ok") is True,
              f"sw_announce round trip completed ({raw[:120]})")
        check("announce" in seen, "addon received the announce command")

        # world_info round trip
        res = mcp.request("tools/call", {"name": "sw_world_info", "arguments": {}})
        data, raw, is_err = tool_result(res)
        check(not is_err and data is not None and "date" in data,
              "sw_world_info round trip completed")
    finally:
        stop.set()
        addon.join(timeout=2)
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()

    print(f"\n{PASSED} passed, {FAILED} failed")
    return 0 if FAILED == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())