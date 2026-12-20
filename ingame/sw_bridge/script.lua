-- =====================================================================
--  sw_bridge — Stormworks MCP bridge (environment mod)
--  Part of stormworks-mcp — MIT licensed.
--
--  Runs inside Stormworks: Build and Rescue as an environment mod
--  (playlist addon). It polls the local MCP bridge server over HTTP with
--  the addon Lua API (server.httpGet / httpReply) and executes commands
--  with the server.* API. Wire protocol: swbridge-1 — see
--  docs/ARCHITECTURE.md.
--
--  Constraints honoured:
--   * game addon HTTP rate limit: 1 request / 2 ticks (we poll ~6 Hz)
--   * request URL cap: 4082 chars (MAX_URL keeps us under it)
--   * Lua 5.1-safe dialect (no goto, no //, no integer division)
--   * addon sandbox has no pcall -> all error handling goes through safe()
-- =====================================================================

local PORT         = 8765  -- MCP bridge HTTP port (must match the server)
local POLL_TICKS   = 10    -- poll interval in ticks (~6 Hz at 60 ticks/s)
local STALE_TICKS  = 120   -- drop an unanswered request after N ticks
local RESULT_BATCH = 40    -- max results attached to one poll
local EVENT_RING   = 200   -- keep the last N events
local MAX_URL      = 4000  -- stay under the game's 4082-char URL limit
local PROTO        = 1
local VEHICLE_CAP  = 100   -- max vehicles returned by list_vehicles

-- ---------------------------------------------------------------------
-- Error-handling shim. The Stormworks addon sandbox has NO pcall (verified
-- in-game: "attempt to call a nil value (global 'pcall')"). safe(f, ...)
-- keeps the pcall result shape:
--   pcall available -> true, results... / false, err
--   xpcall only     -> true, results... / false, err
--   neither         -> true, f(...)  (errors propagate; the game surfaces
--                        them as an in-game script error and that one
--                        command result is lost -- the poll loop survives)
-- ---------------------------------------------------------------------
local _pcall = pcall
local _xpcall = xpcall
local _unpack = (table and table.unpack) or unpack
local function safe(f, ...)
    if _pcall then
        return _pcall(f, ...)
    end
    if _xpcall and _unpack then
        return _unpack({ _xpcall(f, function(e) return false, e end, ...) })
    end
    return true, f(...)
end

-- The addon sandbox has no error() either (probe-verified). die(msg) raises
-- when error() exists; otherwise it forces a VM-level error (concatenating
-- nil) so the call aborts instead of continuing in a corrupt state.
local _error = error
local function die(msg)
    if _error then
        _error(msg, 0)
        return
    end
    if debug and debug.log then debug.log("sw_bridge die: " .. tostring(msg)) end
    local t = {}
    return t[1] .. t[2]  -- nil .. nil -> VM raises, aborting the call
end

-- string.char is not guaranteed in the addon sandbox either; string.format
-- is probe-confirmed, and "%c" produces a character via the C implementation
-- without needing the string.char global.
local function chr1(n)
    if string.char then return string.char(n) end
    return string.format("%c", n)
end

-- Set false once you trust the environment (dev aid: announces which
-- standard-library functions the addon sandbox is missing).
local PROBE_STDLIB = true

local function probe_stdlib()
    if not PROBE_STDLIB then return end
    local missing = {}
    local function add(name, v)
        if v == nil then missing[#missing + 1] = name end
    end
    add("pcall", pcall)
    add("xpcall", xpcall)
    add("unpack", unpack)
    add("table.unpack", table and table.unpack)
    add("setmetatable", setmetatable)
    add("getmetatable", getmetatable)
    add("select", select)
    add("error", error)
    add("assert", assert)
    add("tonumber", tonumber)
    add("tostring", tostring)
    add("type", type)
    add("pairs", pairs)
    add("ipairs", ipairs)
    add("next", next)
    add("rawget", rawget)
    add("rawset", rawset)
    add("print", print)
    add("string.format", string and string.format)
    add("string.gsub", string and string.gsub)
    add("table.concat", table and table.concat)
    add("table.remove", table and table.remove)
    add("table.insert", table and table.insert)
    add("math.abs", math and math.abs)
    add("math.floor", math and math.floor)
    add("math.huge", math and math.huge)
    add("os.time", os and os.time)
    add("string.char", string and string.char)
    add("string.rep", string and string.rep)
    add("string.len", string and string.len)
    add("load", load)
    if #missing > 0 then
        safe(server.announce, "SW-MCP",
             "stdlib probe, missing: " .. table.concat(missing, ", "))
    else
        safe(server.announce, "SW-MCP", "stdlib probe: all present")
    end
end

-- ---------------------------------------------------------------------
-- Minimal JSON codec (encode + decode). Adapted in spirit from
-- stormworks-micro-serial/lua/json.lua (MIT, same project family).
-- ---------------------------------------------------------------------
local json = {}

local function num2str(n)
    if n % 1 == 0 and math.abs(n) < 2^53 then
        return string.format("%d", n)
    end
    return string.format("%.14g", n)
end

local function encode_string(s)
    s = tostring(s)
    local out = {'"'}
    for i = 1, #s do
        local c = s:sub(i, i)
        local b = c:byte()
        if c == '"' then out[#out + 1] = '\\"'
        elseif c == "\\" then out[#out + 1] = "\\\\"
        elseif b == 8 then out[#out + 1] = "\\b"
        elseif b == 12 then out[#out + 1] = "\\f"
        elseif b == 10 then out[#out + 1] = "\\n"
        elseif b == 13 then out[#out + 1] = "\\r"
        elseif b == 9 then out[#out + 1] = "\\t"
        elseif b < 32 then out[#out + 1] = string.format("\\u%04x", b)
        else out[#out + 1] = c end
    end
    out[#out + 1] = '"'
    return table.concat(out)
end

local function encode_value(v)
    local t = type(v)
    if t == "nil" then
        return "null"
    elseif t == "boolean" then
        return v and "true" or "false"
    elseif t == "number" then
        if v ~= v then return "null" end  -- NaN
        return num2str(v)
    elseif t == "string" then
        return encode_string(v)
    elseif t == "table" then
        local n = #v
        local is_array = true
        for k in pairs(v) do
            if type(k) ~= "number" or k % 1 ~= 0 or k < 1 or k > n then
                is_array = false
                break
            end
        end
        if is_array then
            local parts = {}
            for i = 1, n do parts[i] = encode_value(v[i]) end
            return "[" .. table.concat(parts, ",") .. "]"
        else
            local keys = {}
            for k in pairs(v) do keys[#keys + 1] = k end
            table.sort(keys, function(a, b) return tostring(a) < tostring(b) end)
            local parts = {}
            for _, k in ipairs(keys) do
                parts[#parts + 1] = encode_string(k) .. ":" .. encode_value(v[k])
            end
            return "{" .. table.concat(parts, ",") .. "}"
        end
    end
    return encode_string(v)
end

json.encode = encode_value

local function skip_ws(s, i)
    while i <= #s do
        local c = s:sub(i, i)
        if c == " " or c == "\t" or c == "\n" or c == "\r" then
            i = i + 1
        else
            break
        end
    end
    return i
end

local function parse_string(s, i)
    -- s:sub(i, i) == '"'
    local out = {}
    i = i + 1
    while true do
        local c = s:sub(i, i)
        if c == "" then die("unterminated string", 0) end
        if c == '"' then
            return table.concat(out), i + 1
        elseif c == "\\" then
            local e = s:sub(i + 1, i + 1)
            i = i + 2
            if e == '"' then out[#out + 1] = '"'
            elseif e == "\\" then out[#out + 1] = "\\"
            elseif e == "/" then out[#out + 1] = "/"
            elseif e == "b" then out[#out + 1] = "\b"
            elseif e == "f" then out[#out + 1] = "\f"
            elseif e == "n" then out[#out + 1] = "\n"
            elseif e == "r" then out[#out + 1] = "\r"
            elseif e == "t" then out[#out + 1] = "\t"
            elseif e == "u" then
                local hex = s:sub(i, i + 3)
                i = i + 4
                local cp = tonumber(hex, 16)
                if cp == nil then die("bad \\u escape", 0) end
                -- encode code point as UTF-8
                if cp < 128 then
                    out[#out + 1] = chr1(cp)
                elseif cp < 2048 then
                    out[#out + 1] = chr1(192 + math.floor(cp / 64))
                        .. chr1(128 + cp % 64)
                else
                    out[#out + 1] = chr1(224 + math.floor(cp / 4096))
                        .. chr1(128 + math.floor(cp / 64) % 64)
                        .. chr1(128 + cp % 64)
                end
            else
                die("bad escape: \\" .. e, 0)
            end
        else
            out[#out + 1] = c
            i = i + 1
        end
    end
end

local function parse_number(s, i)
    local j = i
    while j <= #s do
        local c = s:sub(j, j)
        if c:match("[0-9%.eE+%-]") then
            j = j + 1
        else
            break
        end
    end
    local num = tonumber(s:sub(i, j - 1))
    if num == nil then die("bad number at " .. i, 0) end
    return num, j
end

local function parse_value(s, i)
    i = skip_ws(s, i)
    local c = s:sub(i, i)
    if c == "" then die("unexpected end of JSON", 0) end
    if c == '"' then
        return parse_string(s, i)
    elseif c == "{" then
        local obj = {}
        i = skip_ws(s, i + 1)
        if s:sub(i, i) == "}" then return obj, i + 1 end
        while true do
            i = skip_ws(s, i)
            local key
            key, i = parse_string(s, i)
            i = skip_ws(s, i)
            if s:sub(i, i) ~= ":" then die("expected ':'", 0) end
            i = skip_ws(s, i + 1)
            local val
            val, i = parse_value(s, i)
            obj[key] = val
            i = skip_ws(s, i)
            local d = s:sub(i, i)
            if d == "," then i = i + 1
            elseif d == "}" then return obj, i + 1
            else die("expected ',' or '}'", 0) end
        end
    elseif c == "[" then
        local arr = {}
        i = skip_ws(s, i + 1)
        if s:sub(i, i) == "]" then return arr, i + 1 end
        while true do
            local val
            val, i = parse_value(s, i)
            arr[#arr + 1] = val
            i = skip_ws(s, i)
            local d = s:sub(i, i)
            if d == "," then i = i + 1
            elseif d == "]" then return arr, i + 1
            else die("expected ',' or ']'", 0) end
        end
    elseif s:sub(i, i + 3) == "true" then
        return true, i + 4
    elseif s:sub(i, i + 4) == "false" then
        return false, i + 5
    elseif s:sub(i, i + 3) == "null" then
        return nil, i + 4
    elseif c == "-" or (c >= "0" and c <= "9") then
        return parse_number(s, i)
    end
    die("unexpected char '" .. c .. "' at " .. i, 0)
end

function json.decode(s)
    local v, i = parse_value(s, 1)
    i = skip_ws(s, i)
    if i <= #s then die("trailing data at " .. i, 0) end
    return v
end

-- ---------------------------------------------------------------------
-- URL encoding (percent-encode everything except unreserved chars)
-- ---------------------------------------------------------------------
local function url_encode(s)
    return (tostring(s):gsub("([^A-Za-z0-9%-_%.])", function(c)
        return string.format("%%%02X", c:byte())
    end))
end

-- ---------------------------------------------------------------------
-- Bridge state
-- ---------------------------------------------------------------------
local g_vehicles = {}     -- vehicle_id -> true (registry of seen vehicles)
local g_events = {}       -- ring buffer of recent events
local g_event_seq = 0
local g_results = {}      -- FIFO of encoded result JSON strings
local g_seq = 0
local g_inflight = false
local g_inflight_tick = 0
local g_last_poll = nil
local g_tick = 0           -- self-managed monotonic tick counter (see onTick)
local g_notes = nil

local function count_players()
    local n = 0
    local ok = safe(function()
        local players = server.getPlayers()
        if type(players) == "table" then
            for _ in pairs(players) do n = n + 1 end
        end
    end)
    if not ok then return 0 end
    return n
end

local function count_vehicles()
    local n = 0
    for _ in pairs(g_vehicles) do n = n + 1 end
    return n
end

local function record_event(kind, data)
    g_event_seq = g_event_seq + 1
    g_events[#g_events + 1] = { seq = g_event_seq, kind = kind, data = data or {} }
    while #g_events > EVENT_RING do
        table.remove(g_events, 1)
    end
end

-- ---------------------------------------------------------------------
-- Helpers
-- ---------------------------------------------------------------------

-- Build an SWMatrix (16 numbers, row-major; [13..15] = x,y,z).
-- yaw_deg rotates around the vertical (Y) axis; rot is an optional
-- explicit 3x3 row-major rotation override.
local function make_matrix(x, y, z, yaw_deg, rot)
    local m = {}
    for i = 1, 16 do m[i] = 0 end
    if type(rot) == "table" and #rot >= 9 then
        m[1], m[2], m[3] = rot[1], rot[2], rot[3]
        m[5], m[6], m[7] = rot[4], rot[5], rot[6]
        m[9], m[10], m[11] = rot[7], rot[8], rot[9]
    elseif yaw_deg and yaw_deg ~= 0 then
        local r = math.rad(yaw_deg)
        local c, s = math.cos(r), math.sin(r)
        m[1], m[3] = c, s
        m[6] = 1
        m[9], m[11] = -s, c
    else
        m[1], m[6], m[11] = 1, 1, 1
    end
    m[16] = 1
    m[13], m[14], m[15] = x or 0, y or 0, z or 0
    return m
end

local function pos_of(m)
    if type(m) ~= "table" then return nil end
    return { x = m[13], y = m[14], z = m[15] }
end

local function need(args, k)
    local v = args[k]
    if v == nil then die("missing required argument: " .. k, 0) end
    return v
end

local function name_lookup(name)
    local ok, ids = safe(server.getVehiclesByName, name)
    if ok and type(ids) == "table" then
        for id in pairs(ids) do return id end
    end
    return nil
end

local function resolve_vehicle(args)
    if args.vehicle_id ~= nil then return args.vehicle_id end
    local vname = args.vehicle_name or args.name
    if vname ~= nil then
        local id = name_lookup(vname)
        if id ~= nil then return id end
        die("no vehicle found with name: " .. tostring(vname), 0)
    end
    die("provide either vehicle_id or name", 0)
end

local function ensure_notes()
    if g_notes == nil then
        g_notes = {}
        if g_savedata ~= nil then
            g_savedata.notes = g_notes
        end
    end
    return g_notes
end

-- ---------------------------------------------------------------------
-- Command handlers
-- ---------------------------------------------------------------------
local HANDLERS = {}
local function handler(name, fn) HANDLERS[name] = fn end

handler("ping", function(_)
    return { pong = true, proto = PROTO }
end)

handler("world_info", function(args)
    args = args or {}
    local out = {}
    local ok, d, mth, y = safe(server.getDate)
    if ok then out.date = { day = d, month = mth, year = y } end
    local ok2, t = safe(server.getTime)
    if ok2 and type(t) == "table" then
        out.time = { hour = t.hour, minute = t.minute, percent = t.percent,
                     daylight = t.daylight_factor }
    end
    local ok3, days = safe(server.getDateValue)
    if ok3 then out.days_survived = days end
    local ok4, money = safe(server.getCurrency)
    if ok4 then out.currency = money end
    local ok5, rp = safe(server.getResearchPoints)
    if ok5 then out.research_points = rp end
    local ok6, settings = safe(server.getGameSettings)
    if ok6 and type(settings) == "table" then out.settings = settings end
    if args.x ~= nil then
        local m = make_matrix(args.x, args.y, args.z)
        local okw, w = safe(server.getWeather, m)
        if okw and type(w) == "table" then
            out.weather = { fog = w.fog, rain = w.rain, snow = w.snow,
                            wind = w.wind, temp = w.temp }
        end
        local okf, floor = safe(server.getOceanFloor, m)
        if okf then out.ocean_floor = floor end
        local okt, tile = safe(server.getTile, m)
        if okt and type(tile) == "table" then out.tile = tile end
    end
    return out
end)

handler("list_vehicles", function(args)
    local limit = (args and args.limit) or VEHICLE_CAP
    local out = {}
    local n = 0
    for id in pairs(g_vehicles) do
        if n >= limit then break end
        n = n + 1
        local entry = { id = id }
        local okd, data = safe(server.getVehicleData, id)
        if okd and type(data) == "table" then
            entry.name = data.name
            entry.simulating = data.simulating
            entry.invulnerable = data.invulnerable
            entry.group_id = data.group_id
        end
        local okp, pos = safe(server.getVehiclePos, id, 0, 0, 0)
        if okp and type(pos) == "table" then
            entry.x, entry.y, entry.z = pos[13], pos[14], pos[15]
        end
        out[#out + 1] = entry
    end
    return out
end)

handler("spawn_vehicle", function(args)
    local save_name = need(args, "save_name")
    local m = make_matrix(need(args, "x"), args.y, need(args, "z"), args.yaw, args.rot)
    local ok, vid, succ, ids, gid = safe(server.spawnVehicle, m, save_name)
    if not ok then die("spawnVehicle failed: " .. tostring(vid), 0) end
    return { vehicle_id = vid, is_success = succ, group_id = gid }
end)

handler("spawn_addon_vehicle", function(args)
    local addon_name = need(args, "addon_name")
    local ok_idx, idx = safe(server.getAddonIndex, addon_name)
    if not ok_idx or idx == nil then
        die("addon not found: " .. tostring(addon_name), 0)
    end
    local m = make_matrix(need(args, "x"), args.y, need(args, "z"), args.yaw, args.rot)
    local ok, vid, succ, ids, gid = safe(server.spawnAddonVehicle, m, idx, need(args, "component_id"))
    if not ok then die("spawnAddonVehicle failed: " .. tostring(vid), 0) end
    return { vehicle_id = vid, is_success = succ, group_id = gid }
end)

handler("spawn_addon_location", function(args)
    local addon_name = need(args, "addon_name")
    local ok_idx, idx = safe(server.getAddonIndex, addon_name)
    if not ok_idx or idx == nil then
        die("addon not found: " .. tostring(addon_name), 0)
    end
    local m = make_matrix(args.x, args.y, args.z, args.yaw, args.rot)
    local pok, a, b
    if args.location_name ~= nil then
        local lok, loc_idx = safe(server.getLocationIndex, idx, args.location_name)
        if lok and loc_idx ~= nil then
            pok, a, b = safe(server.spawnAddonLocation, m, idx, loc_idx)
        else
            pok, a, b = safe(server.spawnNamedAddonLocation, addon_name, m)
        end
    else
        pok, a, b = safe(server.spawnNamedAddonLocation, addon_name, m)
    end
    if not pok then die(tostring(a), 0) end
    return { ok = true }
end)

handler("addons", function(args)
    local okn, n = safe(server.getAddonCount)
    if not okn or type(n) ~= "number" then return {} end
    local out = {}
    local cap = (args and args.limit) or 200
    for i = 1, math.min(n, cap) do
        local okd, data = safe(server.getAddonData, i)
        local entry = { index = i }
        if okd and type(data) == "table" then
            if type(data.name) == "string" then entry.name = data.name end
            entry.data = data
        end
        out[#out + 1] = entry
    end
    return out
end)

handler("despawn_vehicle", function(args)
    local vid = resolve_vehicle(args)
    local instant = args.instant and true or false
    local ok, succ = safe(server.despawnVehicle, vid, instant)
    if not ok then die(tostring(succ), 0) end
    return { vehicle_id = vid, is_success = succ }
end)

handler("vehicle_info", function(args)
    local vid = resolve_vehicle(args)
    local out = { vehicle_id = vid }
    local okd, data = safe(server.getVehicleData, vid)
    if okd then out.data = data end
    local okp, pos = safe(server.getVehiclePos, vid, 0, 0, 0)
    if okp then out.pos = pos_of(pos) end
    local okl, is_local = safe(server.getVehicleLocal, vid)
    if okl then out.is_local = is_local end
    local oks, sim = safe(server.getVehicleSimulating, vid)
    if oks then out.simulating = sim end
    local okf, fire_count = safe(server.getVehicleFireCount, vid)
    if okf then out.fire_count = fire_count end
    return out
end)

handler("set_vehicle_pos", function(args)
    local vid = resolve_vehicle(args)
    local m = make_matrix(need(args, "x"), args.y, need(args, "z"), args.yaw, args.rot)
    if args.safe then
        local ok, succ, res = safe(server.setVehiclePosSafe, vid, m)
        if not ok then die(tostring(succ), 0) end
        return { vehicle_id = vid, is_success = succ, result_pos = pos_of(res) }
    end
    local ok, err = safe(server.setVehiclePos, vid, m)
    if not ok then die(tostring(err), 0) end
    return { vehicle_id = vid }
end)

handler("press_button", function(args)
    local vid = resolve_vehicle(args)
    local name = need(args, "button_name")
    local ok, succ = safe(server.pressVehicleButton, vid, name)
    if not ok then die(tostring(succ), 0) end
    return { is_success = succ }
end)

handler("set_seat", function(args)
    local vid = resolve_vehicle(args)
    local seat = need(args, "seat_name")
    local b = args.buttons or {}
    local ok, err = safe(server.setVehicleSeat, vid, seat,
        args.ws or 0, args.da or 0, args.ud or 0, args.rl or 0,
        b[1] and true or false, b[2] and true or false, b[3] and true or false,
        b[4] and true or false, b[5] and true or false, b[6] and true or false,
        args.trigger and true or false)
    if not ok then die(tostring(err), 0) end
    return { vehicle_id = vid, seat = seat }
end)

handler("fill", function(args)
    local vid
    if args.vehicle_id ~= nil then
        vid = args.vehicle_id
    elseif args.vehicle_name ~= nil then
        vid = name_lookup(args.vehicle_name)
        if vid == nil then die("no vehicle found with name: " .. tostring(args.vehicle_name), 0) end
    else
        die("provide vehicle_id or vehicle_name", 0)
    end
    local kind = need(args, "kind")
    local name = need(args, "name")
    local amount = need(args, "amount")
    local ok, succ
    if kind == "tank" then
        ok, succ = safe(server.setVehicleTank, vid, name, amount, args.fluid_type or 0)
    elseif kind == "battery" then
        ok, succ = safe(server.setVehicleBattery, vid, name, amount)
    elseif kind == "weapon" then
        ok, succ = safe(server.setVehicleWeapon, vid, name, amount)
    elseif kind == "hopper" then
        ok, succ = safe(server.setVehicleHopper, vid, name, amount, args.resource_type or 0)
    else
        die("unknown fill kind (tank|battery|weapon|hopper): " .. tostring(kind), 0)
    end
    if not ok then die(tostring(succ), 0) end
    return { is_success = succ }
end)

handler("vehicle_flags", function(args)
    local vid = resolve_vehicle(args)
    local out = { vehicle_id = vid }
    if args.invulnerable ~= nil then
        local ok, succ = safe(server.setVehicleInvulnerable, vid, args.invulnerable)
        out.invulnerable_set = (ok and succ) or nil
        if not ok then out.invulnerable_error = tostring(succ) end
    end
    if args.editable ~= nil then
        local ok, succ = safe(server.setVehicleEditable, vid, args.editable)
        out.editable_set = (ok and succ) or nil
    end
    if args.transponder ~= nil then
        local ok, succ = safe(server.setVehicleTransponder, vid, args.transponder)
        out.transponder_set = (ok and succ) or nil
    end
    if args.tooltip ~= nil then
        local ok, succ = safe(server.setVehicleTooltip, vid, tostring(args.tooltip))
        out.tooltip_set = (ok and succ) or nil
    end
    return out
end)

handler("despawn_object", function(args)
    local oid = need(args, "object_id")
    local ok, succ = safe(server.despawnObject, oid, args.instant and true or false)
    if not ok then die(tostring(succ), 0) end
    return { is_success = succ }
end)

handler("players", function(_)
    local out = {}
    local ok, players = safe(server.getPlayers)
    if not ok then die(tostring(players), 0) end
    if type(players) ~= "table" then return out end
    for id, p in pairs(players) do
        local e = { id = id }
        if type(p) == "table" then
            e.name = p.name
            e.admin = p.admin
            e.auth = p.auth
        end
        local okp, pos = safe(server.getPlayerPos, id)
        if okp and type(pos) == "table" then
            e.x, e.y, e.z = pos[13], pos[14], pos[15]
        end
        out[#out + 1] = e
    end
    return out
end)

handler("teleport_player", function(args)
    local peer = need(args, "peer_id")
    local m = make_matrix(need(args, "x"), args.y, need(args, "z"), args.yaw, args.rot)
    local ok, err = safe(server.setPlayerPos, peer, m)
    if not ok then die(tostring(err), 0) end
    return { peer_id = peer }
end)

handler("announce", function(args)
    local msg = need(args, "message")
    local name = args.name or "SW-MCP"
    local peer = args.peer_id
    local ok, err = safe(server.announce, name, tostring(msg), peer)
    if not ok then die(tostring(err), 0) end
    return { ok = true }
end)

handler("chat", function(args)
    local ok, err = safe(server.command, tostring(need(args, "message")))
    if not ok then die(tostring(err), 0) end
    return { ok = true }
end)

handler("notify", function(args)
    local peer = need(args, "peer_id")
    local ok, err = safe(server.notify, peer, tostring(args.title or ""),
                          tostring(args.message or ""), args.type or 0)
    if not ok then die(tostring(err), 0) end
    return { ok = true }
end)

handler("map_marker", function(args)
    local peer = args.peer_id or -1
    local ui = need(args, "ui_id")
    local action = args.action or "add"
    if action == "remove" then
        local ok, err = safe(server.removeMapObject, peer, ui)
        if not ok then die(tostring(err), 0) end
        return { ok = true }
    end
    local ok, err = safe(server.addMapObject, peer, ui,
        args.position_type or 0, args.marker_type or 0,
        need(args, "x"), need(args, "z"),
        args.parent_local_x or 0, args.parent_local_z or 0,
        args.vehicle_id or 0, args.object_id or 0,
        args.label or "", args.radius or 0, args.hover_label or "",
        args.r or 255, args.g or 255, args.b or 0, args.a or 255)
    if not ok then die(tostring(err), 0) end
    return { ok = true, ui_id = ui }
end)

handler("map_label", function(args)
    local peer = args.peer_id or -1
    local ui = need(args, "ui_id")
    if (args.action or "add") == "remove" then
        local ok, err = safe(server.removeMapLabel, peer, ui)
        if not ok then die(tostring(err), 0) end
        return { ok = true }
    end
    local ok, err = safe(server.addMapLabel, peer, ui, args.label_type or 0,
                          tostring(need(args, "name")), need(args, "x"), need(args, "z"))
    if not ok then die(tostring(err), 0) end
    return { ok = true, ui_id = ui }
end)

handler("popup", function(args)
    local peer = args.peer_id or -1
    local ui = need(args, "ui_id")
    local show = args.show ~= false
    local ok, err = safe(server.setPopup, peer, ui, args.name or "", show,
        tostring(args.text or ""), args.x or 0, args.y or 0, args.z or 0,
        args.render_distance or 50, args.vehicle_parent_id, args.object_parent_id)
    if not ok then die(tostring(err), 0) end
    return { ok = true, ui_id = ui }
end)

handler("set_weather", function(args)
    local ok, err = safe(server.setWeather, args.fog or 0, args.rain or 0, args.wind or 0)
    if not ok then die(tostring(err), 0) end
    return { ok = true }
end)

handler("spawn_disaster", function(args)
    local kind = need(args, "kind")
    local m = make_matrix(need(args, "x"), args.y, need(args, "z"), args.yaw, args.rot)
    local mag = args.magnitude or 1
    local ok, err
    if kind == "tsunami" then
        ok, err = safe(server.spawnTsunami, m, mag)
    elseif kind == "tornado" then
        ok, err = safe(server.spawnTornado, m)
    elseif kind == "meteor" then
        ok, err = safe(server.spawnMeteor, m, mag, args.spawn_tsunami and true or false)
    elseif kind == "meteor_shower" then
        ok, err = safe(server.spawnMeteorShower, m, mag, args.spawn_tsunami and true or false)
    elseif kind == "volcano" then
        ok, err = safe(server.spawnVolcano, m)
    elseif kind == "whirlpool" then
        ok, err = safe(server.spawnWhirlpool, m, mag)
    elseif kind == "explosion" then
        ok, err = safe(server.spawnExplosion, m, mag)
    elseif kind == "fire" then
        ok, err = safe(server.spawnFire, m, args.size or 1, mag,
            args.is_lit ~= false, args.is_explosive and true or false,
            nil, args.explosion_magnitude)
    else
        die("unknown disaster kind: " .. tostring(kind), 0)
    end
    if not ok then die(tostring(err), 0) end
    return { ok = true, kind = kind }
end)

handler("clear_oil", function(_)
    local ok, err = safe(server.clearOilSpill)
    if not ok then die(tostring(err), 0) end
    return { ok = true }
end)

handler("spawn_entity", function(args)
    local kind = need(args, "kind")
    local m = make_matrix(need(args, "x"), args.y, need(args, "z"), args.yaw, args.rot)
    local ok, a, b
    if kind == "object" then
        ok, a, b = safe(server.spawnObject, m, need(args, "type") or 0)
    elseif kind == "character" then
        ok, a, b = safe(server.spawnCharacter, m, need(args, "outfit") or 1)
    elseif kind == "animal" then
        ok, a, b = safe(server.spawnAnimal, m, need(args, "type") or 0, args.size_multiplier or 1)
    elseif kind == "creature" then
        ok, a, b = safe(server.spawnCreature, m, need(args, "type") or 0, args.size_multiplier or 1)
    elseif kind == "equipment" then
        ok, a, b = safe(server.spawnEquipment, m, need(args, "type") or 0,
            args.int_data or 0, args.float_data or 0)
    elseif kind == "fire" then
        ok, a, b = safe(server.spawnFire, m, args.size or 1, args.magnitude or 1,
            args.is_lit ~= false, args.is_explosive and true or false,
            args.parent_vehicle_id, args.explosion_magnitude)
        b = ok
    else
        die("unknown entity kind (object|character|animal|creature|equipment|fire): "
              .. tostring(kind), 0)
    end
    if not ok then die(tostring(a), 0) end
    return { object_id = a, is_success = b }
end)

handler("game_settings", function(args)
    local action = args.action or "get"
    if action == "get" then
        local ok, settings = safe(server.getGameSettings)
        if not ok then die(tostring(settings), 0) end
        if type(settings) ~= "table" then return {} end
        return settings
    end
    local name = need(args, "setting")
    local value = need(args, "value")
    local ok, err = safe(server.setGameSetting, name, value)
    if not ok then die(tostring(err), 0) end
    return { ok = true, setting = name, value = value }
end)

handler("currency", function(args)
    local action = args.action or "get"
    if action == "get" then
        local out = {}
        local okm, money = safe(server.getCurrency)
        if okm then out.money = money end
        local okr, rp = safe(server.getResearchPoints)
        if okr then out.research_points = rp end
        return out
    end
    local ok, err = safe(server.setCurrency, args.money or 0, args.research_points or 0)
    if not ok then die(tostring(err), 0) end
    return { ok = true }
end)

handler("save_game", function(args)
    local ok, err = safe(server.save, args.name)
    if not ok then die(tostring(err), 0) end
    return { ok = true, name = args.name }
end)

handler("pathfind", function(args)
    local a = make_matrix(need(args, "x1"), args.y1, need(args, "z1"))
    local b = make_matrix(need(args, "x2"), args.y2, need(args, "z2"))
    local ok, pts
    if args.ocean then
        ok, pts = safe(server.pathfindOcean, a, b)
    else
        ok, pts = safe(server.pathfind, a, b, args.required_tags or "", args.avoided_tags or "")
    end
    if not ok then die(tostring(pts), 0) end
    local out = {}
    if type(pts) == "table" then
        for _, p in pairs(pts) do
            if type(p) == "table" then
                out[#out + 1] = { x = p.x, z = p.z }
            end
        end
    end
    return out
end)

handler("note", function(args)
    local notes = ensure_notes()
    local action = args.action or "list"
    if action == "set" then
        notes[tostring(need(args, "key"))] = need(args, "value")
        return { ok = true }
    elseif action == "get" then
        local v = notes[tostring(need(args, "key"))]
        return { value = v, found = v ~= nil }
    end
    return notes
end)

handler("events", function(args)
    local since = (args and args.since) or 0
    local out = {}
    for _, e in ipairs(g_events) do
        if e.seq > since then out[#out + 1] = e end
    end
    return { events = out, latest_seq = g_event_seq }
end)

-- ---------------------------------------------------------------------
-- Game callbacks
-- ---------------------------------------------------------------------

function onCreate(is_world_create)
    ensure_notes()
    probe_stdlib()
end

function onTick(game_ticks)
    -- The game passes the tick DELTA since the last onTick call (normally 1,
    -- ~400 while sleeping) — NOT an absolute tick count. Accumulate our own
    -- monotonic counter for cadence and stale-request bookkeeping.
    local dt = tonumber(game_ticks)
    if dt == nil or dt < 1 then dt = 1 end
    g_tick = g_tick + dt

    -- recover from a request that never got a reply
    if g_inflight and (g_tick - g_inflight_tick) > STALE_TICKS then
        g_inflight = false
    end
    if g_inflight then return end
    if g_last_poll ~= nil and (g_tick - g_last_poll) < POLL_TICKS then return end
    g_last_poll = g_tick
    g_seq = g_seq + 1

    -- attach up to RESULT_BATCH finished-command results
    local parts = {}
    local n = 0
    while #g_results > 0 and n < RESULT_BATCH do
        parts[#parts + 1] = table.remove(g_results, 1)
        n = n + 1
    end
    local url = "/poll?n=" .. g_seq
    if #parts > 0 then
        url = url .. "&r=" .. url_encode("[" .. table.concat(parts, ",") .. "]")
    end

    -- compact state blob
    local ms = 0
    local okms, v = safe(server.getTimeMillisec)
    if okms and type(v) == "number" then ms = v end
    local state = string.format('{"v":%d,"ms":%s,"players":%d,"vehicles":%d}',
        PROTO, num2str(ms), count_players(), count_vehicles())
    local with_state = url .. "&s=" .. url_encode(state)
    if #with_state <= MAX_URL then
        url = with_state
    end

    g_inflight = true
    g_inflight_tick = g_tick
    local ok, err = safe(server.httpGet, PORT, url)
    if not ok then
        g_inflight = false  -- request never went out; retry next poll
        debug.log("sw_bridge httpGet failed: " .. tostring(err))
    end
end

local g_announced = false

function httpReply(port, request, reply)
    g_inflight = false
    if type(reply) ~= "string" or reply == "" then return end
    local ok, data = safe(json.decode, reply)
    if not ok or type(data) ~= "table" then return end
    local cmds = data.cmds
    if type(cmds) ~= "table" then return end
    for _, cmd in ipairs(cmds) do
        local cid = cmd.id
        local fname = cmd.fn
        local h = HANDLERS[fname]
        local res
        if h == nil then
            res = '{"id":' .. num2str(cid or 0)
                  .. ',"ok":false,"error":' .. json.encode("unknown command: " .. tostring(fname))
                  .. '}'
        else
            local pok, out = safe(h, cmd.args)
            if pok then
                res = '{"id":' .. num2str(cid or 0)
                      .. ',"ok":true,"result":' .. json.encode(out) .. '}'
            else
                res = '{"id":' .. num2str(cid or 0)
                      .. ',"ok":false,"error":' .. json.encode(tostring(out)) .. '}'
            end
        end
        g_results[#g_results + 1] = res
    end

    if not g_announced then
        g_announced = true
        safe(server.announce, "SW-MCP",
             "MCP bridge online (protocol " .. PROTO .. ") - HTTP round trip OK")
    end
end

-- world tracking -------------------------------------------------------

function onVehicleSpawn(vehicle_id, peer_id, x, y, z, group_cost, group_id)
    g_vehicles[vehicle_id] = true
    record_event("vehicle_spawn", { id = vehicle_id, peer_id = peer_id,
                                    x = x, y = y, z = z, group_id = group_id })
end

function onVehicleDespawn(vehicle_id, peer_id)
    g_vehicles[vehicle_id] = nil
    record_event("vehicle_despawn", { id = vehicle_id, peer_id = peer_id })
end

function onVehicleLoad(vehicle_id)
    g_vehicles[vehicle_id] = true
    record_event("vehicle_load", { id = vehicle_id })
end

function onVehicleUnload(vehicle_id)
    record_event("vehicle_unload", { id = vehicle_id })
end

function onVehicleDamaged(vehicle_id, damage_amount, voxel_x, voxel_y, voxel_z, body_index)
    record_event("vehicle_damaged", { id = vehicle_id, damage = damage_amount,
        voxel_x = voxel_x, voxel_y = voxel_y, voxel_z = voxel_z,
        body_index = body_index })
end

function onPlayerJoin(steam_id, name, peer_id, is_admin, is_auth)
    record_event("player_join", { peer_id = peer_id, name = name,
                                  is_admin = is_admin, auth = is_auth })
end

function onPlayerLeave(steam_id, name, peer_id, is_admin, is_auth)
    record_event("player_leave", { peer_id = peer_id, name = name })
end

function onPlayerDie(steam_id, name, peer_id, is_admin, is_auth)
    record_event("player_die", { peer_id = peer_id, name = name })
end

function onChatMessage(peer_id, sender_name, message)
    record_event("chat", { peer_id = peer_id, sender = sender_name,
                           message = tostring(message) })
end

function onButtonPress(vehicle_id, peer_id, button_name, is_pressed)
    record_event("button", { vehicle_id = vehicle_id, peer_id = peer_id,
                             button = button_name, pressed = is_pressed })
end