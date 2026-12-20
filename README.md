# stormworks-mcp

A [Model Context Protocol](https://modelcontextprotocol.io) server for
*Stormworks: Build and Rescue* that drives the game through an in-game
**environment mod** written in the game's built-in Lua.

Everything runs on your machine. The MCP server speaks MCP over stdio to your
AI client, and runs a small HTTP bridge on `127.0.0.1`. Inside Stormworks, an
environment mod (a playlist addon with Lua) polls that bridge using the game's
addon Lua API (`server.httpGet` / `httpReply`) and executes commands with the
`server.*` API. The AI assistant gets a real-time window into the world —
time, weather, players, vehicles, ocean data — and hands: spawn vehicles,
teleport players, drop disasters, draw map markers, flip game settings, save
the game, and more.

```
AI client (MCP)  <-stdio->  stormworks-mcp  <-http->  Stormworks (environment mod Lua)
                                  |
                                  +-- reads your vehicle library / saves (filesystem)
```

No game files are modified except `scene.xml` (one playlist reference, with a
backup) and the `rom/data/missions/sw_bridge/` folder the bridge mod lives in.

## Install

Requirements: Python 3.10+, Stormworks installed, and one of:

```sh
pip install -e .          # from a clone of this repo
# or run without installing:
python -m venv .venv && .venv/bin/pip install -e .
```

Then install the in-game environment mod (see [docs/IN-GAME.md](docs/IN-GAME.md)):

```sh
python tools/install_env_mod.py --list        # see your saves
python tools/install_env_mod.py --all         # install into every save
python tools/install_env_mod.py --save "my save"
```

The installer copies the bridge mod into the game's `rom/data/missions/`
folder and adds one playlist reference to each save's `scene.xml` (backed up
first). Start Stormworks and load the save; you should see the chat message
`SW-MCP: MCP bridge online (protocol 1)`.

### MCP client configuration

For any MCP client that runs stdio servers (Claude Desktop, Hermes, etc.):

```json
{
  "mcpServers": {
    "stormworks": {
      "command": "stormworks-mcp",
      "env": {}
    }
  }
}
```

Or without installing the package: `"command": "/path/to/.venv/bin/python", "args": ["/path/to/stormworks-mcp/src", ...]` —
the packaged console script is the clean way. Environment variables:

- `SW_MCP_BRIDGE_PORT` — bridge HTTP port (default `8765`)
- `SW_STORMWORKS_USER` — override the Stormworks user folder (saves, vehicle library)
- `SW_STORMWORKS_ROM` — override the game's ROM data folder

## What the assistant can do (v1 tools)

| Tool | Does |
|---|---|
| `sw_status` | Bridge connection + cached game state (time, date, weather, players, vehicles) |
| `sw_world_info` | Date/time/weather/settings/currency; ocean floor + tile at an optional position |
| `sw_list_vehicles` | Vehicles currently in the world (id, name, position, simulating) |
| `sw_spawn_vehicle` | Spawn a vehicle from your saved-vehicle library at a position |
| `sw_despawn_vehicle` | Despawn by id or name |
| `sw_vehicle_info` | Full data + position + simulation state for one vehicle |
| `sw_set_vehicle_pos` | Teleport a vehicle (safe mode displaces overlapping vehicles) |
| `sw_press_button` / `sw_set_seat` / `sw_fill` / `sw_vehicle_flags` | Direct vehicle control: buttons, chair axes, tanks/batteries/weapons/hoppers, invulnerability/editability/transponder/tooltips |
| `sw_players` | Players with names, positions, admin/auth flags |
| `sw_teleport_player` | Move a player |
| `sw_announce` / `sw_chat` / `sw_notify` | Chat messages, chat commands, notifications |
| `sw_map_marker` / `sw_map_label` / `sw_popup` | In-game map markers, labels, world popups |
| `sw_set_weather` | Fog / rain / wind |
| `sw_spawn_disaster` | Tsunami, tornado, meteor, meteor shower, volcano, whirlpool, explosion, fire |
| `sw_spawn_entity` | Objects, NPCs, animals, creatures, equipment, fire |
| `sw_clear_oil` | Clear the oil spill |
| `sw_game_settings` | Read/write game settings |
| `sw_currency` | Read/write money and research points |
| `sw_save_game` | Trigger an in-game save |
| `sw_spawn_addon_vehicle` / `sw_spawn_addon_location` | Spawn from other addons (missions, environment mods) |
| `sw_pathfind` | Pathfind between two points (land graph or ocean) |
| `sw_events` | Recent in-game events (spawns, chat, buttons, damage, joins) |
| `sw_note` | Persistent key-value notes across sessions (survives save reloads) |
| `sw_list_vehicles_library` | Your saved vehicle names (for `sw_spawn_vehicle`) |
| `sw_list_saves` | Your save folders |

## Development

```sh
make test          # Python (unittest) + Lua (Lua 5.5 and LuaJIT) suites
make e2e           # end-to-end demo: real MCP server + simulated addon over HTTP
make install-env   # install the environment mod into all saves
```

The Lua bridge is tested against a fake `server` API (fake-wire harness), the
Python bridge over real HTTP, and the installer against synthetic `scene.xml`
files. See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the wire protocol
and the tool→API mapping.

## Layout

```
src/stormworks_mcp/     MCP server + HTTP bridge + path resolution
ingame/sw_bridge/       the environment mod (playlist.xml + script.lua)
tools/install_env_mod.py  installer for saves + rom/data
tests/                  Python and Lua suites
scripts/e2e_demo.py     end-to-end smoke test (no game required)
docs/                   architecture + in-game guide
```

## Compatibility notes

- The in-game Lua runs inside Stormworks' embedded Lua (Lua 5.1-era dialect);
  `script.lua` sticks to 5.1-safe constructs and is tested on Lua 5.5 + LuaJIT.
- Addon HTTP is rate-limited by the game to 1 request per 2 ticks; the bridge
  polls at ~6 Hz with an in-flight guard. URLs are capped under the game's
  4082-character limit.
- `server.httpGet` runs on whichever machine runs the Lua (host or client), so
  the bridge on `127.0.0.1` works for single-player and the host in
  multiplayer.

## License

MIT — see [LICENSE](LICENSE).