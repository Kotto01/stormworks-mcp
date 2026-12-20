"""MCP server construction for stormworks-mcp."""

from __future__ import annotations

import asyncio
import logging
import os
from contextlib import asynccontextmanager

from mcp.server.mcpserver import MCPServer

from . import PROTOCOL_VERSION, __version__
from .bridge import DEFAULT_PORT, BridgeServer

log = logging.getLogger(__name__)

INSTRUCTIONS = """\
stormworks-mcp controls Stormworks: Build and Rescue through an environment mod
that runs inside the game.

Workflow:
1. Call sw_status first. If the bridge is offline, tell the user to start
   Stormworks and load a save with the sw_bridge environment mod installed
   (tools/install_env_mod.py), then retry.
2. sw_list_vehicles_library / sw_list_saves work without the game running.
3. World interaction: sw_world_info, sw_set_weather, sw_spawn_disaster,
   sw_spawn_entity, sw_pathfind.
4. Vehicles: sw_spawn_vehicle, sw_list_vehicles, sw_vehicle_info,
   sw_set_vehicle_pos, sw_press_button, sw_set_seat, sw_fill, sw_vehicle_flags.
5. Players: sw_players, sw_teleport_player, sw_announce, sw_chat_command, sw_notify.
6. Guidance: sw_map_marker, sw_map_label, sw_popup.
7. Session: sw_game_settings, sw_currency, sw_save_game, sw_events, sw_note.

World space is metres; Y is up. Positions given without y are treated as y=0.
Tool results come from the live game; if the game is mid-load, retry.
"""


def build_server() -> MCPServer:
    """Build the MCP server with the bridge lifecycle wired in."""
    port = int(os.environ.get("SW_MCP_BRIDGE_PORT", str(DEFAULT_PORT)))
    bridge = BridgeServer(port=port)

    @asynccontextmanager
    async def lifespan(server):
        bridge.start(asyncio.get_running_loop())
        log.info(
            "stormworks-mcp %s — bridge on 127.0.0.1:%d (protocol %d)",
            __version__, bridge.port, PROTOCOL_VERSION,
        )
        try:
            yield
        finally:
            bridge.stop()

    server = MCPServer(
        "stormworks",
        version=__version__,
        description=(
            "MCP server for Stormworks: Build and Rescue — drive the game through an "
            "in-game environment mod (spawn vehicles, control players, weather, "
            "disasters, map markers, settings, saves)."
        ),
        instructions=INSTRUCTIONS,
        lifespan=lifespan,
    )

    from .tools import register_tools

    register_tools(server, bridge)
    return server