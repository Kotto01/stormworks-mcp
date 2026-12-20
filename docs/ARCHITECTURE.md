# Architecture

stormworks-mcp connects an AI client (MCP over stdio) to a running game of
*Stormworks: Build and Rescue* through an **environment mod** written in the
game's built-in Lua.

```
┌────────────┐  stdio/MCP  ┌───────────────────┐  HTTP (poll)  ┌─────────────────────┐
│ AI client  │ ◄──────────► │  stormworks-mcp   │ ◄────────────► │ Stormworks          │
│ (Claude etc)│             │  • MCP server     │               │ • environment mod    │
└────────────┘             │  • bridge HTTP    │               │   (playlist addon     │
                           │    127.0.0.1:8765 │               │    with script.lua)   │
                           │  • fs reads       │               │ • server.* game API   │
                           │   (saves/library) │               └─────────────────────┘
                           └───────────────────┘
```

## Why a pull-based HTTP bridge

- Stormworks addon Lua has an HTTP **client** (`server.httpGet(port, url)`
  with an `httpReply(port, request, reply)` callback) but no server. The
  request is made from the machine running the Lua — `127.0.0.1` reaches the
  host, which is where the MCP server lives (single-player; for multiplayer,
  run the bridge on the host machine).
- The game rate-limits addon HTTP to **1 request per 2 ticks** and caps URLs
  at **4082 characters**. The bridge therefore polls at ~6 Hz
  (`POLL_TICKS = 10`) with an in-flight guard and stays under the URL cap.
- A pull model keeps everything firewall-friendly: no inbound ports, no
  mDNS, no Steam networking involved.

## Wire protocol (swbridge-1)

Addon → bridge, every poll:

```
GET /poll?n=<seq>[&r=<urlencoded JSON results>][&s=<urlencoded JSON state>]
```

- `n` — monotonic sequence number (diagnostics only).
- `r` — results of previously executed commands:
  `[{"id": <int>, "ok": <bool>, "result": <any>, "error": <string>}, ...]`
- `s` — compact state the addon attaches on every poll:
  `{"v": 1, "ms": <millis>, "players": <count>, "vehicles": <count>}`
  (used by `sw_status`; the bridge timestamps it on arrival).

Bridge → addon:

```
200 {"cmds": [{"id": <int>, "fn": <string>, "args": <object>}, ...], "proto": 1, "seq": <echo>}
```

Correlation: each MCP tool call gets a unique `id`; the addon executes the
command and queues the result, which rides on the **next** poll's `r`
parameter. The bridge resolves the waiter by `id`. Typical end-to-end latency
is one poll interval (~170 ms); `sw_status` reads the cached state, so it is
always ≤ one poll stale.

Failure handling:

- No poll for 5 s → tools raise a "bridge offline" error with setup hints.
- Command unanswered within the tool timeout (default 10 s) → the waiter is
  cancelled and the queued command dropped.
- The addon drops an in-flight request after `STALE_TICKS` (120) ticks without
  a reply, so a dead bridge cannot wedge the poll loop.
- The addon caps attached results per poll (`RESULT_BATCH = 40`) and keeps a
  bounded FIFO, so results can never blow the URL limit.

## In-game agent (ingame/sw_bridge)

An environment mod is a playlist addon; the game runs its `script.lua` with
the **addon Lua API** (`server.*`, `property.*`, `g_savedata`, world
callbacks). The bridge script:

- polls the bridge from `onTick`,
- dispatches commands to a `HANDLERS` table (pure `server.*` calls wrapped in
  `pcall`; results/errors are JSON-encoded back),
- tracks the world through callbacks — `onVehicleSpawn/Despawn/Load/Unload`,
  `onPlayerJoin/Leave/Die`, `onChatMessage`, `onButtonPress`,
  `onVehicleDamaged` — feeding the vehicle registry and a bounded event ring
  that `sw_events` reads,
- persists MCP notes in `g_savedata.notes` (survives save reloads).

It is deliberately dependency-free: one file, a Lua 5.1-safe dialect, and a
small embedded JSON codec (encode + decode). Tested against Lua 5.5 and
LuaJIT with a fake `server` API (`tests/test_bridge.lua`).

## Installation model

- The playlist is installed into the game's ROM data folder
  (`<steamapps>/common/Stormworks/rom/data/missions/sw_bridge/`) — the same
  place the game's own mission playlists live — and referenced from each save
  via `scene.xml`:
  `<playlist_name value="rom/data/missions/sw_bridge"/>` inside
  `<active_playlists>`. This mirrors exactly how the default playlists and
  workshop playlists (`S:/workshop/content/573090/<id>/playlist`) are
  referenced, so no workshop publish/subscribe loop is needed for development.
- `tools/install_env_mod.py --dev` instead writes a Proton `Z:`-mapped
  absolute path pointing at the repo folder, so edits to `script.lua` apply on
  the next save reload without re-copying.
- The user folder (saves + vehicle library) is resolved from
  `~/.steam/steam/.../compatdata/573090/pfx/.../AppData/Roaming/Stormworks`
  (overridable via `SW_STORMWORKS_USER` / `SW_STORMWORKS_ROM`).

## Tool → game API mapping (v1)

| MCP tool | Addon API calls |
|---|---|
| `sw_status` | cached poll state (no game call) |
| `sw_world_info` | `getDate`, `getTime`, `getDateValue`, `getCurrency`, `getResearchPoints`, `getGameSettings`, `getWeather`, `getOceanFloor`, `getTile` |
| `sw_set_weather` | `setWeather` |
| `sw_spawn_disaster` | `spawnTsunami/Tornado/Meteor/MeteorShower/Volcano/Whirlpool/Explosion/Fire` |
| `sw_spawn_entity` | `spawnObject/Character/Animal/Creature/Equipment/Fire` |
| `sw_clear_oil` | `clearOilSpill` |
| `sw_pathfind` | `pathfind`, `pathfindOcean` |
| `sw_list_vehicles` | registry + `getVehicleData`, `getVehiclePos` |
| `sw_spawn_vehicle` | `spawnVehicle(matrix, save_name)` |
| `sw_spawn_addon_vehicle` | `getAddonIndex`, `spawnAddonVehicle` |
| `sw_spawn_addon_location` | `getAddonIndex`, `getLocationIndex`, `spawnAddonLocation`, `spawnNamedAddonLocation` |
| `sw_list_addons` | `getAddonCount`, `getAddonData` |
| `sw_despawn_vehicle` | `despawnVehicle`, `getVehiclesByName` |
| `sw_vehicle_info` | `getVehicleData/Pos/Local/Simulating/FireCount` |
| `sw_set_vehicle_pos` | `setVehiclePos`, `setVehiclePosSafe` |
| `sw_press_button` | `pressVehicleButton` |
| `sw_set_seat` | `setVehicleSeat` |
| `sw_fill` | `setVehicleTank/Battery/Weapon/Hopper` |
| `sw_vehicle_flags` | `setVehicleInvulnerable/Editable/Transponder/Tooltip` |
| `sw_despawn_object` | `despawnObject` |
| `sw_players` | `getPlayers`, `getPlayerPos` |
| `sw_teleport_player` | `setPlayerPos` |
| `sw_announce` / `sw_chat_command` / `sw_notify` | `announce`, `command`, `notify` |
| `sw_map_marker` / `sw_map_label` / `sw_popup` | `addMapObject/removeMapObject`, `addMapLabel/removeMapLabel`, `setPopup` |
| `sw_game_settings` | `getGameSettings`, `setGameSetting` |
| `sw_currency` | `getCurrency/getResearchPoints`, `setCurrency` |
| `sw_save_game` | `save` |
| `sw_events` | event ring buffer |
| `sw_note` | `g_savedata.notes` |
| `sw_list_vehicles_library` / `sw_list_saves` | filesystem only (no bridge) |

## Matrices and coordinates

World space is metres, Y is up. The addon API passes transforms as 16-number
row-major matrices (`SWMatrix`, translation at indices 13–15). The bridge
builds them from `{x, y, z}` plus an optional `yaw` (degrees around Y) or an
explicit 3×3 `rot`; outputs are reported back as plain `{x, y, z}`. Yaw sign
conventions should be confirmed in-game once (see docs/IN-GAME.md checklist).

## Known limits / future work

- Addon Lua cannot read microcontroller composite signals directly; vehicle
  integration goes through named components (tanks, batteries, seats,
  buttons, keypads). A microcontroller-side HTTP agent (`async.httpGet`) is
  a natural v2 addition for deep vehicle telemetry.
- `getVehiclesByName`/registry only see vehicles spawned/loaded while the
  addon is attached; world vehicles present at save load arrive via
  `onVehicleLoad`.
- Multiplayer: addon Lua runs on both host and clients; only the host-side
  instance should reach the bridge (clients' `127.0.0.1` is their own machine).