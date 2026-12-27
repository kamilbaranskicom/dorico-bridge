# Plans: describe the result (`apply`)

Part of the [dorico-bridge README](../README.md).

## Example: the agent task "transpose down a minor third, check ranges, propose fixes"

```sh
dorico-bridge transpose-score Song.dorico m3 down --base ~/dorico-bridge-hs
```

1. copies `Song.dorico` to `Song_TR-m3.dorico` (the original is never touched);
2. opens the copy in Dorico and switches to the full score (projects can open in a part);
3. switches to Galley View, where every instrument has its own staff (Dorico does not edit condensed
   staves; `--editable condensing` switches condensing off instead), and back to Page View afterwards;
4. Write › Transpose, interval set through the dialog's "Calculate interval" fields;
5. saves (confirmed by `File.Save` in Dorico's log), reads the file and checks that every pitched note moved by exactly −3 semitones;
6. runs the range check: every note outside an instrument's range, grouped into phrases, with fixes.

Output: JSON report + text report, e.g.
`[ERROR] Bassoon 2 bars 42-50 in REF1: 9 note(s) out of range Bb1-A4 … Move Bassoon 2 bars 42-51 an octave up`.

## Plans: describe the result, let the bridge make it so (`apply`)

Instead of a list of steps, write what the project should look like. `apply` compares the plan with the file,
changes only what differs, saves the **next version** (`Song_k03.dorico` → `Song_k04.dorico`; the input is never
touched), reads that file back and reports what is still different. Running it again changes nothing.

```json
{
  "marks":    {"25": "VERSE 1", "41": "CHORUS 1"},
  "barlines": {"25": "double", "41": "thick", "88": "final"},
  "breaks":   {"Piano": [5, 9, 45], "Flute 1": {"system": [9], "frame": [61]}},
  "layout_options": {"*": {"barNumberLayoutOptions/barNumberFrequency": "kEveryBar"}},
  "page_size": {"Full score": "A3"},
  "project_info": {"title": "Song", "composer": "Me"},
  "chords": {"erase_background": true, "hide": ["Flute 1"]},
  "steps": [{"verb": "layout.page_turns", "note": "after the breaks"}]
}
```

```sh
dorico-bridge apply plan.json Song_k03.dorico --dry-run   # what would change
dorico-bridge apply plan.json Song_k03.dorico             # writes Song_k04.dorico and checks it
```

Every key is optional: `marks` (rehearsal marks, added if missing, and their suffixes), `barlines` (`double`,
`thick`, `final`, `start-repeat`, ... at the start of a displayed bar), `breaks` per layout, `layout_options` (`"*"`
= every layout), `options` (`engraving`, `notation`), `page_size`, `project_info`, `flow_info`, `chords`, and
`steps` (other verbs, listed with the command that runs them). The reference is the docstring of
`dorico_bridge/apply.py`; in MCP the tool is `apply_plan`. Chord settings are applied without a read-back yet.

**Does Dorico keep a file edit?** `roundtrip` answers that on a test file, never on your project:

```sh
dorico-bridge roundtrip data/plans/roundtrip-marks-barlines.json fixture.dorico --work /tmp/rt --base ~/dorico-bridge-hs
```

It applies the plan to a copy, opens and saves the copy in Dorico (macOS with Hammerspoon; no other project may be
open), reads the saved file back and lists what Dorico kept and what it dropped. A capability moves from
`implemented` to `verified` only after such a check. New rehearsal marks and barline types written offline passed
it (fixture F10, 11.12.2026: Dorico kept 2 marks and the double, thick and final barlines).

**Problem list.** What `apply` or `roundtrip` could not do goes to a problem list instead of being retried blindly:
`~/.dorico-bridge/problems.jsonl`, or `<share>/../problems/inbox/<host>.jsonl` when `share` (or `problems`) is set in
`~/.dorico-bridge/discover.json`. Each record says what failed, how to tell it is solved and what it needs (Dorico
or nothing). The bridge only records them; working through them (a test queue on a spare computer) is left to
your own tooling for now. Only the project's file name goes into a shared record, never its path.
