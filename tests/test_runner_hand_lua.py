"""runner.lua in plain Lua with a pretended Hammerspoon and clock (no Mac needed): a job of a test queue lets go of the
mouse while the user's hand is on it, and ends at once when Ready for testing is switched off."""
import os
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
LUA = shutil.which("lua5.4") or shutil.which("lua")
RUNNER = os.path.join(HERE, "..", "hammerspoon", "runner.lua")
FAKE = r'''
T, READY, FRONT, OUT, POSTED = 1000, true, "Dorico 6", arg[2], {}
local timers, tap = {}, nil
local stub; stub = setmetatable({}, { __index = function() return stub end, __call = function() return stub end,
  __concat = function() return "" end })
local function timer(at, every, f) local t = { at = at, every = every, f = f, on = true }
  t.stop = function() t.on = false end; t.start = function() t.on = true; return t end; t.running = function() return t.on end
  timers[#timers + 1] = t; return t end
function go(seconds)
  local t_end = T + seconds
  while true do
    local n
    for _, t in ipairs(timers) do if t.on and t.at <= t_end and (not n or t.at < n.at) then n = t end end
    if not n then break end
    T = math.max(T, n.at)
    if n.every then n.at = T + n.every else n.on = false end
    n.f()
  end
  T = t_end
end
os.time = function() return math.floor(T) end
local json = { ["queue-now.json"] = function() return { title = "t" } end, ["ready.json"] = function() return { ready = READY } end, ["discover.json"] = function() return { labpath = "/lab" } end }
local base = function(p) return p:match("([^/]+)$") end
local ty = { mouseMoved = 5, leftMouseDown = 1, leftMouseUp = 2, rightMouseDown = 3, rightMouseUp = 4, otherMouseDown = 25, otherMouseUp = 26,
  leftMouseDragged = 6, rightMouseDragged = 7, scrollWheel = 22, keyDown = 10, keyUp = 11, flagsChanged = 12 }
local name = {}; for k, v in pairs(ty) do name[v] = k end
local ev, appmt = {}, {}; ev.__index, appmt.__index = ev, appmt
local function event(kind) return setmetatable({ kind = kind }, ev) end
function ev:getType() return self.kind end
function ev:copy() return event(self.kind) end
function ev:setType(k) self.kind = k; return self end
function ev:getProperty() return self.pid or 0 end
function ev:post() POSTED[#POSTED + 1] = string.format("%.1f %s", T, name[self.kind]); return self end
function appmt:name() return FRONT end
function appmt:bundleID() return "x" end
function appmt:activate() FRONT = "Dorico 6"; return true end
local app = setmetatable({}, appmt)
local E = setmetatable({ types = ty, properties = { eventSourceUnixProcessID = 41 } }, { __index = function() return stub end })
E.newMouseEvent = function(k) return event(k) end
E.newScrollEvent = function() return event(ty.scrollWheel) end
hs = setmetatable({
  timer = { usleep = function() error("slept outside a job") end, secondsSinceEpoch = function() return T end,
    doAfter = function(s, f) return timer(T + s, nil, f) end, doEvery = function(s, f) return timer(T + s, s, f) end },
  json = { read = function(p) return json[base(p)] and json[base(p)]() end,
    write = function(t, p) if base(p) == "ready.json" then READY = t.ready elseif base(p) == "user-input.json" then BURSTS = t.bursts end end,
    encode = function() return "{}" end, decode = function() return {} end },
  fs = { mkdir = function() end, attributes = function(p) if json[base(p)] then return stub end local f = io.open(p); if f then f:close(); return stub end end,
    dir = function(d) local p = io.popen('ls "' .. d .. '"'); return function() return p:read("l") end, nil end, currentDir = function() return "/" end },
  execute = function() return "", true end,
  host = { idleTime = function() return T - (LAST or 0) end, localizedName = function() return "test" end },
  processInfo = { processID = 77 }, reload = function() end,
  mouse = { absolutePosition = function(p) if p then POSTED[#POSTED + 1] = string.format("%.1f pointer", T) end; return { x = 0, y = 0 } end },
  application = setmetatable({ watcher = { activated = "activated", new = function(f) CAME = f; return stub end }, frontmostApplication = function() return app end, get = function() return app end }, { __index = function() return stub end }),
  getObjectMetatable = function(n) return n == "hs.eventtap.event" and ev or n == "hs.application" and appmt or {} end,
  eventtap = { event = E, new = function(types, f) if #types > 5 then tap = f end; return stub end },
}, { __index = function() return stub end })
hs.eventtap.leftClick = function() E.newMouseEvent(ty.leftMouseDown):post(); hs.timer.usleep(200000); E.newMouseEvent(ty.leftMouseUp):post() end
hs.eventtap.scrollWheel = function() E.newScrollEvent():post() end
hs.eventtap.keyStroke, hs.eventtap.keyStrokes = function() end, function() end
function hand(kind, n, pid) if not pid then LAST = T end; for _ = 1, n or 5 do local e = event(ty[kind or "mouseMoved"]); e.pid = pid; tap(e) end end
function job(n, body, owner)
  local f = io.open(OUT .. "/jobs/" .. n .. ".lua", "w"); f:write("-- dorico-bridge owner: " .. (owner or "test queue: a test") .. "\n" .. body); f:close()
end
function answer(n) local f = io.open(OUT .. "/out/" .. n .. ".txt"); if not f then return "no answer" end; local s = f:read("a"); f:close(); return s end
WALK = "for _ = 1, 100 do hs.mouse.absolutePosition({x = 1, y = 1}); hs.eventtap.scrollWheel({0, 3}, {}, 'line'); hs.timer.usleep(1e6) end return 'walked'"
CLICKS = "for _ = 1, 100 do hs.eventtap.leftClick({x = 1, y = 1}); hs.timer.usleep(800000) end return 'clicked'"
DORICO_BRIDGE_BASE = OUT; DORICO_BRIDGE_QUIET = true; print = function() end
dofile(arg[1])
local function say(...) io.write(table.concat({ ... }, "\t"), "\n") end
SAY = say
'''


@unittest.skipUnless(LUA, "no Lua")
class Hand(unittest.TestCase):
    def go(self, script):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "jobs", "done"))
            os.makedirs(os.path.join(d, "out"))
            with open(os.path.join(d, "t.lua"), "w") as f:
                f.write(FAKE + script)
            r = subprocess.run([LUA, os.path.join(d, "t.lua"), RUNNER, d], capture_output=True, text=True, timeout=60)
            self.assertEqual(r.returncode, 0, r.stderr)
            return [x.split("\t") for x in r.stdout.strip().splitlines()]

    def test_no_pointer_no_scroll_while_the_hand_is_on_the_mouse(self):
        (before,), (during,), (waiting,), (after, back) = self.go("""
            job("job_a", WALK); go(5); SAY(#POSTED); POSTED = {}
            for _ = 1, 30 do hand(); go(1) end; SAY(#POSTED)
            SAY((answer("job_waiting"):gsub("%s+", " ")))
            go(15); POSTED = {}; go(10); SAY(#POSTED, table.concat(POSTED, ","):match("%d+%.%d ([a-z]+)"))""")
        self.assertGreater(int(before), 4)
        self.assertEqual(int(during), 0)                   # Dorico is in front all the time
        self.assertIn("waits for the user", waiting)       # the watchdog of the queue sees progress
        self.assertGreater(int(after), 4)                  # 20 s without the hand: the job goes on
        self.assertEqual(back, "pointer")

    def test_a_probe_with_a_name_of_its_own_is_a_job_of_the_queue_too(self):
        (posted,), (ans,) = self.go("""
            hand(); job("job_a", WALK, "dorico-lab pdf probe\\n-- dorico-bridge queue-job: 2026-x"); go(5); SAY(#POSTED)
            READY = false; go(2); SAY((answer("job_a"):gsub("%s+", " ")))""")
        self.assertEqual(int(posted), 0)
        self.assertIn("STOPPED", ans)

    def test_a_scroll_after_the_wait_goes_where_the_job_put_the_pointer(self):
        (posted,), = self.go("""
            job("job_a", "hs.mouse.absolutePosition({x = 1, y = 1}); hs.timer.usleep(1e6); hs.eventtap.scrollWheel({0, 3}, {}, 'line'); return 1")
            go(0.5); hand(); go(40); SAY((table.concat(POSTED, ","):gsub("%d+%.%d ", "")))""")
        self.assertEqual(posted, "pointer,pointer,scrollWheel")

    def test_other_hands_do_not_count(self):
        (stray,), (own,), (agent,) = self.go("""
            job("job_a", WALK); go(3); hand("mouseMoved", 2); POSTED = {}; go(5); SAY(#POSTED)
            hand("mouseMoved", 9, 77); POSTED = {}; go(5); SAY(#POSTED)
            READY = false; go(5); READY = true
            hand(); job("job_b", WALK, "Claude Code"); POSTED = {}; go(5); SAY(#POSTED)""")
        self.assertGreater(int(stray), 4)                  # a table that shook
        self.assertGreater(int(own), 4)                    # events the tests post themselves
        self.assertGreater(int(agent), 4)                  # a job the user asked for is not a job of the queue

    def test_ready_off_ends_the_job_at_once_and_lets_the_button_go(self):
        (ans,), (last,), (after,), (refused,), (again,) = self.go("""
            job("job_a", CLICKS); while #POSTED == 0 or not POSTED[#POSTED]:find("Down") do go(0.05) end
            READY = false; go(1.1); SAY((answer("job_a"):gsub("\\n", " ")))
            SAY(POSTED[#POSTED]:match("%a+")); POSTED = {}; go(30); SAY(#POSTED)
            job("job_b", CLICKS); go(2); SAY((answer("job_b"):gsub("\\n", " ")))
            READY = true; job("job_c", "return 'fine'"); go(2); SAY((answer("job_c"):gsub("\\n", " ")))""")
        self.assertTrue(ans.startswith("ERROR (runner) STOPPED: Ready for testing is off"), ans)
        self.assertEqual(last, "leftMouseUp")
        self.assertEqual(int(after), 0)
        self.assertIn("STOPPED", refused)
        self.assertIn("fine", again)

    def test_ready_on_is_a_go(self):
        (soon, late, typing),  = self.go("""
            local function first(script)
              POSTED = {}; READY = false; go(4); hand("leftMouseDown", 1); READY = true; go(1); hand("mouseMoved", 5)
              job("job_a", WALK); local t0 = T; script(); while #POSTED == 0 do go(0.2) end; return T - t0 end
            local soon = first(function() end)
            hand("leftMouseDown", 1); POSTED = {}; local t0 = T; while #POSTED == 0 do go(0.2) end; local late = T - t0
            SAY(soon, late, first(function() go(0.5); hand("keyDown", 1) end))""")
        self.assertLess(float(soon), 4)                    # 2 s after the pointer stopped, not 20
        self.assertGreater(float(late), 19)                # but only for the start
        self.assertGreater(float(typing), 19)              # and not for someone who types on

    def test_work_without_the_mouse_goes_on_behind_the_users_window(self):
        (busy, ans, front), = self.go("""
            FRONT = "Claude"; hand("keyDown", 5)
            job("job_a", "local b = DORICO_BRIDGE_USER_BUSY(); hs.timer.usleep(3e6); return tostring(b)"); go(4)
            SAY(tostring(DORICO_BRIDGE_USER_BUSY()), (answer("job_a"):gsub("%s+", " ")), FRONT)""")
        self.assertEqual((busy, front), ("false", "Claude"))         # outside a job nobody waits
        self.assertRegex(ans, r"^OK \(3.0 s\) true")

    def test_the_user_gets_the_front_back_when_dorico_takes_it(self):
        (typing, went_there, idle), = self.go("""
            local BACK = 0; local claude = { name = function() return "Claude" end, activate = function() BACK = BACK + 1 end }
            local function dorico() BACK = 0; CAME("Dorico 6", "activated", {}); return BACK end
            CAME("Claude", "activated", claude); hand("keyDown", 5); local a = dorico()
            go(3); hand("leftMouseDown", 1); local b = dorico()
            go(60); SAY(a, b, dorico())""")
        self.assertEqual((typing, went_there, idle), ("1", "0", "0"))

    def test_and_again_when_dorico_did_not_let_go(self):
        (stubborn, then),  = self.go("""
            local BACK = 0; local claude = { name = function() return "Claude" end }
            claude.activate = function() BACK = BACK + 1; if BACK == 4 then FRONT = "Claude" end end
            CAME("Claude", "activated", claude); hand("keyDown", 5); FRONT = "Dorico 6"; CAME("Dorico 6", "activated", {})
            go(1); local a = BACK; go(3); SAY(a, BACK)""")
        self.assertEqual((stubborn, then), ("4", "4"))

    def test_the_answer_says_whether_the_mouse_was_used_and_the_bursts_whether_dorico_got_them(self):
        (without,), (with_input,), (claude, dorico, move) = self.go("""
            job("job_a", "return 1"); go(1); SAY((answer("job_a"):gsub("\\n.*", "")))
            job("job_b", "hs.eventtap.leftClick({x = 1, y = 1}); return 1"); go(1); SAY((answer("job_b"):gsub("\\n.*", "")))
            FRONT = "Claude"; hand("keyDown", 3); go(9); FRONT = "Dorico 6"; hand("keyDown", 3); go(9); hand("mouseMoved", 9); go(2)
            SAY(BURSTS[1].dorico, BURSTS[2].dorico, BURSTS[3].dorico)""")
        self.assertNotIn("[input]", without)
        self.assertIn("[input]", with_input)
        self.assertEqual((claude, dorico, move), ("0", "3", "0"))

    def test_ready_off_leaves_the_work_of_other_agents(self):
        (ans,), = self.go("""
            job("job_a", "hs.timer.usleep(3e6); return 'mine'", "Claude Code"); go(1); READY = false; go(5); SAY((answer("job_a"):gsub("\\n", " ")))""")
        self.assertIn("mine", ans)


if __name__ == "__main__":
    unittest.main()
