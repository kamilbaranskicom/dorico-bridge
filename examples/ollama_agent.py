#!/usr/bin/env python3
"""
Let a local model (Ollama) use dorico-bridge's tools without an MCP client.

    python3 examples/ollama_agent.py --model qwen3:30b "Which page size does layout 'Full score' of /path/Song.dorico use?"
    python3 examples/ollama_agent.py --tools layout_list,layout_headers ...   # offer fewer tools to small models

The tools are the MCP server's functions, called in this process (the mcp package is not needed). File tools
write new files only; live tools need Dorico (see README, Install). Prints the tool calls and the answer.
"""
import argparse
import inspect
import json
import os
import sys
import types
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TOOLS = {}


class _Registry:                               # stands in for the MCP server: collects the tool functions
    def __init__(self, *a, **k):
        pass

    def tool(self, *a, **k):
        def deco(f):
            TOOLS[f.__name__] = f
            return f
        return deco

    def run(self):
        pass


for _name in ("mcp", "mcp.server", "mcp.server.fastmcp"):
    sys.modules.setdefault(_name, types.ModuleType(_name))
sys.modules["mcp.server.fastmcp"].FastMCP = _Registry
import dorico_bridge.mcp_server  # noqa: E402,F401  (registers the tools)

TYPES = {str: "string", int: "integer", bool: "boolean", float: "number", dict: "object"}


def schema(f):
    props, required = {}, []
    for n, p in inspect.signature(f).parameters.items():
        t = TYPES.get(p.annotation, "array" if "list" in str(p.annotation) else "string")
        props[n] = {"type": t, **({"items": {"type": "string"}} if t == "array" else {})}
        if p.default is inspect.Parameter.empty:
            required.append(n)
    return {"type": "function", "function": {"name": f.__name__, "description": inspect.getdoc(f) or "",
                                             "parameters": {"type": "object", "properties": props, "required": required}}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("--model", default="qwen3:30b")
    ap.add_argument("--tools", help="comma-separated tool names (default: all)")
    ap.add_argument("--url", default="http://127.0.0.1:11434/api/chat")
    ap.add_argument("--steps", type=int, default=12)
    a = ap.parse_args()
    names = a.tools.split(",") if a.tools else sorted(TOOLS)
    tools = [schema(TOOLS[n]) for n in names]
    msgs = [{"role": "system", "content": "You work on Dorico projects with the tools. Use absolute paths exactly "
                                          "as given. Never overwrite an input file: write new files."},
            {"role": "user", "content": a.task}]
    for _ in range(a.steps):
        body = json.dumps({"model": a.model, "messages": msgs, "tools": tools, "stream": False, "think": False,
                           "options": {"num_ctx": 32768, "temperature": 0}}).encode()
        m = json.load(urllib.request.urlopen(urllib.request.Request(a.url, body), timeout=900))["message"]
        msgs.append(m)
        if not m.get("tool_calls"):
            print(m.get("content", ""))
            return
        for c in m["tool_calls"]:
            fn, args = c["function"]["name"], c["function"]["arguments"]
            try:
                res = str(TOOLS[fn](**args))
            except Exception as e:  # noqa: BLE001 - the model reads the error and corrects itself
                res = "ERROR %s: %s" % (type(e).__name__, e)
            print("-> %s(%s)\n   %s" % (fn, json.dumps(args, ensure_ascii=False)[:200], res[:200]), file=sys.stderr)
            msgs.append({"role": "tool", "content": res[:6000]})
    print("(stopped after %d steps)" % a.steps)


if __name__ == "__main__":
    main()
