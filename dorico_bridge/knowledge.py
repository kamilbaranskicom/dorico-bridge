"""
Learned knowledge about the running Dorico: commands, menus, dialogs, observed behaviours.

The bridge learns by observing Dorico (its UI, its log, the files it saves, text in its application
files); it never decompiles, disassembles, debugs or patches Dorico. It learns in four ways, and keeps what it learns as JSON files in a knowledge folder
(default ~/.dorico-bridge/knowledge, or $DORICO_BRIDGE_KNOWLEDGE):

  menus.json            every menu item (path, enabled, shortcut)        <- Hammerspoon.menu_tree()
  commands.json         command names, with parameter examples and where they were seen
                        (Dorico's log, application files)      <- record_stop(), learn_command_names()
  dialogs/<name>.json   controls of a dialog (AXIdentifier, role, options) <- learn_dialog()
  notes.json            free-form findings with status and Dorico version  <- add_note()

Everything is tagged with the Dorico version it was seen in, so knowledge from an older version is
recognisable after an update. Nothing here is sent anywhere.
"""
import json
import os
import re
import time

DEFAULT_DIR = os.environ.get("DORICO_BRIDGE_KNOWLEDGE", os.path.expanduser("~/.dorico-bridge/knowledge"))


class Knowledge:
    def __init__(self, folder=DEFAULT_DIR, dorico_version=None):
        self.folder = folder
        self.version = dorico_version
        os.makedirs(os.path.join(folder, "dialogs"), exist_ok=True)

    # storage -------------------------------------------------------------
    def _path(self, name):
        return os.path.join(self.folder, name)

    def load(self, name, default):
        try:
            with open(self._path(name)) as f:
                return json.load(f)
        except (OSError, ValueError):
            return default

    def save(self, name, data):
        tmp = self._path(name) + ".tmp"
        with open(tmp, "w") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self._path(name))

    def _stamp(self):
        return {"dorico": self.version, "date": time.strftime("%Y-%m-%d")}

    # menus ---------------------------------------------------------------
    def store_menus(self, tree):
        self.save("menus.json", {"seen": self._stamp(), "items": tree})
        return len(tree)

    def find_menu(self, text):
        t = text.lower()
        return [" > ".join(i["path"]) for i in self.load("menus.json", {}).get("items", [])
                if t in " > ".join(i["path"]).lower()]

    # commands ------------------------------------------------------------
    def add_commands(self, entries, source):
        """entries: iterable of command strings ('Edit.Foo?Bar=1') or {'command': ...} dicts."""
        db = self.load("commands.json", {})
        new = 0
        for e in entries:
            c = e["command"] if isinstance(e, dict) else e
            name, _, params = c.partition("?")
            if not re.fullmatch(r"[A-Za-z]+\.[A-Za-z0-9]+", name):
                continue
            rec = db.setdefault(name, {"sources": [], "examples": [], "first_seen": self._stamp()})
            if not rec["sources"] and not rec["examples"]:
                new += 1
            if source not in rec["sources"]:
                rec["sources"].append(source)
            if params and c not in rec["examples"] and len(rec["examples"]) < 10:
                rec["examples"].append(c)
        self.save("commands.json", db)
        return new

    def add_command_list(self, commands, source="remote-api"):
        """Official command list from the Remote Control API: names, display names, parameter names."""
        db = self.load("commands.json", {})
        for c in commands:
            rec = db.setdefault(c["name"], {"sources": [], "examples": [], "first_seen": self._stamp()})
            if source not in rec["sources"]:
                rec["sources"].append(source)
            for k in ("displayName", "requiredParameters", "optionalParameters"):
                if c.get(k):
                    rec[k] = c[k]
        self.save("commands.json", db)
        return len(commands)

    def find_commands(self, text):
        t = text.lower()
        db = self.load("commands.json", {})
        return {k: v for k, v in db.items() if t in k.lower()}

    # dialogs -------------------------------------------------------------
    def store_dialog(self, name, inspected):
        data = {"name": name, "menu": inspected.get("menu"), "title": inspected.get("title"),
                "seen": self._stamp(), "controls": [c for c in inspected.get("controls", []) if c.get("role") != "AXStaticText"],
                "labels": [c.get("value") for c in inspected.get("controls", []) if c.get("role") == "AXStaticText"]}
        self.save(os.path.join("dialogs", re.sub(r"[^A-Za-z0-9_-]+", "_", name) + ".json"), data)
        return data

    def dialog(self, name):
        return self.load(os.path.join("dialogs", re.sub(r"[^A-Za-z0-9_-]+", "_", name) + ".json"), None)

    def dialogs(self):
        d = os.path.join(self.folder, "dialogs")
        return sorted(f[:-5] for f in os.listdir(d) if f.endswith(".json"))

    # notes ---------------------------------------------------------------
    def add_note(self, topic, text, status="observed"):
        """status: confirmed | observed | hypothesis (same meaning as in the dorico-file-format spec)."""
        notes = self.load("notes.json", [])
        notes.append({"topic": topic, "text": text, "status": status, **self._stamp()})
        self.save("notes.json", notes)
        return len(notes)

    def notes(self, topic=None):
        return [n for n in self.load("notes.json", []) if not topic or topic.lower() in n["topic"].lower()]


def command_names_from_text(text):
    """Dorico command names ('Family.Name') from text, one candidate per line."""
    pat = re.compile(r"^(Window|Edit|Write|View|Play|Engrave|Setup|Print|File|Project|NoteInput|UI|Library|Script|"
                     r"Filter|Select|Video|Transport|Mixer|Help|Tools|Key|Layout)\.[A-Za-z0-9]+$")
    return sorted({l.strip() for l in text.splitlines() if pat.match(l.strip())})
