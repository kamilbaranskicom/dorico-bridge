-- dorico-bridge job runner for Hammerspoon.
-- In ~/.hammerspoon/init.lua:
--     DORICO_BRIDGE_BASE = "/Users/you/dorico-bridge-hs"     -- folder with jobs/, jobs/done/, out/
--     dofile("/path/to/dorico-bridge/hammerspoon/runner.lua")
-- Every second it runs the oldest jobs/*.lua once, moves it to jobs/done/ and writes out/<name>.txt.
-- Anyone who can write into jobs/ can run code on this Mac: keep the folder private.
--
-- Menu bar: "🎼" waiting, "🎼●" working in Dorico (do not touch keyboard or mouse), "🎼⏸" paused, "🧪" ready for
-- testing (a test queue may use Dorico here; switched in the menu).
-- Click for a menu: pause/resume, the screen for the Dorico windows the bridge opens, and Discover (an AI
-- agent maps the file format on your projects; "🔎" in the menu bar while it runs; see discover.py).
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
  -- written aside and renamed, so a client never reads half an answer
  local path = out .. "/" .. name .. ".txt"
  local f = io.open(path .. ".tmp", "w")
  if f then f:write(text); f:close(); os.rename(path .. ".tmp", path) end
end

-- Jobs run as coroutines (12.12.2026). Every wait inside a job - DB.sleep, hs.timer.usleep, hs.execute - hands
-- control back to Hammerspoon until it is over, so the menu bar (pause, release, Ready, Restart Dorico), the guard
-- and the other timers keep answering while a job works. Outside a job both functions behave as before.
local origUsleep = DORICO_BRIDGE_ORIG_USLEEP or hs.timer.usleep
local origExecute = DORICO_BRIDGE_ORIG_EXECUTE or hs.execute
DORICO_BRIDGE_ORIG_USLEEP, DORICO_BRIDGE_ORIG_EXECUTE = origUsleep, origExecute
DORICO_BRIDGE_JOB_CO = nil
local wakeTimers = {}                     -- keep the wake-up timers referenced until they fire
local function inJob()
  local co, main = coroutine.running()
  return not main and co == DORICO_BRIDGE_JOB_CO and coroutine.isyieldable()
end
local function resumeJob(co)
  if co ~= DORICO_BRIDGE_JOB_CO or coroutine.status(co) ~= "suspended" then return end   -- stale (reload, job over)
  local ok, err = coroutine.resume(co)
  if not ok and DORICO_BRIDGE_JOB_FAILED then DORICO_BRIDGE_JOB_FAILED(err) end
end
local function jobWait(seconds)
  local co = coroutine.running()
  local t
  t = hs.timer.doAfter(math.max(0, seconds), function() wakeTimers[t] = nil; resumeJob(co) end)
  wakeTimers[t] = true
  coroutine.yield()
end
hs.timer.usleep = function(us)
  if inJob() then return jobWait((tonumber(us) or 0) / 1e6) end
  return origUsleep(us)
end
-- the same command line as hs.execute (io.popen = /bin/sh -c), run by hs.task while the job waits
hs.execute = function(command, userEnv)
  if not inJob() then return origExecute(command, userEnv) end
  local line = userEnv and (os.getenv("SHELL") .. [[ -l -i -c "]] .. command .. [["]]) or command
  local co, res = coroutine.running(), nil
  local task = hs.task.new("/bin/sh", function(code, so) res = { so or "", code }; resumeJob(co) end, { "-c", line })
  if not task then return origExecute(command, userEnv) end
  pcall(function() task:setWorkingDirectory(hs.fs.currentDir()) end)
  if not task:start() then return origExecute(command, userEnv) end
  pcall(function() task:closeInput() end)
  while not res do coroutine.yield() end
  local how = task:terminationReason() == "interrupt" and "signal" or "exit"
  return res[1], (res[2] == 0 and how == "exit") or nil, how, res[2]
end

DORICO_BRIDGE_PAUSED = DORICO_BRIDGE_PAUSED or false
local busy = false
local discoverOn = false                 -- a discover run is going on (checked every 10 s)
local discoverText, discoverNow = "", "" -- its progress for the menu bar title ("123/652") and what it checks now
local lastState, lastWithout = "idle", false
local stopQueueJob                       -- set below: ends a job of the test queue when Ready is switched off

-- "Ready for testing" (dorico_bridge/ready.py): may a test queue use Dorico on this computer now? The menu bar
-- shows 🧪 while it is on. A scheduler writes what it runs here to queue-now.json (shown in the menu).
local bridgeHome = os.getenv("HOME") .. "/.dorico-bridge"
local readyPath, queueNowPath = bridgeHome .. "/ready.json", bridgeHome .. "/queue-now.json"
-- Lab (dorico_bridge/ready.py) and the shared-folder watchdog: defined further down, used from here on
local labPath, shareStatePath = bridgeHome .. "/lab.json", bridgeHome .. "/share-state.json"
local labOn, shareUp, shareText
-- hs.json.read logs an error for every missing file (ready.json is absent while Ready is off): check first
local function readJson(path)
  if not hs.fs.attributes(path) then return nil end
  return hs.json.read(path)
end
-- allow_tests: false in discover.json (a computer for production) wins over ready.json, as in ready.py is_ready
local function testsAllowed()
  return (readJson(os.getenv("HOME") .. "/.dorico-bridge/discover.json") or {}).allow_tests ~= false
end
local function readyOn()
  local t = readJson(readyPath)
  return t ~= nil and t.ready == true and testsAllowed()
end
local function setReady(flag)
  hs.json.write({ ready = flag, since = os.date("%Y-%m-%d %H:%M:%S"), by = "menu" }, readyPath, true, true)
end

local function show(state, withoutDorico)
  lastState, lastWithout = state, withoutDorico
  write("_state", state .. "\n")
  if not DORICO_BRIDGE_MENU then return end
  local mark = (readyOn() and "🧪" or "") .. (discoverOn and ("🔎" .. discoverText) or "")
  if labOn and DORICO_BRIDGE_HAS_LAB and not labOn() then mark = "🔕" .. mark end   -- lab off: a concert, a rehearsal
  if state == "busy" and withoutDorico then
    DORICO_BRIDGE_MENU:setTitle("🎼○" .. mark)
    DORICO_BRIDGE_MENU:setTooltip("dorico-bridge: running a job that does not use Dorico")
    return
  end
  DORICO_BRIDGE_MENU:setTitle((({ idle = "🎼", busy = "🎼●", paused = "🎼⏸", away = "🎼💤" })[state] or "🎼") .. mark)
  DORICO_BRIDGE_MENU:setTooltip(({
    idle = "dorico-bridge: waiting (click to pause)",
    busy = "dorico-bridge: WORKING in Dorico - do not touch keyboard or mouse",
    paused = "dorico-bridge: PAUSED (click to resume)",
    away = "dorico-bridge: job waits - you are using another app (continues when you go back to Dorico or leave the\n"
      .. "keyboard and mouse alone for a moment)" })[state] .. (discoverOn and discoverNow ~= "" and ("\nNow: " .. discoverNow) or ""))
end

local function header(path)
  local fh = io.open(path); local head = fh and fh:read(1000) or ""; if fh then fh:close() end
  local owner = head:match("%-%- dorico%-bridge owner: ([^\r\n]+)")
  -- a job of a test queue: live.py says so (its probes call themselves what they like)
  local queue = head:match("%-%- dorico%-bridge queue%-job: %S") ~= nil or (owner or ""):match("^test queue") ~= nil
  return owner, head:match("%-%- dorico%-bridge uses%-dorico: no") ~= nil, queue
end

-- <base>/config.json: {"screen_uuid": "...", "screen_name": "..."} = screen for the Dorico windows the
-- bridge opens (read by doricobridge.lua). Chosen in the menu below.
local leasePath = out .. "/_lease.json"
local function lease()
  local t = readJson(leasePath)
  if t and t.owner and (tonumber(t.expires) or 0) > os.time() then return t end
end
local function busyText(l)
  return string.format("BUSY: %s is working in Dorico (%s) since %s; try again in about %d s, or use the file "
    .. "tools meanwhile (they do not need Dorico)", l.owner, l.task or "?", l.since or "?",
    math.floor(math.max(5, (tonumber(l.expires) or 0) - os.time())))
end

local cfgPath = base .. "/config.json"
local function cfg() return readJson(cfgPath) or {} end
local function setCfg(t) hs.json.write(t, cfgPath, true, true) end


-- Discover (dorico_bridge/discover.py): settings ~/.dorico-bridge/discover.json (written by
-- `dorico-bridge setup` and `discover config`), agents ~/.dorico-bridge/agents.json, current run
-- ~/.dorico-bridge/discover/current.json. The menu starts `python -m dorico_bridge.cli discover run` in the
-- background; Stop asks the run to finish its current step.
local home = os.getenv("HOME")
local dDir = home .. "/.dorico-bridge"
local dConfPath, dStatusPath, dAgentsPath = dDir .. "/discover.json", dDir .. "/discover/current.json", dDir .. "/agents.json"
local dTask

local function alive(pid)
  return pid and os.execute("kill -0 " .. math.floor(tonumber(pid) or 0) .. " 2>/dev/null") == true
end
local function dStatus()
  local st = readJson(dStatusPath)
  if st and (st.state == "running" or st.state == "paused") and not alive(st.pid) then
    st.state, st.note = "failed", "the process ended without finishing (killed or crashed); see menu-run.log"
  end
  return st
end
local function dConf() return readJson(dConfPath) or {} end
-- Lab: is this computer part of the test cluster now? Off (a concert, a rehearsal): no dashboard watch, no mounting,
-- Ready off; the cluster's services that read lab.json (test queue, kbci runner, kbshell, engraver) stand still.
-- No file: on, except where discover.json says allow_tests: false (a computer for production).
labOn = function()
  local t = readJson(labPath)
  if t == nil then return dConf().allow_tests ~= false end
  return t.on == true
end
local function setLab(flag)
  hs.json.write({ on = flag, since = os.date("%Y-%m-%d %H:%M:%S"), by = "menu" }, labPath, true, true)
end
DORICO_BRIDGE_HAS_LAB = dConf().labpath ~= nil
local function sq(p) return "'" .. p:gsub("'", "'\\''") .. "'" end
local function dSetConf(changes)
  local c = dConf()
  for k, v in pairs(changes) do c[k] = v end
  hs.fs.mkdir(dDir)
  hs.json.write(c, dConfPath, true, true)
end
local function dAgents()
  local a = readJson(dAgentsPath) or {}
  local out, names = a.agents or a, {}
  for k in pairs(out) do if k:sub(1, 1) ~= "_" then names[#names + 1] = k end end
  table.sort(names)
  return names
end

local dMenuLog = dDir .. "/discover/menu-run.log"

-- tell the user, in a notification that stays until clicked (a bare alert is gone in seconds)
local function dNotify(text, logPath)
  local n = hs.notify.new(function() hs.execute("open -a TextEdit " .. sq(logPath or dMenuLog)) end, {
    title = "dorico-bridge discover", informativeText = text, hasActionButton = true,
    actionButtonTitle = "Open log", withdrawAfter = 0 })
  n:send()
  hs.alert.show("dorico-bridge: " .. text, 6)
end

local function lastLine(path)
  local f = io.open(path)
  if not f then return nil end
  local last
  for l in f:lines() do if l:match("%S") then last = l end end
  f:close()
  return last
end

-- what each kind of run is called, and its log
local MODES = { run = "file-format discover", live = "experiments in Dorico", sweep = "command sweep in Dorico",
  dialogs = "dialog sweep in Dorico", describe = "description of sweep results" }
local function dLogOf(st) return st and st.out and (st.out .. "/" .. (st.mode == "live" and "live" or st.mode == "sweep" and "sweep" or st.mode == "dialogs" and "dialogs" or "discover") .. ".log") end

local function dStart(agent, mode)
  mode = (mode == true and "live") or mode or "run"
  local live = mode == "live" or mode == "sweep" or mode == "dialogs"
  local c = dConf()
  if not c.python then
    dNotify("set it up once in Terminal: dorico-bridge discover config --corpus FOLDER")
    return
  end
  hs.fs.mkdir(dDir .. "/discover")
  local f = io.open(dMenuLog, "a")
  if f then f:write("\n==== " .. os.date("%Y-%m-%d %H:%M:%S") .. " " .. mode .. " --agent " .. agent .. "\n"); f:close() end
  local env = {}
  for k, v in pairs(hs.task.new("/usr/bin/true", nil):environment() or {}) do env[k] = v end
  env.PYTHONPATH = c.pythonpath
  env.PATH = c.path or ("/opt/homebrew/bin:/usr/local/bin:" .. home .. "/.local/bin:" .. (env.PATH or "/usr/bin:/bin"))
  env.PYTHONUNBUFFERED = "1"
  -- everything the run prints goes to menu-run.log (the run's own log is in its folder)
  local args = { "-c", 'exec "$0" -m dorico_bridge.cli discover "$1" --agent "$2" >> "$3" 2>&1',
                 c.python, mode, agent, dMenuLog }
  dTask = hs.task.new("/bin/sh", function(code)
    discoverOn, discoverText, discoverNow = false, "", ""; show(lastState, lastWithout)
    local st = dStatus()
    if st and st.state == "failed" then
      dNotify("failed: " .. (st.note or "?"):gsub("^failed: ", ""), dLogOf(st))
    elseif code ~= 0 then
      dNotify("stopped with an error: " .. (lastLine(dMenuLog) or "see the log"))
    else      -- a notification that stays: the run may have ended while nobody watched (e.g. out of questions)
      dNotify(MODES[mode] .. " finished: " .. ((st and st.note) or "done"), dLogOf(st))
    end
  end, args)
  dTask:setEnvironment(env)
  if dTask:start() then
    discoverOn = true; show(lastState, lastWithout)
    hs.alert.show("dorico-bridge: " .. MODES[mode] .. " started (" .. agent .. "); it checks "
      .. (live and "Dorico" or "the agent") .. " first", 3)
  else
    dNotify("could not start " .. c.python)
  end
end

local function dMode(st)
  return MODES[st and st.mode or "run"] or MODES.run
end
-- the two counts the menu shows for a run, with their names
local function dCounts(st)
  local s = st.stats or {}
  if st.mode == "sweep" then return s.commands or 0, "commands", s.changed or 0, "changed the file" end
  if st.mode == "dialogs" then return s.dialogs or 0, "dialogs", s.changed or 0, "changed the file" end
  if st.mode == "live" then return s.tries or 0, "questions", s.holds or 0, "confirmed" end
  return s.tries or 0, "tries", s.holds or 0, "hold"
end

-- Stop a run: after its current step (a STOP file), or now (end the process, unload local models, release
-- Dorico if the run held it).
local function dStop(st, now)
  if not st or not st.out then return end
  local f = io.open(st.out .. "/STOP", "w"); if f then f:close() end
  if not now then
    hs.alert.show("dorico-bridge: " .. dMode(st) .. " stops after the current step", 2)
    return
  end
  if st.pid then os.execute("kill -TERM " .. math.floor(tonumber(st.pid) or 0) .. " 2>/dev/null") end
  -- not hs.execute(cmd, true): that wraps cmd in double quotes, which breaks $(...) and quoting
  hs.execute("export PATH=/usr/local/bin:/opt/homebrew/bin:$PATH; for m in $(ollama ps 2>/dev/null | awk 'NR>1 {print $1}'); do ollama stop \"$m\"; done")
  local l = lease()
  if l and tostring(l.owner):find("discover") then os.remove(leasePath) end
  hs.alert.show("dorico-bridge: " .. dMode(st) .. " stopped", 2)
end

local function dStopItems(st)
  return {
    { title = "⏹ Stop " .. dMode(st) .. " (after the current step)", fn = function() dStop(st, false) end },
    { title = "⏹ Stop " .. dMode(st) .. " now", fn = function() dStop(st, true) end },
  }
end

local function dProgress(st)
  local p = st and st.progress
  if type(p) ~= "table" or not p.total or p.total == 0 then return "" end
  return string.format(" %d/%d", p.done or 0, p.total)
end

-- What a running sweep checks now, how far it is and its last results (sweep.py writes them to current.json).
local function dLiveLines(st)
  local lines = {}
  if st.now and st.now ~= "" then lines[#lines + 1] = "   Now: " .. st.now end
  local p = st.progress
  if type(p) == "table" and p.total and p.total > 0 then
    local left = ""
    if type(p.left_min) == "number" then
      left = p.left_min < 60 and string.format(", about %d min left", p.left_min)
        or string.format(", about %d h %02d min left", p.left_min // 60, p.left_min % 60)
    end
    lines[#lines + 1] = string.format("   Progress: %d of %d (%d%%)%s", p.done or 0, p.total, math.floor(100 * (p.done or 0) / p.total), left)
  end
  if type(st.recent) == "table" and #st.recent > 0 then
    lines[#lines + 1] = "   Last results (newest first):"
    for i, r in ipairs(st.recent) do
      if i > 6 then break end
      lines[#lines + 1] = string.format("     %s %s: %s%s", r.t or "", r.what or "?", r.result or "?",
        (r.detail and r.detail ~= "") and (" - " .. r.detail) or "")
    end
  end
  return lines
end

local function dMenu()
  local st, c = dStatus(), dConf()
  local running = st and (st.state == "running" or st.state == "paused")
  local items = {}
  if running then
    local n1, l1, n2, l2 = dCounts(st)
    items[#items + 1] = { title = string.format("%s (%s): %s, %d %s, %d %s%s", st.state == "paused" and "Paused" or "Running",
      dMode(st), st.agent or "?", n1, l1, n2, l2, (st["until"] or "") ~= "" and (", until " .. st["until"]) or ""), disabled = true }
    if st.note and st.note ~= "" then items[#items + 1] = { title = "   " .. st.note, disabled = true } end
    for _, l in ipairs(dLiveLines(st)) do items[#items + 1] = { title = l:sub(1, 130), disabled = true } end
    for _, it in ipairs(dStopItems(st)) do items[#items + 1] = it end
  else
    if st and st.out then
      if st.state == "failed" then
        items[#items + 1] = { title = "Last run FAILED (" .. (st.updated or "?") .. "): " .. (st.note or "?"):gsub("^failed: ", ""):sub(1, 110), disabled = true }
      else
        local _, _, n2, l2 = dCounts(st)
        items[#items + 1] = { title = string.format("Last run (%s): %s, %d %s (%s)", dMode(st), st.agent or "?",
          n2, l2, st.updated or "?"), disabled = true }
      end
    end
    local start, live, sweep, dialogs, describe = {}, {}, {}, {}, {}
    for _, n in ipairs(dAgents()) do
      start[#start + 1] = { title = n, fn = function() dStart(n, "run") end }
      live[#live + 1] = { title = n, fn = function() dStart(n, "live") end }
      sweep[#sweep + 1] = { title = n, fn = function() dStart(n, "sweep") end }
      dialogs[#dialogs + 1] = { title = n, fn = function() dStart(n, "dialogs") end }
      describe[#describe + 1] = { title = n, fn = function() dStart(n, "describe") end }
    end
    if #start == 0 then
      start = { { title = "No agents: copy examples/agents.json to ~/.dorico-bridge/", disabled = true } }
      live, sweep, dialogs, describe = start, start, start, start
    end
    items[#items + 1] = { title = "Start with agent (file format)", menu = start }
    items[#items + 1] = { title = "Experiments in Dorico with agent", menu = live }
    items[#items + 1] = { title = "Sweep Dorico commands (fast; the agent answers dialogs)", menu = sweep }
    items[#items + 1] = { title = "Inspect & probe Dorico dialogs with agent", menu = dialogs }
    items[#items + 1] = { title = "Describe sweep results with agent (no Dorico)", menu = describe }
  end
  if st and st.out then
    items[#items + 1] = { title = "Open the report", fn = function()      -- HTML: .md may belong to any app
      local html, md = st.out .. "/report.html", st.out .. "/report.md"
      local p = hs.fs.attributes(html) and html or (hs.fs.attributes(md) and md)
      if p then hs.execute("open " .. sq(p))
      else hs.alert.show("dorico-bridge: report not written yet", 2) end end }
    items[#items + 1] = { title = "Open the results folder", fn = function() hs.execute("open " .. sq(st.out)) end }
    items[#items + 1] = { title = "Open the log", fn = function()
      hs.execute("open -a TextEdit " .. sq(dLogOf(st))) end }
  end
  items[#items + 1] = { title = "-" }
  local corpus = c.corpus or {}
  items[#items + 1] = { title = "Projects: " .. (#corpus == 0 and "none chosen" or
    (corpus[1]:match("[^/]+$") .. (#corpus > 1 and (" + " .. (#corpus - 1)) or ""))), disabled = true }
  items[#items + 1] = { title = "Choose project folders...", fn = function()
    local chosen = hs.dialog.chooseFileOrFolder("Folders with Dorico projects for Discover", home, false, true, true)
    if chosen then
      local list = {}
      for _, p in pairs(chosen) do list[#list + 1] = p end
      table.sort(list)
      dSetConf({ corpus = list })
    end
  end }
  items[#items + 1] = { title = "Keep the screen awake during experiments", checked = c.keep_awake == true,
    fn = function() dSetConf({ keep_awake = not (c.keep_awake == true) }) end }
  local untilNow = c["until"] or "none"
  local times = {}
  local function opt(label, value)
    times[#times + 1] = { title = label, checked = untilNow == value, fn = function() dSetConf({ ["until"] = value }) end }
  end
  opt("No time limit", "none")
  opt("In 1 hour", os.date("%H:%M", os.time() + 3600))
  opt("In 3 hours", os.date("%H:%M", os.time() + 3 * 3600))
  for _, t in ipairs({ "06:00", "07:00", "08:00", "10:30" }) do opt("At " .. t, t) end
  items[#items + 1] = { title = "Stop at: " .. (untilNow == "none" and "no time limit" or untilNow), menu = times }
  return items
end

if DORICO_BRIDGE_DISCOVER_TIMER then DORICO_BRIDGE_DISCOVER_TIMER:stop() end
DORICO_BRIDGE_DISCOVER_TIMER = hs.timer.doEvery(10, function()
  local st = dStatus()
  local on = st ~= nil and (st.state == "running" or st.state == "paused")
  local text, now = on and dProgress(st) or "", on and (st.now or "") or ""
  if on ~= discoverOn or text ~= discoverText or now ~= discoverNow then
    discoverOn, discoverText, discoverNow = on, text, now
    show(lastState, lastWithout)
  end
end)

local dashTask, dashCmdTask, dashStarted = nil, nil, 0

local function dashWww()
  local c = dConf()
  if c.www and c.www ~= "" then return c.www end
  if c.share and c.share ~= "" then
    return c.share:gsub("/+$", ""):gsub("/[^/]+$", "") .. "/www"
  end
  return nil
end

-- "Find a tool for a task...": dorico-bridge find (verbs with their offline/live ways, plugins, options atlas);
-- the answer opens as a text file (~/.dorico-bridge/find-last.txt).
local findTask = nil
local function findTool()
  local c = dConf()
  if not (c.python and c.pythonpath) then
    hs.alert.show("dorico-bridge: python path missing in discover.json", 3)
    return
  end
  hs.focus()
  local button, text = hs.dialog.textPrompt("dorico-bridge: find a tool",
    "What do you want to do? (English or Polish, e.g. \"system breaks in the piano part\")", "", "Find", "Cancel")
  if button ~= "Find" or not text or text == "" then return end
  local env = {}
  for k, v in pairs(hs.task.new("/usr/bin/true", nil):environment() or {}) do env[k] = v end
  env.PYTHONPATH = c.pythonpath
  env.PATH = c.path or env.PATH
  local outPath = dDir .. "/find-last.txt"
  findTask = hs.task.new(c.python, function(code, stdOut, stdErr)
    findTask = nil
    local f = io.open(outPath, "w")
    if f then
      f:write("dorico-bridge find: " .. text .. "\n\n" .. (stdOut or "") .. ((stdErr and stdErr ~= "") and ("\n" .. stdErr) or ""))
      f:close()
      hs.open(outPath)
    else
      hs.alert.show("dorico-bridge find failed (" .. tostring(code) .. ")", 3)
    end
  end, { "-m", "dorico_bridge.cli", "find", text })
  if findTask then
    findTask:setEnvironment(env)
    findTask:start()
  end
end

local function runDashboardCli(args, label)
  local c = dConf()
  if not (c.python and c.pythonpath) then
    hs.alert.show("dorico-bridge: python path missing in discover.json", 3)
    return false
  end
  local env = {}
  for k, v in pairs(hs.task.new("/usr/bin/true", nil):environment() or {}) do env[k] = v end
  -- the dashboard lives in dorico-lab (discover.json "labpath"), which uses this dorico-bridge
  env.PYTHONPATH = (c.labpath and (c.labpath .. ":") or "") .. c.pythonpath
  env.PATH = c.path or env.PATH
  env.PYTHONUNBUFFERED = "1"
  -- the dashboard is a dorico-lab command (moved out of dorico-bridge): without "labpath" there is nothing to run
  if not c.labpath then
    hs.alert.show("dorico-bridge: the dashboard needs dorico-lab (\"labpath\" in discover.json)", 3)
    return false
  end
  if label then hs.alert.show("dorico-bridge: " .. label .. "...", 2) end
  local fullArgs = { "-m", "dorico_lab.cli", "dashboard" }
  for _, a in ipairs(args) do fullArgs[#fullArgs + 1] = a end
  local t = hs.task.new(c.python, function(code, stdOut, stdErr)
    dashCmdTask = nil
    if code ~= 0 then
      print("dorico-bridge dashboard cmd failed (" .. tostring(code) .. "): " .. tostring(stdErr))
    end
    if label then
      if code == 0 then hs.alert.show("dorico-bridge: " .. label .. " done", 3)
      else hs.alert.show("dorico-bridge: " .. label .. " failed (" .. tostring(code) .. ")", 4) end
    end
  end, fullArgs)
  if not t then return false end
  t:setEnvironment(env)
  dashCmdTask = t
  if not t:start() then
    dashCmdTask = nil
    return false
  end
  return true
end

local function dashControl(action, label)
  local www = dashWww()
  if not www then
    hs.alert.show("dorico-bridge: shared www folder not configured", 3)
    return
  end
  runDashboardCli({ "control", action, "--www", www }, label)
end

if DORICO_BRIDGE_MENU then DORICO_BRIDGE_MENU:delete() end
DORICO_BRIDGE_MENU = hs.menubar.new()
if DORICO_BRIDGE_MENU then
  DORICO_BRIDGE_MENU:setMenu(function()
    local c = cfg()
    local l = lease()
    local dc = dConf()
    local lab, dashUrl = dc.labpath ~= nil, dc.dashboard_url
    local items = {
      { title = l and ("Reserved by " .. l.owner .. ": " .. (l.task or "?") .. " (since " .. (l.since or "?") .. ")")
          or "Dorico is not reserved by an agent", disabled = true },
      l and { title = "Release the reservation", fn = function()
          os.remove(leasePath); hs.alert.show("dorico-bridge: reservation released", 1.5) end } or { title = "-" },
      { title = "Find a tool for a task…", fn = findTool },
      -- test-queue and cluster entries only where a lab is set up (discover.json "labpath", e.g. dorico-lab)
      lab and { title = "Lab: this computer works for the test cluster (shared folder, updates, services)",
          checked = labOn(), fn = function() DORICO_BRIDGE_SET_LAB(not labOn()) end } or false,
      lab and { title = "Shared folder: " .. shareText(), disabled = true } or false,
      lab and dc.allow_tests == false and { title = "Ready for testing: not on this computer (allow_tests: false in discover.json)",
          disabled = true } or false,
      lab and dc.allow_tests ~= false and { title = "Ready for testing (a test queue may use Dorico here)", checked = readyOn(), fn = function()
          local on = not readyOn()
          if on and not labOn() then DORICO_BRIDGE_SET_LAB(true) end
          setReady(on)
          DORICO_BRIDGE_QUICK = on and hs.timer.secondsSinceEpoch() or nil
          if not on then stopQueueJob() end
          if not busy then show(DORICO_BRIDGE_PAUSED and "paused" or "idle") end
          hs.alert.show(on and "dorico-bridge: ready for testing" or
            "dorico-bridge: not ready for testing (the running test stops now)", 2)
        end } or false,
      lab and (function()
        local q = readJson(queueNowPath)
        if not q or not q.title then return { title = "Test queue: nothing runs here", disabled = true } end
        return { title = "Now: " .. q.title .. (q.owner and (" (" .. q.owner .. ")") or "") ..
          (q.progress and q.progress ~= "" and (" - " .. q.progress) or ""), disabled = true }
      end)() or false,
      (function()
        local g = readJson(out .. "/_guard.json")
        if not g then return false end
        if g.hanging_seconds then return { title = "⚠️ Dorico has not answered for " .. g.hanging_seconds .. " s", disabled = true } end
        if not g.open then return false end
        return { title = string.format("Dorico: %d project(s) open, %d of them test copies", #g.open, #(g.work_copies or {})),
          disabled = true }
      end)(),
      { title = "Close test copies now (never your projects)", fn = function()
          if lease() then hs.alert.show("dorico-bridge: Dorico is reserved - release the reservation first", 2); return end
          if DORICO_BRIDGE_CLOSE_COPIES then DORICO_BRIDGE_CLOSE_COPIES() end
          hs.alert.show("dorico-bridge: closing test copies", 1.5)
        end },
      { title = "Restart Dorico now", fn = function()
          local g = readJson(out .. "/_guard.json")
          local users = g and g.user_projects or nil
          if not users or #users > 0 then
            local what = users and ("Your project(s) are open: " .. table.concat(users, ", ")) or "Which projects are open is not known."
            if hs.dialog.blockAlert("Restart Dorico?", what .. " Unsaved changes will be lost.", "Cancel", "Restart") ~= "Restart" then
              return
            end
          end
          if DORICO_BRIDGE_RESTART_DORICO then DORICO_BRIDGE_RESTART_DORICO("from the menu", true) end
        end },
      { title = DORICO_BRIDGE_PAUSED and "Resume the bridge" or "Pause (no new jobs start)", fn = function()
          DORICO_BRIDGE_PAUSED = not DORICO_BRIDGE_PAUSED
          if not busy then show(DORICO_BRIDGE_PAUSED and "paused" or "idle") end
          hs.alert.show(DORICO_BRIDGE_PAUSED and "dorico-bridge: paused" or "dorico-bridge: resumed", 1.5)
        end },
      { title = "-" },
      lab and { title = "Update & Continue (git pull)", fn = function() dashControl("update", "Update & Continue") end } or false,
      lab and { title = "Cluster & Remote", menu = {
        dashUrl and { title = "Open Dashboard (" .. dashUrl .. ")", fn = function() hs.urlevent.openURL(dashUrl) end }
          or { title = "Dashboard: set \"dashboard_url\" in discover.json", disabled = true },
        { title = "Update & Continue (git pull)", fn = function() dashControl("update", "Update & Continue") end },
        { title = "Restart active task", fn = function() dashControl("restart_task", "Restart task") end },
        { title = "Start Atlas", fn = function() dashControl("start_atlas", "Start Atlas") end },
        { title = "Stop active task", fn = function() dashControl("stop_task", "Stop task") end },
        { title = "Restart Dorico", fn = function() dashControl("restart_dorico", "Restart Dorico") end },
      } } or false,
      { title = "Reload Hammerspoon", fn = function() hs.reload() end },
      { title = "-" },
      { title = (function()
          local st = dStatus()
          if st and (st.state == "running" or st.state == "paused") then
            return "Discover: " .. st.state .. " (" .. dMode(st) .. ")"
          end
          return "Discover (an AI agent maps the file format)"
        end)(), menu = dMenu() },
    }
    local st = dStatus()
    if st and (st.state == "running" or st.state == "paused") then     -- stopping a run should not be hidden
      for _, it in ipairs(dStopItems(st)) do items[#items + 1] = it end
    end
    for _, it in ipairs({
      { title = "-" },
      { title = "Dorico windows opened by the bridge:", disabled = true },
      { title = "   leave where they are", checked = not c.screen_uuid, fn = function() setCfg({}) end },
    }) do items[#items + 1] = it end
    for _, scr in ipairs(hs.screen.allScreens()) do
      local u, n = scr:getUUID(), scr:name()
      items[#items + 1] = { title = "   " .. n, checked = c.screen_uuid == u,
        fn = function() setCfg({ screen_uuid = u, screen_name = n }); hs.alert.show("Dorico windows: " .. n, 1.5, scr) end }
    end
    local shown = {}
    for i = 1, #items do if items[i] then shown[#shown + 1] = items[i] end end
    return shown
  end)
end

-- Stepping in (12.12.2026): bring another app to the front while a Dorico job runs, and the job waits before its
-- next keystroke, click or activation of Dorico, so nothing is typed into your app. It goes on when Dorico is in
-- front again, or when keyboard and mouse have been idle for config.json "user_away_resume_seconds" (default 20;
-- then it brings Dorico back itself). The job's answer gets "[interrupted: ...]" on its first line, so a test can
-- repeat that trial. The bridge never takes the front from an app you touched in the last few seconds.
--
-- The user's hand comes first (30.12.2026: a test put the pointer back on Dorico's page list every second, so the user
-- could not even reach the menu bar). In a job of a test queue (see header() above) the user's own mouse or keys
-- (recorded by the event tap at the end of this file) count also with Dorico in front: no click, key, scroll or
-- pointer move until they have been still for the same number of seconds.
-- Ready for testing switched off ends such a job at once, not after its step: its answer is "ERROR (runner)\nSTOPPED: ...".
DORICO_BRIDGE_JOB_DORICO, DORICO_BRIDGE_JOB_INTERRUPTED, DORICO_BRIDGE_JOB_QUEUE = false, nil, false
local NOT_READY = "STOPPED: Ready for testing is off"
local held, lastPointer = {}, nil                  -- buttons and keys a job holds down; where a job put the pointer
-- Ready for testing just switched on means "go": then 2 s without the hand are enough, once and for half a minute; a key
-- or another click says that the user works on after all.
DORICO_BRIDGE_QUICK = nil
local function resumeIdle()
  if DORICO_BRIDGE_QUICK and hs.timer.secondsSinceEpoch() - DORICO_BRIDGE_QUICK < 30 then return 2 end
  return tonumber(cfg().user_away_resume_seconds) or 20
end
local function doricoInFront()
  local f = hs.application.frontmostApplication()
  if not f then return true end
  local n, b = f:name() or "", f:bundleID() or ""
  return n:match("^Dorico") ~= nil or b == "org.hammerspoon.Hammerspoon"
end
local function userElsewhere()
  if not inJob() or not DORICO_BRIDGE_JOB_DORICO or doricoInFront() then return false end
  return hs.host.idleTime() < resumeIdle()
end
-- DORICO_BRIDGE_PRETEND_USER = <time>: until then as if the user were working (a test of all this; ends by itself)
local function handOn()
  local now = hs.timer.secondsSinceEpoch()
  if DORICO_BRIDGE_PRETEND_USER and now < DORICO_BRIDGE_PRETEND_USER then return true end
  local t = DORICO_BRIDGE_UI and DORICO_BRIDGE_UI.hand
  return t ~= nil and now - t < resumeIdle()
end
local function userHand()
  if not inJob() or not DORICO_BRIDGE_JOB_DORICO or not DORICO_BRIDGE_JOB_QUEUE then return false end
  return handOn()
end
-- Dorico takes the front by itself when a project opens or closes, also after `open -g` (30.12.2026). While a job of the
-- queue runs here and the user is working, the user's app gets the front back at once - unless the user went to Dorico
-- (a click or the Command key within the last second).
local userApp
-- one request is not always heard while Dorico is still coming up (30.12.2026: once in six it stayed 1.9 s): look again
local function giveBack(more)
  userApp:activate()
  DORICO_BRIDGE_FRONT_TIMER = more > 0 and hs.timer.doAfter(0.15, function()
    local f = hs.application.frontmostApplication()
    local chose = DORICO_BRIDGE_UI and DORICO_BRIDGE_UI.chose
    if f and (f:name() or ""):match("^Dorico") and handOn() and readyOn()
        and not (chose and hs.timer.secondsSinceEpoch() - chose < 1) then giveBack(more - 1) end
  end) or nil
end
if DORICO_BRIDGE_FRONT_WATCH then DORICO_BRIDGE_FRONT_WATCH:stop() end
DORICO_BRIDGE_FRONT_WATCH = hs.application.watcher.new(function(name, event, app)
  if event ~= hs.application.watcher.activated or not name then return end
  if not name:match("^Dorico") then
    if name ~= "Hammerspoon" then userApp = app end
    return
  end
  local chose = DORICO_BRIDGE_UI and DORICO_BRIDGE_UI.chose
  if chose and hs.timer.secondsSinceEpoch() - chose < 1 then return end
  if userApp and handOn() and hs.fs.attributes(queueNowPath) and readyOn() then
    print(os.date("%H:%M:%S") .. " dorico-bridge: Dorico came to the front by itself, back to " .. tostring(userApp:name()))
    giveBack(12)
  end
end)
DORICO_BRIDGE_FRONT_WATCH:start()
-- a watchdog of a test queue takes a job without progress for a stuck one (closes dialogs, restarts Hammerspoon): a
-- job that waits for the user says so every few seconds in the two files the watchdog looks at
local function stillWaiting(name)
  local f = io.open(out .. "/_running.txt", "w")
  if f then f:write(name .. "\nwaits for the user, " .. os.date("%H:%M:%S") .. "\n"); f:close() end
  write("job_waiting", "OK\nwaits for the user, " .. os.date("%H:%M:%S") .. "\n")
end
-- For steps that only like Dorico in front and need neither mouse nor keys (opening and closing a copy, an export): while
-- this is true they go on behind the user's windows (doricobridge.lua, activateSoft) instead of waiting.
DORICO_BRIDGE_USER_BUSY = function()
  return inJob() and DORICO_BRIDGE_JOB_QUEUE and (userElsewhere() or userHand()) or false
end
local function waitForUser()
  if not (userElsewhere() or userHand()) then DORICO_BRIDGE_QUICK = nil; return false end
  local f = hs.application.frontmostApplication()
  local who, t0 = userElsewhere() and f and f:name() or "mouse or keyboard", os.time()
  print(os.date("%H:%M:%S") .. " dorico-bridge: the user is busy (" .. who .. ") - the job waits")
  show("away")
  local n, rf = 0, io.open(out .. "/_running.txt")
  local name = rf and rf:read("l")
  if rf then rf:close() end
  while userElsewhere() or userHand() do
    if name and n % 5 == 0 then stillWaiting(name) end
    n = n + 1
    jobWait(1)
  end
  DORICO_BRIDGE_QUICK = nil
  local secs = os.time() - t0
  DORICO_BRIDGE_JOB_INTERRUPTED = (DORICO_BRIDGE_JOB_INTERRUPTED and (DORICO_BRIDGE_JOB_INTERRUPTED .. ", ") or "")
    .. who .. " " .. secs .. " s"
  print(os.date("%H:%M:%S") .. string.format(" dorico-bridge: going on after %d s", secs))
  show("busy", false)
  return true
end
local appMT = hs.getObjectMetatable("hs.application")
DORICO_BRIDGE_ORIG_ACTIVATE = DORICO_BRIDGE_ORIG_ACTIVATE or appMT.activate
local origActivate = DORICO_BRIDGE_ORIG_ACTIVATE
appMT.activate = function(self, ...)
  if inJob() and ((self:name() or ""):match("^Dorico")) then waitForUser() end
  return origActivate(self, ...)
end
-- before synthetic input in a job: wait for the user, then make sure the input goes to Dorico
local function beforeInput()
  if not inJob() or not DORICO_BRIDGE_JOB_DORICO then return false end
  local waited = waitForUser()
  DORICO_BRIDGE_JOB_INPUT = true
  if not doricoInFront() then
    local a = hs.application.get("com.steinberg.dorico6")
    if a then origActivate(a); jobWait(0.4) end
  end
  return waited
end
-- for a job that looks before it clicks (hit test): call this first, then nothing waits between the look and the click
DORICO_BRIDGE_BEFORE_INPUT = beforeInput
DORICO_BRIDGE_ORIG_EVENTTAP = DORICO_BRIDGE_ORIG_EVENTTAP or {}
for _, fname in ipairs({ "keyStroke", "keyStrokes", "leftClick", "rightClick", "middleClick" }) do
  local orig = DORICO_BRIDGE_ORIG_EVENTTAP[fname] or hs.eventtap[fname]
  DORICO_BRIDGE_ORIG_EVENTTAP[fname] = orig
  if orig then hs.eventtap[fname] = function(...) beforeInput(); return orig(...) end end
end
-- the same for the pointer and for events a job makes itself (hs.eventtap.scrollWheel posts one too)
DORICO_BRIDGE_ORIG_POINTER = DORICO_BRIDGE_ORIG_POINTER or hs.mouse.absolutePosition
local origPointer = DORICO_BRIDGE_ORIG_POINTER
hs.mouse.absolutePosition = function(...)
  if (...) ~= nil and inJob() then beforeInput(); lastPointer = (...) end
  return origPointer(...)
end
local evMT, EV = hs.getObjectMetatable("hs.eventtap.event"), hs.eventtap.event.types
DORICO_BRIDGE_ORIG_POST = DORICO_BRIDGE_ORIG_POST or evMT.post
local origPost = DORICO_BRIDGE_ORIG_POST
local RELEASE = { [EV.leftMouseUp] = EV.leftMouseDown, [EV.rightMouseUp] = EV.rightMouseDown,
  [EV.otherMouseUp] = EV.otherMouseDown, [EV.keyUp] = EV.keyDown }
local PRESS = {}
for up, down in pairs(RELEASE) do PRESS[down] = up end
evMT.post = function(self, ...)
  if inJob() and DORICO_BRIDGE_JOB_DORICO then
    local kind = self:getType()
    if RELEASE[kind] then
      held[RELEASE[kind]] = nil                    -- a button or key already down always comes up, without waiting
    elseif next(held) == nil then                  -- a drag that has begun is finished
      -- a scroll goes where the pointer is, and the user has just moved it: back to where the job wanted it
      if beforeInput() and kind == EV.scrollWheel and lastPointer then origPointer(lastPointer); jobWait(0.05) end
    end
    if PRESS[kind] then held[kind] = { event = self, app = (...) } end
  end
  return origPost(self, ...)
end
local function releaseHeld()
  for down, h in pairs(held) do
    pcall(function()
      local e = h.event:copy()
      e:setType(PRESS[down])
      if h.app then origPost(e, h.app) else origPost(e) end
    end)
  end
  held, lastPointer = {}, nil
end
-- Ready for testing was switched off: the job of a test queue ends now, wherever it is
stopQueueJob = function()
  if not (DORICO_BRIDGE_JOB_CO and DORICO_BRIDGE_JOB_QUEUE and DORICO_BRIDGE_JOB_DORICO) or readyOn() then return false end
  print(os.date("%H:%M:%S") .. " dorico-bridge: Ready for testing is off - the running job ends now")
  DORICO_BRIDGE_JOB_FAILED(NOT_READY)
  return true
end

-- the job itself; runs inside the job's coroutine (see above), `done` is called once at the end
local function run1(n, done)
  -- modules to load fresh for every job (e.g. a module you are editing): DORICO_BRIDGE_FRESH_MODULES = {"name"}
  for _, m in ipairs(DORICO_BRIDGE_FRESH_MODULES or {}) do package.loaded[m] = nil end
  local path = jobs .. "/" .. n
  local name = n:gsub("%.lua$", "")
  local t0 = hs.timer.secondsSinceEpoch()
  local owner, withoutDorico, queue = header(path)
  local l = lease()
  if l and l.owner ~= owner and not withoutDorico then
    os.rename(path, jobs .. "/done/" .. n)
    write(name, busyText(l) .. "\n")
    return done()
  end
  if queue and not withoutDorico and not readyOn() then
    os.rename(path, jobs .. "/done/" .. n)
    write(name, "ERROR (runner)\n" .. NOT_READY .. "\n")
    return done()
  end
  write("_running", n .. "\n")                     -- if Hammerspoon stops now, the job is not run twice
  DORICO_BRIDGE_JOB_DORICO, DORICO_BRIDGE_JOB_INTERRUPTED, DORICO_BRIDGE_JOB_QUEUE = not withoutDorico, nil, queue
  DORICO_BRIDGE_JOB_INPUT = false
  if not DORICO_BRIDGE_QUIET then
    print(os.date("%H:%M:%S") .. " ▶ job " .. name .. " from " .. tostring(owner or "?") ..
      (withoutDorico and " (no Dorico)" or ""))
  end
  local ok, res = xpcall(function() return dofile(path) end, debug.traceback)
  if not DORICO_BRIDGE_QUIET then
    local r = tostring(res):gsub("%s+", " ")
    print(os.date("%H:%M:%S") .. string.format(" ◀ %s %s (%.1f s) %s", name, ok and "OK" or "ERROR",
      hs.timer.secondsSinceEpoch() - t0, #r > 160 and (r:sub(1, 160) .. "…") or r))
  end
  os.rename(path, jobs .. "/done/" .. n)
  os.remove(out .. "/_running.txt")
  local stepped = DORICO_BRIDGE_JOB_INTERRUPTED and (" [interrupted: " .. DORICO_BRIDGE_JOB_INTERRUPTED .. "]") or ""
  if queue and DORICO_BRIDGE_JOB_INPUT then stepped = " [input]" .. stepped end    -- announce.py: could a hand disturb it?
  DORICO_BRIDGE_JOB_DORICO, DORICO_BRIDGE_JOB_INTERRUPTED = false, nil
  write(name, (ok and "OK" or "ERROR") .. string.format(" (%.1f s)", hs.timer.secondsSinceEpoch() - t0) .. stepped
    .. "\n" .. tostring(res) .. "\n")
  done()
end

-- whatever happens in a job or in the checks around it, the runner must not stay "busy"
local function run(n)
  local finished = false
  local function done()
    if finished then return end
    finished = true
    DORICO_BRIDGE_JOB_CO, DORICO_BRIDGE_JOB_FAILED = nil, nil
    releaseHeld()
    DORICO_BRIDGE_JOB_DORICO, DORICO_BRIDGE_JOB_INTERRUPTED, DORICO_BRIDGE_JOB_QUEUE = false, nil, false
    busy = false
    show(DORICO_BRIDGE_PAUSED and "paused" or "idle")
  end
  local function failed(err)
    pcall(os.rename, jobs .. "/" .. n, jobs .. "/done/" .. n)
    os.remove(out .. "/_running.txt")
    write(n:gsub("%.lua$", ""), "ERROR (runner)\n" .. tostring(err) .. "\n")
    done()
  end
  local co = coroutine.create(function()
    local ok, err = xpcall(function() run1(n, done) end, debug.traceback)
    if not ok then failed(err) end
  end)
  DORICO_BRIDGE_JOB_CO, DORICO_BRIDGE_JOB_FAILED = co, failed
  resumeJob(co)                                    -- runs until the job's first wait, then continues from timers
end

local busySince, readyLook = 0, 0
local function tick()
  if busy then
    if os.time() ~= readyLook then            -- once a second: Ready switched off from the dashboard or the CLI
      readyLook = os.time()
      if stopQueueJob() then return end
    end
    -- safety net: "busy" with no job coroutine for 15 s means the start was lost (never stay busy forever)
    if DORICO_BRIDGE_JOB_CO ~= nil or os.time() - busySince < 15 then return end
    print(os.date("%H:%M:%S") .. " dorico-bridge: runner was busy without a job, back to idle")
    busy = false
    show(DORICO_BRIDGE_PAUSED and "paused" or "idle")
  end
  if DORICO_BRIDGE_PAUSED then return end
  local names = {}
  local ok, iter, dir = pcall(hs.fs.dir, jobs)
  if not ok then return end
  for n in iter, dir do if n:match("%.lua$") then names[#names + 1] = n end end
  table.sort(names)
  if not names[1] then return end
  busy = true
  busySince = os.time()
  local n = names[1]
  local _, withoutDorico = header(jobs .. "/" .. n)
  show("busy", withoutDorico)
  -- let the menu bar redraw before the job starts; the timer is kept referenced (an unreferenced hs.timer can be
  -- garbage-collected before it fires: the job never started and the runner stayed "busy", Mac #2 12.12.2026)
  DORICO_BRIDGE_START_TIMER = hs.timer.doAfter(0.02, function() DORICO_BRIDGE_START_TIMER = nil; run(n) end)
end

-- A job that was running when Hammerspoon stopped (quit, crash, reload during a job) is not run again: it may
-- have done part of its work (opened or saved a project, sent commands). Its caller gets an answer instead.
do
  local f = io.open(out .. "/_running.txt")
  if f then
    local n = (f:read("l") or ""):gsub("%s+$", "")
    f:close()
    os.remove(out .. "/_running.txt")
    if n ~= "" and hs.fs.attributes(jobs .. "/" .. n) then
      os.rename(jobs .. "/" .. n, jobs .. "/done/" .. n)
      write(n:gsub("%.lua$", ""), "ERROR (interrupted)\nHammerspoon stopped while this job was running; it was not "
        .. "run again. Part of it may have happened (check Dorico and the files before repeating it).\n")
    end
  end
end

local dashHost = (hs.execute("uname -n", false) or ""):gsub("%s+$", "")
if dashHost == "" then dashHost = hs.host.localizedName() or "host" end
local dashBusy = false

local lastReady = nil
local function pollDashboard()
  local r = readyOn()                       -- switched from the dashboard or the CLI: redraw the 🧪 mark
  if r ~= lastReady then
    if r and lastReady == false and (readJson(readyPath) or {}).by ~= "menu" then
      DORICO_BRIDGE_QUICK = hs.timer.secondsSinceEpoch()
    end
    lastReady = r
    show(lastState, lastWithout)
  end
  -- _reload.req: new hammerspoon/ files (dorico-lab updater, dashboard "Update & Continue"); only between jobs and
  -- when no agent or test holds the Dorico reservation (a long run makes many jobs; reloading between them broke it)
  local reloadReq = base .. "/_reload.req"
  if hs.fs.attributes(reloadReq) and not busy and not lease() then   -- not inside a reserved run either
    os.remove(reloadReq)
    print(os.date("%H:%M:%S") .. " dorico-bridge: reload requested (new runner files), reloading Hammerspoon")
    hs.timer.doAfter(0.5, hs.reload)
    return
  end
  if dashBusy and (hs.timer.secondsSinceEpoch() - dashStarted) > 120 then
    if dashTask and dashTask:isRunning() then dashTask:terminate() end
    dashTask, dashBusy = nil, false
  end
  if dashBusy then return end
  -- the requests lie on the shared folder: never touch it from here when it is down or hanging (main thread)
  if not (labOn() and shareUp()) then return end
  local www = dashWww()
  if not www then return end
  local c = dConf()
  if not (c.python and c.pythonpath and c.labpath) then return end   -- the dashboard is part of dorico-lab

  local req = www .. "/requests/" .. dashHost .. ".req"
  if hs.fs.attributes(req) then
    os.remove(req)
    dashBusy = true
    local env = {}
    for k, v in pairs(hs.task.new("/usr/bin/true", nil):environment() or {}) do env[k] = v end
    env.PYTHONPATH = (c.labpath and (c.labpath .. ":") or "") .. c.pythonpath
    env.PATH = c.path or env.PATH
    local t = hs.task.new(c.python, function(code, _, err)
      if code ~= 0 then print("dorico-bridge dashboard screenshot failed (" .. tostring(code) .. "): " .. tostring(err)) end
      dashTask, dashBusy = nil, false
    end, {
      "-m", "dorico_lab.cli", "dashboard", "screenshot", "--www", www
    })
    if t then
      t:setEnvironment(env)
      dashTask, dashStarted = t, hs.timer.secondsSinceEpoch()
      if not t:start() then dashTask, dashBusy = nil, false end
    else
      dashBusy = false
    end
    return
  end

  local cmdFile = www .. "/requests/" .. dashHost .. ".cmd.json"
  local attr = hs.fs.attributes(cmdFile)
  if attr and attr.modification and (os.time() - attr.modification) >= 8 then
    local payload = readJson(cmdFile)
    os.remove(cmdFile)
    if payload and type(payload.action) == "string" and payload.action ~= "" then
      runDashboardCli({ "control", payload.action, "--www", www }, payload.action)
    end
  end
end

-- Keep dorico-lab's `dashboard watch` (test-queue scheduler, updater) running on this computer: started when it is
-- not there (after a reboot, a crash, or when a new version restarted itself). discover.json "watch": false = off.
local function ensureWatcher()
  local c = dConf()
  if c.watch == false or not (c.labpath and c.python and c.pythonpath) then return end
  if not (labOn() and shareUp()) then return end      -- lab off (a concert) or the shared folder is not there
  local www = dashWww()
  if not www then return end
  local out = hs.execute("/usr/bin/pgrep -f 'dorico_lab.cli dashboard watch'")
  if out and out:match("%d") then return end
  -- sq, not %q: Lua's %q leaves $ and ` to the shell.
  -- hs.execute outside a job is io.popen + read to EOF on the main thread. With "cd X && nohup ... &" the "&" puts the
  -- whole list in a subshell that keeps the popen pipe as its stdout while it waits for Python, so the read never
  -- ends and Hammerspoon hangs (Mac #2, 27.12.2026). The group "( ... ) > /dev/null 2>&1 < /dev/null &" gives the
  -- subshell no handle on the pipe, so the read returns at once.
  local cmd = string.format("( cd %s && PYTHONPATH=%s PATH=%s PYTHONUNBUFFERED=1 exec nohup %s -m dorico_lab.cli dashboard watch "
    .. "--www %s >> %s 2>&1 ) > /dev/null 2>&1 < /dev/null &", sq(c.labpath), sq(c.labpath .. ":" .. c.pythonpath),
    sq(c.path or os.getenv("PATH") or "/usr/bin:/bin"), sq(c.python), sq(www), sq(dDir .. "/dashboard-watch.log"))
  hs.execute(cmd)
  print(os.date("%H:%M:%S") .. " dorico-bridge: started dorico-lab dashboard watch (test queue, updater)")
end
if DORICO_BRIDGE_WATCH_TIMER then DORICO_BRIDGE_WATCH_TIMER:stop() end
DORICO_BRIDGE_WATCH_TIMER = hs.timer.doEvery(60, ensureWatcher)
hs.timer.doAfter(5, ensureWatcher)

-- Shared-folder watchdog (Kamil 31.12.2026). A dead SMB mount (the server restarted, the network went away) hangs every
-- process that touches it, Hammerspoon too when it does so on its main thread; once that took a hard power-off. So:
--   * Is the server there? A TCP connection to its SMB port (445), which never touches the mount and works over a VPN.
--   * Server there, lab on, not mounted: mount it (password from the keychain; no dialog while the server is away).
--   * Server there and mounted: a child process looks inside the mount; no answer in 8 s = stale: force unmount, then
--     mount again (lab on).
--   * Server gone for 3 looks in a row (about 45 s; a smbd restart is shorter): force unmount, lab on or off, so nothing
--     hangs on it (network down, the computer taken elsewhere). Switching the lab off never unmounts a working share.
-- discover.json "share_url" (smb://user@host/share) switches it on; the mount point comes from "share"
-- (/Volumes/<name>/...). Every command runs as a task in the background: nothing here waits on the main thread.
-- State for the other processes: ~/.dorico-bridge/share-state.json (dorico_bridge.ready.share_usable).
local shareSt = { state = "unknown", fails = 0, lastMount = 0, busy = false, since = os.time(), statBusy = false }
DORICO_BRIDGE_SHARE_TASKS = {}
local function shareConf()
  local c = dConf()
  local url = c.share_url
  if type(url) ~= "string" or url == "" or type(c.share) ~= "string" then return nil end
  local hostPart, shareName = url:match("^smb://([^/]+)/([^/]+)")
  local mp = c.share:match("^(/Volumes/[^/]+)")
  if not hostPart or not shareName or not mp then return nil end
  return { url = url, host = (hostPart:gsub("^.*@", ""):gsub(":%d+$", "")), name = shareName, mount = mp, probe = c.share }
end
shareUp = function()
  if not shareConf() then return true end            -- not watched (no share_url): as before
  return shareSt.state == "up"
end
shareText = function()
  local sc = shareConf()
  if not sc then return "not watched (no share_url in discover.json)" end
  return shareSt.state .. " (" .. sc.host .. ", since " .. os.date("%H:%M", shareSt.since) .. ")"
end
local function shareSet(state, note)
  if state ~= shareSt.state then
    print(os.date("%H:%M:%S") .. " dorico-bridge: shared folder " .. state .. (note and (" - " .. note) or ""))
    shareSt.state, shareSt.since = state, os.time()
    show(lastState, lastWithout)
  end
  local sc = shareConf()
  hs.json.write({ state = state, since = os.date("%Y-%m-%d %H:%M:%S", shareSt.since), time = os.date("%Y-%m-%d %H:%M:%S"),
    host = sc and sc.host or "", mount = sc and sc.mount or "", lab = labOn(), note = note or "" }, shareStatePath, true, true)
end
-- run a command in the background: done(code, stdout) once, or done(nil, "") after `limit` s (a process stuck on a dead
-- mount cannot be killed; it is left behind, and the force unmount frees it)
local function bg(path, args, limit, done)
  local finished, t = false, nil
  t = hs.task.new(path, function(code, so)
    DORICO_BRIDGE_SHARE_TASKS[t] = nil
    if finished then return end
    finished = true
    done(code, so or "")
  end, args)
  if not t or not t:start() then done(-1, ""); return end
  DORICO_BRIDGE_SHARE_TASKS[t] = hs.timer.doAfter(limit, function()   -- kept referenced (garbage collection)
    DORICO_BRIDGE_SHARE_TASKS[t] = nil
    if finished then return end
    finished = true
    pcall(function() t:terminate() end)
    done(nil, "")
  end)
end
local function shareUnmount(sc, reason, after)
  shareSet("unmounting", reason)
  bg("/usr/sbin/diskutil", { "unmount", "force", sc.mount }, 30, function(code)
    shareSet(code == 0 and after or "stale", code == 0 and reason or ("force unmount failed: " .. reason))
    shareSt.busy = false
  end)
end
local function shareWatch()
  local sc = shareConf()
  if not sc or shareSt.busy then return end
  shareSt.busy = true
  bg("/usr/bin/nc", { "-z", "-G", "3", sc.host, "445" }, 8, function(code)
    local reachable = code == 0
    bg("/sbin/mount", {}, 10, function(mc, mo)
      if mc ~= 0 then shareSt.busy = false; return end
      local isMounted = mo:find(" on " .. sc.mount .. " (", 1, true) ~= nil
      if not reachable then
        shareSt.fails = shareSt.fails + 1
        if isMounted and shareSt.fails >= 3 then
          return shareUnmount(sc, "server " .. sc.host .. " not reachable", "down")
        end
        shareSet("down", "server " .. sc.host .. " not reachable (" .. shareSt.fails .. ")")
        shareSt.busy = false
        return
      end
      shareSt.fails = 0
      if not isMounted then
        -- the same share mounted at another place (/Volumes/kb-1 next to a leftover folder): do not add one more.
        -- Other shares of the same server (/Volumes/Web) are not it (Mac #1, 31.12.2026).
        local same = (sc.host .. "/" .. sc.name .. " on "):lower()
        for line in mo:gmatch("[^\n]+") do
          if line:lower():find(same, 1, true) and line:find("smbfs", 1, true) then
            shareSet("not mounted", "mounted elsewhere: " .. line:sub(1, 120))
            shareSt.busy = false
            return
          end
        end
        if labOn() and os.time() - shareSt.lastMount >= 60 then
          shareSt.lastMount = os.time()
          shareSet("mounting")
          bg("/usr/bin/osascript", { "-e", 'mount volume "' .. sc.url .. '"' }, 45, function(oc)
            shareSet(oc == 0 and "up" or "not mounted", oc == 0 and "mounted" or "mount failed")
            shareSt.busy = false
          end)
          return
        end
        shareSet("not mounted", labOn() and nil or "lab off: not mounting")
        shareSt.busy = false
        return
      end
      if shareSt.statBusy then shareSt.busy = false; return end   -- an earlier look still hangs: wait for it
      shareSt.statBusy = true
      bg("/usr/bin/stat", { "-f", "%N", sc.probe }, 8, function(sc2)
        shareSt.statBusy = sc2 == nil and shareSt.statBusy or false
        if sc2 == 0 then
          shareSet("up")
          shareSt.busy = false
        elseif sc2 == nil then
          shareSt.statBusy = false
          shareSt.lastMount = 0
          shareUnmount(sc, "mounted but not answering", "not mounted")
        else
          shareSet("not mounted", "mounted, but " .. sc.probe .. " is not there")
          shareSt.busy = false
        end
      end)
    end)
  end)
end
if DORICO_BRIDGE_SHARE_TIMER then DORICO_BRIDGE_SHARE_TIMER:stop() end
DORICO_BRIDGE_SHARE_TIMER = hs.timer.doEvery(15, shareWatch)
DORICO_BRIDGE_SHARE_FIRST = hs.timer.doAfter(2, shareWatch)
-- after sleep and when the network changes (Wi-Fi, cable, VPN): look again soon instead of within 15 s
if DORICO_BRIDGE_WAKE_WATCH then DORICO_BRIDGE_WAKE_WATCH:stop() end
DORICO_BRIDGE_WAKE_WATCH = hs.caffeinate.watcher.new(function(ev)
  if ev == hs.caffeinate.watcher.systemDidWake then DORICO_BRIDGE_SHARE_SOON = hs.timer.doAfter(5, shareWatch) end
end):start()
if DORICO_BRIDGE_NET_WATCH then DORICO_BRIDGE_NET_WATCH:stop() end
DORICO_BRIDGE_NET_WATCH = hs.network.configuration.open()
if DORICO_BRIDGE_NET_WATCH then
  DORICO_BRIDGE_NET_WATCH:setCallback(function() DORICO_BRIDGE_SHARE_SOON = hs.timer.doAfter(3, shareWatch) end)
  DORICO_BRIDGE_NET_WATCH:monitorKeys({ "State:/Network/Global/IPv4" })
  DORICO_BRIDGE_NET_WATCH:start()
end

-- Lab switched from the menu (or Ready switched on). Off: Ready off and the running test stops, dashboard watch ends;
-- the shared folder stays mounted. On: the watchdog mounts it if needed and the dashboard watch starts.
function DORICO_BRIDGE_SET_LAB(on)
  setLab(on)
  if not on then
    if readyOn() then setReady(false); stopQueueJob() end
    DORICO_BRIDGE_PKILL = hs.task.new("/usr/bin/pkill", nil, { "-f", "dorico_lab.cli dashboard watch" })
    if DORICO_BRIDGE_PKILL then DORICO_BRIDGE_PKILL:start() end
    hs.alert.show("dorico-bridge: lab off - nothing of the test cluster runs here (the shared folder stays)", 3)
  else
    shareSt.lastMount = 0
    hs.alert.show("dorico-bridge: lab on", 2)
    DORICO_BRIDGE_LAB_SOON = hs.timer.doAfter(1, function() shareWatch() end)
    DORICO_BRIDGE_LAB_LATER = hs.timer.doAfter(50, ensureWatcher)
  end
  if not busy then show(DORICO_BRIDGE_PAUSED and "paused" or "idle") end
end

if DORICO_BRIDGE_DASH_TIMER then DORICO_BRIDGE_DASH_TIMER:stop() end
DORICO_BRIDGE_DASH_TIMER = hs.timer.doEvery(3, pollDashboard)

-- A test computer (Ready for testing on) left alone: after a crash Dorico starts with dialogs nobody answers, and
-- the next queue job cannot open its copy (11.12.2026: "An essential component used by Dorico for playback",
-- then "Send Crash Reports to Steinberg"). Every 15 s, while no job runs, answer only these harmless dialogs.
local IDLE_ANSWERS = {
  { text = "crash reports", button = "Don't Send" },
  { text = "essential component", button = "OK" },
  { text = "audio engine is taking longer", button = "Continue to Wait" },
}
local here = (debug.getinfo(1, "S").source or ""):match("^@(.*)/[^/]*$")
DORICO_BRIDGE_IDLE_DB = nil                                    -- loaded again after a reload (new files)
local function answerIdleDialogs()
  if busy or DORICO_BRIDGE_PAUSED or not here or not readyOn() then return end
  local ok, err = pcall(function()
    DORICO_BRIDGE_IDLE_DB = DORICO_BRIDGE_IDLE_DB or dofile(here .. "/doricobridge.lua")
    local DB = DORICO_BRIDGE_IDLE_DB
    if not DB.app() then return end
    for _, d in ipairs(DB.dialogs()) do
      local low = (d.text or ""):lower()
      for _, r in ipairs(IDLE_ANSWERS) do
        local has = false
        for _, b in ipairs(d.buttons or {}) do if b == r.button then has = true end end
        if has and low:find(r.text, 1, true) then
          DB.press(DB.find(d.el, "AXButton", "^" .. r.button:gsub("%p", "%%%0") .. "$", 8))
          print(os.date("%H:%M:%S") .. " dorico-bridge: idle, Ready for testing: answered \"" ..
                (d.text or ""):sub(1, 60) .. "\" with " .. r.button)
          break
        end
      end
    end
  end)
  if not ok then print(os.date("%H:%M:%S") .. " dorico-bridge: idle dialog check failed: " .. tostring(err)) end
end
if DORICO_BRIDGE_IDLE_TIMER then DORICO_BRIDGE_IDLE_TIMER:stop() end
DORICO_BRIDGE_IDLE_TIMER = hs.timer.doEvery(15, answerIdleDialogs)

-- Guard (12.12.2026): a test computer must not end up with ten projects open and a Dorico that no longer answers.
-- Every 20 s, only while Ready for testing is on (never on a computer used for production):
--  * Dorico hangs (Accessibility does not answer) for config.json "hang_restart_seconds" (default 120) and every
--    project known to be open is a work copy -> Dorico is quit (forced if needed) and started again. With a project
--    of the user's open it only warns.
--  * more work copies open than "max_open_projects" (default 2) -> the oldest ones are closed without saving;
--  * nothing runs (no bridge job, no reservation, no test-queue job) and work copies are still open after
--    "idle_close_seconds" (default 120) -> all of them are closed.
-- Work copies: DB.isWorkCopy (exp-*, atlas/fixture copies, projects the bridge created). The user's projects are
-- never closed. State: out/_guard.json; actions: out/_guard.log.
local G = DORICO_BRIDGE_GUARD_STATE or { known = nil, unresp = nil, idleSince = nil, warned = {}, restarting = false }
DORICO_BRIDGE_GUARD_STATE = G
local function glog(msg)
  local line = os.date("%Y-%m-%d %H:%M:%S") .. " " .. msg
  print("dorico-bridge guard: " .. msg)
  local f = io.open(out .. "/_guard.log", "a"); if f then f:write(line .. "\n"); f:close() end
end
local function warnOnce(key, msg)
  if G.warned[key] then return end
  G.warned[key] = true
  glog(msg)
  hs.notify.new({ title = "dorico-bridge", informativeText = msg, withdrawAfter = 0 }):send()
end
local function guardDB()
  DORICO_BRIDGE_IDLE_DB = DORICO_BRIDGE_IDLE_DB or dofile(here .. "/doricobridge.lua")
  DORICO_BRIDGE_IDLE_DB.base = DORICO_BRIDGE_IDLE_DB.base or base
  return DORICO_BRIDGE_IDLE_DB
end
-- a job through the normal queue (a coroutine, never two at once with other jobs)
local function guardJobPending()
  for n in hs.fs.dir(jobs) do if n:match("^zz%-guard%-.*%.lua$") then return true end end
  return false
end
local function queueGuardJob(body, label)
  for n in hs.fs.dir(jobs) do if n:match("^zz%-guard%-.*%.lua$") then return end end   -- one at a time
  local n = "zz-guard-" .. os.date("%Y%m%d-%H%M%S") .. "-" .. label .. ".lua"
  local f = io.open(jobs .. "/.guard.tmp", "w"); if not f then return end
  f:write("-- dorico-bridge owner: dorico-bridge guard\nlocal DB = dofile(" .. string.format("%q", here .. "/doricobridge.lua")
    .. ")\nDB.base = DB.base or " .. string.format("%q", base) .. "\n" .. body .. "\n")
  f:close()
  os.rename(jobs .. "/.guard.tmp", jobs .. "/" .. n)
end
local function restartDorico(why, relaunch)
  if G.restarting then return end
  G.restarting = true
  glog("restarting Dorico: " .. why)
  hs.notify.new({ title = "dorico-bridge", informativeText = "Restarting Dorico: " .. why, withdrawAfter = 0 }):send()
  local DB = guardDB()
  local a = DB.app(); if a then a:kill() end
  hs.timer.doAfter(20, function()
    local b = DB.app(); if b then glog("Dorico did not quit in 20 s, forcing it"); b:kill9() end
    hs.timer.doAfter(8, function()
      G.restarting, G.unresp, G.known, G.idleSince = false, nil, { all = {}, work = {}, user = {} }, nil
      if (relaunch or readyOn()) and not DB.app() then
        glog("starting Dorico again")
        hs.application.launchOrFocusByBundleID(DB.bundle)          -- crash dialogs: answerIdleDialogs
      end
    end)
  end)
end
DORICO_BRIDGE_RESTART_DORICO = restartDorico
local function queueRunning()
  local q = readJson(queueNowPath)
  return q ~= nil and q.title ~= nil and q.title ~= ""
end
local function saveGuard(extra)
  local t = { time = os.date("%Y-%m-%d %H:%M:%S"), ready = readyOn(), busy = busy,
    unresponsive_since = G.unresp and os.date("%H:%M:%S", G.unresp) or nil,
    open = G.known and G.known.all or nil, work_copies = G.known and G.known.work or nil,
    user_projects = G.known and G.known.user or nil }
  for k, v in pairs(extra or {}) do t[k] = v end
  pcall(hs.json.write, t, out .. "/_guard.json", true, true)
end
local function guardTick()
  if G.restarting or not here then return end
  local ok, err = pcall(function()
    if not readyOn() then G.unresp, G.idleSince = nil, nil; os.remove(out .. "/_guard.json"); return end
    local DB = guardDB()
    local c = DB.config()
    local hang = tonumber(c.hang_restart_seconds) or 120
    local idle = tonumber(c.idle_close_seconds) or 120
    local max = tonumber(c.max_open_projects) or 2
    local r = DB.responsive()
    if r == nil then G.unresp, G.idleSince, G.known = nil, nil, { all = {}, work = {}, user = {} }; return saveGuard() end
    if r == false then
      G.unresp = G.unresp or os.time()
      local secs = os.time() - G.unresp
      saveGuard({ hanging_seconds = secs })
      if secs < hang then return end
      if not G.known then
        return warnOnce("hang-unknown", "Dorico has not answered for " .. secs .. " s; which projects are open is "
          .. "not known, so it is not restarted. Quit it yourself or use Restart Dorico in the menu.")
      end
      if #G.known.user > 0 then
        return warnOnce("hang-user", "Dorico has not answered for " .. secs .. " s, but your project "
          .. G.known.user[1] .. " is open: not restarting it.")
      end
      return restartDorico("no answer for " .. secs .. " s (open: " .. #G.known.all .. " work copies)")
    end
    G.unresp, G.warned["hang-unknown"], G.warned["hang-user"] = nil, nil, nil
    G.known = DB.openSummary()
    local n, w = #G.known.all, #G.known.work
    if n > max + 2 then
      warnOnce("many-" .. n, string.format("%d projects open in Dorico (limit %d) - a test does not close its copies; "
        .. "see out/_guard.log", n, max))
    end
    saveGuard()
    if busy or lease() or DORICO_BRIDGE_PAUSED then G.idleSince = nil; return end
    if w > max then
      -- 13.12.2026: closing that fails twice in a row (no fewer copies after a finished guard job), or a greyed-out
      -- File > Close Project, means Dorico itself is stuck: with only work copies open it is restarted instead of
      -- queueing a closing job every few minutes forever (Mac #2 had 11 copies open for 5 hours, queue blocked).
      if not guardJobPending() then
        if G.lastLimitW and w >= G.lastLimitW then G.limitFails = (G.limitFails or 0) + 1 else G.limitFails = 0 end
        G.lastLimitW = w
        local en = DB.closeProjectEnabled and DB.closeProjectEnabled()
        if en == false then G.limitFails = math.max(G.limitFails, 1) end
        if G.limitFails >= 2 and #G.known.user == 0 then
          G.limitFails, G.lastLimitW = 0, nil
          return restartDorico(string.format("%d work copies open and closing them fails (File > Close Project %s)",
            w, en == false and "disabled" or "enabled"))
        end
      end
      glog(string.format("%d work copies open (limit %d), closing the oldest", w, max))
      return queueGuardJob("return table.concat(DB.limitOpen(" .. max .. "), ', ')", "limit")
    end
    G.limitFails, G.lastLimitW = 0, nil
    if w == 0 or queueRunning() then G.idleSince = nil; return end
    G.idleSince = G.idleSince or os.time()
    if os.time() - G.idleSince >= idle then
      G.idleSince = nil
      glog("nothing runs, closing " .. w .. " work copies: " .. table.concat(G.known.work, ", "))
      queueGuardJob("return table.concat(DB.limitOpen(0), ', ')", "idle")
    end
  end)
  if not ok then print(os.date("%H:%M:%S") .. " dorico-bridge: guard failed: " .. tostring(err)) end
end
DORICO_BRIDGE_GUARD_NOW = guardTick
DORICO_BRIDGE_CLOSE_COPIES = function() queueGuardJob("return table.concat(DB.limitOpen(0), ', ')", "menu") end
if DORICO_BRIDGE_GUARD_TIMER then DORICO_BRIDGE_GUARD_TIMER:stop() end
DORICO_BRIDGE_GUARD_TIMER = hs.timer.doEvery(20, guardTick)

-- "Now testing" strip (13.12.2026): a dark band at the bottom of Dorico's screen saying what the running test does
-- now and why, written by the test itself (dorico-lab dorico_lab/now_testing.py -> ~/.dorico-bridge/now-testing.json).
-- Shown only while Ready for testing is on and a bridge or test-queue job runs; hidden when the file is older than
-- 15 minutes. Its height is set like a taskbar: drag its top edge (kept in config.json "now_strip_height",
-- 24-600 px); a taller band also lists the trials before. DB.placeWindows keeps Dorico's windows above it
-- (DORICO_BRIDGE_NOW_STRIP = its height), so it never covers what the test clicks or reads.
-- config.json "now_strip": false turns it off.
local NOW_PATH = bridgeHome .. "/now-testing.json"
local NOW_MIN, NOW_MAX, NOW_GRIP = 24, 600, 7
local nowCanvas, nowStamp, nowDrag, nowDrawnH = nil, nil, nil, nil
DORICO_BRIDGE_NOW_HISTORY = DORICO_BRIDGE_NOW_HISTORY or {}
local function nowHeight()
  local h = tonumber(guardDB().config().now_strip_height) or 40
  return math.max(NOW_MIN, math.min(NOW_MAX, math.floor(h)))
end
local function nowSaveHeight(h)
  local DB = guardDB()
  if not DB.base then return end
  local c = DB.config(); c.now_strip_height = h
  pcall(hs.json.write, c, DB.base .. "/config.json", true, true)
end
local function nowHide()
  if nowCanvas and not nowDrag then nowCanvas:delete(); nowCanvas = nil end
  nowStamp = nil
end
local function nowScreenFrame()
  local DB = guardDB()
  local scr = (DB.preferredScreen and DB.preferredScreen()) or hs.screen.primaryScreen()
  return scr:frame()
end
-- Right corner of the strip (Kamil 13.12): how long the job runs, when it last did something, its ETA and a rough ETA
-- of the whole queue for this Mac. Read from the share's jobs/ at most once a minute (cached).
-- The share's jobs/ folder: discover.json "jobs", else next to "share" (.../share -> .../jobs), like the dashboard's www.
local function jobsDir()
  local c = dConf()
  if c.jobs and c.jobs ~= "" then return c.jobs end
  if c.share and c.share ~= "" then return c.share:gsub("/+$", ""):gsub("/[^/]+$", "") .. "/jobs" end
  return nil
end
-- 30.12.2026: these numbers were read here, on Hammerspoon's main thread, once a minute: one small file per job ever
-- queued (about 2000 on the share). While that went on, 20 s and more, nothing else in Hammerspoon ran, and a job that
-- needs 0.0 s waited 23 s for its turn. Now hammerspoon/now_stats.py reads them in a process of its own, never two at
-- once, and the strip shows the last answer.
local nowStatsCache, nowStatsAt = {}, 0
DORICO_BRIDGE_NOW_STATS_TASK = DORICO_BRIDGE_NOW_STATS_TASK or nil
local function nowStats()
  local task = DORICO_BRIDGE_NOW_STATS_TASK
  if task and task:isRunning() then
    if os.time() - nowStatsAt > 300 then task:terminate() end
    return nowStatsCache
  end
  if os.time() - nowStatsAt < 60 then return nowStatsCache end
  nowStatsAt = os.time()
  local dir, c = jobsDir(), dConf()
  if not dir or not here or not shareUp() then return nowStatsCache end
  local t = hs.task.new(c.python or "/usr/bin/python3", function(code, so)
    local ok, r = pcall(hs.json.decode, so or "")
    nowStatsCache = (code == 0 and ok and r) or {}
    DORICO_BRIDGE_NOW_STATS_TASK = nil
  end, { here .. "/now_stats.py", dir, queueNowPath, hs.host.localizedName() or "", (hs.host.names() or {})[1] or "" })
  if t and t:start() then DORICO_BRIDGE_NOW_STATS_TASK = t end
  return nowStatsCache
end
local function nowDraw(t, h)
  local fr = nowScreenFrame()
  local rect = { x = fr.x, y = fr.y + fr.h - h, w = fr.w, h = h }
  if not nowCanvas then
    nowCanvas = hs.canvas.new(rect)
    nowCanvas:level(hs.canvas.windowLevels.status)
    nowCanvas:behavior({ "canJoinAllSpaces", "stationary" })
    nowCanvas:canvasMouseEvents(true, true, false, false)
    nowCanvas:mouseCallback(function(_, msg, _, x, y)
      if msg ~= "mouseDown" then return end
      if y > NOW_GRIP then
        if x < 60 and y < 40 then                         -- the ▶ / ▼ arrow: unfold / fold the description
          DORICO_BRIDGE_NOW_EXPANDED = not DORICO_BRIDGE_NOW_EXPANDED
          nowStamp = nil
          if not DORICO_BRIDGE_NOW_EXPANDED and nowCanvas then
            local f = nowScreenFrame(); local hh = nowHeight()
            nowCanvas:frame({ x = f.x, y = f.y + f.h - hh, w = f.w, h = hh })
          end
          if DORICO_BRIDGE_NOW_TICK then DORICO_BRIDGE_NOW_TICK() end
        end
        return
      end
      -- drag the top edge: follow the mouse until the button is released
      nowDrag = hs.eventtap.new({ hs.eventtap.event.types.leftMouseDragged, hs.eventtap.event.types.leftMouseUp },
        function(ev)
          local f = nowScreenFrame()
          local p = hs.mouse.absolutePosition()
          local nh = math.max(NOW_MIN, math.min(NOW_MAX, math.floor(f.y + f.h - p.y)))
          if nowCanvas then nowCanvas:frame({ x = f.x, y = f.y + f.h - nh, w = f.w, h = nh }) end
          DORICO_BRIDGE_NOW_STRIP = nh
          if ev:getType() == hs.eventtap.event.types.leftMouseUp then
            if nowDrag then nowDrag:stop() end
            nowDrag = nil
            nowSaveHeight(nh)
            nowStamp = nil                                -- redraw the text for the new height
          end
          return false
        end)
      nowDrag:start()
    end)
  else
    nowCanvas:frame(rect)
  end
  local function has(s) return s and s ~= "" end
  -- 13.12 (Kamil): the description may be long. Click ▶ to unfold the strip to its full text (▼ folds it back);
  -- a strip made taller by its edge also wraps the text instead of cutting it.
  local expanded = DORICO_BRIDGE_NOW_EXPANDED == true
  local big = math.max(13, math.min(22, math.floor(nowHeight() * 0.3)))
  local small = math.max(11, big - 2)
  local line1 = (expanded and "▼ " or "▶ ") .. (t.what or "?") .. (has(t.where) and ("    @ " .. t.where) or "")
  local tail = {}
  if has(t.why) then tail[#tail + 1] = t.why end
  if has(t.step) then tail[#tail + 1] = t.step end
  if has(t.job) then tail[#tail + 1] = t.job end
  if has(t.job_id) and not (t.job or ""):find(t.job_id, 1, true) then tail[#tail + 1] = "job " .. t.job_id end
  if has(t.disturbed) then table.insert(tail, 1, "⚠ " .. t.disturbed) end
  if type(t.bridge) == "table" and (t.bridge.command or t.bridge.other) then
    local ago = t.bridge.epoch and math.max(0, os.time() - t.bridge.epoch) or nil
    tail[#tail + 1] = "bridge -> Dorico: " .. (t.bridge.command or t.bridge.other)
      .. (ago and ("  (" .. ago .. " s ago, " .. tostring(t.bridge.n or "?") .. " sent)") or "")
  end
  local why = table.concat(tail, "   ·   ")
  -- right corner first: it decides how wide the text on the left may be
  local okS, S = pcall(nowStats)
  local RW, r = 0, {}
  if okS and S and (S.runs or S.waiting) then
    if S.runs then r[#r + 1] = "running " .. S.runs .. (S.lastStep and ("  ·  last step " .. S.lastStep) or "") end
    if S.eta or S.progress then r[#r + 1] = "job ETA " .. (S.eta or "?") .. (S.progress and ("  (" .. S.progress .. ")") or "") end
    if S.waiting then r[#r + 1] = "queue: " .. S.waiting .. " waiting  ·  all done ~" .. (S.etaAll or "?") end
    RW = math.min(620, math.floor(fr.w * 0.3))
  end
  local textW = fr.w - 24 - (RW > 0 and RW + 16 or 0)
  local function linesOf(text, size)
    local ok, sz = pcall(hs.drawing.getTextDrawingSize, text, { size = size })
    if not ok or not sz or not sz.w then return 1 end
    return math.max(1, math.ceil(sz.w * 1.04 / textW))
  end
  local L1, LH1, LH2 = linesOf(line1, big), big + 5, small + 5
  local W = has(why) and linesOf(why, small) or 0
  local hist = DORICO_BRIDGE_NOW_HISTORY
  local l1, lw
  if expanded then
    l1, lw = L1, W
    local need = 6 + l1 * LH1 + 4 + lw * LH2 + 8
    if #hist > 0 then need = need + (math.min(#hist, 12) + 1) * (small + 4) + 4 end
    need = math.max(need, #r * LH2 + 12, h)
    h = math.min(NOW_MAX, need)
    rect = { x = fr.x, y = fr.y + fr.h - h, w = fr.w, h = h }
    nowCanvas:frame(rect)                    -- over the windows for now; DORICO_BRIDGE_NOW_STRIP keeps the folded height
  else
    if h < 70 then
      l1, lw = 1, (W > 0 and 1 or 0)
    else
      local rows = h - 12
      l1 = math.max(1, math.min(L1, math.floor((rows - (W > 0 and LH2 or 0)) / LH1)))
      lw = math.max(W > 0 and 1 or 0, math.min(W, math.floor((rows - l1 * LH1) / LH2)))
    end
  end
  local els = {
    { type = "rectangle", action = "fill", fillColor = { white = 0.08, alpha = expanded and 0.96 or 0.9 } },
    { type = "rectangle", action = "fill", fillColor = { white = 0.35, alpha = 0.9 },    -- the grip (drag to resize)
      frame = { x = 0, y = 0, w = rect.w, h = 2 } },
    { type = "text", text = line1, textSize = big, textColor = { white = 1 },
      frame = { x = 12, y = 4, w = textW, h = l1 * LH1 + 2 },
      textLineBreak = (l1 > 1) and "wordWrap" or "truncateTail" },
  }
  if RW > 0 then
    local rl = math.max(1, math.min(#r, math.floor((h - 6) / LH2)))
    local shown = {}
    for i = 1, rl do shown[i] = r[i] end
    els[#els + 1] = { type = "text", text = table.concat(shown, "\n"), textSize = small,
      textColor = { white = 0.85 }, textAlignment = "right",
      frame = { x = rect.w - RW - 12, y = 6, w = RW, h = h - 8 }, textLineBreak = "truncateTail" }
  end
  local y = 4 + l1 * LH1 + 4
  if lw > 0 then
    els[#els + 1] = { type = "text", text = why, textSize = small, textColor = { white = 0.75 },
      frame = { x = 12, y = y, w = textW, h = LH2 * lw + 2 },
      textLineBreak = (lw > 1) and "wordWrap" or "truncateTail" }
    y = y + LH2 * lw + 6
  end
  if h - y >= small + 6 and #hist > 0 then
    local hl = {}
    for i = #hist, 1, -1 do
      if (#hl + 2) * (small + 4) > h - y - 4 then break end
      hl[#hl + 1] = hist[i]
    end
    els[#els + 1] = { type = "text", text = "earlier:\n" .. table.concat(hl, "\n"), textSize = small - 1,
      textColor = { white = 0.55 }, frame = { x = 12, y = y, w = textW, h = h - y - 2 },
      textLineBreak = "truncateTail" }
  end
  nowCanvas:replaceElements(table.unpack(els))
  nowCanvas:show()
end
local nowLast = nil
local function nowTick()
  if nowDrag then return end
  local attr = hs.fs.attributes(NOW_PATH)
  local DB = guardDB()
  if DB.config().now_strip == false then DORICO_BRIDGE_NOW_STRIP = nil; return nowHide() end
  local h = nowHeight()
  DORICO_BRIDGE_NOW_STRIP = h
  if not readyOn() or not (busy or queueRunning()) then
    return nowHide()
  end
  -- 13.12 (Mac #2): the strip hid itself when the test wrote nothing for 15 min - exactly when a test hung on a dialog
  -- ("playback template") and the strip was most needed. Now it stays: the queue job's title, how long without news
  -- and the dialog Dorico waits on (looked up every 30 s).
  local stale = not attr or os.time() - attr.modification > 900
  local stamp = (stale and "silent" or tostring(attr.modification)) .. ":" .. math.floor(os.time() / 30)
  stamp = stamp .. (DORICO_BRIDGE_NOW_EXPANDED and ":open" or "")
  if nowCanvas and nowStamp == stamp and nowDrawnH == h then return end
  local t
  if stale then
    local q = readJson(queueNowPath) or {}
    local mins = attr and math.floor((os.time() - attr.modification) / 60) or nil
    -- 14.12 (Kamil): the bridge, not the test, says what goes to Dorico (dorico_bridge/announce.py refreshes
    -- now-testing.json with every command), so a stale file means nothing went to Dorico at all.
    local cur = readJson(NOW_PATH) or {}
    local last = type(cur.bridge) == "table" and (cur.bridge.command or cur.bridge.other) or nil
    local why = mins and ("nothing sent to Dorico through the bridge for " .. mins .. " min"
      .. (last and ("  (last: " .. last .. ")") or "")) or "the test has not said what it tests (the bridge refuses it)"
    local ok, ds = pcall(DB.dialogs)
    if ok and ds and ds[1] then
      why = "DORICO WAITS ON A DIALOG: " .. ds[1].text:sub(1, 160) .. " [" .. table.concat(ds[1].buttons, " / ") .. "]   ·   " .. why
    end
    t = { what = q.title or cur.what or "test running", why = why, job = q.id and ("queue job " .. q.id) or "" }
  else
    t = readJson(NOW_PATH) or {}
  end
  local fresh = nowStamp ~= stamp
  nowStamp, nowDrawnH = stamp, h
  local key = (t.what or "") .. "|" .. (t.where or "")
  if fresh and nowLast and nowLast.key ~= key then
    local hist = DORICO_BRIDGE_NOW_HISTORY
    hist[#hist + 1] = os.date("%H:%M ") .. nowLast.text
    while #hist > 40 do table.remove(hist, 1) end
  end
  nowLast = { key = key, text = (t.what or "?") .. ((t.where and t.where ~= "") and ("  @ " .. t.where) or "") }
  nowDraw(t, h)
end
DORICO_BRIDGE_NOW_TICK = function() local ok, err = pcall(nowTick); if not ok then print("dorico-bridge now strip: " .. tostring(err)) end end
if DORICO_BRIDGE_NOW_TIMER then DORICO_BRIDGE_NOW_TIMER:stop() end
DORICO_BRIDGE_NOW_TIMER = hs.timer.doEvery(1, DORICO_BRIDGE_NOW_TICK)

if DORICO_BRIDGE_TIMER then DORICO_BRIDGE_TIMER:stop() end
DORICO_BRIDGE_TIMER = hs.timer.doEvery(0.2, tick)     -- was 1 s: every step of an export waited for it
show(DORICO_BRIDGE_PAUSED and "paused" or "idle")

-- 14.12 (Kamil): mark the test steps during which the user touched the mouse or keyboard, so the computer can be
-- used while tests run and the disturbed results are known. A passive event tap (it never blocks or changes an
-- event) records bursts of input whose source is not a test: events posted by Hammerspoon itself (clicks, keys,
-- scrolls of the tests) and by dialogwatch carry their process id and are skipped; hardware events and remote
-- control (Screen Sharing) count. ~/.dorico-bridge/user-input.json, written at most once a second; dorico-bridge
-- announce.py reads it for every step of a queue job.
-- Only on a test computer: when discover.json has "labpath" (the dorico-lab test queue runs here) and does not say
-- "user_input": false. It stores only kinds and counts of events (mouse, click, scroll, key) and the name of the
-- process that posted them, never which keys or where; nothing leaves the computer. Elsewhere it is off.
local USER_INPUT_PATH = bridgeHome .. "/user-input.json"
DORICO_BRIDGE_UI = DORICO_BRIDGE_UI or { bursts = {}, dirty = false, names = {} }
local UI = DORICO_BRIDGE_UI
local uiOwnPid = hs.processInfo.processID
local UI_T, UI_P = hs.eventtap.event.types, hs.eventtap.event.properties
local UI_SYNTHETIC = { Hammerspoon = true, dialogwatch = true }
local UI_KIND = { [UI_T.mouseMoved] = "mouse", [UI_T.leftMouseDragged] = "mouse", [UI_T.rightMouseDragged] = "mouse",
  [UI_T.leftMouseDown] = "click", [UI_T.rightMouseDown] = "click", [UI_T.otherMouseDown] = "click",
  [UI_T.scrollWheel] = "scroll", [UI_T.keyDown] = "key", [UI_T.flagsChanged] = "key" }
local function uiSource(pid)
  if not pid or pid == 0 then return "hardware" end
  if UI.names[pid] == nil then
    local out = hs.execute("/bin/ps -p " .. math.floor(pid) .. " -o comm= 2>/dev/null") or ""
    UI.names[pid] = (out:gsub("%s+$", "")):match("([^/]+)$") or ("pid " .. pid)
  end
  return UI.names[pid]
end
local uiFront, uiFrontAt = false, 0
local function uiDoricoFront()               -- looked up at most twice a second: scrolling makes 100 events a second
  local now = hs.timer.secondsSinceEpoch()
  if now - uiFrontAt > 0.5 then
    local f = hs.application.frontmostApplication()
    uiFront, uiFrontAt = f ~= nil and (f:name() or ""):match("^Dorico") ~= nil, now
  end
  return uiFront
end
local function uiEvent(e)
  local ok, pid = pcall(function() return e:getProperty(UI_P.eventSourceUnixProcessID) end)
  pid = ok and pid or 0
  if pid == uiOwnPid then return end
  local src = uiSource(pid)
  if UI_SYNTHETIC[src] then return end
  local kind = UI_KIND[e:getType()] or "other"
  local now = hs.timer.secondsSinceEpoch()
  local b = UI.bursts[#UI.bursts]
  if not b or now - b.to > 3 then
    b = { from = now, to = now, kinds = {}, src = src, dorico = 0 }
    UI.bursts[#UI.bursts + 1] = b
    while #UI.bursts > 300 do table.remove(UI.bursts, 1) end
  end
  b.to = now
  b.kinds[kind] = (b.kinds[kind] or 0) + 1
  if not (b.src or ""):find(src, 1, true) then b.src = (b.src or "") .. "," .. src end
  -- the hand is on the mouse or the keys (one or two stray moves are a table that shook)
  if kind ~= "mouse" or b.kinds.mouse >= 3 then UI.hand = now end
  if kind == "click" or (e:getType() == UI_T.flagsChanged and (e:getFlags() or {}).cmd) then UI.chose = now end
  if kind ~= "mouse" then
    DORICO_BRIDGE_QUICK = nil
    -- clicks, keys and scrolls that Dorico got: only they can change what a test without mouse and keys does
    if uiDoricoFront() then
      b.dorico = b.dorico + 1
    elseif kind == "click" then                                 -- the click that brings Dorico to the front
      UI.look = hs.timer.doAfter(0.4, function()
        uiFrontAt = 0
        if uiDoricoFront() then b.dorico = b.dorico + 1; UI.dirty = true end
      end)
    end
  end
  UI.dirty = true
end
local function uiFlush()
  if UI.tap and not UI.tap:isEnabled() then UI.tap:start() end     -- macOS disables a tap that was too slow once
  if not UI.dirty then return end
  UI.dirty = false
  local last = UI.bursts[#UI.bursts]
  hs.json.write({ updated = hs.timer.secondsSinceEpoch(), last = last and last.to or nil, bursts = UI.bursts },
    USER_INPUT_PATH, false, true)
end
if UI.tap then UI.tap:stop() end
if UI.timer then UI.timer:stop() end
UI.tap, UI.timer = nil, nil
local uiConf = dConf()
if uiConf.labpath and uiConf.user_input ~= false then
UI.tap = hs.eventtap.new({ UI_T.mouseMoved, UI_T.leftMouseDragged, UI_T.rightMouseDragged, UI_T.leftMouseDown,
  UI_T.rightMouseDown, UI_T.otherMouseDown, UI_T.scrollWheel, UI_T.keyDown, UI_T.flagsChanged },
  function(e) pcall(uiEvent, e); return false end)
UI.tap:start()
UI.timer = hs.timer.doEvery(1, function() pcall(uiFlush) end)
end

write("_bridge", "runner loaded " .. os.date("%Y-%m-%d %H:%M:%S") .. " accessibility=" .. tostring(hs.accessibilityState()) .. "\n")
