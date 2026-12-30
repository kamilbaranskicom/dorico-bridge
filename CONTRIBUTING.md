# Contributing to dorico-bridge

Thank you for helping. The bridge learns from people who use Dorico; you do not need to be a programmer to
teach it something, and an AI agent can do the coding part with you.

## Teach it something new

1. `dorico-bridge learn begin SOME.dorico short-name` (use a fixture or a scratch project, not your work).
2. Do the one thing in Dorico, then `dorico-bridge learn end short-name --describe "what I did"`.
3. Turn `FINDING.md` into a function, a catalog entry and a test (skill `learn-dorico-feature`; any agent
   can follow `.claude/skills/learn-dorico-feature/SKILL.md`). Format findings go to dorico-file-format.
4. `dorico-bridge contribute short-name` checks everything; add `--yes` to open the pull request.

## Rules

- Observation only: Dorico's files, UI, log, scripting and Remote Control. Never decompile, disassemble,
  debug or patch Dorico.
- Messages, code and documentation in English.
- Privacy: shared changes describe Dorico, never your music. No real titles, names, lyrics or passages, not
  even as examples; no projects except anonymized fixtures. `contribute` checks Project Info, paths, the
  projects of your learning sessions and the terms you add with `dorico-bridge private-terms add PROJECT`.
- Every capability has a status (`implemented` until tested end to end, then `verified` with the Dorico
  version) and is exposed in both the CLI and the MCP server.
- `python3 -m unittest discover -s tests` must pass (it runs on every pull request, on the maintainer's own computers: `.kbci.json`, statuses `kbci/...`).

## Rules for changes (agents and people)

- **Agent instructions** (AGENTS.md, CLAUDE.md, `.claude/skills/`, the principles) change only when the
  owner asks for it, in a pull request that says so in its title and changes no code. `dorico-bridge contribute`
  refuses them otherwise (`--agent-instructions` once the owner asked).
- **Invitations to share** must be seen: after a finding, end the reply with a short block of its own (a
  bold line or small heading) that says what would be shared, that sharing is optional, and how (`contribute`).
  Once per finding, not in every reply; nothing is sent without the user's yes.
- **Status follows the evidence.** Confirmed / verified only when Dorico shows, plays or exports exactly
  the predicted result. A file that opens without errors and keeps the values on saving is Observed /
  implemented. The entry says what was checked.
- **Name the agent.** Every change says who made it: `dorico-bridge contribute --made-with "<agent and model>"`
  (or "<name>, by hand"); commits made without `contribute` carry a `Co-Authored-By:` trailer.
- **Code:** Python 3.10 or newer (the checks run 3.10 and 3.12); file edits never write over their input;
  every capability in both the CLI and the MCP server.
