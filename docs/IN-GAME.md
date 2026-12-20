# In-game setup guide

## 1. Install the environment mod

From a clone of this repo:

```sh
python tools/install_env_mod.py --list          # confirm your saves are visible
python tools/install_env_mod.py --all           # install into every save
# or:  python tools/install_env_mod.py --save "my save"
# or:  python tools/install_env_mod.py --dev --save "my save"   (live-edit mode)
```

What it does:

- copies `ingame/sw_bridge/{playlist.xml,script.lua}` into
  `<steamapps>/common/Stormworks/rom/data/missions/sw_bridge/`
- adds `<playlist_name value="rom/data/missions/sw_bridge"/>` to each save's
  `scene.xml` inside `<active_playlists>` (first run creates `scene.xml.bak`)

Close Stormworks before installing. `--dev` writes a Proton `Z:` path to the
repo folder instead of copying, so editing `script.lua` only requires a save
reload (no re-install).

## 2. Start the game

1. Launch Stormworks and load the save you installed into.
2. The bridge attaches when the addon loads. You should see
   `SW-MCP: stdlib probe, ...` on load and then
   `SW-MCP: MCP bridge online (protocol 1) - HTTP round trip OK` once the
   first poll reply arrives.
3. Start your MCP client with the `stormworks-mcp` server configured and call
   `sw_status` — it should report `bridge_online: true` with player/vehicle
   counts.

## 3. Verify (in-game checklist)

Run through these once; they validate assumptions the offline tests cannot:

- [ ] `sw_status` reports online, `poll_count` climbing (~6/s), `last_poll_age_s` < 1.
- [ ] `sw_world_info` returns the in-game date/time matching what you see.
- [ ] `sw_list_vehicles_library` lists your saved vehicles; `sw_spawn_vehicle`
      with one of them spawns it at the requested position.
- [ ] Yaw direction: spawn with `yaw: 90` and check the vehicle rotated the
      expected way (if mirrored, flip the sign in `make_matrix` in script.lua).
- [ ] `sw_players` + `sw_teleport_player` moves you; `sw_announce` posts chat.
- [ ] `sw_set_weather` takes effect (needs `override_weather` — check with
      `sw_game_settings(action="get")`, set via `sw_game_settings(action="set", ...)`).
- [ ] `sw_spawn_disaster` (try `explosion` first) behaves as expected.
- [ ] `sw_events` shows entries after you press a vehicle button / chat.
- [ ] `sw_note(action="set")` survives a save reload (`sw_note(action="get")`).
- [ ] `sw_save_game` triggers a save.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `sw_status` says bridge offline | Game closed, or the save wasn't reloaded after install. Re-run the installer, then load the save. Check `SW_MCP_BRIDGE_PORT` matches `PORT` in script.lua. |
| No `SW-MCP` chat message | The playlist isn't in the save: `python tools/install_env_mod.py --list` should show `[x]`. Re-install; confirm `scene.xml` contains the `sw_bridge` playlist reference. |
| Game overwrites scene.xml | Install while the game is closed; the installer warns if `stormworks64` is running. |
| Bridge online but commands time out | Check the game isn't paused/mid-load; retry. Look at `SW_MCP_LOG_LEVEL=DEBUG` output on the server for poll activity. |
| Multiplayer: bridge offline for clients | Expected — addon HTTP originates from each client's machine. Run the MCP server on the host. |
| Game update wiped `rom/data/missions/sw_bridge` | Re-run the installer (scene.xml references survive; only the copied files need refreshing). |

## Publishing to the Workshop (alternative)

If you prefer the official route: create the playlist in-game (Mission editor →
new playlist, paste `script.lua` into the script editor, mark a location as an
environment mod location), upload to the Workshop, subscribe, and enable it at
save creation. The scene.xml injection above is equivalent for development and
needs no publish cycle.