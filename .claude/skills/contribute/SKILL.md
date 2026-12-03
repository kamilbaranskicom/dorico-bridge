---
name: contribute
description: Share what dorico-bridge learned (a new capability, spec property, check or fixture) as a pull request on GitHub, after checks for tests, English, projects, private data and size. Optional for the user; use when they want to share, or offer it after a learning session.
---

# Share what was learned

Sharing is optional. Say so when you offer it: what the bridge learned already works on this computer.

1. **Find the changes.** Bridge code, KNOWLEDGE.md, catalog, tests → the dorico-bridge checkout. SPEC.md,
   `experiments/run.py`, fixtures → the dorico-file-format checkout (`--repo`). One pull request per
   repository.
2. **Dry run:** `dorico-bridge contribute NAME [--repo DIR] [--only PATH ...]` (MCP: `contribute`,
   `send=false`). NAME is the learning session; without one, give `--title`.
3. **Fix every error** it lists, then run it again:
   - tests failing → fix the code or the check, not the test's expectation, unless the test is wrong;
   - "not in English" → translate the message or text (lyrics and names in examples are fine);
   - Dorico project outside `fixtures/` → never send the user's projects; make a fixture from its recipe;
   - personal path, token or session file → remove it (use `~/` or a placeholder such as `/Users/you/`);
   - too large → leave the file out (`--only`) or make it smaller.
   Read the warnings and decide with the user.
4. **Show the user** the title, the file list and the target repository, and ask whether to send it. The
   score.dtn diff from FINDING.md is left out unless they agree to `--include-diff` (it can contain the
   music of the project used in the session).
5. **Send** only after a clear yes: add `--yes` (MCP `send=true`) and `--made-with "<your agent name and
   model>"` (MCP `made_with`). It creates `learn/<name>`, commits,
   pushes (to a fork if the user cannot write to the repository) and opens the pull request; report the
   link and the branch the checkout is now on.

Needs the GitHub CLI signed in (`gh auth status`; otherwise ask the user to run `gh auth login`).
