# AI agents: MCP clients, Claude Code, several agents at once

Part of the [dorico-bridge README](../README.md).

## Using it with AI agents

Any MCP client can use the bridge (`dorico-bridge setup --mcp DIR` writes the configuration). Agent
instructions are in [AGENTS.md](../AGENTS.md); step-by-step procedures in `.claude/skills/*/SKILL.md` are plain
Markdown. Without an MCP client, `examples/ollama_agent.py` lets a local model (Ollama) call the same tools;
qwen3:30b answered layout questions and changed a layout option correctly with all tools offered (46 at the time).

### Claude Code


Both repositories carry a `CLAUDE.md` (principles, map, common tasks) and project skills in
`.claude/skills/`: `dorico-task` (do a task safely and verify it), `learn-dorico-feature` (teach the
bridge something new) and `contribute` (share it as a pull request, optional); in dorico-file-format `add-format-property` and `check-dorico-version`. Copy
`.mcp.json.example` to `.mcp.json`, fill in your paths, and Claude Code gets the MCP tools in this folder.
A typical request: *"Teach the bridge to hide empty staves in the full score"* - Claude runs
`learn_begin`, asks you to do it once in Dorico, reads the finding, and turns it into a property, a
check and a capability.

## Several agents at once

One agent can review pull requests while another edits a score. Live work in Dorico is reserved by one agent
at a time; the file layer needs no reservation.

```sh
export DORICO_BRIDGE_AGENT="Gemini CLI"                          # who you are (MCP: also via the environment)
dorico-bridge live --base ~/dorico-bridge-hs reserve "fix notes in Song"
dorico-bridge live --base ~/dorico-bridge-hs lease               # who has reserved Dorico, for what
dorico-bridge live --base ~/dorico-bridge-hs finish              # save and close what you opened, release
```

Another agent then gets, at once and without queuing: *BUSY: Gemini CLI is working in Dorico (fix notes in
Song) since 20:50 CET; try again in about 110 s, or use the file tools meanwhile*. The reservation is renewed
by every live call and expires 2 minutes after the last one; multi-step workflows (PDF export, transposition,
learning sessions, fixtures) reserve by themselves. The Hammerspoon runner refuses other agents' jobs too, and
its menu shows who works on what and can release a forgotten reservation. MCP tools: `dorico_reserve`,
`dorico_status`, `dorico_finish`.

Jobs that never touch Dorico (reading files, git, a shell command) can pass a reservation:
`Hammerspoon.run(lua, dorico=False)` marks the job `-- dorico-bridge uses-dorico: no`, the runner runs it between
the reserving agent's jobs and shows 🎼○ meanwhile. Keep such jobs short: the runner does one job at a time.
