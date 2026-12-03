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
local base = assert(DORICO_BRIDGE_BASE, "set DORICO_BRIDGE_BASE before loading runner.lua")
local jobs, out = base .. "/jobs", base .. "/out"
hs.fs.mkdir(jobs); hs.fs.mkdir(jobs .. "/done"); hs.fs.mkdir(out)

local function write(name, text)
  local f = io.open(out .. "/" .. name .. ".txt", "w")
  if f then f:write(text); f:close() end
end

DORICO_BRIDGE_PAUSED = DORICO_BRIDGE_PAUSED or false
local busy = false

local function show(state)
  write("_state", state .. "\n")
  if not DORICO_BRIDGE_MENU then return end
  DORICO_BRIDGE_MENU:setTitle(({ idle = "🎼", busy = "🎼●", paused = "🎼⏸" })[state] or "🎼")
  DORICO_BRIDGE_MENU:setTooltip(({
    idle = "dorico-bridge: waiting (click to pause)",
    busy = "dorico-bridge: WORKING in Dorico - do not touch keyboard or mouse",
    paused = "dorico-bridge: PAUSED (click to resume)" })[state])
end

-- <base>/config.json: {"screen_uuid": "...", "screen_name": "..."} = screen for the Dorico windows the
-- bridge opens (read by doricobridge.lua). Chosen in the menu below.
local cfgPath = base .. "/config.json"
local function cfg() return hs.json.read(cfgPath) or {} end
local function setCfg(t) hs.json.write(t, cfgPath, true, true) end

if DORICO_BRIDGE_MENU then DORICO_BRIDGE_MENU:delete() end
DORICO_BRIDGE_MENU = hs.menubar.new()
if DORICO_BRIDGE_MENU then
  DORICO_BRIDGE_MENU:setMenu(function()
    local c = cfg()
    local items = {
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

local function run(n)
  -- modules to load fresh for every job (e.g. a module you are editing): DORICO_BRIDGE_FRESH_MODULES = {"name"}
  for _, m in ipairs(DORICO_BRIDGE_FRESH_MODULES or {}) do package.loaded[m] = nil end
  local path = jobs .. "/" .. n
  local name = n:gsub("%.lua$", "")
  local t0 = hs.timer.secondsSinceEpoch()
  local ok, res = xpcall(function() return dofile(path) end, debug.traceback)
  os.rename(path, jobs .. "/done/" .. n)
  write(name, (ok and "OK" or "ERROR") .. string.format(" (%.1f s)\n", hs.timer.secondsSinceEpoch() - t0) .. tostring(res) .. "\n")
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
  show("busy")
  local n = names[1]
  hs.timer.doAfter(0.3, function() run(n) end)   -- let the menu bar redraw before the job blocks Hammerspoon
end

if DORICO_BRIDGE_TIMER then DORICO_BRIDGE_TIMER:stop() end
DORICO_BRIDGE_TIMER = hs.timer.doEvery(1, tick)
show(DORICO_BRIDGE_PAUSED and "paused" or "idle")
write("_bridge", "runner loaded " .. os.date("%Y-%m-%d %H:%M:%S") .. " accessibility=" .. tostring(hs.accessibilityState()) .. "\n")
