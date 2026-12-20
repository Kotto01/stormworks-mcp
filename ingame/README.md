# sw_bridge — the in-game half of stormworks-mcp

`sw_bridge` is a Stormworks **environment mod** (a playlist addon) containing
one Lua script. It is the agent that talks to the MCP server:

- `playlist.xml` — declares the addon (one empty OCEAN location marked
  `is_env_mod="true"`; nothing is spawned, it exists to run `script.lua`).
- `script.lua` — the bridge. Polls `http://127.0.0.1:8765/poll` via
  `server.httpGet`, executes commands with the `server.*` API, returns
  results on the next poll, and tracks world events (vehicle/player spawns,
  chat, buttons, damage) in a ring buffer.

## Install

Use the installer from the repo root (it copies these files into the game's
`rom/data/missions/sw_bridge/` and adds one playlist reference to each save's
`scene.xml`):

```sh
python tools/install_env_mod.py --list     # see saves
python tools/install_env_mod.py --all      # install into every save
python tools/install_env_mod.py --save "my save"
```

Then start Stormworks and load the save. Confirm the bridge by looking for
the chat message `SW-MCP: MCP bridge online (protocol 1)` (world create) or
by calling `sw_status` from your MCP client.

## Tuning (edit script.lua, then re-install + reload the save)

| Constant | Default | Meaning |
|---|---|---|
| `PORT` | `8765` | bridge HTTP port — must match `SW_MCP_BRIDGE_PORT` |
| `POLL_TICKS` | `10` | poll interval in ticks (~6 Hz; game limit is 1 req/2 ticks) |
| `STALE_TICKS` | `120` | reset an unanswered request after this many ticks |
| `RESULT_BATCH` | `40` | max command results attached per poll |
| `EVENT_RING` | `200` | event history size |
| `MAX_URL` | `4000` | URL cap (game limit is 4082 chars) |

## Notes

- The script sticks to a Lua 5.1-safe dialect (the game's embedded Lua is
  older than 5.2) and is tested against Lua 5.5 and LuaJIT in `tests/`.
- In multiplayer, addon Lua HTTP requests originate from the machine running
  that Lua instance; run the bridge on the host for single-player, or on the
  machine hosting the session for multiplayer.
- Notes stored via the MCP `sw_note` tool persist in `g_savedata` across save
  reloads.