-- bridge.lua -- the MAME-side half of the agentic-galaga bridge.
--
-- Launched by launcher.py as:
--     mame galaga -rompath roms -autoboot_script mame/bridge.lua
--
-- Connects back to the Python server (already listening) and exchanges
-- newline-delimited JSON: one state packet out, one action packet in. Python
-- decides; this script only does I/O.
--
-- Ported from ../agentic-activision-enduro/mame/bridge.lua, itself from
-- ../agentic-pac-man. The structure is unchanged: a straight-line main loop
-- on emu.wait_next_frame(), never frame callbacks, because on MAME 0.289 the
-- frame notifier keeps firing while the machine is paused. What differs:
--
--   * Galaga's three Z80s share one data space. Each state packet carries four
--     blocks of it ($8000-$87FF, $8800-$8BFF, $9000-$93FF, $9800-$9BFF: 5,120
--     bytes) as one hex blob, read with read_range. There is no watch list.
--   * Inputs are a held move (LEFT/RIGHT/NONE) and a held fire button, plus
--     pulsed Coin 1 and 1 Player Start. Fields are found by name across all
--     ports, and the port each was bound on is reported in the hello packet.
--
-- MAME's Lua API has been reshaped across releases, so everything
-- version-sensitive is feature-detected and fails loudly: silently misreading
-- memory would be far worse than refusing to start.

local HOST        = os.getenv("GALAGA_BRIDGE_HOST") or "127.0.0.1"
local PORT        = tonumber(os.getenv("GALAGA_BRIDGE_PORT") or "8900")
local MECHANISM   = os.getenv("GALAGA_BRIDGE_MECHANISM") or "block"
local FRAME_SKIP  = math.max(1, tonumber(os.getenv("GALAGA_BRIDGE_FRAME_SKIP") or "1"))
local PROTOCOL    = 1

-- Frames to hold Coin or Start. Six is what the step 0 spike used; the 51xx
-- MCU debounces, so a single frame may not register.
local PULSE_FRAMES = 6

-- `pause` mechanism only: how long to wait non-yielding before pausing and
-- yielding so the window keeps redrawing.
local PAUSE_AFTER_S = tonumber(os.getenv("GALAGA_BRIDGE_PAUSE_AFTER") or "0.1")

-- Hard ceiling on one wait, so a dead peer cannot wedge MAME into a window the
-- user cannot close. Generous because a model in the loop may be slow.
local WAIT_TIMEOUT_S = tonumber(os.getenv("GALAGA_BRIDGE_WAIT_TIMEOUT") or "300")

-- The blocks sent each frame, in order. Must match memory_map.REGIONS.
local REGIONS = { {0x8000, 0x800}, {0x8800, 0x400}, {0x9000, 0x400}, {0x9800, 0x400} }

-- ---------------------------------------------------------------------------
-- Minimal JSON. Hand-rolled on purpose: an -autoboot_script does not reliably
-- get MAME's plugin search path, and we control both ends of this wire.
-- ---------------------------------------------------------------------------

local function esc(s)
  s = s:gsub('[%c"\\]', function(c)
    if     c == '"'  then return '\\"'
    elseif c == '\\' then return '\\\\'
    elseif c == '\n' then return '\\n'
    elseif c == '\r' then return '\\r'
    elseif c == '\t' then return '\\t'
    else return string.format('\\u%04x', c:byte()) end
  end)
  return s
end

local encode  -- forward declaration; encode_value recurses through it

local function encode_value(v)
  local t = type(v)
  if t == "nil"     then return "null"
  elseif t == "boolean" then return v and "true" or "false"
  elseif t == "number"  then
    if v == math.floor(v) and math.abs(v) < 2^53 then return string.format("%d", v) end
    return string.format("%.17g", v)
  elseif t == "string"  then return '"' .. esc(v) .. '"'
  elseif t == "table"   then return encode(v)
  else error("cannot encode a " .. t) end
end

--- Encode a table. Arrays (t[1] present or empty) become [...]; else {...}.
encode = function(t)
  if #t > 0 or next(t) == nil then
    local parts = {}
    for i = 1, #t do parts[i] = encode_value(t[i]) end
    return "[" .. table.concat(parts, ",") .. "]"
  end
  local parts, n = {}, 0
  for k, v in pairs(t) do
    n = n + 1
    parts[n] = '"' .. esc(tostring(k)) .. '":' .. encode_value(v)
  end
  return "{" .. table.concat(parts, ",") .. "}"
end

--- Decode one *flat* JSON object of string/number/bool/null values. That is the
--- whole set of shapes Python sends.
local function decode_flat(s)
  local obj = {}
  for key, raw in s:gmatch('"([^"]+)"%s*:%s*([^,{}%[%]]+)') do
    raw = raw:gsub("^%s+", ""):gsub("%s+$", "")
    if raw:sub(1, 1) == '"' then
      obj[key] = raw:sub(2, -2)
    elseif raw == "true" then obj[key] = true
    elseif raw == "false" then obj[key] = false
    elseif raw == "null" then obj[key] = nil
    else obj[key] = tonumber(raw) or raw end
  end
  return obj
end

-- ---------------------------------------------------------------------------
-- MAME API compatibility shims
-- ---------------------------------------------------------------------------

local api = {}  -- records which variant we bound, reported in the hello packet

local function get_machine()
  if manager.machine then api.machine = "manager.machine"; return manager.machine end
  local ok, m = pcall(function() return manager:machine() end)
  if ok and m then api.machine = "manager:machine()"; return m end
  error("bridge.lua: cannot reach the machine object through this MAME's Lua API")
end

local machine = get_machine()

local function require_fn(name, fn, why)
  if fn then api[name] = "emu." .. name; return fn end
  error("bridge.lua: this MAME has no emu." .. name .. "(). " .. why)
end

local next_frame = require_fn("wait_next_frame", emu.wait_next_frame,
  "The bridge needs a yielding per-frame wait; MAME 0.289 or newer is required.")
local next_update = emu.wait_next_update or function() emu.wait(0) end
api.wait_update = emu.wait_next_update and "emu.wait_next_update" or "emu.wait(0)"

--- Verified on MAME 0.289: pause is emu.pause()/emu.unpause(), not a machine method.
local pause_emu, unpause_emu
if type(emu.pause) == "function" and type(emu.unpause) == "function" then
  api.pause = "emu.pause/emu.unpause"
  pause_emu, unpause_emu = emu.pause, emu.unpause
else
  api.pause = "none"
end

local function mame_version()
  if emu.app_version then
    local ok, v = pcall(emu.app_version)
    if ok and v then return tostring(v) end
  end
  return "unknown"
end

--- The main Z80's program space; the shared RAM is visible from it.
local function get_program_space()
  local dev = machine.devices[":maincpu"]
  if not dev then error("bridge.lua: no :maincpu device; is this really galaga?") end
  local space = dev.spaces["program"]
  if not space then error("bridge.lua: :maincpu has no program space") end
  return space
end

local space = get_program_space()

--- MAME's own count of emulated frames. frame_count below counts exchanges; the
--- two agree in lockstep and drift apart in realtime, by exactly the frames that
--- went by while Python was deciding.
local screen = machine.screens[":screen"]
local function emu_frame()
  return screen and screen:frame_number() or -1
end

-- One table lookup per byte, done by gsub in C: much faster than formatting
-- 5,120 bytes one at a time every frame.
local HEX = {}
for b = 0, 255 do HEX[string.char(b)] = string.format("%02x", b) end

local read_block
if space.read_range then
  api.read = "read_range"
  read_block = function(base, size) return space:read_range(base, base + size - 1, 8) end
else
  api.read = "read_u8"
  read_block = function(base, size)
    local out = {}
    for a = base, base + size - 1 do out[#out + 1] = string.char(space:read_u8(a)) end
    return table.concat(out)
  end
end

local function read_ram_hex()
  local out = {}
  for i, r in ipairs(REGIONS) do
    out[i] = read_block(r[1], r[2]):gsub(".", HEX)
  end
  return table.concat(out)
end

-- ---------------------------------------------------------------------------
-- Input binding. Field names measured on MAME 0.289 / galaga in the step 0
-- spike (:IN0 holds the joystick, :IN1 the button, coin and start). Bound by
-- name across all ports; a missing one is reported in hello.
-- ---------------------------------------------------------------------------

local INPUTS = {
  LEFT  = "P1 Left",
  RIGHT = "P1 Right",
  FIRE  = "P1 Button 1",
  COIN  = "Coin 1",
  START = "1 Player Start",
}

local fields, field_names = {}, {}
for logical, wanted in pairs(INPUTS) do
  field_names[logical] = ""
  for tag, port in pairs(machine.ioport.ports) do
    local f = port.fields[wanted]
    if f then
      fields[logical] = f
      field_names[logical] = tag .. " " .. wanted
      break
    end
  end
end

-- ---------------------------------------------------------------------------
-- Socket
-- ---------------------------------------------------------------------------

local sock = emu.file("rw")
local rx = ""

do
  local target = string.format("socket.%s:%d", HOST, PORT)
  local err = sock:open(target)
  -- MAME has returned both 0 and a falsy error_condition for success.
  if err ~= nil and err ~= 0 then
    error(string.format("bridge.lua: cannot connect to %s (%s)", target, tostring(err)))
  end
end

--- Failures are swallowed: Python hangs up right after `quit`, so the farewell
--- `bye` routinely races a closed socket.
local function send(tbl)
  pcall(function() sock:write(encode(tbl) .. "\n") end)
end

local function log(level, msg)
  send({ type = "log", level = level, msg = msg })
end

--- MAME's socket reads do not block: they return "" when nothing has arrived.
local function try_read_line()
  local nl = rx:find("\n", 1, true)
  if not nl then
    local chunk = sock:read(4096)
    if chunk and #chunk > 0 then rx = rx .. chunk end
    nl = rx:find("\n", 1, true)
    if not nl then return nil end
  end
  local line = rx:sub(1, nl - 1)
  rx = rx:sub(nl + 1)
  return line
end

-- ---------------------------------------------------------------------------
-- Input application
-- ---------------------------------------------------------------------------

local MOVES = { LEFT = true, RIGHT = true, NONE = true }
local PULSES = { COIN = true, START = true }

local held_move = "NONE"
local held_fire = false
local pulse = nil          -- { input = "COIN" | "START", until_frame = N }
local frame_count = 0

--- Re-applied every frame: MAME does not latch a set_value across frames
--- reliably enough to trust, and Pac-Man found the same.
local function apply_inputs()
  local function set(name, on)
    local f = fields[name]
    if f then f:set_value(on and 1 or 0) end
  end
  set("LEFT", held_move == "LEFT")
  set("RIGHT", held_move == "RIGHT")
  set("FIRE", held_fire)
  local pulsing = pulse ~= nil and frame_count < pulse.until_frame
  set("COIN", pulsing and pulse.input == "COIN")
  set("START", pulsing and pulse.input == "START")
  if pulse and not pulsing then pulse = nil end
end

--- Act on one decoded action packet. Returns false if Python asked us to quit.
local function apply_action(act)
  local kind = act.type
  if kind == "quit" then
    send({ type = "bye", reason = "quit requested" })
    return false
  elseif kind == "action" then
    -- Absent fields keep what is held, so a bare action is a no-op.
    if act.move then
      if MOVES[act.move] then held_move = act.move
      else log("warn", "ignoring unknown move: " .. tostring(act.move)) end
    end
    if act.fire ~= nil then held_fire = act.fire == true end
    if act.snap then
      -- A snapshot of the current screen into -snapshot_directory. Needs a
      -- video path: under -video none MAME writes nothing.
      local ok, err = pcall(function() machine.video:snapshot() end)
      if not ok then log("warn", "snapshot failed: " .. tostring(err)) end
    end
    if act.pulse then
      if PULSES[act.pulse] then
        pulse = { input = act.pulse, until_frame = frame_count + PULSE_FRAMES }
      else
        log("warn", "ignoring unknown pulse: " .. tostring(act.pulse))
      end
    end
    return true
  end
  log("warn", "ignoring unknown action type: " .. tostring(kind))
  return true
end

-- ---------------------------------------------------------------------------
-- Startup handshake
-- ---------------------------------------------------------------------------

local stopped = false

-- `pause` degrades to `block` if there is nothing to pause with.
if MECHANISM == "pause" and pause_emu == nil then MECHANISM = "block" end

send({
  type         = "hello",
  protocol     = PROTOCOL,
  mame_version = mame_version(),
  game         = machine.system and machine.system.name or "unknown",
  mechanism    = MECHANISM,
  inputs       = field_names,
  api          = api,
  regions      = REGIONS,
})

if MECHANISM == "block" and os.getenv("GALAGA_BRIDGE_MECHANISM") == "pause" then
  log("warn", "no pause function in this MAME; falling back to block")
end
if MECHANISM == "realtime" then
  log("warn", "realtime mechanism: emulation keeps advancing while Python decides")
end
for logical, bound in pairs(field_names) do
  if bound == "" then log("error", "no ioport field bound for " .. logical) end
end

-- ---------------------------------------------------------------------------
-- Main loop
-- ---------------------------------------------------------------------------

local function send_state()
  send({
    type   = "state",
    frame  = frame_count,
    emu_frame = emu_frame(),
    ram    = read_ram_hex(),
    move   = held_move,
    fire   = held_fire,
    paused = machine.paused and true or false,
  })
end

--- Block until Python answers. While this coroutine runs without yielding,
--- emulation does not advance at all (measured on 0.289 in the Pac-Man project),
--- so `block` is lockstep for free. os.time(), not os.clock(): a tight spin
--- makes CPU time run ahead of wall clock.
local function await_action()
  local started = os.time()
  local paused = false

  while not stopped do
    local line = try_read_line()
    if line then
      if not apply_action(decode_flat(line)) then stopped = true end
      break
    end
    local waited = os.time() - started
    if waited > WAIT_TIMEOUT_S then
      log("error", string.format(
        "no action from Python within %.0fs; shutting the bridge down", WAIT_TIMEOUT_S))
      stopped = true
      break
    end
    if MECHANISM == "realtime" then
      next_update()
    elseif MECHANISM == "pause" and waited > PAUSE_AFTER_S then
      if not paused then pause_emu(); paused = true end
      next_update()
    end
    -- Otherwise: tight loop, no yield. Emulation stays frozen.
  end

  if paused then unpause_emu() end
end

while not stopped do
  next_frame()
  frame_count = frame_count + 1
  if frame_count % FRAME_SKIP == 0 then
    send_state()
    await_action()
  end
  -- Applied after the action lands, so it is in place for the frame that
  -- next_frame() is about to emulate.
  apply_inputs()
end

pcall(function() sock:close() end)
machine:exit()
