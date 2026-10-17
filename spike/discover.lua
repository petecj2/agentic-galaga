-- discover.lua: list ioports, CPUs and address spaces, then exit.
local m = manager.machine
print("SYSTEM " .. m.system.name)
for tag, port in pairs(m.ioport.ports) do
  for name, f in pairs(port.fields) do
    print(string.format("PORT %s | %s | mask=%x def=%x", tag, name, f.mask, f.defvalue))
  end
end
for tag, dev in pairs(m.devices) do
  local sp = {}
  for n, _ in pairs(dev.spaces) do sp[#sp+1] = n end
  if #sp > 0 then print("DEV " .. tag .. " spaces=" .. table.concat(sp, ",")) end
end
for tag, s in pairs(m.screens) do print("SCREEN " .. tag .. " " .. s.width .. "x" .. s.height .. " rate " .. s.refresh) end
local api = {}
local sp = m.devices[":maincpu"].spaces["program"]
print("read_range " .. tostring(sp.read_range ~= nil))
m:exit()
