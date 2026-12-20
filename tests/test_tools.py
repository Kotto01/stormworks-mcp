"""Tests for tool registration on the real MCPServer (mcp 2.x)."""

import asyncio
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))


def _tool_names(server) -> list[str]:
    """Extract registered tool names, tolerating mcp 2.x internals."""
    mgr = getattr(server, "_tool_manager", None)
    if mgr is not None:
        for attr in ("tools", "_tools"):
            tools = getattr(mgr, attr, None)
            if isinstance(tools, dict):
                return sorted(tools.keys())
    # fall back to the public listing API if present
    listing = getattr(server, "list_tools", None)
    if listing is not None:
        try:
            result = listing()
            if asyncio.iscoroutine(result):
                result = asyncio.run(result)
            items = getattr(result, "tools", result)
            return sorted(t["name"] for t in items)
        except Exception:
            pass
    return []


class ToolRegistrationTests(unittest.TestCase):
    def test_build_server_registers_all_tools(self) -> None:
        from stormworks_mcp.server import build_server

        server = build_server()
        names = _tool_names(server)
        self.assertGreaterEqual(len(names), 25, f"only {len(names)} tools registered: {names}")

        expected = {
            "sw_status", "sw_world_info", "sw_set_weather", "sw_spawn_disaster",
            "sw_spawn_entity", "sw_clear_oil", "sw_pathfind", "sw_list_vehicles",
            "sw_spawn_vehicle", "sw_spawn_addon_vehicle", "sw_spawn_addon_location",
            "sw_list_addons", "sw_despawn_vehicle", "sw_vehicle_info",
            "sw_set_vehicle_pos", "sw_press_button", "sw_set_seat", "sw_fill",
            "sw_vehicle_flags", "sw_despawn_object", "sw_players",
            "sw_teleport_player", "sw_announce", "sw_chat_command", "sw_notify",
            "sw_map_marker", "sw_map_label", "sw_popup", "sw_game_settings",
            "sw_currency", "sw_save_game", "sw_events", "sw_note",
            "sw_list_vehicles_library", "sw_list_saves",
        }
        missing = expected - set(names)
        self.assertEqual(missing, set(), f"missing tools: {missing}")
        for name in names:
            self.assertTrue(name.startswith("sw_"), f"tool without sw_ prefix: {name}")


if __name__ == "__main__":
    unittest.main()