-- doricobridge.lua - Hammerspoon side of dorico-bridge (macOS).
--
-- 1. A job queue: every second, each *.lua file dropped into <base>/jobs is run once inside Hammerspoon;
--    its return value goes to <base>/out/<name>.txt ("OK (1.2 s)\n<result>" or "ERROR ...").
--    This lets an agent that can only write files (a sandbox, a VM, a remote session) drive the Mac.
-- 2. Helpers to drive Dorico without screenshots: open/close projects, run Dorico commands,
--    export PDFs, read window titles and the status bar through the Accessibility API.
--
-- Install: put this file next to your Hammerspoon config and add to ~/.hammerspoon/init.lua:
--     DB = dofile("/path/to/doricobridge.lua")
--     DB.start("/path/to/bridge-folder")        -- folder with jobs/ and out/ (created if missing)
-- Hammerspoon needs Accessibility permission. Dorico commands are run through Dorico's own Lua
-- (Script > Run Last Script), so run any script once with Script > Run Script... after installing.
--
-- SECURITY: whoever can write into <base>/jobs can run code on this Mac. Keep the folder private.

local M = {}
local ax = require("hs.axuielement")

-- A Dorico that hangs (too many projects, a beachball) answers no Accessibility call; macOS waits 6 s for each one,
-- and Hammerspoon with it, menu bar included. 3 s is plenty for a Dorico that answers (12.12.2026).
M.axTimeout = 3
pcall(function() ax.systemWideElement():setTimeout(M.axTimeout) end)

M.bundle = "com.steinberg.dorico6"
M.audioBundle = "com.steinberg.app.vstaudioengine"
M.base = nil
M.script = nil        -- Lua file executed by Dorico via Script > Run Last Script
M.logfile = os.getenv("HOME") .. "/Library/Application Support/Steinberg/Dorico 6/application.log"

-------------------------------------------------------------------------- queue
local function write(path, text) local f = io.open(path, "w"); if f then f:write(text); f:close() end end
-- One shell word: in single quotes, a ' inside as '\'' (13.12.2026: in double quotes a project named
-- "x $(...).dorico" ran the command between the parentheses when the bridge opened it).
local function shq(s) return "'" .. tostring(s):gsub("'", "'\\''") .. "'" end
M.shq = shq

function M.start(base)
  M.base = base
  M.script = base .. "/dorico_command.lua"
  hs.fs.mkdir(base); hs.fs.mkdir(base .. "/jobs"); hs.fs.mkdir(base .. "/jobs/done"); hs.fs.mkdir(base .. "/out")
  package.path = base .. "/?.lua;" .. package.path
  local busy = false
  M.timer = hs.timer.doEvery(1, function()
    if busy then return end
    local names = {}
    for n in hs.fs.dir(base .. "/jobs") do if n:match("%.lua$") then names[#names + 1] = n end end
    table.sort(names)
    if not names[1] then return end
    busy = true
    local n = names[1]; local path = base .. "/jobs/" .. n; local name = n:gsub("%.lua$", "")
    local t0 = hs.timer.secondsSinceEpoch()
    local ok, res = xpcall(function() return dofile(path) end, debug.traceback)
    os.rename(path, base .. "/jobs/done/" .. n)
    write(base .. "/out/" .. name .. ".txt", (ok and "OK" or "ERROR") ..
      string.format(" (%.1f s)\n", hs.timer.secondsSinceEpoch() - t0) .. tostring(res) .. "\n")
    busy = false
  end)
  write(base .. "/out/_bridge.txt", "doricobridge loaded " .. os.date("%Y-%m-%d %H:%M:%S") ..
    " accessibility=" .. tostring(hs.accessibilityState()) .. "\n")
  return M
end

-------------------------------------------------------------------------- basics
function M.app() return hs.application.get(M.bundle) end
-- Inside a job of runner.lua hs.timer.usleep hands control back to Hammerspoon (the job is a coroutine), so the menu
-- bar answers while a job waits; elsewhere it blocks as before.
function M.sleep(s) hs.timer.usleep(math.floor(s * 1e6)) end
-- Wait until fn() is true, looking every `step` s, at most `timeout` s; returns its value (30.12.2026: fixed waits of
-- 0.5-1 s after every click made up a third of an export).
function M.waitFor(fn, timeout, step)
  local t_end = hs.timer.secondsSinceEpoch() + (timeout or 1)
  while true do
    local v = fn()
    if v then return v end
    if hs.timer.secondsSinceEpoch() >= t_end then return nil end
    M.sleep(step or 0.1)
  end
end
-- Preferred screen for Dorico windows: <bridge folder>/config.json {"screen_uuid", "screen_name"},
-- chosen in the runner's menu-bar menu. Without it windows stay where they are.
function M.preferredScreen()
  local c = M.base and hs.json.read(M.base .. "/config.json") or nil
  if not c or not c.screen_uuid then return nil end
  for _, scr in ipairs(hs.screen.allScreens()) do if scr:getUUID() == c.screen_uuid then return scr end end
  for _, scr in ipairs(hs.screen.allScreens()) do if scr:name() == c.screen_name then return scr end end
  return nil                                     -- that screen is not connected now: leave windows alone
end
function M.placeWindows()
  local a = M.app()
  if not a then return false end
  local scr = M.preferredScreen()
  local strip = tonumber(DORICO_BRIDGE_NOW_STRIP)      -- runner.lua's "now testing" strip: keep it uncovered
  if not scr and not (strip and strip > 0) then return false end
  local moved = false
  for _, w in ipairs(a:allWindows()) do
    if w:isStandard() then
      if scr and w:screen() ~= scr then w:moveToScreen(scr, false, true, 0); moved = true end
      if strip and strip > 0 and not w:isFullScreen() then
        local sf, wf = w:screen():frame(), w:frame()
        local limit = sf.y + sf.h - strip
        if wf.y + wf.h > limit + 1 then
          wf.h = math.max(300, limit - wf.y); w:setFrame(wf, 0); moved = true
        end
      end
    end
  end
  if moved then M.sleep(0.4) end
  return moved
end
function M.activate() local a = M.app(); if a then M.placeWindows(); a:activate(); M.sleep(0.4) end; return a end
-- The user is working now and this is a job of a test queue (runner.lua): do not take the front.
function M.userBusy() return DORICO_BRIDGE_USER_BUSY ~= nil and DORICO_BRIDGE_USER_BUSY() end
-- Dorico to the front for steps that need neither mouse nor keys: while the user works they go on in the background.
function M.activateSoft() if M.userBusy() then return M.app() end; return M.activate() end
function M.menu(path) return M.app():selectMenuItem(path) end
local function A(e, n) local ok, v = pcall(function() return e:attributeValue(n) end); if ok then return v end end
M.attr = A
-- nil while Dorico is not running (ax.applicationElement(nil) raised, e.g. in projects() before a roundtrip)
function M.axapp() local a = M.app(); return a and ax.applicationElement(a) or nil end
function M.text(e)
  local t = {}
  for _, n in ipairs({ "AXTitle", "AXValue", "AXDescription" }) do
    local v = A(e, n); if type(v) == "string" and v ~= "" then t[#t + 1] = v end
  end
  return table.concat(t, " | ")
end
function M.findAll(root, role, pat, maxDepth, limit, skip)      -- skip: { AXRole = true } whose children are not walked
  local res, n = {}, 0
  local function walk(e, d)
    if n > (limit or 8000) or d > (maxDepth or 14) then return end
    n = n + 1
    local r = A(e, "AXRole")
    if r ~= "AXMenuBar" then
      if (not role or r == role) and (not pat or M.text(e):find(pat)) then res[#res + 1] = e end
      local kids = not (skip and skip[r]) and A(e, "AXChildren")
      if type(kids) == "table" then for _, k in ipairs(kids) do walk(k, d + 1) end end
    end
  end
  walk(root, 0)
  return res
end
function M.find(root, role, pat, maxDepth) return M.findAll(root, role, pat, maxDepth)[1] end
function M.press(e) return e and e:performAction("AXPress") end

-- pattern tolerant to NFC/NFD differences in accented characters
function M.loose(name)
  local out, i = {}, 1
  while i <= #name do
    local c = name:sub(i, i)
    if c:byte() >= 128 then
      while i <= #name and name:byte(i) >= 128 do i = i + 1 end
      if #out > 0 and out[#out]:match("^%a$") then out[#out] = "" end
      out[#out + 1] = ".-"
    else
      out[#out + 1] = c:gsub("[%^%$%(%)%%%.%[%]%*%+%-%?]", "%%%0"); i = i + 1
    end
  end
  return table.concat(out)
end

function M.windows()
  local t = {}
  if not M.app() then return "Dorico is not running" end
  for _, w in ipairs(A(M.axapp(), "AXWindows") or {}) do t[#t + 1] = (A(w, "AXTitle") or "?") end
  return table.concat(t, "\n")
end
-- project windows are titled "Flow 1 in <project>"
-- Project (score) windows: standard windows other than the Hub and Dorico's tool windows. Their title is
-- "Flow N in <project>" or just "<project>" (both seen in 6.2.40), with " – 2" for a second window.
local TOOL_WINDOWS = { ["Steinberg Hub"] = true, ["Mixer"] = true, ["Transport"] = true, ["Video"] = true, ["Key Editor"] = true }
function M.projectName(title)
  if not title or title == "" or TOOL_WINDOWS[title] then return nil end
  -- Layouts > Override Flow Headings opens a standard window titled "Override Flow Headings – <layout>" (6.2.40, KNOWLEDGE LIVE-53)
  if title == "Override Flow Headings" or title:sub(1, #"Override Flow Headings – ") == "Override Flow Headings – " then return nil end
  local name = title:match("^Flow %d+ in (.+)$") or title
  return (name:gsub(" %– %d+$", ""))
end
local function docName(url)
  if not url then return nil end
  local s = url:gsub("%%(%x%x)", function(h) return string.char(tonumber(h, 16)) end)
  return s:match("([^/]+)%.dorico$")
end
function M.projects()
  local out = {}
  for _, w in ipairs(A(M.axapp(), "AXWindows") or {}) do
    if A(w, "AXSubrole") == "AXStandardWindow" then
      local name = docName(A(w, "AXDocument")) or M.projectName(A(w, "AXTitle"))
      if name then out[#out + 1] = { w = w, name = name } end
    end
  end
  return out
end


-------------------------------------------------------------------------- open projects: limit and hangs
-- The bridge's own work copies may be closed without saving at any time: experiment copies (exp-...), atlas copies
-- of fixtures (<host>-F08-..., <host>-A3-..., F01-..., atlas-...), projects the bridge created from the Hub
-- (out/_created.json) and names matching config.json "disposable_patterns" (Lua patterns). Everything else is the
-- user's work and is never closed by these helpers. Same rule as live.py WORK_COPY.
local function createdPath() return M.base and (M.base .. "/out/_created.json") or nil end
local function readJ(p) if p and hs.fs.attributes(p) then return hs.json.read(p) end end
function M.config() return (M.base and readJ(M.base .. "/config.json")) or {} end
function M.rememberCreated(name)
  local p = createdPath(); if not p or not name then return end
  local t = readJ(p) or {}
  t[name] = os.date("%Y-%m-%d %H:%M:%S")
  hs.json.write(t, p, true, true)
end
function M.isWorkCopy(name)
  if not name or name == "" then return false end
  if name:find("^exp%-") or name:find("^atlas%-") or name:find("%-F%d%d[%-_ ]") or name:find("%-A%d+[%-_ ]")
     or name:find("^F%d%d%-") or name:find("^A%d+%-") then return true end
  local created = readJ(createdPath())
  if created and created[name] then return true end
  for _, pat in ipairs(M.config().disposable_patterns or {}) do
    local ok, hit = pcall(string.find, name, pat)
    if ok and hit then return true end
  end
  return false
end
-- How many projects may be open at once; DB.open closes the oldest work copies before it opens another one.
-- config.json "max_open_projects" (default 2); a job may set DB.maxOpen for itself.
function M.maxOpenProjects() return tonumber(M.maxOpen) or tonumber(M.config().max_open_projects) or 2 end
-- {all = {names}, work = {names}, user = {names}} - project windows front to back
function M.openSummary()
  local r = { all = {}, work = {}, user = {} }
  local seen = {}
  for _, p in ipairs(M.projects()) do
    if not seen[p.name] then
      seen[p.name] = true
      r.all[#r.all + 1] = p.name
      if M.isWorkCopy(p.name) then r.work[#r.work + 1] = p.name else r.user[#r.user + 1] = p.name end
    end
  end
  return r
end
-- Close work copies (without saving) until at most `keep` of them are open; the front ones stay, `except` (a
-- name) always stays. Returns the names closed.
function M.limitOpen(keep, except)
  local s = M.openSummary()
  local stay, close = 0, {}
  for _, n in ipairs(s.work) do
    if n == except then
      stay = stay + 1
    end
  end
  for _, n in ipairs(s.work) do
    if n ~= except then
      if stay < (keep or 0) then stay = stay + 1 else close[#close + 1] = n end
    end
  end
  if #close > 0 then
    print(os.date("%H:%M:%S") .. " dorico-bridge: closing work copies (" .. #s.all .. " projects open, limit "
      .. tostring(keep) .. " work copies): " .. table.concat(close, ", "))
    local ok, err = M.closeNamed(close)
    -- report only what really closed (it used to return the names it tried, so a failed close looked done)
    local still = {}
    for _, n in ipairs(M.openSummary().work) do still[n] = true end
    local done = {}
    for _, n in ipairs(close) do if not still[n] then done[#done + 1] = n end end
    if not ok then print(os.date("%H:%M:%S") .. " dorico-bridge: closing work copies failed: " .. tostring(err)) end
    return done, (not ok) and err or nil
  end
  return close
end
-- Does Dorico answer Accessibility? true, false (hangs: the call timed out) or nil (not running).
function M.responsive()
  local a = M.app(); if not a then return nil, "not running" end
  local el = ax.applicationElement(a); if not el then return nil, "no element" end
  pcall(function() el:setTimeout(M.axTimeout) end)
  local t0 = hs.timer.secondsSinceEpoch()
  local ok, v, err = pcall(function() return el:attributeValue("AXWindows") end)
  local dt = hs.timer.secondsSinceEpoch() - t0
  if not ok then err = v; v = nil end
  if v == nil and err and tostring(err):find("CannotComplete") then return false, tostring(err) end
  if v == nil and dt >= M.axTimeout * 0.9 then return false, string.format("no answer in %.1f s", dt) end
  return true, dt
end
-- Quit Dorico (force after `grace` seconds); used for a hung Dorico that has only work copies open.
function M.quitDorico(grace)
  local a = M.app(); if not a then return true end
  a:kill()
  for _ = 1, math.floor((grace or 15) * 2) do
    M.sleep(0.5)
    if not M.app() then return true end
  end
  a = M.app(); if a then a:kill9() end
  for _ = 1, 20 do M.sleep(0.5); if not M.app() then return true end end
  return not M.app()
end

function M.status(win)
  local wf = A(win, "AXFrame"); if not wf then return nil end
  for _, e in ipairs(M.findAll(win, "AXStaticText", nil, 4)) do
    local f = A(e, "AXFrame")
    if f and f.y > wf.y + wf.h - 45 and f.x < wf.x + 500 and f.h < 40 then return A(e, "AXValue") end
  end
end

-------------------------------------------------------------------------- log
local function logsize() local f = io.open(M.logfile); if not f then return 0 end; local n = f:seek("end"); f:close(); return n end
function M.logSince(pos) local f = io.open(M.logfile); if not f then return "" end; f:seek("set", pos); local s = f:read("a"); f:close(); return s end
-- What follows the last `what` (plain text) in s, or nil. Not s:match(".*what(.*)"): without `what` in 200 kB of log that pattern,
-- not tied to the start, tried every start against every end and held Hammerspoon for 75 s (30.12.2026).
local function afterLast(s, what)
  local at, from = nil, 1
  while true do
    local _, b = s:find(what, from, true)
    if not b then break end
    at, from = b + 1, b + 1
  end
  return at and s:sub(at) or nil
end
local function count(s, pat) local n = 0; for _ in s:gmatch(pat) do n = n + 1 end; return n end
function M.logErrors(s)
  local e = {}
  for l in s:gmatch("[^\n]+") do local x = l:lower(); if x:find("error") or x:find("corrupt") or x:find("assert") then e[#e + 1] = l end end
  return e
end

-------------------------------------------------------------------------- Dorico commands (through Dorico's Lua)
-- cmds: list of command strings, e.g. { "Edit.SelectAll", "Window.SwitchMode?WindowMode=kWriteMode" }
-- Waits until application.log shows every command executed (notifyPostCommandExecute), up to `wait` s.
-- Wait until every command in `cmds` appears as executed in the log after position `p0`.
function M.waitCommands(cmds, p0, wait)
  local s = ""
  for _ = 1, (wait or 20) * 4 do
    s = M.logSince(p0)
    local done = 0
    for _, c in ipairs(cmds) do
      local name = c:match("^([^?]+)")
      if s:find("notifyPostCommandExecute: " .. name:gsub("%.", "%%."), 1) then done = done + 1 end
    end
    if done >= #cmds then return true, s end
    M.sleep(0.25)
  end
  return false, s
end

-- Run commands through Dorico's Lua (Script > Run Last Script). Brings Dorico to the front; prefer the
-- Remote Control path (live.Hammerspoon.command), which works in the background.
function M.cmd(cmds, wait)
  local p0 = logsize()
  local f = io.open(M.script, "w")
  f:write("local app = DoApp.DoApp()\n")
  for _, c in ipairs(cmds) do f:write(string.format("app:doCommand(%q)\n", c)) end
  f:close()
  M.activate()
  M.menu({ "Script", "Run Last Script" })
  return M.waitCommands(cmds, p0, wait)
end

-- run arbitrary Lua inside Dorico; the code should write its result to `out` (a file path)
function M.doricoLua(code, out, wait)
  os.remove(out)
  write(M.script, code)
  M.activate(); M.menu({ "Script", "Run Last Script" })
  for i = 1, (wait or 20) * 4 do
    M.sleep(0.25); local g = io.open(out); if g then g:close(); M.sleep(0.5); break end
  end
  local g = io.open(out); if not g then return nil end
  local s = g:read("a"); g:close(); return s
end

-------------------------------------------------------------------------- projects
-- Dialogs Dorico shows while it opens a project, and the answer the bridge gives everywhere. An answer keeps
-- the project as it is and changes no preference ("Do not show this again" is never ticked). `text`: a plain,
-- lowercase part of the dialog's text (nil: any dialog with that button).
-- Fail-closed check for Dorico's auto-save recovery dialog: returns true only when every listed project
-- name is an automated test/atlas copy (exp-*, *.local-*, F##-*, A#-*, or containing "atlas"). exp-* as in
-- experiments.py recovery_rule: every copy the bridge makes for live work has that prefix.
local function isTestProjectName(s)
  return s:find("^exp%-") ~= nil or s:find("%.local%-") ~= nil or s:find("^[FA]%d+%-") ~= nil or s:lower():find("atlas", 1, true) ~= nil
end
local function onlyTestProjects(d)
  if not d or not d.el then return false end
  local names = {}
  for _, e in ipairs(M.findAll(d.el, "AXCell", nil, 16, 400)) do
    local raw = A(e, "AXValue") or A(e, "AXTitle")
    if type(raw) == "string" then
      local v = raw:gsub("^%s+", ""):gsub("%s+$", "")
      local isTime = v == "" or v:match("%d+:%d%d") ~= nil or v:match("^%d[%d%s/:.,%-]+$") ~= nil
      if not isTime then names[#names + 1] = v end
    end
  end
  if #names == 0 then return false end
  for _, n in ipairs(names) do
    if not isTestProjectName(n) then return false end
  end
  return true
end

-- The text of a dialog can be out of reach (a dead reference, KNOWLEDGE LIVE-75) while its buttons are there: a button that only
-- one dialog has tells which one it is.
local function textless(button)
  return function(d)
    if d.text ~= "" then return false end
    for _, b in ipairs(d.buttons) do if b == button then return true end end
    return false
  end
end

-- "Missing Fonts" with an unreadable text: Dorico's log says that it stands at that question ("Checking for missing fonts", and
-- "...done" only after the answer).
local function askingFonts(d)
  if d.text ~= "" then return false end
  local f = io.open(M.logfile)
  if not f then return false end
  f:seek("set", math.max(0, f:seek("end") - 200000))
  local s = f:read("a"); f:close()
  local last = afterLast(s, "Checking for missing fonts")
  return last ~= nil and not last:match("^[^\n]*"):find("done", 1, true)
end

-- "Save changes to 'exp-...' before closing?" about a copy the bridge made and throws away. Its "Don't Save" can be a dead reference;
-- then Save is as good: it writes into that copy.
local function ownCopyAsked(d) return d.text:find("^Save changes to .exp%-") ~= nil end

M.openAnswers = {
  { text = "save changes to", button = "Don't Save", check = ownCopyAsked },
  { text = "save changes to", button = "Save", check = ownCopyAsked },
  { button = "Do Not Activate" },                       -- "Activate playback?"
  { text = "earlier version", button = "OK" },          -- the project was saved by an earlier Dorico
  { text = "automatically updated", button = "OK" },    -- Dorico 5.x -> 6.x automatic project update notice
  { text = "missing fonts", button = "OK", key = "return" },  -- missing fonts on this host (keep project references);
                                                       -- its OK button has no AX title (13.12, MusGlyphs on A2): Return
  { text = "playback template", button = "Continue" },  -- missing third-party playback template (keep project as is)
  { text = "factory playback template", button = "Use Auto Playback Template" },  -- factory template (e.g. HSO) not installed here
  -- 13.12 (Mac #2): a user template (NotePerformer) not installed here offers ONLY "Use Auto Playback Template" - the
  -- Continue rule above matched the text but had no button, and every open stopped at the dialog. Fallback:
  { text = "playback template", button = "Use Auto Playback Template" },
  { button = "OK", check = askingFonts },
  { button = "Continue", check = textless("Use Auto Playback Template") },                    -- the same two, text unreadable
  { button = "Use Auto Playback Template", check = textless("Use Auto Playback Template") },
  { text = "future application", button = "OK" },       -- VST plugin (e.g. Kontakt) needs a newer version
  { text = "newer version", button = "OK" },            -- VST plugin patch created by a newer version
  { text = "kontakt", button = "OK" },                  -- Kontakt warning dialog during startup or project load
  { text = "essential component", button = "OK" },      -- missing HALion/playback content at Dorico startup
  { text = "cannot locate impulse response", button = "Cancel All" }, -- VSTAudioEngine: REVerence impulse responses
  { text = "cannot locate impulse response", button = "Cancel" },     -- missing (LIVE-47); never "Locate" (file picker)
  { text = "crash reports", button = "Don't Send" },    -- post-crash report prompt on restart
  { text = "audio engine is taking longer", button = "Continue to Wait" },
  { text = "auto-saved projects can be recovered", button = "Discard All", check = onlyTestProjects },
}

local function isGlyph(t) return t == "" or t:find("^[\238\239]") ~= nil end      -- icon-font buttons
-- 31.12.2026 (Mac #2, kbScoreHub prints of k00 scores): Missing Fonts listed 79 fonts in a table that stands before
-- the group with OK and Cancel; the 400 elements ran out inside the table, the dialog had "no buttons", was taken for a
-- progress window and nobody answered it until the watchdogs quit Dorico and Hammerspoon (every such print failed).
-- A dialog's own buttons are not inside a table, an outline or a list: their rows are not walked.
local ROWS = { AXTable = true, AXOutline = true, AXList = true, AXBrowser = true }
-- what a dialog says and offers: { text = "...", buttons = { "Continue", ... }, el = <AX element> }
function M.dialogInfo(x)
  local text, buttons = {}, {}
  for _, e in ipairs(M.findAll(x, "AXStaticText", nil, 8, 400)) do
    local v = A(e, "AXValue") or A(e, "AXTitle") or ""
    if v ~= "" then text[#text + 1] = v end
  end
  if #text == 0 then
    local wt = A(x, "AXTitle") or ""
    if wt ~= "" then text[1] = wt end
  end
  local found = M.findAll(x, "AXButton", nil, 8, 400, ROWS)
  if #found == 0 then found = M.findAll(x, "AXButton", nil, 8, 400) end
  for _, e in ipairs(found) do
    local t = A(e, "AXTitle") or A(e, "AXDescription") or ""
    if not isGlyph(t) then buttons[#buttons + 1] = t end
  end
  return { text = table.concat(text, " "), buttons = buttons, el = x }
end

local DIALOG_BUTTONS = { OK = true, Continue = true, ["Continue to Wait"] = true, Ignore = true, Skip = true, Close = true, Cancel = true }
local function hasDialogButton(info)
  if #info.buttons == 0 or #info.buttons > 6 then return false end
  for _, b in ipairs(info.buttons) do if DIALOG_BUTTONS[b] then return true end end
  return false
end

-- the dialogs on screen (not project windows, the Hub or "Flow" windows): Dorico and VSTAudioEngine dialogs/sheets
function M.dialogs()
  local out = {}
  local dapp = M.app()
  if dapp then
    for _, x in ipairs(A(ax.applicationElement(dapp), "AXWindows") or {}) do
      local sub, title = A(x, "AXSubrole"), A(x, "AXTitle") or ""
      if sub ~= "AXStandardWindow" and not title:find("^Flow ") then out[#out + 1] = M.dialogInfo(x) end
      for _, k in ipairs(A(x, "AXChildren") or {}) do
        if A(k, "AXRole") == "AXSheet" then out[#out + 1] = M.dialogInfo(k) end
      end
    end
  end
  local aapp = hs.application.get(M.audioBundle)
  if aapp then
    for _, x in ipairs(A(ax.applicationElement(aapp), "AXWindows") or {}) do
      local sub = A(x, "AXSubrole")
      if sub ~= "AXStandardWindow" then
        local info = M.dialogInfo(x); info.app = M.audioBundle; out[#out + 1] = info
      else
        local info = M.dialogInfo(x)
        if hasDialogButton(info) then info.app = M.audioBundle; out[#out + 1] = info end
      end
      for _, k in ipairs(A(x, "AXChildren") or {}) do
        if A(k, "AXRole") == "AXSheet" then
          local info = M.dialogInfo(k); info.app = M.audioBundle; out[#out + 1] = info
        end
      end
    end
  end
  return out
end

local function answerFor(d, answers)
  local low = d.text:lower()
  for _, r in ipairs(answers) do
    if (not r.text or low:find(r.text:lower(), 1, true)) and (not r.check or r.check(d)) then
      for _, b in ipairs(d.buttons) do if b == r.button then return r end end
      if r.key then return r end                      -- button not readable by Accessibility: its key instead
    end
  end
end
-- Answer a dialog with rule r: press its button, or (no such button readable) send r.key to the dialog.
local function answerWith(d, r)
  local pat = "^" .. r.button:gsub("%p", "%%%0") .. "$"
  local b = M.findAll(d.el, "AXButton", pat, 8, nil, ROWS)[1] or M.find(d.el, "AXButton", pat, 8)
  if b then return M.press(b) end
  if r.key then
    M.activate(); pcall(function() d.el:performAction("AXRaise") end); M.sleep(0.3)
    hs.eventtap.keyStroke({}, r.key, 0, M.app())
  end
end

-- Dismiss Dorico's first-run Guided Tour overlay ("Finish Tour" button inside a project window, shown once per mode).
function M.dismissTour()
  local dapp = M.app()
  if not dapp then return 0 end
  local n = 0
  for _, w in ipairs(A(ax.applicationElement(dapp), "AXWindows") or {}) do
    if A(w, "AXSubrole") == "AXStandardWindow" then
      local btn = M.findAll(w, "AXButton", "^Finish Tour$", 10, 600)[1]
      if btn then
        M.press(btn)
        n = n + 1
      end
    end
  end
  return n
end

-- Dismiss any dialogs matching M.openAnswers + `answers` (on Dorico or VSTAudioEngine), polling up to `seconds`.
function M.dismissDialogs(answers, seconds)
  local rules = {}
  for _, r in ipairs(M.openAnswers) do rules[#rules + 1] = r end
  for _, r in ipairs(answers or {}) do rules[#rules + 1] = r end
  local dismissed, deadline = {}, hs.timer.secondsSinceEpoch() + (seconds or 0)
  repeat
    local did = false
    for _, d in ipairs(M.dialogs()) do
      local onlyCancel = #d.buttons == 0 or (#d.buttons == 1 and d.buttons[1] == "Cancel")
      if not onlyCancel then
        local r = answerFor(d, rules)
        if r then
          answerWith(d, r)
          dismissed[#dismissed + 1] = { text = d.text, buttons = d.buttons, pressed = r.button, app = d.app }
          did = true
        end
      end
    end
    if not did and hs.timer.secondsSinceEpoch() >= deadline then break end
    M.sleep(did and 0.25 or 0.15)
  until not did and hs.timer.secondsSinceEpoch() >= deadline
  if M.dismissTour() > 0 then
    dismissed[#dismissed + 1] = { text = "Guided Tour", buttons = { "Finish Tour" }, pressed = "Finish Tour" }
  end
  return dismissed
end

-- Open a .dorico file and answer the dialogs Dorico shows on the way: M.openAnswers, then `answers` (the
-- caller's, e.g. learned in experiments). A dialog with no answer ends the open at once with
-- nil, "dialog: " .. JSON {text, buttons}, so that the caller can decide (it stays on screen). A dialog with
-- only Cancel is Dorico working (a progress window) and is waited for. launch = false: do not ask macOS to open
-- the file again (it is already opening, e.g. behind a dialog). Returns the window and the dialogs answered.
function M.open(path, answers, launch)
  local name = path:match("([^/]+)%.dorico$")
  local pat = M.loose(name)
  local rules = {}
  for _, r in ipairs(M.openAnswers) do rules[#rules + 1] = r end
  for _, r in ipairs(answers or {}) do rules[#rules + 1] = r end
  M.lastOpenDialogs = {}
  local function win()
    for _, p in ipairs(M.projects()) do
      if p.name:find("^" .. pat .. "$") then return p.w end
    end
  end
  M.dismissDialogs(answers, 0)
  if M.app() and not win() then                -- most tests need one project: do not let copies pile up
    pcall(M.limitOpen, M.maxOpenProjects() - 1, name)
    -- 13.12.2026: the limit was best effort; when closing failed (Dorico stuck) every open added one more copy
    -- (Mac #2: 5-7 work copies at once). Now it is a hard limit: no new copy while too many are open.
    local work = #M.openSummary().work
    if work >= M.maxOpenProjects() then
      return nil, string.format("%d work copies already open (limit %d) and closing them failed: not opening another",
        work, M.maxOpenProjects())
    end
  end
  -- 13.12.2026 (Mac #2): while a dialog nobody answers is up (Missing Fonts), every `open` was queued by macOS and
  -- Dorico opened them all at once when the dialog went away (11 copies in a minute). No open behind such a dialog.
  if launch ~= false and M.app() then
    for _, d in ipairs(M.dialogs()) do
      local onlyCancel = #d.buttons == 0 or (#d.buttons == 1 and d.buttons[1] == "Cancel")
      if not onlyCancel and not answerFor(d, rules) then
        return nil, "dialog: " .. hs.json.encode({ text = d.text, buttons = d.buttons }, false)
      end
    end
  end
  -- 30.12.2026: dialogs were looked for once a second, and 3 more seconds went by after the window was there. Now
  -- every 0.2 s, and the log says when the project is ready ("Document setup and activation complete" comes after
  -- File.Open, seconds later in a big project). Without a File.Open in the log (already open, other version) a window
  -- without dialogs for 3 s counts as open, as before; with it, but without the line about being ready, 20 s.
  local pos, now = logsize(), hs.timer.secondsSinceEpoch
  local function ready()
    local s = M.logSince(pos)
    if s:find("notifyPostCommandExecute: File.Open", 1, true)
        and s:find("Document setup and activation complete", 1, true) then return 0 end
    return s:find("Executing command: File.Open", 1, true) and 20 or 3
  end
  if launch ~= false and not (M.app() and win()) then
    -- A Dorico that runs takes the file itself, wherever its application is. 31.12.2026: a version started from the
    -- version store (dorico-bridge dorico, ~/.dorico-bridge/dorico-versions) got none of the files, "open -b" started
    -- the installed Dorico beside it and two ran at once. Not running: by bundle id, as before.
    local running = M.app()
    local appPath = running and running:path()
    local how = (appPath and appPath ~= "") and ("-a " .. shq(appPath)) or ("-b " .. shq(M.bundle))
    hs.execute("open " .. (M.userBusy() and "-g " or "") .. how .. " " .. shq(path))
  end
  local unknown, since, quiet, t_end = nil, 0, nil, now() + 180
  while now() < t_end do
    M.sleep(0.2)
    if M.app() then
      local seen, pressed = nil, false
      for _, d in ipairs(M.dialogs()) do
        local onlyCancel = #d.buttons == 0 or (#d.buttons == 1 and d.buttons[1] == "Cancel")
        if not onlyCancel then
          local r = answerFor(d, rules)
          if r then
            answerWith(d, r)
            M.lastOpenDialogs[#M.lastOpenDialogs + 1] = { text = d.text, buttons = d.buttons, pressed = r.button, app = d.app }
            pressed = true
          else
            seen = d
          end
        end
      end
      local w = win()
      if not w or seen or pressed then quiet = nil else quiet = quiet or now() end
      if quiet and now() - quiet >= ready() then
        if M.userBusy() then
          pcall(function() w:setAttributeValue("AXMain", true) end)
        else
          M.activate(); w:performAction("AXRaise"); pcall(function() w:setAttributeValue("AXMain", true) end)
          M.placeWindows()
        end
        local late = M.dismissDialogs(answers, 0.5)
        for _, ld in ipairs(late) do M.lastOpenDialogs[#M.lastOpenDialogs + 1] = ld end
        return w, nil, M.lastOpenDialogs
      end
      if seen then                                   -- unknown dialog: still there after 3 s -> ask the caller
        if unknown ~= seen.text then unknown, since = seen.text, now() end
        if now() - since >= 3 then
          return nil, "dialog: " .. hs.json.encode({ text = seen.text, buttons = seen.buttons }, false)
        end
      else
        unknown = nil
      end
    end
  end
  return nil, "could not open " .. path
end

-- Bring a project window to the front and wait until it is the main window (0.7 s at most). While the user works the
-- window becomes Dorico's main window behind the user's (File > Close Project acts on it); if Dorico does not do that
-- or its menu stays grey, or closing did not work that way (hard), the job waits for the user after all.
function M.bringFront(w, hard)
  local function main() return A(w, "AXMain") == true end
  if M.userBusy() and not hard then
    pcall(function() w:setAttributeValue("AXMain", true) end)
    if M.waitFor(main, 1.5, 0.05) and M.waitFor(M.closeProjectEnabled, 1.5, 0.1) then return end
  end
  M.activate(); w:performAction("AXRaise"); pcall(function() w:setAttributeValue("AXMain", true) end)
  M.waitFor(main, 0.7, 0.05)
end
-- Has the window of project `p` (from M.projects()) closed? While Dorico is busy closing it answers nothing at all,
-- which must not be taken for a closed window: then ask again.
function M.windowGone(p)
  if A(p.w, "AXTitle") then return false end
  return M.responsive() ~= false
end

-- close every open project; projects with unsaved changes are discarded only if their name matches `discard`
-- (a list of plain names) - otherwise the close is cancelled and an error returned.
function M.closeAll(discard)
  discard = discard or {}
  for round = 1, 12 do
    local ps = M.projects()
    if #ps == 0 then return true end
    local p = ps[1]
    local mine = discard == true
    if not mine then for _, n in ipairs(discard) do if p.name:find(M.loose(n)) then mine = true end end end
    if mine and not M.closeOwnWindows(p.name) then return false, "a window of " .. p.name .. " stays open" end
    M.bringFront(p.w, round > 1)
    M.menu({ "File", "Close Project" })
    for i = 1, 100 do
      M.sleep(0.15)
      local dlg
      for _, x in ipairs(A(M.axapp(), "AXWindows") or {}) do if M.find(x, "AXButton", "^Don.t Save$", 5) then dlg = x end end
      if dlg then
        local ok = discard == true
        if not ok then for _, n in ipairs(discard) do if p.name:find(M.loose(n)) then ok = true end end end
        if ok then M.press(M.find(dlg, "AXButton", "^Don.t Save$", 5))
        else M.press(M.find(dlg, "AXButton", "^Cancel$", 5)); return false, "unsaved changes in " .. p.name end
      end
      if M.windowGone(p) then break end
    end
  end
  return false, "could not close all projects"
end

-- Close the projects with exactly these names, discarding their changes (the bridge's own work copies).
-- Every other open project stays open, whatever its state (the user's work is never closed or discarded).
-- true / false (greyed out) / nil (Dorico not running or no such item)
function M.closeProjectEnabled()
  local a = M.app(); if not a then return nil end
  local ok, mi = pcall(function() return a:findMenuItem({ "File", "Close Project" }) end)
  if not ok or not mi then return nil end
  return mi.enabled and true or false
end
-- 13.12.2026 (Mac #2): a text item left in edit (NoteInput.CreateText through Remote Control) greys out File >
-- Close Project with no dialog open; Dorico then refuses every command, closing fails and the test copies piled up
-- (5-7 open, the guard restarted Dorico three times). Escape ends the edit (Dorico keeps the text). Presses Escape
-- up to 3 times while Close Project stays disabled and no dialog is open; returns closeProjectEnabled() after.
function M.unstick()
  local en = M.closeProjectEnabled()
  if en ~= false then return en end
  for i = 1, 3 do
    if #M.dialogs() > 0 then break end
    M.activate(); M.sleep(0.3)
    local a = M.app(); if not a then return nil end
    hs.eventtap.keyStroke({}, "escape", 0, a); M.sleep(0.5)
    en = M.closeProjectEnabled()
    if en ~= false then
      print(os.date("%H:%M:%S") .. " dorico-bridge: Dorico unstuck with Escape x" .. i)
      return en
    end
  end
  return en
end
-- 30.12.2026 (Mac #2, Dorico 6.2.40): closing a project while its Engraving Options window is open crashes Dorico (twice; Qt assert
-- in setFocusWidget while the window is hidden), and the next job finds "auto-saved projects can be recovered". So a
-- project's own windows ("<project> - Engraving Options", ...) go first: Cancel or Close, never Apply or OK.
-- An options window can ask "You have made changes to the Layout Options. Do you want to apply them now?" although nobody
-- touched it (30.12.2026: after options set through Remote Control were only looked at). The changes of a copy that is
-- being closed are dropped. True when that question was there.
function M.discardChanges()
  for _, w in ipairs(A(M.axapp(), "AXWindows") or {}) do
    if M.find(w, "AXButton", "^Apply Changes$", 8) and M.pressTitled(w, "Discard Changes") then return true end
  end
  return false
end
function M.closeOwnWindows(name)
  local pat = "^" .. M.loose(name) .. " %- "
  for _ = 1, 12 do
    local x
    for _, w in ipairs(A(M.axapp(), "AXWindows") or {}) do
      if A(w, "AXSubrole") ~= "AXStandardWindow" and (A(w, "AXTitle") or ""):find(pat) then x = w; break end
    end
    if not x then return true end
    if not (M.pressTitled(x, "Cancel") or M.pressTitled(x, "Close")) then
      local b = A(x, "AXCloseButton")
      if b then b:performAction("AXPress") end
    end
    M.sleep(0.3)
    if M.discardChanges() then M.sleep(0.3) end
  end
  return false
end
--
-- 30.12.2026 (Mac #2): after long work in an options window the whole question "Save changes to 'exp-...' before closing?" was out of
-- reach of Accessibility (KNOWLEDGE LIVE-75). Each round clicked File > Close Project again, Dorico queued every click behind
-- the question, and the copy stood for 27 minutes; two exports waiting behind it failed. So: an experiment's own copy is
-- saved first (a saved project closes without a question), a close that stands at its question is not clicked again, and
-- after three rounds the caller hears about it.
local function experimentCopy(name) return name:find("^exp%-%d%d%d%d%d%d%d%d%-%d%d%d%d%d%d%-") ~= nil end
-- Dorico's log says "Executing command: File.CloseProject", and "notifyPostCommandExecute: File.CloseProject" only when it is closed.
local function closeStands()
  local size = logsize()
  local s = M.logSince(math.max(0, size - 200000))
  local last = afterLast(s, "Executing command: File.CloseProject")
  return last ~= nil and not last:find("notifyPostCommandExecute: File.CloseProject", 1, true)
end
-- Save the experiment's copy in front into its own file, if that file is still there; 10 s at most.
local function saveCopy(p)
  local path = (A(p.w, "AXDocument") or ""):gsub("^file://[^/]*", ""):gsub("%%(%x%x)", function(h) return string.char(tonumber(h, 16)) end)
  if path == "" or not hs.fs.attributes(path) then return end
  local pos = logsize()
  M.menu({ "File", "Save" })
  if M.waitFor(function() return M.logSince(pos):find("File.Save", 1, true) end, 1, 0.1) then
    M.waitFor(function() return M.logSince(pos):find("notifyPostCommandExecute: File.Save", 1, true) end, 10, 0.1)
  end
end
function M.closeNamed(names)
  local want, tries = {}, {}
  for _, n in ipairs(names or {}) do want[n] = true end
  for round = 1, 3 * math.max(4, #(names or {})) do
    local p
    for _, q in ipairs(M.projects()) do if want[q.name] then p = q; break end end
    if not p then return true end
    tries[p.name] = (tries[p.name] or 0) + 1
    if tries[p.name] > 3 then
      return false, "could not close " .. p.name .. (closeStands() and " (Dorico asks something Accessibility cannot read)" or "")
    end
    if not M.closeOwnWindows(p.name) then
      return false, "a window of " .. p.name .. " stays open; closing the project now would crash Dorico"
    end
    M.bringFront(p.w, round > 1)
    -- 13.12.2026 (Mac #2): Dorico can keep every File menu item greyed out with no dialog open; clicking then
    -- does nothing and each round waited 15 s for nothing (closeNamed of 11 copies took 267 s, every 5 min).
    if not M.closeProjectEnabled() and not M.unstick() then
      return false, "File > Close Project is disabled (no dialog open: Dorico's menus are stuck)"
    end
    if not closeStands() then
      if experimentCopy(p.name) then saveCopy(p) end
      M.menu({ "File", "Close Project" })
    end
    for i = 1, 100 do
      M.sleep(0.15)
      for _, x in ipairs(A(M.axapp(), "AXWindows") or {}) do
        local b = M.find(x, "AXButton", "^Don.t Save$", 5)
        if b then M.press(b) end
      end
      if i % 14 == 0 then                             -- 2 s and still there: see ownCopyAsked
        for _, d in ipairs(M.dialogs()) do
          local s = ownCopyAsked(d) and d.text:find(p.name, 1, true) and M.find(d.el, "AXButton", "^Save$", 8)
          if s then M.press(s) end
        end
      end
      if M.windowGone(p) then break end
    end
  end
  return false, "could not close the work copies"
end

-- Save (if `save`) and close ONE open project by name. Never discards changes: if Dorico still asks about
-- unsaved changes, the close is cancelled and an error returned.
function M.closeOne(name, save)
  for _, p in ipairs(M.projects()) do
    if p.name == name or p.name:find(M.loose(name)) then
      M.bringFront(p.w)
      if save and not M.save() then return false, "not saved: " .. p.name end
      M.menu({ "File", "Close Project" })
      for _ = 1, 100 do
        M.sleep(0.15)
        for _, x in ipairs(A(M.axapp(), "AXWindows") or {}) do
          if M.find(x, "AXButton", "^Don.t Save$", 5) then
            M.press(M.find(x, "AXButton", "^Cancel$", 5)); return false, "unsaved changes in " .. p.name
          end
        end
        if M.windowGone(p) then return true, "closed " .. p.name end
      end
      return false, "could not close " .. p.name
    end
  end
  return true, "not open: " .. name
end

-- File > Save, confirmed by File.Save in the log (a menu click while Dorico is busy can be lost).
function M.save(timeout)
  M.activate()
  local pos = logsize()
  for _ = 1, 3 do
    M.selectMenu({ "File", "Save" })
    local t_end = hs.timer.secondsSinceEpoch() + (timeout or 20)
    while hs.timer.secondsSinceEpoch() < t_end do
      if M.logSince(pos):find("notifyPostCommandExecute: File.Save", 1, true) then return true end
      M.sleep(0.25)
    end
  end
  return false
end

-- export every layout of the active project to PDF (Dorico's current export folder); returns ok, folder, count
function M.exportPdf()
  local p0 = logsize()
  write(M.script, 'local app = DoApp.DoApp()\napp:doCommand("Print.ExportAllLayoutsAsPDF")\n')
  M.activate(); M.menu({ "Script", "Run Last Script" })
  local s, ok = "", false
  for i = 1, 480 do
    M.sleep(0.5); s = M.logSince(p0)
    if s:find("notifyPostCommandExecute: Print%.ExportAllLayoutsAsPDF") then ok = true; break end
    for _, x in ipairs(A(M.axapp(), "AXWindows") or {}) do
      local b = M.find(x, "AXButton", "^Overwrite$", 5); if b then M.press(b) end
    end
  end
  return ok, s:match("Exporting PDF to ([^\n]+)"), count(s, "Exporting PDF to")
end

---------------------------------------------------------------- menus
-- Every menu item as {path = {...}, enabled = bool}. Used to discover features.
function M.menuTree()
  local out = {}
  local function walk(items, path)
    for _, it in ipairs(items or {}) do
      local t = it.AXTitle
      if t and t ~= "" then
        local p = {}; for i, x in ipairs(path) do p[i] = x end; p[#p + 1] = t
        if it.AXChildren and it.AXChildren[1] and #it.AXChildren[1] > 0 then walk(it.AXChildren[1], p)
        else out[#out + 1] = { path = p, enabled = it.AXEnabled == true, shortcut = it.AXMenuItemCmdChar ~= "" and it.AXMenuItemCmdChar or nil } end
      end
    end
  end
  walk(M.app():getMenuItems(), {})
  return out
end

-- Select a menu item; accepts "..." or "…" in titles.
function M.selectMenu(path)
  local app = M.app()
  if app:selectMenuItem(path) then return true end
  local alt = {}
  for i, x in ipairs(path) do alt[i] = x:find("…", 1, true) and x:gsub("…", "...") or x:gsub("%.%.%.$", "…") end
  return app:selectMenuItem(alt) and true or false
end

---------------------------------------------------------------- dialogs
-- Dialogs are driven by the AXIdentifier of their controls (stable, unlike positions or titles).
function M.findWindow(title, tries)
  for _ = 1, tries or 20 do
    for _, x in ipairs(A(M.axapp(), "AXWindows") or {}) do if A(x, "AXTitle") == title then return x end end
    M.sleep(0.25)
  end
end

local function shortId(e) local i = A(e, "AXIdentifier") or ""; return i:match("([^%.]+)$") or i end

function M.control(w, id)
  for _, e in ipairs(M.findAll(w, nil, nil, 14, 4000)) do
    local i = A(e, "AXIdentifier") or ""
    if i == id or shortId(e) == id then return e end
  end
end

-- Items of the open pop-up menu. Qt shows each pop-up as an untitled window and keeps closed ones in
-- the window list, so only the frontmost untitled window with items counts.
local function popupItems()
  local t = {}
  for _, win in ipairs(A(M.axapp(), "AXWindows") or {}) do
    local title = A(win, "AXTitle")
    if title == nil or title == "" then
      for _, it in ipairs(M.findAll(win, "AXMenuItem", nil, 8, 3000)) do t[#t + 1] = it end
      if #t > 0 then return t end   -- AXWindows is front to back: the first one is the open menu,
    end                             -- later ones are closed menus Qt keeps alive
  end
  return t
end

function M.menuOptions(e)
  e:performAction("AXShowMenu"); M.sleep(0.5)
  local o = {}; for _, it in ipairs(popupItems()) do o[#o + 1] = A(it, "AXTitle") end
  hs.eventtap.keyStroke({}, "escape", 20000); M.sleep(0.2)
  return o
end

-- Controls of a dialog: {id, role, title, value, enabled[, options]}.
function M.dialogState(w, withOptions)
  local out = {}
  for _, e in ipairs(M.findAll(w, nil, nil, 14, 4000)) do
    local id = shortId(e)
    local role = A(e, "AXRole")
    if id ~= "" and role ~= "AXStaticText" and role ~= "AXGroup" then
      local c = { id = id, role = role, title = A(e, "AXTitle"), value = A(e, "AXValue"), enabled = A(e, "AXEnabled") }
      if type(c.value) == "userdata" or type(c.value) == "table" then c.value = tostring(c.value) end
      if withOptions and role == "AXMenuButton" and c.enabled then c.options = M.menuOptions(e) end
      out[#out + 1] = c
    elseif role == "AXStaticText" then
      out[#out + 1] = { id = id, role = role, value = A(e, "AXValue") }
    end
  end
  return out
end

local function pressTitled(w, title)
  for _, e in ipairs(M.findAll(w, "AXButton", nil, 14)) do
    if A(e, "AXTitle") == title then e:performAction("AXPress"); return true end
  end
  return false
end
M.pressTitled = pressTitled

-- True only if keyboard focus is in `e` (or inside it) and in a dialog, not in a score window.
function M.typingSafe(e)
  local f = A(M.axapp(), "AXFocusedUIElement")
  if not f then return false end
  local x, hops = f, 0
  while x and hops < 6 do
    if x == e then
      local win = A(f, "AXWindow")
      return not (A(win, "AXTitle") or ""):find("^Flow ")
    end
    x = A(x, "AXParent"); hops = hops + 1
  end
  return false
end

-- Stop playback if it was toggled on since `pos` (odd number of Play.StartOrStop in the log).
function M.stopIfPlaying(pos)
  local s = M.logSince(pos)
  local n = 0
  for _ in s:gmatch("Executing command: Play%.StartOrStop") do n = n + 1 end
  if n % 2 == 1 then M.cmd({ "Play.Stop" }, 10); return true end
  return false
end

-- Set one control. Menu buttons take the item title; check boxes and radio-like buttons take
-- true/false (radio groups: set the one that should be on); buttons are pressed; anything else
-- gets its AXValue set, falling back to typing.
function M.setControl(w, id, value)
  local e = M.control(w, id)
  if not e then return false, "no control " .. id end
  local role = A(e, "AXRole")
  if role == "AXMenuButton" or role == "AXPopUpButton" then
    -- Always choose from the menu: Qt does not always refresh AXTitle, so the title can be stale.
    local seen = {}
    for attempt = 1, 3 do
      e:performAction("AXShowMenu"); M.sleep(0.4 * attempt)
      seen = {}
      for _, it in ipairs(popupItems()) do
        local t = A(it, "AXTitle"); seen[#seen + 1] = tostring(t)
        if t == value then it:performAction("AXPress"); M.sleep(0.4); return true end
      end
      hs.eventtap.keyStroke({}, "escape", 20000); M.sleep(0.3)
    end
    return false, "no option '" .. tostring(value) .. "' in " .. id .. " (options: " .. table.concat(seen, ", ") .. ")"
  elseif role == "AXCheckBox" or role == "AXRadioButton" then
    local want = (value == true or value == 1 or value == "1" or value == "on" or value == "true") and 1 or 0
    if A(e, "AXValue") ~= want and role == "AXRadioButton" then e:performAction("AXPress"); M.sleep(0.3) end
    if A(e, "AXValue") ~= want then
      -- Check boxes: space on the focused box first (a real toggle with Qt's signal; AXPress only changes the
      -- look on some boxes), AXPress below as the fallback.
      -- Some Qt check boxes change their look on AXPress but do not emit the signal (Export Audio: "Export
      -- players as separate files" leaves the player list disabled), or ignore AXPress (the players in that
      -- list). Space on the focused box behaves like a click. Keys go only when focus is verifiably on it.
      -- 13.12 (Kamil): the space went to the score, not to the box, and started playback (Play.StartOrStop in the
      -- log 1.5 s after each options dialog opened: the focused element matched, but the dialog was not the key
      -- window). No keys here: a mouse click on the box's centre, with its window raised, lands on the box.
      local win = A(e, "AXWindow")
      if win then pcall(function() win:setAttributeValue("AXMain", true) end); pcall(function() win:performAction("AXRaise") end); M.sleep(0.2) end
      local f = A(e, "AXFrame")
      if f and f.w and f.w > 0 then hs.eventtap.leftClick({ x = f.x + f.w / 2, y = f.y + f.h / 2 }); M.sleep(0.4) end
    end
    if A(e, "AXValue") ~= want then e:performAction("AXPress"); M.sleep(0.3) end
    if A(e, "AXValue") ~= want then return false, id .. " did not change (radio group? set the other button)" end
    return true
  elseif role == "AXButton" then
    e:performAction("AXPress"); M.sleep(0.4); return true
  else
    pcall(function() e:setAttributeValue("AXValue", tostring(value)) end)
    if tostring(A(e, "AXValue")) ~= tostring(value) then
      -- Typing is the last resort and only into this control: keystrokes that reach the score are
      -- Dorico shortcuts (space = play, letters = notes and commands).
      pcall(function() e:setAttributeValue("AXFocused", true) end); M.sleep(0.2)
      if not M.typingSafe(e) then return false, id .. ": value not accepted and focus is not in the field" end
      hs.eventtap.keyStroke({ "cmd" }, "a", 20000); hs.eventtap.keyStrokes(tostring(value)); hs.eventtap.keyStroke({}, "tab", 20000)
      M.sleep(0.3)
    end
    if tostring(A(e, "AXValue")) ~= tostring(value) then return false, id .. " is " .. tostring(A(e, "AXValue")) end
    return true
  end
end

local function applyAndConfirm(w, title, settings, confirm, waitCommand, timeout, pos)
  local report = {}
  for _, s in ipairs(settings or {}) do
    local ok, err = M.setControl(w, s[1], s[2])
    report[#report + 1] = { id = s[1], value = s[2], ok = ok, error = err }
    if not ok then
      if not pressTitled(w, "Cancel") then hs.eventtap.keyStroke({}, "escape", 20000) end
      return { ok = false, title = title, error = err, report = report }
    end
  end
  local state = M.dialogState(w)
  if confirm == false then return { ok = true, title = title, state = state, report = report, left_open = true } end
  if not pressTitled(w, confirm or "OK") then
    hs.eventtap.keyStroke({}, "escape", 20000)
    return { ok = false, title = title, error = "confirm button not found: " .. tostring(confirm or "OK"), report = report }
  end
  local cmds = {}
  local t_end = hs.timer.secondsSinceEpoch() + (timeout or 150)
  while hs.timer.secondsSinceEpoch() < t_end do
    local s = M.logSince(pos)
    cmds = {}
    for c in s:gmatch("notifyPostCommandExecute: ([^\n]-) %(%d+ ms%)") do cmds[#cmds + 1] = c end
    local done = (waitCommand == nil and #cmds > 0 and not M.findWindow(title, 1))
    for _, c in ipairs(cmds) do if waitCommand and c:find(waitCommand, 1, true) then done = true end end
    if done or (confirm == "Cancel" and not M.findWindow(title, 1)) then break end
    M.sleep(0.25)
  end
  local stopped = M.stopIfPlaying(pos)
  return { ok = true, title = title, state = state, report = report, commands = cmds, errors = M.logErrors(M.logSince(pos)), stopped_playback = stopped }
end

-- Find the frontmost open dialog or sheet (polling up to `waitSeconds`), returning (el, title).
function M.findDialog(waitSeconds)
  local tries = math.max(1, math.floor((waitSeconds or 5) / 0.25))
  for _ = 1, tries do
    local ds = M.dialogs()
    if #ds > 0 then
      local el = ds[1].el
      return el, A(el, "AXTitle") or ""
    end
    M.sleep(0.25)
  end
end

-- Open a dialog from the menu, apply settings in order, press `confirm` (default "OK"; false = leave
-- open, "Cancel" = inspect only), and wait for the command it triggers in application.log.
-- settings: list of {controlId, value}. Returns a table (encode with hs.json).
function M.dialog(menuPath, title, settings, confirm, waitCommand, timeout)
  M.activate()
  local pos = logsize()
  if not M.findWindow(title, 1) then
    if not M.selectMenu(menuPath) then return { ok = false, error = "menu item not found: " .. table.concat(menuPath, " > ") } end
  end
  local w = M.findWindow(title)
  if not w then return { ok = false, error = "dialog '" .. title .. "' did not open" } end
  return applyAndConfirm(w, title, settings, confirm, waitCommand, timeout, pos)
end

-- Inspect whatever dialog is already open (e.g. triggered via Remote Control command or menu), then close it.
function M.inspectOpenDialog(waitSeconds, closeButton)
  M.activate()
  local w, title = M.findDialog(waitSeconds or 5)
  if not w then return { ok = false, error = "no dialog opened" } end
  local st = M.dialogState(w, true)
  local btn = closeButton or "Cancel"
  if not pressTitled(w, btn) and not pressTitled(w, "Close") then
    hs.eventtap.keyStroke({}, "escape", 20000)
  end
  M.sleep(0.25)
  return { ok = true, title = title, controls = st }
end

-- Drive a dialog that is already open: apply settings, confirm, wait for command execution in log.
function M.driveOpenDialog(settings, confirm, waitCommand, timeout)
  M.activate()
  local pos = logsize()
  local w, title = M.findDialog(5)
  if not w then return { ok = false, error = "no dialog open" } end
  return applyAndConfirm(w, title, settings, confirm, waitCommand, timeout, pos)
end

-- Open a dialog, describe every control (with the options of each menu button), then cancel.
function M.inspectDialog(menuPath, title)
  M.activate()
  if not M.findWindow(title, 1) and not M.selectMenu(menuPath) then return { ok = false, error = "menu item not found" } end
  local w = M.findWindow(title)
  if not w then return { ok = false, error = "dialog '" .. title .. "' did not open" } end
  local st = M.dialogState(w, true)
  pressTitled(w, "Cancel")
  return { ok = true, title = title, menu = menuPath, controls = st }
end

---------------------------------------------------------------- learning from the log
M.logsize = logsize
-- Commands Dorico executed since a log position (from M.logsize()), with parameters when logged.
function M.commandsSince(pos)
  local out = {}
  for c, ms in M.logSince(pos):gmatch("notifyPostCommandExecute: ([^\n]-) %((%d+) ms%)") do out[#out + 1] = { command = c, ms = tonumber(ms) } end
  return out
end

---------------------------------------------------------------- layouts
-- The toolbar layout selector (QML combo box). Window.SwitchToLayout with LayoutID/LayoutName parameters
-- runs without error but does not switch (6.2.40), and Dorico may open a project in a part layout.
local function layoutCombo(w)
  for _, e in ipairs(M.findAll(w, "AXMenuButton", nil, 8, 1500)) do
    local id = A(e, "AXIdentifier") or ""
    if id:find("upperContainer", 1, true) and id:find("ComboBox", 1, true) then return e end
  end
end
function M.currentLayout()
  local w = A(M.axapp(), "AXFocusedWindow"); local c = w and layoutCombo(w)
  return c and A(c, "AXTitle")
end

-- Switch the front window to the layout `name`. maxSteps: at most this many Window > Next Layout steps
-- (pass the project's layout count). The selector element is looked up again after every step: Qt
-- replaces it when the layout changes, so a kept reference goes stale.
function M.switchLayout(name, maxSteps)
  M.activate()
  local first = M.currentLayout()
  if not first then return false, "layout selector not found" end
  if first == name then return true end
  local misses = 0
  for _ = 1, maxSteps or 80 do
    if not M.selectMenu({ "Window", "Next Layout" }) then return false, "Window > Next Layout not available" end
    local t
    for _ = 1, 8 do M.sleep(0.15); t = M.currentLayout(); if t then break end end
    if t == name then return true end
    if t == nil then misses = misses + 1; if misses >= 3 then return false, "cannot read the layout selector" end end
    if t == first then return false, "no layout named '" .. name .. "' (cycled back to " .. first .. ")" end
  end
  return false, "layout '" .. name .. "' not reached in " .. tostring(maxSteps or 80) .. " steps"
end

---------------------------------------------------------------- new project from the Hub
-- Window > Hub > Create New > Empty, with a time signature and number of bars (Hub options), then
-- "Create project". Answers the playback-activation prompt with "Do Not Activate".
-- opts: {num = 4, den = 4, bars = 2} (num/den other than the Hub's current values are not set yet).
function M.newProject(opts)
  opts = opts or {}
  if M.app() then pcall(M.limitOpen, M.maxOpenProjects() - 1) end
  M.activate()
  local function hubWin() for _, w in ipairs(A(M.axapp(), "AXWindows") or {}) do if (A(w, "AXTitle") or ""):find("Hub") then return w end end end
  local hub = hubWin()
  if not hub then M.selectMenu({ "Window", "Hub" }); M.sleep(2); hub = hubWin() end
  if not hub then return nil, "Hub did not open" end
  if M.placeWindows() then hub = hubWin() end
  for _, e in ipairs(M.findAll(hub, "AXButton", nil, 14, 3000)) do if M.text(e) == "Create New" then e:performAction("AXPress") end end
  M.sleep(1.2)
  local function texts(t) local r = {} for _, e in ipairs(M.findAll(hub, "AXStaticText", nil, 18, 6000)) do if M.text(e) == t then r[#r + 1] = e end end return r end
  local function click(e) local f = A(e, "AXFrame"); hs.eventtap.leftClick({ x = f.x + f.w / 2, y = f.y + f.h / 2 }); M.sleep(1) end
  local e = texts("Empty"); if not e[1] then return nil, "no Empty category" end
  click(e[1]); e = texts("Empty"); if not e[2] then return nil, "no Empty template" end
  click(e[2])
  local ts
  for _, c in ipairs(M.findAll(hub, "AXCheckBox", nil, 18, 6000)) do if A(c, "AXTitle") == "Time signature:" then ts = c end end
  if ts and (A(ts, "AXValue") == 1) ~= (opts.bars ~= nil) then ts:performAction("AXPress"); M.sleep(0.3) end
  if opts.bars then
    local inc; for _, c in ipairs(M.findAll(hub, "AXIncrementor", nil, 18, 6000)) do inc = c end
    if inc then
      pcall(function() inc:setAttributeValue("AXValue", tostring(opts.bars)) end)
      local n = 0
      while tonumber(A(inc, "AXValue")) ~= opts.bars and n < 200 do
        inc:performAction(tonumber(A(inc, "AXValue")) > opts.bars and "AXDecrement" or "AXIncrement"); n = n + 1; M.sleep(0.03)
      end
    end
  end
  local before = {}; for _, w in ipairs(A(M.axapp(), "AXWindows") or {}) do before[A(w, "AXTitle") or ""] = true end
  for _, b in ipairs(M.findAll(hub, "AXButton", nil, 18, 6000)) do if M.text(b) == "Create project" then b:performAction("AXPress") end end
  for _ = 1, 40 do
    M.sleep(0.5)
    for _, x in ipairs(A(M.axapp(), "AXWindows") or {}) do
      local t = A(x, "AXTitle") or ""
      if t == "Activate Project for Playback" then M.press(M.find(x, "AXButton", "Do Not Activate", 6)) end
      if A(x, "AXSubrole") == "AXStandardWindow" and M.projectName(t) and not before[t] then
        M.rememberCreated(M.projectName(t)); M.placeWindows(); return t
      end
    end
  end
  return nil, "no new project window"
end

---------------------------------------------------------------- transpose (dialog preset)
-- Transpose the selection (selectAll: everything) by the interval from one note to another, using the
-- dialog's "Calculate interval" section. Its menus are fixed lists; the Interval/Quality menus are not
-- reliable through accessibility (the Quality menu shows a changing subset of qualities).
-- from/to: {name="C", accidental="Natural", octave="4"}.
function M.transpose(from, to, selectAll)
  M.activate()
  if selectAll ~= false then
    -- menu items, not keystrokes: after a view change the keyboard focus may not be in the score
    M.selectMenu({ "Edit", "Select None" }); M.sleep(0.3)
    if not M.selectMenu({ "Edit", "Select All" }) then return { ok = false, error = "Edit > Select All not available" } end
    M.sleep(1.0)
  end
  local settings = {
    { "transposeByQualityButton", true },
    { "sourceNoteName", from.name }, { "sourceNoteAccidental", from.accidental or "Natural" }, { "sourceNoteOctave", tostring(from.octave) },
    { "destNoteName", to.name }, { "destNoteAccidental", to.accidental or "Natural" }, { "destNoteOctave", tostring(to.octave) },
    { "applyCalculation", true },
  }
  return M.dialog({ "Write", "Transpose..." }, "Transpose", settings, "OK", "Edit.TransposeSelection")
end

-- Console log of what the bridge does in Dorico (Hammerspoon > Console). Off with DORICO_BRIDGE_QUIET = true.
local function short(v, n)
  local t = type(v) == "table" and hs.inspect(v, { depth = 2, newline = " ", indent = "" }) or tostring(v)
  t = t:gsub("%s+", " ")
  return #t > (n or 160) and (t:sub(1, n or 160) .. "…") or t
end
function M.say(what, ...)
  if DORICO_BRIDGE_QUIET then return end
  local parts = {}
  for i = 1, select("#", ...) do
    local v = (select(i, ...))          -- parentheses: only the i-th value, not the rest
    parts[#parts + 1] = short(v)
  end
  print(os.date("%H:%M:%S") .. " 🎼 " .. what .. (#parts > 0 and (": " .. table.concat(parts, " · ")) or ""))
end
for _, name in ipairs({ "cmd", "doricoLua", "menu", "open", "save", "closeAll", "closeNamed", "closeOne", "dialog",
                        "setControl", "switchLayout", "exportPdf", "transpose", "newProject", "selectMenu" }) do
  local f = M[name]
  if type(f) == "function" then
    M[name] = function(...)
      local ok, err = pcall(function(...)
        if name == "setControl" then
          local _, id, value = ...
          M.say(name, id, value)                                 -- skip the window object
        elseif name == "doricoLua" then
          M.say(name, tostring((...) or ""):sub(1, 120))
        else
          M.say(name, ...)
        end
      end, ...)
      if not ok then print("dorico-bridge log: " .. tostring(err)) end   -- logging must never break a job
      return f(...)
    end
  end
end

return M
