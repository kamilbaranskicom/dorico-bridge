"""
Share what the bridge learned: check the changes in a repository and open a pull request on GitHub.

    dorico-bridge contribute [NAME] [--repo DIR] [--title T] [--only PATH ...] [--include-diff]   # plan + checks
    dorico-bridge contribute [NAME] ... --yes                                                      # send
    dorico-bridge contribute --check-only [--repo DIR] [--base REF]        # checks only (also run on GitHub)

Sharing is optional. Whatever the bridge learned already works on this computer; a pull request offers it
to everyone else who uses dorico-bridge or dorico-file-format. Nothing leaves this computer unless the
command is run with --yes.

NAME is a learning session (`learn begin/end`): its FINDING.md gives the title and the description. The
changes themselves are the files changed in the repository (spec entry, check, bridge function, ...).

Before anything is sent the changes must pass these checks:
  tests        experiments/run.py --fixtures (dorico-file-format), unittest in tests/, every module compiles
  english      messages and documentation in English (lines that read like another language are listed)
  projects     no Dorico projects (.dorico) except new, anonymous fixtures in fixtures/ (dorico-bridge anonymize)
  private      no tokens, keys, session files or personal paths (/Users/<name>/...), and none of the names,
               titles or lyric phrases of the projects used in learning sessions or listed with
               `dorico-bridge private-terms add PROJECT` (privacy.PrivateTerms). Examples in a shared change
               describe the format with made-up values.
  size         at most 3 MB per file and 10 MB in total
Then: branch learn/<name>, commit, push (to a fork when there is no write access), pull request (gh).
"""
import json
import os
import re
import subprocess
import sys
import time

MAX_FILE = 3 * 1024 * 1024
MAX_TOTAL = 10 * 1024 * 1024
TEXT_EXT = (".py", ".lua", ".md", ".txt", ".json", ".yml", ".yaml", ".toml", ".cfg", ".sh", ".example")
CODE_EXT = (".py", ".lua", ".sh")

SECRET_PATTERNS = [
    (r"gh[pousr]_[A-Za-z0-9]{30,}", "GitHub token"),
    (r"github_pat_[A-Za-z0-9_]{30,}", "GitHub token"),
    (r"sk-(?:ant-)?[A-Za-z0-9_-]{20,}", "API key"),
    (r"AKIA[0-9A-Z]{16}", "AWS key"),
    (r"xox[abprs]-[A-Za-z0-9-]{10,}", "Slack token"),
    (r"-----BEGIN [A-Z ]*PRIVATE KEY-----", "private key"),
    (r"""(?i)["']?(?:token|secret|password|api_key|apikey)["']?\s*[:=]\s*["'][^"'\s]{16,}["']""", "credential value"),
]
SECRET_FILES = re.compile(r"(^|/)(\.env|\.mcp\.json|session\.json|sessions\.json|.*\.pem|id_rsa.*|id_ed25519.*|"
                          r"credentials.*\.json|.*token.*\.(json|txt))$", re.I)
PERSONAL_PATH = re.compile(r"(/Users/|/home/|[A-Za-z]:\\\\?Users\\\\?)(?!you\b|user\b|USER\b|me\b|name\b|<|\$|\*)[A-Za-z0-9._-]+")
SHARE_HINT = ("SHARE THIS WITH OTHER DORICO USERS? Once it works, `dorico-bridge contribute %s` checks the changes "
              "and opens a pull request on GitHub. Optional: what was learned already works on this computer.")


# ---------------------------------------------------------------------- git helpers

def _run(args, cwd, check=True, input=None, timeout=600):
    r = subprocess.run(args, cwd=cwd, input=input, capture_output=True, text=True, timeout=timeout)
    if check and r.returncode != 0:
        raise RuntimeError("%s failed: %s" % (" ".join(args[:3]), (r.stderr or r.stdout).strip()[-800:]))
    return r


def _git(repo, *args, check=True, input=None):
    return _run(["git", "-C", repo] + list(args), repo, check, input).stdout


def default_repo():
    """The git repository this package lives in (a dorico-bridge checkout), or None."""
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return here if os.path.isdir(os.path.join(here, ".git")) else None


def changed_files(repo, base=None, only=()):
    """
    Files to send: [(path, status)] with status A (added), M (modified), D (deleted), R (renamed).
    base=None: uncommitted changes, including new files. base=REF: commits since REF (as in a pull request).
    """
    out = []
    if base:
        for line in _git(repo, "diff", "--name-status", "-M", "%s...HEAD" % base).splitlines():
            parts = line.split("\t")
            out.append((parts[-1], parts[0][0]))
    else:
        raw = _git(repo, "status", "--porcelain=v1", "-z", "--untracked-files=all")
        items = raw.split("\0")
        i = 0
        while i < len(items):
            e = items[i]
            i += 1
            if len(e) < 4:
                continue
            xy, path = e[:2], e[3:]
            if "R" in xy:
                i += 1                                   # the old name follows a rename
                st = "R"
            elif "D" in xy:
                st = "D"
            elif xy == "??" or "A" in xy:
                st = "A"
            else:
                st = "M"
            out.append((path, st))
    if only:
        keep = [o.rstrip("/") for o in only]
        out = [(p, s) for p, s in out if any(p == k or p.startswith(k + "/") for k in keep)]
    return out


def added_lines(repo, path, status, base=None):
    """Lines a change adds to `path` (all lines of a new file)."""
    full = os.path.join(repo, path)
    if status == "D" or not os.path.isfile(full):
        return []
    if not path.endswith(TEXT_EXT) and "." in os.path.basename(path):
        return []
    if status == "A" and not base:
        try:
            with open(full, encoding="utf-8") as f:
                return f.read().splitlines()
        except (UnicodeDecodeError, OSError):
            return []
    rng = ["%s...HEAD" % base] if base else ["HEAD"]
    diff = _git(repo, "diff", "-U0", *rng, "--", path, check=False)
    return [l[1:] for l in diff.splitlines() if l.startswith("+") and not l.startswith("+++")]


# ---------------------------------------------------------------------- checks

ENGLISH_WORDS = {"the", "a", "an", "of", "to", "and", "or", "is", "are", "in", "on", "for", "with", "not", "no",
                 "also", "after", "before", "from", "by", "as", "it", "this", "that", "be", "at", "if", "when"}


def looks_non_english(line):
    """True for a line whose words are largely written with letters outside English (e.g. a Polish sentence).
    Single accented words, hyphenated examples (syllables of lyrics) and English sentences that quote
    such words pass."""
    tokens = [t.strip(".,;:!?'\"()[]{}<>*`") for t in line.split()]
    ws = [w for t in tokens if "-" not in t and "_" not in t for w in re.findall(r"[^\W\d_]+", t)]
    if len(ws) < 3 or sum(w.lower() in ENGLISH_WORDS for w in ws) >= 2:
        return False
    foreign = [w for w in ws if any(ord(c) > 127 for c in w)]
    return len(foreign) >= 2 and len(foreign) / len(ws) >= 0.3


def scan_lines(path, lines, private=None):
    """Problems in added lines of one file: [(level, path, message)]. private: a privacy.PrivateTerms."""
    probs = []
    is_license = os.path.basename(path).upper().startswith(("LICENSE", "COPYING", "NOTICE"))
    for n, line in enumerate(lines, 1):
        hit = private.find(line) if private is not None and not is_license else None
        if hit:
            probs.append(("error", path, "line %d: contains private content (%s); use a made-up example" % (n, hit)))
        for pat, what in SECRET_PATTERNS:
            if re.search(pat, line):
                probs.append(("error", path, "line %d: looks like a %s" % (n, what)))
        m = PERSONAL_PATH.search(line)
        if m:
            probs.append(("error", path, "line %d: personal path %r (use ~/ or a placeholder)" % (n, m.group(0))))
        if looks_non_english(line):
            probs.append(("error" if path.endswith(CODE_EXT) else "warning", path,
                          "line %d: not in English? %r" % (n, line.strip()[:80])))
    return probs


def check_files(repo, files, base=None, private=None):
    probs, total = [], 0
    if not files:
        return [("error", "", "nothing to send: no changed files")]
    for path, st in files:
        full = os.path.join(repo, path)
        if st == "D":
            continue
        size = os.path.getsize(full) if os.path.isfile(full) else 0
        total += size
        if size > MAX_FILE:
            probs.append(("error", path, "%.1f MB; at most %d MB per file" % (size / 1048576, MAX_FILE // 1048576)))
        low = path.lower()
        if low.endswith((".dorico", ".dtn", ".dorico.bak")) and not low.startswith("fixtures/"):
            probs.append(("error", path, "Dorico project outside fixtures/ (projects may hold someone's music or personal data)"))
        if low.endswith(".dorico") and low.startswith("fixtures/") and st != "A":
            probs.append(("warning", path, "an existing fixture changed; fixtures are saved once (see CONTRIBUTING.md)"))
        if low.endswith(".dorico") and low.startswith("fixtures/") and os.path.isfile(full):
            from .privacy import fixture_problems
            for m in fixture_problems(full):
                probs.append(("error", path, "not anonymous: %s (dorico-bridge anonymize)" % m))
        if SECRET_FILES.search(path):
            probs.append(("error", path, "file that usually holds credentials or sessions"))
        probs += scan_lines(path, added_lines(repo, path, st, base), private)
    if total > MAX_TOTAL:
        probs.append(("error", "", "%.1f MB in total; at most %d MB" % (total / 1048576, MAX_TOTAL // 1048576)))
    return probs


def run_tests(repo):
    """[(name, ok, output tail)] for the tests this repository has."""
    py = sys.executable or "python3"
    res = []
    pkgs = [d for d in ("dorico_bridge", "reference", "experiments", "tests") if os.path.isdir(os.path.join(repo, d))]
    if pkgs:
        r = _run([py, "-m", "compileall", "-q"] + pkgs, repo, check=False)
        res.append(("compile", r.returncode == 0, (r.stdout + r.stderr)[-1500:]))
    if os.path.isfile(os.path.join(repo, "experiments", "run.py")):
        r = _run([py, "experiments/run.py", "--fixtures"], repo, check=False)
        res.append(("experiments/run.py --fixtures", r.returncode == 0, (r.stdout + r.stderr)[-1500:]))
    if os.path.isdir(os.path.join(repo, "tests")):
        # the whole suite takes 11-13 minutes on our own check runner (it took 6-9 on GitHub's)
        r = _run([py, "-m", "unittest", "discover", "-s", "tests", "-q"], repo, check=False, timeout=1800)
        res.append(("unittest tests/", r.returncode == 0, (r.stdout + r.stderr)[-1500:]))
    return res


def private_terms(knowledge=None):
    """Remembered private terms plus the names, titles and lyric phrases of every learning session's project."""
    from .privacy import PrivateTerms, project_terms
    pt = PrivateTerms()
    try:
        if knowledge is None:
            from .knowledge import Knowledge
            knowledge = Knowledge()
        for sess in knowledge.load("sessions.json", {}).values():
            src = sess.get("source")
            if src and os.path.exists(src):
                pt.update(*project_terms(src))
    except Exception:  # noqa: BLE001 - no knowledge folder (e.g. on GitHub): remembered terms only
        pass
    return pt


AGENT_FILES = ("AGENTS.md", "CLAUDE.md", ".claude/")


def instruction_problems(files, allowed=False, base=None):
    """Agent instructions change only when the owner asked, and never together with code."""
    instr = [p for p, _ in files if p.startswith(AGENT_FILES)]
    if not instr:
        return []
    code = [p for p, _ in files if not p.startswith(AGENT_FILES) and not p.endswith(".md")]
    if code:
        return [("error", ", ".join(instr), "agent instructions and code in one change; send them separately")]
    if allowed:
        return []
    level = "warning" if base else "error"          # on GitHub the owner decides while reviewing
    return [(level, ", ".join(instr), "agent instructions change only when the owner asked for it "
             "(then: --agent-instructions); see AGENTS.md, Rules for changes")]


def check(repo=None, base=None, only=(), knowledge=None, agent_instructions=False):
    """All checks for the changes in `repo` (uncommitted, or commits since `base`). Returns a report dict."""
    repo = os.path.abspath(repo or default_repo() or ".")
    files = changed_files(repo, base, only)
    private = private_terms(knowledge)
    probs = check_files(repo, files, base, private) + instruction_problems(files, agent_instructions, base)
    tests = run_tests(repo)
    probs += [("error", name, "tests failed:\n" + out) for name, ok, out in tests if not ok]
    return {"repo": repo, "files": files, "tests": [(n, ok) for n, ok, _ in tests],
            "errors": [p for p in probs if p[0] == "error"], "warnings": [p for p in probs if p[0] == "warning"],
            "ok": not any(p[0] == "error" for p in probs), "_private": private}


# ---------------------------------------------------------------------- finding -> title and description

def read_finding(knowledge, name):
    """{'name', 'what', 'dorico', 'commands', 'changed', 'path', 'text'} from a learning session's FINDING.md."""
    sess = knowledge.load("sessions.json", {}).get(name)
    if not sess:
        raise KeyError("no learning session %r (dorico-bridge learn list)" % name)
    path = os.path.join(sess["dir"], "FINDING.md")
    text = open(path, encoding="utf-8").read() if os.path.exists(path) else ""
    what = re.search(r"^- What was done: (.*)$", text, re.M)
    cmds = re.search(r"## Commands Dorico executed\s+```\n(.*?)```", text, re.S)
    changed = re.search(r"## What changed in score.dtn \((\d+) lines", text)
    return {"name": name, "path": path, "text": text, "dorico": sess.get("dorico"),
            "what": what.group(1).strip() if what else "",
            "commands": [c for c in (cmds.group(1).strip().splitlines() if cmds else []) if c and not c.startswith("(none")],
            "changed": int(changed.group(1)) if changed else None}


def describe(finding, files, report, title=None, include_diff=False):
    """(title, body) of the commit and the pull request."""
    if not title:
        what = (finding or {}).get("what") or ""
        if what.startswith("(describe"):
            what = ""
        title = ("Learned: %s" % (what or finding["name"])) if finding else "Update"
    title = title if len(title) <= 72 else title[:71] + "..."
    body = []
    if finding:
        body += ["Taught to dorico-bridge by demonstration (`learn begin/end %s`)." % finding["name"], "",
                 "- What was done in Dorico: %s" % (finding["what"] or "(not described)"),
                 "- Dorico version: %s" % (finding["dorico"] or "unknown")]
        if finding["commands"]:
            body += ["- Commands Dorico logged: " + ", ".join("`%s`" % c for c in finding["commands"][:12])]
        if finding["changed"] is not None:
            body += ["- Lines changed in score.dtn: %d" % finding["changed"]]
        body.append("")
    body += ["## Files", ""] + ["- `%s` (%s)" % (p, {"A": "new", "M": "changed", "D": "deleted", "R": "renamed"}[s])
                                for p, s in files] + [""]
    body += ["## Checks", ""] + ["- %s: %s" % (n, "passed" if ok else "FAILED") for n, ok in report["tests"]]
    body += ["- english, projects, private data, size: passed"]
    if report["warnings"]:
        body += ["", "Warnings:"] + ["- %s: %s" % (p or "-", m) for _, p, m in report["warnings"]]
    if include_diff and finding and finding["text"]:
        m = re.search(r"(## What changed in score.dtn.*?)(?=\n## Draft|\Z)", finding["text"], re.S)
        if m:
            body += ["", m.group(1).strip()]
    body += ["", "Sent with `dorico-bridge contribute`."]
    return title, "\n".join(body) + "\n"


# ---------------------------------------------------------------------- sending

def _slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower())[:40].strip("-") or time.strftime("%Y%m%d-%H%M")


def _origin(repo):
    url = _git(repo, "remote", "get-url", "origin").strip()
    m = re.search(r"github\.com[:/]([^/]+)/([^/]+?)(?:\.git)?$", url)
    if not m:
        raise RuntimeError("origin is not a GitHub repository: %s" % url)
    return m.group(1), m.group(2)


def contribute(name=None, repo=None, title=None, only=(), include_diff=False, send=False, knowledge=None, trailers=(),
               agent_instructions=False, made_with=None):
    """
    Check the changes and, with send=True, open a pull request. Returns a report dict; nothing is sent
    when a check fails or send is False (then 'result' says what would happen). trailers: lines added at
    the end of the commit message (e.g. "Signed-off-by: ..."), not to the pull request description.
    """
    repo = os.path.abspath(repo or default_repo() or ".")
    finding = None
    if name:
        if knowledge is None:
            from .knowledge import Knowledge
            knowledge = Knowledge()
        finding = read_finding(knowledge, name)
    rep = check(repo, None, only, knowledge, agent_instructions)
    private = rep.pop("_private")
    files = rep["files"]
    if include_diff and finding:
        from .privacy import fixture_problems
        sess = (knowledge.load("sessions.json", {}) if knowledge else {}).get(name, {})
        src = sess.get("source")
        if not src or not os.path.exists(src) or fixture_problems(src):
            rep["errors"].append(("error", "--include-diff", "the session used a project that is not anonymous; the diff "
                                  "can hold its music and text. Repeat the session on a fixture or an anonymized copy"))
    t, body = describe(finding, files, rep, title, include_diff)
    if made_with:
        body = body.replace("Sent with `dorico-bridge contribute`.", "Made with: %s. Sent with `dorico-bridge contribute`." % made_with)
    elif not any(x.lower().startswith("co-authored-by:") for x in trailers):
        rep["errors"].append(("error", "--made-with", "say who made the change: --made-with \"<person>, by hand\" or "
                              "--made-with \"<agent name and model>\" (AGENTS.md, Rules for changes)"))
    if looks_non_english(t) or (finding and looks_non_english(finding["what"])):
        rep["errors"].append(("error", "title", "write the title and the description in English (--title)"))
    for where, text in (("title", t), ("description", body)):
        for line in text.splitlines():
            hit = private.find(line)
            if hit:
                rep["errors"].append(("error", where, "contains private content (%s)" % hit))
                break
    rep["ok"] = not rep["errors"]
    owner, name_ = _origin(repo)
    branch = "learn/" + _slug(name or t)
    rep.update({"title": t, "body": body, "branch": branch, "target": "%s/%s" % (owner, name_)})
    if not rep["ok"]:
        rep["result"] = "not sent: fix the errors above"
        return rep
    if not send:
        rep["result"] = ("checks passed; nothing sent. Run again with --yes to create branch %s, commit %d file(s), "
                         "push and open a pull request on %s/%s. Sharing is optional." % (branch, len(files), owner, name_))
        return rep
    # --- send
    if _run(["gh", "auth", "status"], repo, check=False).returncode != 0:
        rep.update(ok=False, result="not sent: GitHub CLI is not signed in (run `gh auth login`)")
        return rep
    meta = json.loads(_run(["gh", "repo", "view", "%s/%s" % (owner, name_), "--json", "defaultBranchRef,viewerPermission"],
                           repo).stdout)
    base_branch = meta["defaultBranchRef"]["name"]
    can_push = meta.get("viewerPermission") in ("ADMIN", "MAINTAIN", "WRITE")
    existing = _git(repo, "branch", "--list", branch).strip()
    if existing:
        branch += "-" + time.strftime("%H%M%S")
        rep["branch"] = branch
    previous = _git(repo, "rev-parse", "--abbrev-ref", "HEAD").strip()
    _git(repo, "switch", "-c", branch)
    paths = [p for p, _ in files]
    _git(repo, "add", "-A", "--", *paths)
    msg = t + "\n\n" + body + ("\n" + "\n".join(trailers) + "\n" if trailers else "")
    _git(repo, "commit", "-q", "-F", "-", input=msg)
    if can_push:
        remote, head = "origin", branch
    else:
        user = _run(["gh", "api", "user", "--jq", ".login"], repo).stdout.strip()
        remotes = _git(repo, "remote").split()
        if "fork" not in remotes:
            _run(["gh", "repo", "fork", "%s/%s" % (owner, name_), "--remote", "--remote-name", "fork"], repo)
        remote, head = "fork", "%s:%s" % (user, branch)
    _git(repo, "push", "-q", "-u", remote, branch)
    pr = _run(["gh", "pr", "create", "--repo", "%s/%s" % (owner, name_), "--base", base_branch, "--head", head,
               "--title", t, "--body-file", "-"], repo, input=body).stdout.strip()
    rep.update({"pull_request": pr.splitlines()[-1] if pr else "", "via": "fork" if remote == "fork" else "origin",
                "result": "pull request opened: %s. You are on branch %s; `git switch %s` goes back."
                          % (pr.splitlines()[-1] if pr else "?", branch, previous)})
    return rep


def format_report(rep):
    out = ["Repository: %s" % rep["repo"], "Files (%d):" % len(rep["files"])]
    out += ["  %s %s" % (s, p) for p, s in rep["files"]]
    out += ["Tests: " + (", ".join("%s %s" % (n, "ok" if ok else "FAILED") for n, ok in rep["tests"]) or "none found")]
    for lvl in ("errors", "warnings"):
        if rep[lvl]:
            out.append("%s:" % lvl.capitalize())
            out += ["  %s%s" % ((p + ": ") if p else "", m) for _, p, m in rep[lvl]]
    if rep.get("title"):
        out += ["Pull request: %s -> %s (branch %s)" % (rep["title"], rep["target"], rep["branch"])]
    if rep.get("result"):
        out.append(rep["result"])
    return "\n".join(out)
