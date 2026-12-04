-- dorico-bridge job runner for Hammerspoon.
-- In ~/.hammerspoon/init.lua:
--     DORICO_BRIDGE_BASE = "/Users/you/dorico-bridge-hs"     -- folder with jobs/, jobs/done/, out/
--     dofile("/path/to/dorico-bridge/hammerspoon/runner.lua")
-- Every second it runs the oldest jobs/*.lua once, moves it to jobs/done/ and writes out/<name>.txt.
-- Anyone who can write into jobs/ can run code on this Mac: keep the folder private.
--
-- Menu bar: "🎼" waiting, "🎼●" working in Dorico (do not touch keyboard or mouse), "🎼⏸" paused.
-- Click for a menu: pause/resume, and the screen for the Dorico windows the bridge opens.
-- While paused, jobs wait in the queue; the current one finishes first.
-- out/_state.txt = idle | busy | paused (clients refuse to queue while paused).
-- out/_lease.json = the reservation of Dorico by one agent ({owner, task, since, expires}); jobs from other
-- owners are answered "BUSY: ..." instead of being run, until the owner releases it or it expires.
-- A job whose header says "-- dorico-bridge uses-dorico: no" (files, git, shell; never Dorico) runs whatever
-- the reservation; the menu bar shows "🎼○" while it runs, since keyboard and mouse are not in use.
local base = assert(DORICO_BRIDGE_BASE, "set DORICO_BRIDGE_BASE before loading runner.lua")
local jobs, out = base .. "/jobs", base .. "/out"
hs.fs.mkdir(jobs); hs.fs.mkdir(jobs .. "/done"); hs.fs.mkdir(out)

local function write(name, text)
  local f = io.open(out .. "/" .. name .. ".txt", "w")
  if f then f:write(text); f:close() end
end

DORICO_BRIDGE_PAUSED = DORICO_BRIDGE_PAUSED or false
local busy = false

local function show(state, withoutDorico)
  write("_state", state .. "\n")
  if not DORICO_BRIDGE_MENU then return end
  if state == "busy" and withoutDorico then
    DORICO_BRIDGE_MENU:setTitle("🎼○")
    DORICO_BRIDGE_MENU:setTooltip("dorico-bridge: running a job that does not use Dorico")
    return
  end
  DORICO_BRIDGE_MENU:setTitle(({ idle = "🎼", busy = "🎼●", paused = "🎼⏸" })[state] or "🎼")
  DORICO_BRIDGE_MENU:setTooltip(({
    idle = "dorico-bridge: waiting (click to pause)",
    busy = "dorico-bridge: WORKING in Dorico - do not touch keyboard or mouse",
    paused = "dorico-bridge: PAUSED (click to resume)" })[state])
end

local function header(path)
  local fh = io.open(path); local head = fh and fh:read(300) or ""; if fh then fh:close() end
  return head:match("%-%- dorico%-bridge owner: ([^\r\n]+)"), head:match("%-%- dorico%-bridge uses%-dorico: no") ~= nil
end

-- <base>/config.json: {"screen_uuid": "...", "screen_name": "..."} = screen for the Dorico windows the
-- bridge opens (read by doricobridge.lua). Chosen in the menu below.
local leasePath = out .. "/_lease.json"
local function lease()
  local t = hs.json.read(leasePath)
  if t and t.owner and (tonumber(t.expires) or 0) > os.time() then return t end
end
local function busyText(l)
  return string.format("BUSY: %s is working in Dorico (%s) since %s; try again in about %d s, or use the file "
    .. "tools meanwhile (they do not need Dorico)", l.owner, l.task or "?", l.since or "?",
    math.floor(math.max(5, (tonumber(l.expires) or 0) - os.time())))
end

local cfgPath = base .. "/config.json"
local function cfg() return hs.json.read(cfgPath) or {} end
local function setCfg(t) hs.json.write(t, cfgPath, true, true) end

if DORICO_BRIDGE_MENU then DORICO_BRIDGE_MENU:delete() end
DORICO_BRIDGE_MENU = hs.menubar.new()
if DORICO_BRIDGE_MENU then
  DORICO_BRIDGE_MENU:setMenu(function()
    local c = cfg()
    local l = lease()
    local items = {
      { title = l and ("Reserved by " .. l.owner .. ": " .. (l.task or "?") .. " (since " .. (l.since or "?") .. ")")
          or "Dorico is not reserved by an agent", disabled = true },
      l and { title = "Release the reservation", fn = function()
          os.remove(leasePath); hs.alert.show("dorico-bridge: reservation released", 1.5) end } or { title = "-" },
      { title = DORICO_BRIDGE_PAUSED and "Resume the bridge" or "Pause (no new jobs start)", fn = function()
          DORICO_BRIDGE_PAUSED = not DORICO_BRIDGE_PAUSED
          if not busy then show(DORICO_BRIDGE_PAUSED and "paused" or "idle") end
          hs.alert.show(DORICO_BRIDGE_PAUSED and "dorico-bridge: paused" or "dorico-bridge: resumed", 1.5)
        end },
      { title = "-" },
      { title = "Dorico windows opened by the bridge:", disabled = true },
      { title = "   leave where they are", checked = not c.screen_uuid, fn = function() setCfg({}) end },
    }
    for _, scr in ipairs(hs.screen.allScreens()) do
      local u, n = scr:getUUID(), scr:name()
      items[#items + 1] = { title = "   " .. n, checked = c.screen_uuid == u,
        fn = function() setCfg({ screen_uuid = u, screen_name = n }); hs.alert.show("Dorico windows: " .. n, 1.5, scr) end }
    end
    return items
  end)
end

local function run1(n)
  -- modules to load fresh for every job (e.g. a module you are editing): DORICO_BRIDGE_FRESH_MODULES = {"name"}
  for _, m in ipairs(DORICO_BRIDGE_FRESH_MODULES or {}) do package.loaded[m] = nil end
  local path = jobs .. "/" .. n
  local name = n:gsub("%.lua$", "")
  local t0 = hs.timer.secondsSinceEpoch()
  local owner, withoutDorico = header(path)
  local l = lease()
  if l and l.owner ~= owner and not withoutDorico then
    os.rename(path, jobs .. "/done/" .. n)
    write(name, busyText(l) .. "\n")
    busy = false
    show(DORICO_BRIDGE_PAUSED and "paused" or "idle")
    return
  end
  local ok, res = xpcall(function() return dofile(path) end, debug.traceback)
  os.rename(path, jobs .. "/done/" .. n)
  write(name, (ok and "OK" or "ERROR") .. string.format(" (%.1f s)\n", hs.timer.secondsSinceEpoch() - t0) .. tostring(res) .. "\n")
  busy = false
  show(DORICO_BRIDGE_PAUSED and "paused" or "idle")
end

-- whatever happens in a job or in the checks around it, the runner must not stay "busy"
local function run(n)
  local ok, err = xpcall(function() run1(n) end, debug.traceback)
  if not ok then
    pcall(os.rename, jobs .. "/" .. n, jobs .. "/done/" .. n)
    write(n:gsub("%.lua$", ""), "ERROR (runner)\n" .. tostring(err) .. "\n")
  end
  busy = false
  show(DORICO_BRIDGE_PAUSED and "paused" or "idle")
end

local function tick()
  if busy or DORICO_BRIDGE_PAUSED then return end
  local names = {}
  local ok, iter, dir = pcall(hs.fs.dir, jobs)
  if not ok then return end
  for n in iter, dir do if n:match("%.lua$") then names[#names + 1] = n end end
  table.sort(names)
  if not names[1] then return end
  busy = true
  local n = names[1]
  local _, withoutDorico = header(jobs .. "/" .. n)
  show("busy", withoutDorico)
  hs.timer.doAfter(0.3, function() run(n) end)   -- let the menu bar redraw before the job blocks Hammerspoon
end

if DORICO_BRIDGE_TIMER then DORICO_BRIDGE_TIMER:stop() end
DORICO_BRIDGE_TIMER = hs.timer.doEvery(1, tick)
show(DORICO_BRIDGE_PAUSED and "paused" or "idle")
write("_bridge", "runner loaded " .. os.date("%Y-%m-%d %H:%M:%S") .. " accessibility=" .. tostring(hs.accessibilityState()) .. "\n")
