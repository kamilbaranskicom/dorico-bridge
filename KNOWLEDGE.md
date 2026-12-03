# Driving Dorico: findings

Behaviour of the running application (not the file format; that is in dorico-file-format/SPEC.md), learned
by using Dorico, reading its log and the text in its application files; never by decompiling or debugging.
Same status words as the spec: **Confirmed** (controlled experiment), **Observed**, **Hypothesis**.
Dorico Pro 6.2.40 on macOS unless stated.

| ID | Finding | Status | How it was checked |
|---|---|---|---|
| LIVE-1 | Every executed command is logged in `~/Library/Application Support/Steinberg/Dorico 6/application.log` as `Executing command: X?params` and `notifyPostCommandExecute: X (n ms)`. | Confirmed | commands sent by the bridge appear with their parameters |
| LIVE-2 | Commands triggered by dialogs are logged **without** their parameters (`Edit.TransposeSelection`). The dialog has to be driven through its controls. | Observed | Transpose dialog |
| LIVE-3 | A project can open in a part layout: the active tab of the saved window state wins. | Confirmed | a 41-player project opened in its "Piano" part; Select All then selects only the piano |
| LIVE-4 | `Window.SwitchToLayout` needs three parameters: `OpenScoreID`, `ScoreLayoutViewContainerID`, `LayoutID` (ids from the Remote Control API: `getstatus` → `activeOpenScoreID`, `activeViewContainerID`; `getlayouts`). With `LayoutID` alone (or a guessed `LayoutName`) it runs without error and does nothing. | Confirmed | Full score → Flute → Full score with all three ids |
| LIVE-5 | Dorico does not edit music on condensed staves: Select All + Transpose leaves condensed players unchanged. Switching condensing off (`Edit.ToggleLayoutCondensing`) first fixes it. | Confirmed | 15 condensed players unchanged, then all 38 transposed |
| LIVE-6 | Galley View shows every instrument on its own staff, so Select All + Transpose there edits condensed players too (alternative to LIVE-5). | Confirmed | full score in Galley View: all 38 pitched instruments −3 (3 Dec 2026) |
| LIVE-7 | Through accessibility, the Quality menu of the Transpose dialog lists a changing subset of qualities, and control titles can be stale. The "Calculate interval" fields (from note → to note, Apply) are reliable. | Confirmed | Third/Minor not offered with direction Down; calculation from C4 to A3 gives −3/12, Third, Minor |
| LIVE-8 | Qt pop-up menus appear as untitled windows; closed ones stay in the window list. The open one is the frontmost untitled window. | Observed | old interval menus still listed after closing |
| LIVE-9 | Searching the whole accessibility tree of a large score hits element limits; search dialogs and pop-ups by window. | Observed | missing menu items with an app-wide search |
| LIVE-10 | The layout selector in the toolbar is a QML combo box whose pop-up is not exposed to accessibility; the element is replaced when the layout changes. | Observed | no items after AXShowMenu; stale element after switching |
| LIVE-11 | Keystrokes that reach the score window are shortcuts: space = Play, S = slur, O = force duration, W = counterpart layout. | Confirmed | accidental typing started playback |
| LIVE-12 | `Script › Run Last Script` runs the last Lua file chosen with *Run Script…*; Lua `app:doCommand(...)` then runs any command. | Confirmed | bridge command path |
| LIVE-13 | About 860 command names are present as text in the application files. Superseded by LIVE-17 (the official list, with parameters). | Observed | `strings` on Dorico 6.2.40 |
| LIVE-14 | Transposing with Write › Transpose keeps correct spelling (letters move by the interval's number). | Confirmed | G→E, E→C, F→D … for −m3 |
| LIVE-15 | A menu click made while Dorico is busy (e.g. re-laying out after a view change) can be lost without any error. Count an action as done only when its command appears in the log. | Confirmed | File › Save after switching back to Page View: no `File.Save` in the log, changes not saved |
| LIVE-16 | Commands chosen from menus are logged with their parameters, e.g. View › Galley View = `Window.SwitchLayoutAspectType?LayoutAspectType=kGalleyViewAspect`. Recording the log while the user works is the way to learn command names and parameters. | Observed | log during the Galley View runs |
| LIVE-17 | The Remote Control API (`ws://127.0.0.1:4560`, Preferences) answers `getcommands` with all 1090 commands, their display names and required/optional parameter names (412 have parameters); also `getstatus`, `getflows`, `getlayouts`, `getlibrarycollections`. It listens on 127.0.0.1 only, so the client runs on the Mac (the bridge starts it through Hammerspoon). The first connection needs "Allow" in Dorico; the session token is then reused. `getappinfo` is not a message (`kUnhandledMessage`). | Confirmed | `dorico-bridge live remote …`, 3 Dec 2026 |
| LIVE-18 | Through the Remote Control API, window, view, project and file commands (`Window.SwitchToLayout`, `Window.SwitchLayoutAspectType`, `Project.Player.*`, `File.Save`, `Edit.Undo`) run while another app is in front. Editing commands (`Edit.SelectAll`, `Edit.ToggleLayoutCondensing`, `NoteInput.CreateTimeSignature`, ...) answer `kCommandNotAllowed` unless Dorico is the active app; with Dorico active they run (no menu clicks needed). | Confirmed | same commands with Finder in front and with Dorico in front |
