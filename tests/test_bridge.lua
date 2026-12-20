#!/usr/bin/env lua
-- ===========================================================================
-- tests/test_bridge.lua — fake-wire harness for ingame/sw_bridge/script.lua
--
-- Runs the real bridge script against a fake `server` API (like the game),
-- drives poll/reply cycles, and asserts command dispatch, correlation,
-- registry/event tracking, and JSON round trips.
--
-- Usage:  lua tests/test_bridge.lua   (also verified under luajit)
-- ===========================================================================

local passed, failed = 0, 0
local function check(cond, msg)
    if cond then
        passed = passed + 1
        print("  PASS  " .. msg)
    else
        failed = failed + 1
        print("  FAIL  " .. msg)
    end
end

-- ---------------------------------------------------------------- script path
local function find_script()
    local here = (arg and arg[0]) or ""
    local dir = here:match("^(.*)[/\\][^/\\]*$") or ""
    local candidates = {
        dir .. "/../ingame/sw_bridge/script.lua",
        "ingame/sw_bridge/script.lua",
        "../ingame/sw_bridge/script.lua",
    }
    for _, c in ipairs(candidates) do
        local f = io.open(c, "r")
        if f then
            f:close()
            return c
        end
    end
    error("cannot find ingame/sw_bridge/script.lua")
end

-- ---------------------------------------------------------------- url helpers
local function urldecode(s)
    return (tostring(s):gsub("%%(%x%x)", function(h)
        return string.char(tonumber(h, 16))
    end))
end

local function query_params(url)
    local q = url:match("%?(.*)$") or ""
    local params = {}
    for part in q:gmatch("[^&]+") do
        local k, v = part:match("^([^=]*)=?([^&]*)$")
        params[urldecode(k or "")] = urldecode(v or "")
    end
    return params
end

-- ---------------------------------------------------------------- fake game API
local fake_requests
local fake_announcements
local fake_commands
local fake_notifications
local fake_logs
local fake_weather
local fake_settings
local fake_saved

local function make_fake_server()
    local srv = {}
    function srv.httpGet(port, url)
        fake_requests[#fake_requests + 1] = { port = port, url = url }
    end
    function srv.getTimeMillisec() return 123456 end
    function srv.getPlayers()
        return { [3] = { name = "alice", admin = true, auth = false } }
    end
    function srv.getPlayerPos(id)
        local m = {}
        m[13], m[14], m[15] = 1.5, 2.5, 3.5
        return m
    end
    function srv.getDate() return 2, 5, 2032 end
    function srv.getTime()
        return { hour = 12, minute = 30, daylight_factor = 0.8, percent = 0.5 }
    end
    function srv.getDateValue() return 42 end
    function srv.getCurrency() return 20000 end
    function srv.getResearchPoints() return 100 end
    function srv.getGameSettings()
        return { photo_mode = false, infinite_money = true, day_length = 20 }
    end
    function srv.setGameSetting(name, value) fake_settings[name] = value end
    function srv.getVehicleData(id)
        return { name = "boat" .. id, tags_full = "", group_id = 1,
                 simulating = true, editable = true, invulnerable = false,
                 static = false }
    end
    function srv.getVehiclePos(id)
        local m = {}
        m[13], m[14], m[15] = id * 1.0, 0, id * 2.0
        return m
    end
    function srv.getVehicleLocal(id) return "local", true end
    function srv.getVehicleSimulating(id) return true, true end
    function srv.getVehicleFireCount(id) return 0, true end
    function srv.spawnVehicle(m, save_name) return 42, true, {}, 7 end
    function srv.despawnVehicle(id, instant) return true end
    function srv.getVehiclesByName(name) return { [99] = 1 } end
    function srv.setVehiclePos(id, m) end
    function srv.setVehiclePosSafe(id, m) return true, m end
    function srv.pressVehicleButton(id, name) return true end
    function srv.setVehicleSeat(id, seat, ws, da, ud, rl, b1, b2, b3, b4, b5, b6, tr) end
    function srv.setVehicleTank(id, name, amt, ft) return true end
    function srv.setVehicleBattery(id, name, amt) return true end
    function srv.setVehicleWeapon(id, name, amt) return true end
    function srv.setVehicleHopper(id, name, amt, rt) return true end
    function srv.setVehicleInvulnerable(id, b) return true end
    function srv.setVehicleEditable(id, b) return true end
    function srv.setVehicleTransponder(id, b) return true end
    function srv.setVehicleTooltip(id, t) return true end
    function srv.despawnObject(id, instant) return true end
    function srv.setPlayerPos(peer, m) end
    function srv.announce(name, msg, peer)
        fake_announcements[#fake_announcements + 1] = { name = name, message = msg, peer = peer }
    end
    function srv.command(msg) fake_commands[#fake_commands + 1] = msg end
    function srv.notify(peer, title, msg, t)
        fake_notifications[#fake_notifications + 1] = { peer = peer, title = title }
    end
    function srv.addMapObject(peer, ui, pt, mt, x, z, plx, plz, vid, oid, label, radius, hl, r, g, b, a) end
    function srv.removeMapObject(peer, ui) end
    function srv.addMapLabel(peer, ui, lt, name, x, z) end
    function srv.removeMapLabel(peer, ui) end
    function srv.setPopup(peer, ui, name, show, text, x, y, z, rd, vpid, oid) end
    function srv.setWeather(f, r, w) fake_weather = { fog = f, rain = r, wind = w } end
    function srv.spawnTsunami(m, mag) return true end
    function srv.spawnTornado(m) end
    function srv.spawnMeteor(m, mag, ts) end
    function srv.spawnMeteorShower(m, mag, ts) end
    function srv.spawnVolcano(m) end
    function srv.spawnWhirlpool(m, mag) end
    function srv.spawnExplosion(m, mag) end
    function srv.spawnFire(m, size, mag, lit, expl, pvid, emag) end
    function srv.clearOilSpill() end
    function srv.spawnObject(m, t) return 5, true end
    function srv.spawnCharacter(m, o) return 6, true end
    function srv.spawnAnimal(m, t, s) return 7, true end
    function srv.spawnCreature(m, t, s) return 8, true end
    function srv.spawnEquipment(m, t, i, f) return 9, true end
    function srv.getAddonCount() return 2 end
    function srv.getAddonData(i) return { name = "addon" .. i } end
    function srv.getAddonIndex(name)
        if name == "known_addon" then return 1 end
        return nil
    end
    function srv.getLocationIndex(idx, name) return 3 end
    function srv.spawnAddonVehicle(m, idx, cid) return 77, true, {}, 8 end
    function srv.spawnNamedAddonLocation(name, m) return true end
    function srv.spawnAddonLocation(m, idx, loc) return true end
    function srv.pathfind(a, b, rt, at) return { { x = 1, z = 2 }, { x = 3, z = 4 } } end
    function srv.pathfindOcean(a, b) return { { x = 5, z = 6 } } end
    function srv.save(name) fake_saved = name or "<current>" end
    function srv.getWeather(m)
        return { fog = 0.1, rain = 0.2, snow = 0, wind = 0.3, temp = 0.5 }
    end
    function srv.getOceanFloor(m) return -375 end
    function srv.getTile(m) return { name = "test_tile" } end
    function srv.setCurrency(m, rp) end
    return srv
end

-- ---------------------------------------------------------------- bridge loader
local function load_bridge()
    fake_requests = {}
    fake_announcements = {}
    fake_commands = {}
    fake_notifications = {}
    fake_logs = {}
    fake_weather = nil
    fake_settings = {}
    fake_saved = nil

    server = make_fake_server()
    g_savedata = {}
    debug = { log = function(m) fake_logs[#fake_logs + 1] = tostring(m) end }

    local chunk = assert(loadfile(find_script()))
    chunk()
    return {
        onCreate = onCreate,
        onTick = onTick,
        httpReply = httpReply,
        onVehicleSpawn = onVehicleSpawn,
        onVehicleDespawn = onVehicleDespawn,
        onVehicleLoad = onVehicleLoad,
        onChatMessage = onChatMessage,
        onButtonPress = onButtonPress,
    }
end

-- deliver a server response body to the addon
local function deliver(cb, body)
    cb.httpReply(8765, "/poll", body)
end

-- ================================================================ tests
print("test_bridge.lua — fake-wire harness for script.lua")

-- T1: first poll shape ------------------------------------------------------
do
    local cb = load_bridge()
    cb.onTick(1)
    check(#fake_requests == 1, "T1 first tick issues a poll")
    local req = fake_requests[1]
    check(req.port == 8765, "T1 poll uses configured port 8765")
    local params = query_params(req.url)
    check(params.n == "1", "T1 sequence starts at 1")
    check(params.s:find('"v":1', 1, true) ~= nil, "T1 state carries protocol version")
    check(params.s:find('"players":1', 1, true) ~= nil, "T1 state carries player count")
    check(params.s:find('"vehicles":0', 1, true) ~= nil, "T1 state carries vehicle count")
end

-- T2: poll cadence + in-flight guard (onTick receives tick DELTAS) -----------
do
    local cb = load_bridge()
    cb.onTick(1)
    cb.onTick(5)  -- delta 5; still in flight (no reply) -> must not re-poll
    check(#fake_requests == 1, "T2 no re-poll while a request is in flight")
    deliver(cb, '{"cmds":[]}')
    cb.onTick(3)  -- total elapsed 9 ticks: interval (10) not yet reached
    check(#fake_requests == 1, "T2 no poll before POLL_TICKS elapsed")
    cb.onTick(11) -- total elapsed 20: poll again
    check(#fake_requests == 2, "T2 polls again after interval")
    check(query_params(fake_requests[2].url).n == "2", "T2 sequence increments")
end

-- T3: command round trip (ping) ---------------------------------------------
do
    local cb = load_bridge()
    cb.onTick(1)
    deliver(cb, '{"cmds":[{"id":7,"fn":"ping","args":{}}]}')
    cb.onTick(11)
    local params = query_params(fake_requests[2].url)
    check(params.r ~= nil, "T3 results attached to next poll")
    check(params.r:find('"pong":true', 1, true) ~= nil, "T3 ping result returned")
    check(params.r:find('"id":7', 1, true) ~= nil, "T3 result correlated by id")
end

-- T4: error propagation (unknown command + missing arg) ---------------------
do
    local cb = load_bridge()
    cb.onTick(1)
    deliver(cb, '{"cmds":[{"id":8,"fn":"nope","args":{}},'
        .. '{"id":9,"fn":"spawn_vehicle","args":{}}]}')
    cb.onTick(11)
    local r = query_params(fake_requests[2].url).r
    check(r ~= nil and r:find("unknown command: nope", 1, true) ~= nil,
          "T4 unknown command reported as error result")
    check(r ~= nil and r:find("missing required argument: save_name", 1, true) ~= nil,
          "T4 handler error reported with message")
end

-- T5: spawn_vehicle success path -------------------------------------------
do
    local cb = load_bridge()
    cb.onTick(1)
    deliver(cb, '{"cmds":[{"id":10,"fn":"spawn_vehicle","args":'
        .. '{"save_name":"my boat","x":10,"z":20,"yaw":90}}]}')
    cb.onTick(11)
    local r = query_params(fake_requests[2].url).r
    check(r:find('"vehicle_id":42', 1, true) ~= nil, "T5 spawn returns vehicle id")
    check(r:find('"is_success":true', 1, true) ~= nil, "T5 spawn success flag")
    check(r:find('"group_id":7', 1, true) ~= nil, "T5 spawn group id")
end

-- T6: vehicle registry + list_vehicles --------------------------------------
do
    local cb = load_bridge()
    cb.onVehicleSpawn(9, 0, 1, 2, 3, 0, 0)
    cb.onTick(1)
    deliver(cb, '{"cmds":[{"id":11,"fn":"list_vehicles","args":{}}]}')
    cb.onTick(11)
    local r = query_params(fake_requests[2].url).r
    check(r:find('"id":9', 1, true) ~= nil, "T6 spawned vehicle registered")
    check(r:find('"name":"boat9"', 1, true) ~= nil, "T6 vehicle name resolved")
    check(r:find('"x":9', 1, true) ~= nil, "T6 vehicle position reported")
    cb.onVehicleDespawn(9, 0)
    deliver(cb, '{"cmds":[{"id":12,"fn":"list_vehicles","args":{}}]}')
    cb.onTick(21)
    local r2 = query_params(fake_requests[3].url).r
    check(r2:find('"id":9', 1, true) == nil, "T6 despawned vehicle removed")
end

-- T7: events ring ------------------------------------------------------------
do
    local cb = load_bridge()
    cb.onChatMessage(0, "alice", "hello world")
    cb.onButtonPress(9, 0, "launch", true)
    cb.onTick(1)
    deliver(cb, '{"cmds":[{"id":13,"fn":"events","args":{"since":0}}]}')
    cb.onTick(11)
    local r = query_params(fake_requests[2].url).r
    check(r:find('"chat"', 1, true) ~= nil, "T7 chat event recorded")
    check(r:find('"button"', 1, true) ~= nil, "T7 button event recorded")
    check(r:find('"hello world"', 1, true) ~= nil, "T7 chat payload intact")
end

-- T8: players ----------------------------------------------------------------
do
    local cb = load_bridge()
    cb.onTick(1)
    deliver(cb, '{"cmds":[{"id":14,"fn":"players","args":{}}]}')
    cb.onTick(11)
    local r = query_params(fake_requests[2].url).r
    check(r:find('"alice"', 1, true) ~= nil, "T8 player name returned")
    check(r:find('"x":1.5', 1, true) ~= nil, "T8 player position returned")
end

-- T9: world_info with position ------------------------------------------------
do
    local cb = load_bridge()
    cb.onTick(1)
    deliver(cb, '{"cmds":[{"id":15,"fn":"world_info","args":{"x":1,"y":0,"z":1}}]}')
    cb.onTick(11)
    local r = query_params(fake_requests[2].url).r
    check(r:find('"day":2', 1, true) ~= nil, "T9 date returned")
    check(r:find('"hour":12', 1, true) ~= nil, "T9 time returned")
    check(r:find('"ocean_floor":-375', 1, true) ~= nil, "T9 ocean floor returned")
    check(r:find('"infinite_money":true', 1, true) ~= nil, "T9 settings returned")
    check(r:find('"currency":20000', 1, true) ~= nil, "T9 currency returned")
end

-- T10: notes persistence + JSON escaping --------------------------------------
do
    local cb = load_bridge()
    cb.onTick(1)
    -- value with quotes, backslash and newline (JSON-escaped in the command)
    deliver(cb, '{"cmds":[{"id":16,"fn":"note","args":{"action":"set","key":"k1",'
        .. '"value":"say \\"hi\\"\\nthen \\\\ bye"}}]}')
    check(g_savedata.notes.k1 == 'say "hi"\nthen \\ bye',
          "T10 note stored with exact characters (incl. quote/backslash/newline)")
    deliver(cb, '{"cmds":[{"id":17,"fn":"note","args":{"action":"get","key":"k1"}}]}')
    cb.onTick(11)
    local r = query_params(fake_requests[2].url).r
    check(r:find('"found":true', 1, true) ~= nil, "T10 note get reports found")
    check(r:find('say \\"hi\\"', 1, true) ~= nil, "T10 note re-encoded with escapes")
    -- nested table round trip
    deliver(cb, '{"cmds":[{"id":18,"fn":"note","args":{"action":"set","key":"k2",'
        .. '"value":{"a":1,"b":"x"}}}]}')
    local nested = type(g_savedata.notes.k2) == "table" and g_savedata.notes.k2.a == 1
    check(nested, "T10 nested table note stored")
end

-- T11: stale request recovery --------------------------------------------------
do
    local cb = load_bridge()
    cb.onTick(1)     -- in flight
    cb.onTick(50)    -- still in flight, no reply
    check(#fake_requests == 1, "T11 no re-poll while in flight")
    cb.onTick(130)   -- 129 ticks > STALE_TICKS -> recover and poll
    check(#fake_requests == 2, "T11 stale request recovered, new poll issued")
end

-- T12: onCreate stdlib probe + first-reply online announcement ----------------
do
    local cb = load_bridge()
    cb.onCreate(true)
    check(#fake_announcements == 1
          and fake_announcements[1].message:find("stdlib probe", 1, true) ~= nil,
          "T12 onCreate runs the stdlib probe announcement")
    cb.onTick(1)
    deliver(cb, '{"cmds":[]}')
    local last = fake_announcements[#fake_announcements]
    check(last ~= nil
          and last.message:find("MCP bridge online", 1, true) ~= nil
          and last.message:find("round trip OK", 1, true) ~= nil,
          "T12 first HTTP reply announces bridge online")
end

-- T13: announce/chat/notify reach the game --------------------------------------
do
    local cb = load_bridge()
    cb.onTick(1)
    deliver(cb, '{"cmds":[{"id":19,"fn":"announce","args":{"message":"hi","peer_id":-1}},'
        .. '{"id":20,"fn":"chat","args":{"message":"/tp 1 2 3"}},'
        .. '{"id":21,"fn":"notify","args":{"peer_id":-1,"title":"T","message":"M"}}]}')
    -- [1] is the handler's announce; [2] is the first-reply online announcement
    check(#fake_announcements == 2 and fake_announcements[1].message == "hi",
          "T13 announce delivered to game")
    check(#fake_commands == 1 and fake_commands[1] == "/tp 1 2 3",
          "T13 chat command delivered to game")
    check(#fake_notifications == 1, "T13 notify delivered to game")
end

-- T14: addon sandbox without pcall/xpcall (safe() direct-call fallback) --------
do
    local real_pcall, real_xpcall = pcall, xpcall
    pcall, xpcall = nil, nil
    local cb = load_bridge()
    check(cb ~= nil, "T14 bridge loads without pcall/xpcall")
    cb.onTick(1)
    deliver(cb, '{"cmds":[{"id":1,"fn":"ping","args":{}}]}')
    cb.onTick(11)
    local r = query_params(fake_requests[2].url).r
    check(r:find('"pong":true', 1, true) ~= nil,
          "T14 ping works via safe() direct-call fallback")
    check(r:find('"id":1', 1, true) ~= nil,
          "T14 correlation preserved without pcall")
    deliver(cb, '{"cmds":[{"id":2,"fn":"nope","args":{}}]}')
    cb.onTick(21)
    local r2 = query_params(fake_requests[3].url).r
    check(r2:find("unknown command", 1, true) ~= nil,
          "T14 unknown-command error path intact")
    pcall, xpcall = real_pcall, real_xpcall
end

-- T15: a large sleep delta does not wedge the loop ----------------------------
do
    local cb = load_bridge()
    cb.onTick(1)          -- poll #1
    deliver(cb, '{"cmds":[]}')
    cb.onTick(400)        -- game slept ~400 ticks; accumulated delta resumes polling
    check(#fake_requests == 2, "T15 resumes polling after a sleep delta")
end

-- T16: sandbox without error()/pcall/xpcall — fail fast, never hang -----------
do
    local rp0, xp0, e0 = pcall, xpcall, error
    pcall, xpcall, error = nil, nil, nil
    local cb = load_bridge()
    cb.onTick(1)  -- poll #1
    -- command with a missing required arg: die() must raise (propagating out
    -- of httpReply) instead of hanging or corrupting state
    local ok = rp0(function()
        cb.httpReply(8765, "/poll",
            '{"cmds":[{"id":1,"fn":"spawn_vehicle","args":{}}]}')
    end)
    check(not ok, "T16 missing-arg command raises instead of hanging")
    -- the poll loop survives the handler error
    cb.onTick(11)
    check(#fake_requests == 2, "T16 poll loop survives a handler error")
    -- a valid command still round-trips
    rp0(function()
        cb.httpReply(8765, "/poll", '{"cmds":[{"id":2,"fn":"ping","args":{}}]}')
    end)
    cb.onTick(21)
    local r = query_params(fake_requests[3].url).r
    check(r:find('"pong":true', 1, true) ~= nil,
          "T16 valid command round-trips without error()/pcall")
    pcall, xpcall, error = rp0, xp0, e0
end

-- ---------------------------------------------------------------- summary
print(string.format("\n%d passed, %d failed", passed, failed))
os.exit(failed > 0 and 1 or 0)