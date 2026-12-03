"""
Keep personal data out of what is shared: anonymise projects, and recognise names, titles and lyrics.

What counts as personal: Project Info (titles, composer, lyricist, ...), paths with a user name, the text and
the music of real pieces. A shared change may describe the FORMAT (record names, value types, made-up
examples), never the content of someone's project.

    anonymize(src, dst)                     # copy with Project Info, paths, export folders and previews cleared
    fixture_problems(path)                  # why a .dorico file is not anonymous (empty = fine)
    PrivateTerms().add_project(path)        # remember a project's names, titles and lyric phrases locally
    PrivateTerms().find(line)               # which remembered term or phrase a line contains

The list of terms is kept in ~/.dorico-bridge/private-terms.txt (or $DORICO_BRIDGE_PRIVATE_TERMS) and never
leaves the computer. `contribute` also reads the projects of the learning sessions it sends.
"""
import os
import re
import unicodedata
import zipfile

INFO_FIELDS = ("title", "subtitle", "dedication", "composer", "arranger", "lyricist", "artist", "copyist",
               "publisher", "editor", "copyright", "workNumber", "composerDates", "compositionYear", "otherInfo")
PERSON_FIELDS = ("composer", "arranger", "lyricist", "artist", "copyist", "publisher", "editor", "copyright")
PATH_FIELDS = ("originalSourcePath", "filePath")
DEFAULT_TITLE = re.compile(r"^(Untitled Project( \d+)?|Flow \d+)?$")
USER_PATH = re.compile(r"(/Users/|/home/|[A-Za-z]:\\Users\\)(?!user\b)[^/\\\x00<\"]+")
TERMS_FILE = os.environ.get("DORICO_BRIDGE_PRIVATE_TERMS", os.path.expanduser("~/.dorico-bridge/private-terms.txt"))
PHRASE_WORDS = 3


def norm(s):
    """Lower case, accents kept, everything but letters and digits -> single spaces."""
    s = unicodedata.normalize("NFC", s.replace("\xa0", " ")).lower()
    return " ".join(re.findall(r"[^\W_]+", s))


# ---------------------------------------------------------------------- projects

def _info_nodes(d):
    out = [n for n in d.find("info") if d.child(n, "title") is not None]
    out += [d.child(f, "flowInfo") for f in d.find("flow") if d.child(f, "flowInfo") is not None]
    return out


def _scrub_unused(d):
    """Overwrite strings no record refers to any more (edits leave the old text in the string table)."""
    used = {x[2] for x in d.walk() if x[0] == "a"}
    n = 0
    for i, v in enumerate(d.V):
        if i not in used and isinstance(v, str) and v:
            d.V[i] = "unused-%d" % i
            n += 1
    return n


def fixture_problems(path, private=None):
    """Reasons why a project is not anonymous enough to publish (an empty list means it is). Checks Project
    Info, user paths, previews, and with `private` (a PrivateTerms) every string in the file. Names given to
    styles, templates or players and the music itself are not judged here: fixtures are made from recipes."""
    from .dtn import Doc
    probs = []
    if not zipfile.is_zipfile(path):
        return ["not a readable Dorico project"]
    for member in ("score.dtn", "scorelibrary.dtn"):
        d = Doc(path, member)
        for v in d.V:
            if isinstance(v, str) and USER_PATH.search(v):
                probs.append("%s holds a path with a user name: %s" % (member, USER_PATH.search(v).group(0)))
                break
        if private is not None:
            for v in d.V:
                hit = private.find(v) if isinstance(v, str) and len(v) >= 4 else None
                if hit:
                    probs.append("%s contains private content (%s)" % (member, hit))
                    break
        if member == "score.dtn":
            for n in _info_nodes(d):
                for f in INFO_FIELDS:
                    v = d.get(n, f) or ""
                    if v and not (f == "title" and DEFAULT_TITLE.match(v)):
                        probs.append("Project Info %s is set (%r)" % (f, v[:40]))
    with zipfile.ZipFile(path) as z:
        for i in z.infolist():
            if i.filename.startswith("supplementary_data/preview/"):
                probs.append("contains a preview image of the score (%s)" % i.filename)
                break
        for name in ("supplementary_data/workspace/workspace.xml", "supplementary_data/scoreinfo/scoreinfo.xml"):
            if name in z.namelist() and USER_PATH.search(z.read(name).decode("utf-8", "replace")):
                probs.append("%s holds a path with a user name" % name)
    return probs


def anonymize(src, dst, title="Untitled Project"):
    """Copy `src` to `dst` with Project Info cleared (title -> `title`, flows -> 'Flow N'), paths and export
    folders emptied, and the preview images removed (Dorico writes new ones on the next save)."""
    from .dtn import Doc
    tmp = dst + ".tmp.dorico"
    with zipfile.ZipFile(src) as zi, zipfile.ZipFile(tmp, "w") as zo:
        for i in zi.infolist():
            if i.filename.startswith("supplementary_data/preview/"):
                continue
            data = zi.read(i)
            if i.filename == "supplementary_data/workspace/workspace.xml":
                from .layout import EXPORT_FOLDER_TAGS
                data = EXPORT_FOLDER_TAGS.sub(lambda m: b"".join(x for x in m.groups() if x is not None), data)
            elif i.filename == "supplementary_data/scoreinfo/scoreinfo.xml":
                txt = data.decode("utf-8")
                flows = iter(range(1, 10000))
                for f in INFO_FIELDS:
                    if f == "title":
                        txt = re.sub(r"<Score>(\s*)<title>[^<]*</title>", r"<Score>\1<title>%s</title>" % title, txt, 1)
                        txt = re.sub(r"(<Flow>\s*)<title>[^<]*</title>",
                                     lambda m: "%s<title>Flow %d</title>" % (m.group(1), next(flows)), txt)
                    else:
                        txt = re.sub(r"<%s>[^<]*</%s>" % (f, f), "<%s/>" % f, txt)
                data = USER_PATH.sub(lambda m: m.group(1) + "user", txt).encode("utf-8")
            zo.writestr(i, data)
    for member in ("score.dtn", "scorelibrary.dtn"):
        d = Doc(tmp, member)
        for k, n in enumerate(_info_nodes(d) if member == "score.dtn" else []):
            for f in INFO_FIELDS + PATH_FIELDS:
                if d.child(n, f) is not None and d.child(n, f)[0] == "a":
                    d.set(n, f, (title if k == 0 else "Flow %d" % k) if f == "title" else "")
        _scrub_unused(d)
        for idx, v in enumerate(d.V):
            if isinstance(v, str) and USER_PATH.search(v):
                d.V[idx] = USER_PATH.sub(lambda m: m.group(1) + "user", v)
        d.save(tmp)
    os.replace(tmp, dst)
    return fixture_problems(dst)


# ---------------------------------------------------------------------- remembered terms

def project_terms(path):
    """(terms, phrases) of a project: Project Info values and the names in person fields; lyric phrases of
    PHRASE_WORDS consecutive words."""
    from .dtn import Doc
    terms, phrases = set(), set()
    d = Doc(path)
    for n in _info_nodes(d):
        for f in INFO_FIELDS:
            v = (d.get(n, f) or "").replace("\xa0", " ").strip()
            if not v or (f == "title" and DEFAULT_TITLE.match(v)) or len(v) < 4:
                continue
            terms.add(v)
            if f in PERSON_FIELDS:
                terms.update(w for w in re.findall(r"[^\W\d_]{4,}", v) if w[0].isupper())
    try:
        from .model import Project
        from . import lyrics as L
        for syl in L.read_lyrics(Project(path)).values():
            ws = [norm(w) for w, _ in L.words(syl)]
            ws = [w for w in ws if w]
            for i in range(len(ws) - PHRASE_WORDS + 1):
                phrases.add(" ".join(ws[i:i + PHRASE_WORDS]))
    except Exception:  # noqa: BLE001 - a project without readable lyrics still gives its Project Info
        pass
    return terms, phrases


class PrivateTerms:
    """Names, titles and lyric phrases that must not appear in shared changes. Lines of the file: a term, or
    'phrase: <words>'. Comments start with #."""

    def __init__(self, path=TERMS_FILE):
        self.path = path
        self.terms, self.phrases = set(), set()
        if os.path.exists(path):
            for line in open(path, encoding="utf-8"):
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                if line.startswith("phrase: "):
                    self.phrases.add(norm(line[8:]))
                else:
                    self.terms.add(line)

    def add_project(self, path, save=True):
        t, p = project_terms(path)
        new = len(t - self.terms) + len(p - self.phrases)
        self.terms |= t
        self.phrases |= p
        if save:
            self.save()
        return new

    def update(self, terms=(), phrases=()):
        self.terms |= set(terms)
        self.phrases |= set(phrases)

    def save(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("# Private names, titles and lyric phrases; dorico-bridge contribute refuses changes containing them.\n")
            f.write("# Kept on this computer only.\n")
            for t in sorted(self.terms):
                f.write(t + "\n")
            for p in sorted(self.phrases):
                f.write("phrase: " + p + "\n")

    def find(self, line):
        """The first remembered term or lyric phrase found in `line`, or None."""
        n = " %s " % norm(line)
        for t in self.terms:
            if " %s " % norm(t) in n:
                return t
        for p in self.phrases:
            if " %s " % p in n:
                return "lyrics: " + p
        return None
