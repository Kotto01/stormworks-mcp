"""Tests for the HTTP bridge: handshake, command round trip, errors, timeouts."""

import asyncio
import json
import sys
import unittest
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from stormworks_mcp.bridge import (  # noqa: E402
    BridgeError,
    BridgeOffline,
    BridgeServer,
    BridgeTimeout,
    format_status,
)


def get_json(url: str):
    with urllib.request.urlopen(url, timeout=5) as resp:
        return json.load(resp)


class BridgeTests(unittest.TestCase):
    def _start(self) -> BridgeServer:
        bridge = BridgeServer(port=0)
        bridge.start(asyncio.new_event_loop())
        return bridge

    def test_offline_call_raises(self) -> None:
        async def run():
            bridge = self._start()
            try:
                with self.assertRaises(BridgeOffline):
                    await bridge.call("ping", {})
            finally:
                bridge.stop()
        asyncio.run(run())

    def test_poll_handshake_and_round_trip(self) -> None:
        async def run():
            bridge = self._start()
            try:
                base = f"http://127.0.0.1:{bridge.port}"

                # first poll: state ingest, no commands
                state = urllib.parse.quote(json.dumps({"v": 1, "players": 2, "vehicles": 0}))
                body = get_json(f"{base}/poll?n=1&s={state}")
                self.assertEqual(body["cmds"], [])
                self.assertIsNotNone(bridge.state)
                self.assertEqual(bridge.state["players"], 2)
                self.assertTrue(bridge.online())

                # submit a command, then poll -> command delivered
                task = asyncio.create_task(bridge.call("announce", {"message": "hi"}))
                await asyncio.sleep(0.05)
                body = get_json(f"{base}/poll?n=2")
                cmds = body["cmds"]
                self.assertEqual(len(cmds), 1)
                self.assertEqual(cmds[0]["fn"], "announce")
                self.assertEqual(cmds[0]["args"], {"message": "hi"})

                # deliver the result on the next poll
                res = urllib.parse.quote(json.dumps(
                    [{"id": cmds[0]["id"], "ok": True, "result": {"ok": True}}]))
                get_json(f"{base}/poll?n=3&r={res}")
                out = await asyncio.wait_for(task, 5)
                self.assertEqual(out, {"ok": True})

                # error propagation
                task2 = asyncio.create_task(bridge.call("boom", {}))
                await asyncio.sleep(0.05)
                cmds = get_json(f"{base}/poll?n=4")["cmds"]
                res = urllib.parse.quote(json.dumps(
                    [{"id": cmds[0]["id"], "ok": False, "error": "kapow"}]))
                get_json(f"{base}/poll?n=5&r={res}")
                with self.assertRaises(BridgeError):
                    await asyncio.wait_for(task2, 5)

                # health endpoint
                health = get_json(f"{base}/health")
                self.assertTrue(health["online"])
                self.assertGreaterEqual(health["poll_count"], 5)
            finally:
                bridge.stop()
        asyncio.run(run())

    def test_timeout_cancels_pending(self) -> None:
        async def run():
            bridge = self._start()
            try:
                base = f"http://127.0.0.1:{bridge.port}"
                get_json(f"{base}/poll?n=1&s=%7B%22v%22%3A1%7D")  # make it online
                task = asyncio.create_task(bridge.call("slow", {}, timeout=0.3))
                await asyncio.sleep(0.05)
                # poll once more but never deliver the result
                get_json(f"{base}/poll?n=2")
                with self.assertRaises(BridgeTimeout):
                    await asyncio.wait_for(task, 2)
                # queue must be drained again
                self.assertEqual(bridge.health()["pending"], 0)
            finally:
                bridge.stop()
        asyncio.run(run())

    def test_format_status(self) -> None:
        offline = format_status({"online": False, "port": 8765, "proto": 1,
                                 "poll_count": 0, "last_poll_age_s": None, "pending": 0}, None)
        self.assertFalse(offline["bridge_online"])
        self.assertIn("hint", offline)

        online = format_status({"online": True, "port": 8765, "proto": 1,
                                "poll_count": 10, "last_poll_age_s": 0.2, "pending": 0},
                               {"v": 1, "players": 3, "vehicles": 2, "received_at": 0.0})
        self.assertTrue(online["bridge_online"])
        self.assertEqual(online["game"]["players"], 3)


if __name__ == "__main__":
    unittest.main()