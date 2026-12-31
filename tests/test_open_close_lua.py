"""Opening and closing in doricobridge.lua, run in plain Lua with a pretended Dorico and clock (no Mac needed)."""
import os
import shutil
import subprocess
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
LUA = shutil.which("lua5.4") or shutil.which("lua")
MODULE = os.path.join(HERE, "..", "hammerspoon", "doricobridge.lua")
FAKE = r'''
T, EVENTS, LOG, NAME = 0, {}, arg[2], arg[4] or "Song"
local wins, nofun = {}, function() end
local function at(t, f) EVENTS[#EVENTS + 1] = { t = t, f = f } end
local function run() for i = #EVENTS, 1, -1 do if EVENTS[i].t <= T then local e = table.remove(EVENTS, i); e.f() end end end
local function el(t) t.attributeValue = function(s, n) if T < (BUSY or 0) then T = T + 3; run(); return nil end return s.a[n] end
  t.setAttributeValue = function(s, n, v) s.a[n] = v end
  t.performAction = function(s, n) if n == "AXPress" and s.press then s.press() end return s end; return t end
local function drop(w) for i = #wins, 1, -1 do if wins[i] == w then table.remove(wins, i) end end; w.a = {} end
local function log(s) local f = io.open(LOG, "a"); f:write(s .. "\n"); f:close() end
local appel = el({ a = {}, setTimeout = nofun }); appel.a.AXWindows = wins
FRONT, OPEN = 0, ""
local app = { activate = function() FRONT = FRONT + 1 end, kill = nofun, path = function() return "" end, findMenuItem = function() return { enabled = true } end }
CLICKS = 0
function app.selectMenuItem(_, p)
  if p[2] == "Save" then SAVED = true; at(T + 0.2, function() log("Executing command: File.Save") end)
    at(T + 1, function() log("notifyPostCommandExecute: File.Save (750 ms)") end) end
  if p[2] == "Close Project" then
  CLICKS = CLICKS + 1
  if CLICKS == 1 then log("Executing command: File.CloseProject") else log("Queue after push: {File.CloseProject}") end
  if SAVED then at(T + 1, function() drop(SONG); log("notifyPostCommandExecute: File.CloseProject (990 ms)") end) return true end
  if arg[3] == "unread" then return true end
  at(T + 0.3, function() local d; d = el({ a = { AXSubrole = "AXDialog", AXTitle = "Close" } })
    if arg[3] == "nodont" then d.a.AXTitle = "Save changes to '" .. NAME .. "' before closing?" end
    d.a.AXChildren = { el({ a = { AXRole = "AXButton", AXTitle = arg[3] == "nodont" and "Save" or "Don't Save" }, press = function() drop(d); BUSY = T + 3.5
      at(T + 3.5, function() drop(SONG) end) end }) }; wins[#wins + 1] = d end) end return true end
package.loaded["hs.axuielement"] = { systemWideElement = function() return { setTimeout = nofun } end, applicationElement = function() return appel end }
hs = { timer = { usleep = function(us) T = T + us / 1e6; run() end, secondsSinceEpoch = function() return T end },
  application = { get = function(b) if b:find("dorico6") then return app end end }, fs = { attributes = function(f) return FILE and f == FILE or nil end },
  screen = { allScreens = function() return {} end, primaryScreen = nofun, find = nofun }, json = { encode = function(t) return t.text .. "|" .. table.concat(t.buttons, ",") end }, eventtap = {},
  execute = function(c) OPEN = OPEN .. c
    if not SILENT then log("Executing command: File.Open?File=Song.dorico") end
    local blank, nofonts = arg[3] == "template", arg[3] == "nofonts"
    if arg[3] == "fonts" then log("Checking for missing fonts") elseif nofonts then log("Checking for missing fonts...done") end
    at(1, function() local d; d = el({ a = { AXSubrole = "AXDialog", AXTitle = arg[3] and ("template fonts nofonts"):find(arg[3], 1, true) and "" or "missing fonts" } })
      d.a.AXChildren = { el({ a = { AXRole = "AXButton", AXTitle = blank and "Continue" or "OK" }, press = function() drop(d); FONTS = T
        at(T + 2, function() SONG = el({ a = { AXSubrole = "AXStandardWindow", AXTitle = "Flow 1 in " .. NAME } }); wins[#wins + 1] = SONG
          if not SILENT then log("notifyPostCommandExecute: File.Open?File=Song.dorico (9 ms)") end end)
        if not SILENT then at(T + 6, function() READY = T; log("Document setup and activation complete") end) end end }) }
      if blank then table.insert(d.a.AXChildren, 1, el({ a = { AXRole = "AXButton", AXTitle = "Use Auto Playback Template" },
        press = function() error("the project was changed") end })) end
      if arg[3] == "manyfonts" then               -- 79 missing fonts: the table of them stands before OK and Cancel
        local rows = {}
        for i = 1, 79 do local cells = {}; for j = 1, 5 do cells[j] = el({ a = { AXRole = "AXCell" } }) end
          rows[i] = el({ a = { AXRole = "AXRow", AXChildren = cells } }) end
        d.a.AXChildren = { el({ a = { AXRole = "AXTable", AXChildren = rows } }), el({ a = { AXRole = "AXGroup", AXChildren = {
          d.a.AXChildren[1], el({ a = { AXRole = "AXButton", AXTitle = "Cancel" }, press = function() error("Cancel was pressed") end }) } } }) }
      end
      wins[#wins + 1] = d end) end }
SILENT = arg[3] == "silent"
if arg[3] == "busy" then DORICO_BRIDGE_USER_BUSY = function() return true end end
local DB = dofile(arg[1]); DB.logfile = LOG; DB.placeWindows = nofun; DB.limitOpen = nofun
assert(DB.open("/x/" .. NAME .. ".dorico")); OPENED = T
if arg[3] == "options" then
  local o; o = el({ a = { AXSubrole = "AXDialog", AXTitle = NAME .. " - Engraving Options" } })
  o.a.AXChildren = { el({ a = { AXRole = "AXButton", AXTitle = "Apply" }, press = function() error("Apply was pressed") end }),
    el({ a = { AXRole = "AXButton", AXTitle = "Close" }, press = function() at(T + 0.1, function()
      if ASKED then return end
      local q; q = el({ a = { AXSubrole = "AXDialog", AXTitle = "" } }); ASKED = true
      q.a.AXChildren = { el({ a = { AXRole = "AXButton", AXTitle = "Apply Changes" }, press = function() error("applied") end }),
        el({ a = { AXRole = "AXButton", AXTitle = "Discard Changes" }, press = function() drop(q); drop(o) end }) }
      wins[#wins + 1] = q end) end }) }
  wins[#wins + 1] = o
  local select = app.selectMenuItem
  app.selectMenuItem = function(s, p) if p[2] == "Close Project" then
    for _, w in ipairs(wins) do if w == o then error("Dorico crashes") end end end return select(s, p) end
end
if arg[3] == "saved" then FILE = "/x/a b/" .. NAME .. ".dorico"; SONG.a.AXDocument = "file:///x/a%20b/" .. NAME .. ".dorico" end
if arg[3] == "unread" then
  local ok, why = DB.closeNamed({ NAME }); assert(not ok); local first = T - OPENED
  assert(not DB.closeNamed({ NAME }))                 -- the next job tries again: still one click
  print(why); print(CLICKS, first); os.exit(0)
end
assert(DB.closeNamed({ NAME }))
print(string.format("%.2f %.2f %.2f %d", FONTS - 1, OPENED - (READY or FONTS + 2), T - OPENED, #wins))
if arg[3] == "busy" then print(FRONT, OPEN:find("open -g -b", 1, true) or 0) end
'''


@unittest.skipUnless(LUA, "no Lua")
class OpenClose(unittest.TestCase):
    def go(self, *args, log=""):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "log"), "w") as f:
                f.write(log)
            with open(os.path.join(d, "t.lua"), "w") as f:
                f.write(FAKE)
            r = subprocess.run([LUA, os.path.join(d, "t.lua"), MODULE, os.path.join(d, "log"), *args], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            return [float(x) for x in r.stdout.strip().splitlines()[-1].split()]

    def test_answers_at_once_and_waits_for_the_log(self):
        fonts, after_ready, close, left = self.go()
        self.assertLessEqual(fonts, 0.3)               # the dialog is answered as soon as it is there
        self.assertGreater(after_ready, 0)             # but the project is not called open before Dorico is ready
        self.assertLess(after_ready, 1.5)
        self.assertGreater(close, 3.5)                 # Dorico is busy closing: no answer is not "closed"
        self.assertLess(close, 9)
        self.assertEqual(left, 0)

    def test_the_playback_template_question_is_known_by_its_buttons(self):
        fonts, *_, left = self.go("template")              # 30 December 2026: its text was a dead reference, every job stopped
        self.assertLessEqual(fonts, 0.3)
        self.assertEqual(left, 0)

    def test_missing_fonts_without_a_text_is_known_from_the_log(self):
        self.assertLessEqual(self.go("fonts")[0], 0.3)
        with self.assertRaisesRegex(AssertionError, "dialog: "):    # any other window with an OK button is still left alone
            self.go("nofonts")

    def test_a_long_table_before_the_buttons_does_not_hide_them(self):
        # 31 December 2026: Missing Fonts with 79 rows; the search for buttons ended inside the table, the dialog was taken
        # for a progress window and stayed until the watchdogs quit Dorico (every kbScoreHub print of a k00 score failed)
        self.assertLessEqual(self.go("manyfonts")[0], 0.3)

    def test_a_work_copy_is_closed_with_save_when_dont_save_is_unreadable(self):
        self.assertEqual(self.go("nodont", "exp-1")[3], 0)

    def test_nothing_else_is_ever_saved(self):
        with self.assertRaisesRegex(AssertionError, "could not close|closeNamed"):
            self.go("nodont")

    def test_an_experiments_copy_is_saved_first_and_closes_without_a_question(self):
        *_, close, left = self.go("saved", "exp-20261230-120000-bench-1a2b3c")
        self.assertEqual(left, 0)
        self.assertLess(close, 4)

    def test_a_long_log_does_not_hold_the_bridge(self):
        t0 = time.time()                                    # 30.12.2026: 75 s in a pattern, real time, not the pretended clock
        self.go("saved", "exp-20261230-120000-bench-1a2b3c", log="2026-12-30 16:00:16.462 [info] ping response\n" * 5000)
        self.go("fonts", log="2026-12-30 16:00:16.462 [info] ping response\n" * 5000)
        self.assertLess(time.time() - t0, 5)

    def test_only_an_experiments_copy_is_saved_first(self):
        for name in ("exp-chk-01", "Song"):                # a copy of the user's score that was exported stays as it is
            self.assertGreater(self.go("saved", name)[2], 3.5, name)      # closed through the question, as before

    def test_a_question_nobody_can_read_is_reported_and_closing_is_clicked_once(self):
        clicks, secs = self.go("unread", "exp-20261230-120000-bench-1a2b3c")    # 30.12.2026: 13 closes queued, 27 minutes
        self.assertEqual(clicks, 1)
        self.assertLess(secs, 60)

    def test_the_options_window_goes_before_the_project(self):
        self.assertEqual(self.go("options")[3], 0)         # closing the project first crashes Dorico

    def test_while_the_user_works_nothing_comes_to_the_front(self):
        front, in_background = self.go("busy")
        self.assertEqual((front, in_background), (0, 1))

    def test_without_the_log_line_a_quiet_window_counts(self):
        _, after_window, _, left = self.go("silent")
        self.assertTrue(3 <= after_window < 5, after_window)
        self.assertEqual(left, 0)


if __name__ == "__main__":
    unittest.main()
