---
name: dorico-task
description: Carry out a user's task on Dorico projects with dorico-bridge (analyse, edit, transpose, export, check ranges), choosing the safest layer and verifying the result.
---

# Do a Dorico task with the bridge

1. **Understand the request** in musical terms (which project, players, bars, layouts). Bars are Dorico's
   displayed numbers (`model.Project.bars`, labels like `0a`).
2. **Find the way**: `find "<task in words>" --state <state>` (MCP `find`; English or Polish). It returns the
   verb, its offline (file) and live (Dorico) ways, the way to take for the project's state, and the check.
   Never edit the file of a project that is open with unsaved work (`choose_way` answers live or ask).
   If nothing fits, `caps` / `capabilities` lists everything. Prefer, in order:
   - `file` layer, status verified (no Dorico needed, exact, fast);
   - `live` layer, status verified (Dorico does the musical work: transposition, respelling, layout);
   - a `recipe` or a learned command/dialog: tell the user it is less tested;
   - nothing fits → skill `learn-dorico-feature` (ask the user to show it once).
3. **Work on copies.** File tools write `out_path`; live workflows copy first. Name new files with the next
   version suffix the project uses (e.g. `_k11`), never overwrite.
4. **Live work**: say who you are (`DORICO_BRIDGE_AGENT`) and reserve Dorico (`dorico_reserve`; a BUSY
   answer: wait or do file work, never loop), make sure no other project is open (ask the user to close
   theirs), and release it with `dorico_finish` when done. The window may open
   in any layout (LIVE-3): switch layout explicitly. For edits across all staves use Galley View
   (LIVE-6). Confirm every step in the log; confirm the save (LIVE-15).
5. **Verify** by reading the saved file (notes, pitches, positions) and, for anything visual, by exporting
   PDFs and checking text or rendered crops.
6. **Report** what changed, where (file name), what was verified, and what needs the user's eye
   (e.g. range proposals that are musical choices: octave vs. swapping lines within the section).
