-- runner.lua: play a fixed input schedule and dump RAM every frame.
-- Env: SPIKE_OUT (dump path), SPIKE_FRAMES, SPIKE_SCHEDULE ("frame:INPUT=0|1;...").
local m = manager.machine
local sp = m.devices[":maincpu"].spaces["program"]
local REGIONS = { {0x8000, 0x87FF}, {0x8800, 0x8BFF}, {0x9000, 0x93FF}, {0x9800, 0x9BFF} }
local FIELDS = {
  LEFT = m.ioport.ports[":IN0"].fields["P1 Left"],
  RIGHT = m.ioport.ports[":IN0"].fields["P1 Right"],
  FIRE = m.ioport.ports[":IN1"].fields["P1 Button 1"],
  COIN = m.ioport.ports[":IN1"].fields["Coin 1"],
  START = m.ioport.ports[":IN1"].fields["1 Player Start"],
}
local held = { LEFT = 0, RIGHT = 0, FIRE = 0, COIN = 0, START = 0 }
local sched = {}
for f, name, v in (os.getenv("SPIKE_SCHEDULE") or ""):gmatch("(%d+):(%u+)=(%d)") do
  f = tonumber(f); sched[f] = sched[f] or {}; table.insert(sched[f], { name, tonumber(v) })
end
local total = tonumber(os.getenv("SPIKE_FRAMES") or "3000")
local out = io.open(os.getenv("SPIKE_OUT"), "wb")
local frame = 0
  while frame < total do
    emu.wait_next_frame()
    frame = frame + 1
    for _, r in ipairs(REGIONS) do out:write(sp:read_range(r[1], r[2], 8)) end
    if sched[frame] then for _, e in ipairs(sched[frame]) do held[e[1]] = e[2] end end
    for k, f in pairs(FIELDS) do f:set_value(held[k]) end
  end
out:close()
m:exit()
