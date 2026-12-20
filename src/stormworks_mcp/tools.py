"""MCP tool implementations.

Each tool is a thin wrapper around ``BridgeServer.call`` (a game command via
the environment-mod bridge), except the filesystem tools which read the
Stormworks user folder directly. Tool names are prefixed ``sw_``.
"""

from __future__ import annotations

import logging
from typing import Any

from . import paths
from .bridge import BridgeError, BridgeServer, format_status

log = logging.getLogger(__name__)


def register_tools(server, bridge: BridgeServer) -> None:
    """Register all sw_* tools on an MCPServer instance."""

    # ---------------------------------------------------------------- status

    @server.tool(
        name="sw_status",
        description=(
            "Connection status of the Stormworks bridge plus the latest cached game "
            "state (in-game time, player count, tracked vehicle count). Use this first "
            "to check whether the game is reachable."
        ),
    )
    async def sw_status() -> dict:
        return format_status(bridge.health(), bridge.state)

    # ---------------------------------------------------------------- world

    @server.tool(
        name="sw_world_info",
        description=(
            "Read the game world: date, time, days survived, currency, research points "
            "and game settings. Provide x/y/z (world space metres) to also get the "
            "weather, ocean floor depth and tile data at that position."
        ),
    )
    async def sw_world_info(
        x: float | None = None,
        y: float | None = None,
        z: float | None = None,
    ) -> dict:
        args: dict[str, Any] = {}
        if x is not None:
            args["x"] = x
            args["y"] = y or 0.0
            args["z"] = z or 0.0
        return await bridge.call("world_info", args)

    @server.tool(
        name="sw_set_weather",
        description=(
            "Set the weather: fog, rain and wind, each 0..1. Requires the game setting "
            "override_weather to be enabled (see sw_game_settings)."
        ),
    )
    async def sw_set_weather(fog: float = 0.0, rain: float = 0.0, wind: float = 0.0) -> dict:
        return await bridge.call("set_weather", {"fog": fog, "rain": rain, "wind": wind})

    @server.tool(
        name="sw_spawn_disaster",
        description=(
            "Spawn a natural disaster or effect at a world-space position. kind: "
            "tsunami | tornado | meteor | meteor_shower | volcano | whirlpool | "
            "explosion | fire. magnitude is kind-dependent (usually 0..1+)."
        ),
    )
    async def sw_spawn_disaster(
        kind: str,
        x: float,
        z: float,
        y: float | None = None,
        magnitude: float | None = None,
        spawn_tsunami: bool | None = None,
        size: float | None = None,
        is_lit: bool | None = None,
        is_explosive: bool | None = None,
    ) -> dict:
        args: dict[str, Any] = {"kind": kind, "x": x, "z": z}
        if y is not None:
            args["y"] = y
        if magnitude is not None:
            args["magnitude"] = magnitude
        if spawn_tsunami is not None:
            args["spawn_tsunami"] = spawn_tsunami
        if size is not None:
            args["size"] = size
        if is_lit is not None:
            args["is_lit"] = is_lit
        if is_explosive is not None:
            args["is_explosive"] = is_explosive
        return await bridge.call("spawn_disaster", args)

    @server.tool(
        name="sw_spawn_entity",
        description=(
            "Spawn an entity at a world-space position. kind: object | character | "
            "animal | creature | equipment | fire. type/outfit numbers are Stormworks "
            "enum ids (e.g. character outfits: 1 worker, 2 fishing, 5 military, "
            "7 police, 11 civilian; animals: 0 shark, 1 whale, 4 kraken)."
        ),
    )
    async def sw_spawn_entity(
        kind: str,
        x: float,
        z: float,
        y: float | None = None,
        type: int | None = None,
        outfit: int | None = None,
        size_multiplier: float | None = None,
        magnitude: float | None = None,
        size: float | None = None,
        is_lit: bool | None = None,
        int_data: int | None = None,
        float_data: float | None = None,
        parent_vehicle_id: int | None = None,
    ) -> dict:
        args: dict[str, Any] = {"kind": kind, "x": x, "z": z}
        if y is not None:
            args["y"] = y
        for key, val in (
            ("type", type), ("outfit", outfit), ("size_multiplier", size_multiplier),
            ("magnitude", magnitude), ("size", size), ("is_lit", is_lit),
            ("int_data", int_data), ("float_data", float_data),
            ("parent_vehicle_id", parent_vehicle_id),
        ):
            if val is not None:
                args[key] = val
        return await bridge.call("spawn_entity", args)

    @server.tool(
        name="sw_clear_oil",
        description="Clear the current oil spill from the world.",
    )
    async def sw_clear_oil() -> dict:
        return await bridge.call("clear_oil", {})

    @server.tool(
        name="sw_pathfind",
        description=(
            "Pathfind between two world-space points. ocean=true uses the ocean "
            "navigation graph; otherwise the land graph (optionally filtered by "
            "comma-separated required/avoided tags). Returns the waypoint list."
        ),
    )
    async def sw_pathfind(
        x1: float, z1: float, x2: float, z2: float,
        y1: float | None = None, y2: float | None = None,
        ocean: bool = False,
        required_tags: str = "",
        avoided_tags: str = "",
    ) -> list:
        args: dict[str, Any] = {"x1": x1, "z1": z1, "x2": x2, "z2": z2}
        if y1 is not None:
            args["y1"] = y1
        if y2 is not None:
            args["y2"] = y2
        args["ocean"] = ocean
        args["required_tags"] = required_tags
        args["avoided_tags"] = avoided_tags
        return await bridge.call("pathfind", args)

    # ---------------------------------------------------------------- vehicles

    @server.tool(
        name="sw_list_vehicles",
        description=(
            "List vehicles currently tracked in the world (vehicles spawned or loaded "
            "since the bridge attached), with id, name, position and simulation state."
        ),
    )
    async def sw_list_vehicles(limit: int = 100) -> list:
        return await bridge.call("list_vehicles", {"limit": limit})

    @server.tool(
        name="sw_spawn_vehicle",
        description=(
            "Spawn a vehicle from the user's saved-vehicle library (names from "
            "sw_list_vehicles_library) at a world-space position, optionally rotated "
            "by yaw degrees around the vertical axis."
        ),
    )
    async def sw_spawn_vehicle(
        save_name: str,
        x: float,
        z: float,
        y: float | None = None,
        yaw: float | None = None,
    ) -> dict:
        args: dict[str, Any] = {"save_name": save_name, "x": x, "z": z}
        if y is not None:
            args["y"] = y
        if yaw is not None:
            args["yaw"] = yaw
        return await bridge.call("spawn_vehicle", args)

    @server.tool(
        name="sw_spawn_addon_vehicle",
        description=(
            "Spawn a vehicle that belongs to another addon (mission or environment "
            "mod): give the addon name (as in the save file) and the component_id "
            "(from the addon's location component data), plus a world-space position."
        ),
    )
    async def sw_spawn_addon_vehicle(
        addon_name: str, component_id: int, x: float, z: float, y: float | None = None,
        yaw: float | None = None,
    ) -> dict:
        args: dict[str, Any] = {
            "addon_name": addon_name, "component_id": component_id, "x": x, "z": z,
        }
        if y is not None:
            args["y"] = y
        if yaw is not None:
            args["yaw"] = yaw
        return await bridge.call("spawn_addon_vehicle", args)

    @server.tool(
        name="sw_spawn_addon_location",
        description=(
            "Spawn an addon's location (the anchored constructions of a mission or "
            "environment mod) by addon name, optionally at a specific location name "
            "and position."
        ),
    )
    async def sw_spawn_addon_location(
        addon_name: str,
        location_name: str | None = None,
        x: float | None = None,
        y: float | None = None,
        z: float | None = None,
        yaw: float | None = None,
    ) -> dict:
        args: dict[str, Any] = {"addon_name": addon_name}
        if location_name is not None:
            args["location_name"] = location_name
        for key, val in (("x", x), ("y", y), ("z", z), ("yaw", yaw)):
            if val is not None:
                args[key] = val
        return await bridge.call("spawn_addon_location", args)

    @server.tool(
        name="sw_list_addons",
        description=(
            "List addons visible to the game (missions, environment mods) with their "
            "index and data. Use addon names with sw_spawn_addon_vehicle and "
            "sw_spawn_addon_location."
        ),
    )
    async def sw_list_addons(limit: int = 200) -> list:
        return await bridge.call("addons", {"limit": limit})

    @server.tool(
        name="sw_despawn_vehicle",
        description=(
            "Despawn a vehicle by vehicle_id or by name. instant=false waits until no "
            "player is near."
        ),
    )
    async def sw_despawn_vehicle(
        vehicle_id: int | None = None,
        name: str | None = None,
        instant: bool = False,
    ) -> dict:
        args: dict[str, Any] = {"instant": instant}
        if vehicle_id is not None:
            args["vehicle_id"] = vehicle_id
        if name is not None:
            args["name"] = name
        if vehicle_id is None and name is None:
            raise BridgeError("provide either vehicle_id or name")
        return await bridge.call("despawn_vehicle", args)

    @server.tool(
        name="sw_vehicle_info",
        description=(
            "Detailed info for one vehicle (by vehicle_id or name): saved data, "
            "position, whether it is local/simulating, and fire count."
        ),
    )
    async def sw_vehicle_info(
        vehicle_id: int | None = None, name: str | None = None
    ) -> dict:
        args: dict[str, Any] = {}
        if vehicle_id is not None:
            args["vehicle_id"] = vehicle_id
        if name is not None:
            args["name"] = name
        if vehicle_id is None and name is None:
            raise BridgeError("provide either vehicle_id or name")
        return await bridge.call("vehicle_info", args)

    @server.tool(
        name="sw_set_vehicle_pos",
        description=(
            "Teleport a vehicle (by vehicle_id or name) to a world-space position, "
            "optionally rotated by yaw degrees. safe=true displaces other vehicles at "
            "the arrival point."
        ),
    )
    async def sw_set_vehicle_pos(
        x: float, z: float,
        vehicle_id: int | None = None,
        name: str | None = None,
        y: float | None = None,
        yaw: float | None = None,
        safe: bool = False,
    ) -> dict:
        args: dict[str, Any] = {"x": x, "z": z, "safe": safe}
        if vehicle_id is not None:
            args["vehicle_id"] = vehicle_id
        if name is not None:
            args["name"] = name
        if y is not None:
            args["y"] = y
        if yaw is not None:
            args["yaw"] = yaw
        if vehicle_id is None and name is None:
            raise BridgeError("provide either vehicle_id or name")
        return await bridge.call("set_vehicle_pos", args)

    @server.tool(
        name="sw_press_button",
        description="Press a named button on a vehicle (button names are editable in the workbench).",
    )
    async def sw_press_button(button_name: str, vehicle_id: int | None = None, name: str | None = None) -> dict:
        args: dict[str, Any] = {"button_name": button_name}
        if vehicle_id is not None:
            args["vehicle_id"] = vehicle_id
        if name is not None:
            args["name"] = name
        return await bridge.call("press_button", args)

    @server.tool(
        name="sw_set_seat",
        description=(
            "Drive a named chair/seat on a vehicle directly: axis values -1..1 "
            "(ws=throttle W/S, da=D/A, ud=up/down, rl=right/left), six boolean buttons "
            "and the trigger. Unspecified axes default to 0."
        ),
    )
    async def sw_set_seat(
        seat_name: str,
        vehicle_id: int | None = None,
        name: str | None = None,
        ws: float = 0.0, da: float = 0.0, ud: float = 0.0, rl: float = 0.0,
        buttons: list[bool] | None = None,
        trigger: bool = False,
    ) -> dict:
        args: dict[str, Any] = {
            "seat_name": seat_name, "ws": ws, "da": da, "ud": ud, "rl": rl,
            "trigger": trigger,
        }
        if buttons:
            args["buttons"] = buttons
        if vehicle_id is not None:
            args["vehicle_id"] = vehicle_id
        if name is not None:
            args["name"] = name
        return await bridge.call("set_seat", args)

    @server.tool(
        name="sw_fill",
        description=(
            "Fill a vehicle resource by name. kind: tank | battery | weapon | hopper. "
            "fluid_type for tanks: 0 freshwater, 1 diesel, 2 jetfuel, 3 air, 5 oil, "
            "6 seawater, 10 oxygen, 11 nitrogen, 12 hydrogen. resource_type for "
            "hoppers: 0 coal, 1 iron, 5 uranium, 12 solid_propellant."
        ),
    )
    async def sw_fill(
        kind: str, name: str, amount: float,
        vehicle_id: int | None = None,
        vehicle_name: str | None = None,
        fluid_type: int | None = None,
        resource_type: int | None = None,
    ) -> dict:
        args: dict[str, Any] = {"kind": kind, "name": name, "amount": amount}
        if vehicle_id is not None:
            args["vehicle_id"] = vehicle_id
        if vehicle_name is not None:
            args["vehicle_name"] = vehicle_name
        if fluid_type is not None:
            args["fluid_type"] = fluid_type
        if resource_type is not None:
            args["resource_type"] = resource_type
        return await bridge.call("fill", args)

    @server.tool(
        name="sw_vehicle_flags",
        description=(
            "Toggle vehicle properties (by vehicle_id or name): invulnerable, "
            "editable at workbenches, transponder on/off, and set a tooltip string."
        ),
    )
    async def sw_vehicle_flags(
        vehicle_id: int | None = None,
        name: str | None = None,
        invulnerable: bool | None = None,
        editable: bool | None = None,
        transponder: bool | None = None,
        tooltip: str | None = None,
    ) -> dict:
        args: dict[str, Any] = {}
        if vehicle_id is not None:
            args["vehicle_id"] = vehicle_id
        if name is not None:
            args["name"] = name
        for key, val in (
            ("invulnerable", invulnerable), ("editable", editable),
            ("transponder", transponder), ("tooltip", tooltip),
        ):
            if val is not None:
                args[key] = val
        if vehicle_id is None and name is None:
            raise BridgeError("provide either vehicle_id or name")
        return await bridge.call("vehicle_flags", args)

    @server.tool(
        name="sw_despawn_object",
        description="Despawn an object/character/creature by object_id.",
    )
    async def sw_despawn_object(object_id: int, instant: bool = False) -> dict:
        return await bridge.call("despawn_object", {"object_id": object_id, "instant": instant})

    # ---------------------------------------------------------------- players

    @server.tool(
        name="sw_players",
        description="List players in the session with id, name, admin/auth flags and position.",
    )
    async def sw_players() -> list:
        return await bridge.call("players", {})

    @server.tool(
        name="sw_teleport_player",
        description="Teleport a player (by peer_id from sw_players) to a world-space position.",
    )
    async def sw_teleport_player(peer_id: int, x: float, z: float, y: float | None = None) -> dict:
        args: dict[str, Any] = {"peer_id": peer_id, "x": x, "z": z}
        if y is not None:
            args["y"] = y
        return await bridge.call("teleport_player", args)

    @server.tool(
        name="sw_announce",
        description=(
            "Send an in-game chat message as 'SW-MCP'. peer_id=-1 (default) messages "
            "all players."
        ),
    )
    async def sw_announce(message: str, peer_id: int = -1, name: str = "SW-MCP") -> dict:
        return await bridge.call("announce", {"message": message, "peer_id": peer_id, "name": name})

    @server.tool(
        name="sw_chat_command",
        description="Run an in-game chat command (e.g. '/tp ...') as if typed in chat.",
    )
    async def sw_chat_command(message: str) -> dict:
        return await bridge.call("chat", {"message": message})

    @server.tool(
        name="sw_notify",
        description=(
            "Show a notification on the right side of the screen. peer_id=-1 for all "
            "players. type: 0 new_mission, 2 failed_mission, 4 complete_mission, "
            "7 network_info, 8 chat_message, 9 rewards, 11 research_complete."
        ),
    )
    async def sw_notify(peer_id: int, title: str, message: str, type: int = 7) -> dict:
        return await bridge.call("notify", {"peer_id": peer_id, "title": title, "message": message, "type": type})

    # ---------------------------------------------------------------- map UI

    @server.tool(
        name="sw_map_marker",
        description=(
            "Add or remove a map marker. action: add | remove. position_type: 0 static, "
            "1 follow vehicle (vehicle_id), 2 follow object (object_id). marker_type "
            "selects the icon; radius draws a red circle (marker_type 8). Colors 0-255."
        ),
    )
    async def sw_map_marker(
        action: str, ui_id: int, x: float = 0.0, z: float = 0.0,
        peer_id: int = -1, position_type: int = 0, marker_type: int = 0,
        vehicle_id: int | None = None, object_id: int | None = None,
        label: str = "", hover_label: str = "", radius: float | None = None,
        r: int = 255, g: int = 255, b: int = 0, a: int = 255,
    ) -> dict:
        args: dict[str, Any] = {
            "action": action, "ui_id": ui_id, "x": x, "z": z, "peer_id": peer_id,
            "position_type": position_type, "marker_type": marker_type,
            "label": label, "hover_label": hover_label,
            "r": r, "g": g, "b": b, "a": a,
        }
        if vehicle_id is not None:
            args["vehicle_id"] = vehicle_id
        if object_id is not None:
            args["object_id"] = object_id
        if radius is not None:
            args["radius"] = radius
        return await bridge.call("map_marker", args)

    @server.tool(
        name="sw_map_label",
        description="Add or remove a map label (text visible under fog of war).",
    )
    async def sw_map_label(
        action: str, ui_id: int, name: str, x: float = 0.0, z: float = 0.0,
        peer_id: int = -1, label_type: int = 0,
    ) -> dict:
        return await bridge.call(
            "map_label",
            {"action": action, "ui_id": ui_id, "name": name, "x": x, "z": z,
             "peer_id": peer_id, "label_type": label_type},
        )

    @server.tool(
        name="sw_popup",
        description=(
            "Show/hide a world-space text popup (max ~13 chars per line before wrap). "
            "One ui_id per distinct popup."
        ),
    )
    async def sw_popup(
        ui_id: int, text: str, x: float = 0.0, y: float = 0.0, z: float = 0.0,
        peer_id: int = -1, show: bool = True, render_distance: float = 50.0,
    ) -> dict:
        return await bridge.call(
            "popup",
            {"ui_id": ui_id, "text": text, "x": x, "y": y, "z": z, "peer_id": peer_id,
             "show": show, "render_distance": render_distance},
        )

    # ---------------------------------------------------------------- game/session

    @server.tool(
        name="sw_game_settings",
        description=(
            "Read (action=get) or write (action=set) game settings. Writable examples: "
            "photo_mode, infinite_money, infinite_fuel, override_weather, day_length, "
            "vehicle_damage, player_damage, no_clip, respawning... use get first to "
            "see current values."
        ),
    )
    async def sw_game_settings(action: str = "get", setting: str | None = None, value: Any = None) -> dict:
        args: dict[str, Any] = {"action": action}
        if setting is not None:
            args["setting"] = setting
        if value is not None:
            args["value"] = value
        return await bridge.call("game_settings", args)

    @server.tool(
        name="sw_currency",
        description="Read (action=get) or set (action=set) money and research points.",
    )
    async def sw_currency(action: str = "get", money: float | None = None, research_points: float | None = None) -> dict:
        args: dict[str, Any] = {"action": action}
        if money is not None:
            args["money"] = money
        if research_points is not None:
            args["research_points"] = research_points
        return await bridge.call("currency", args)

    @server.tool(
        name="sw_save_game",
        description="Trigger an in-game save (optionally named).",
    )
    async def sw_save_game(name: str | None = None) -> dict:
        args: dict[str, Any] = {}
        if name is not None:
            args["name"] = name
        return await bridge.call("save_game", args)

    # ---------------------------------------------------------------- events

    @server.tool(
        name="sw_events",
        description=(
            "Recent in-game events the bridge recorded (vehicle spawn/despawn/load, "
            "player join/leave/die, chat messages, button presses, vehicle damage). "
            "Pass since=<seq> to fetch only events newer than a sequence number."
        ),
    )
    async def sw_events(since: int = 0) -> dict:
        return await bridge.call("events", {"since": since})

    # ---------------------------------------------------------------- notes

    @server.tool(
        name="sw_note",
        description=(
            "Persistent key-value notes that survive save reloads (stored in the "
            "environment mod's saved data). action: set | get | list."
        ),
    )
    async def sw_note(action: str, key: str | None = None, value: Any = None) -> dict:
        args: dict[str, Any] = {"action": action}
        if key is not None:
            args["key"] = key
        if value is not None:
            args["value"] = value
        return await bridge.call("note", args)

    # ---------------------------------------------------------------- filesystem (no bridge)

    @server.tool(
        name="sw_list_vehicles_library",
        description=(
            "List names of vehicles saved in the user's vehicle library — these are "
            "the save_name values accepted by sw_spawn_vehicle."
        ),
    )
    async def sw_list_vehicles_library() -> dict:
        try:
            names = paths.vehicle_library()
            return {"count": len(names), "names": names, "folder": str(paths.user_folder() / "data" / "vehicles")}
        except paths.StormworksNotFound as exc:
            return {"error": str(exc)}

    @server.tool(
        name="sw_list_saves",
        description="List the user's Stormworks save folders.",
    )
    async def sw_list_saves() -> dict:
        try:
            names = paths.list_saves()
            return {"count": len(names), "names": names, "folder": str(paths.saves_dir())}
        except paths.StormworksNotFound as exc:
            return {"error": str(exc)}