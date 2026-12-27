"""Every MCP tool loads (also on the oldest supported Python), has a description and simple parameter types."""
import inspect
import sys
import types
import unittest

TOOLS = {}


class _Registry:
    def __init__(self, *a, **k):
        pass

    def tool(self, *a, **k):
        def deco(f):
            TOOLS[f.__name__] = f
            return f
        return deco

    def run(self):
        pass


class McpTools(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for name in ("mcp", "mcp.server", "mcp.server.fastmcp"):
            sys.modules.setdefault(name, types.ModuleType(name))
        sys.modules["mcp.server.fastmcp"].FastMCP = _Registry
        sys.modules.pop("dorico_bridge.mcp_server", None)
        import dorico_bridge.mcp_server  # noqa: F401

    def test_tools_have_descriptions_and_simple_types(self):
        self.assertGreater(len(TOOLS), 30)
        simple = (str, int, bool, float, dict, list, inspect.Parameter.empty)
        for name, f in TOOLS.items():
            self.assertTrue((f.__doc__ or "").strip(), "%s has no description" % name)
            for p in inspect.signature(f).parameters.values():
                ok = p.annotation in simple or str(p.annotation).startswith(("list[", "dict["))
                self.assertTrue(ok, "%s(%s: %s)" % (name, p.name, p.annotation))

    def test_docs_list_every_tool(self):
        import os
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        sys.path.insert(0, os.path.join(root, "tools"))
        import mcp_tools_doc
        with open(os.path.join(root, "docs", "mcp-tools.md"), encoding="utf-8") as f:
            self.assertEqual(f.read(), mcp_tools_doc.markdown(),
                             "docs/mcp-tools.md is out of date: python3 tools/mcp_tools_doc.py > docs/mcp-tools.md")


if __name__ == "__main__":
    unittest.main()
