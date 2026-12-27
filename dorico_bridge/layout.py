"""
Layouts, page templates and Project Info in the file (no Dorico needed). Format: dorico-file-format LAY-*.

    layouts(doc)                                    # name, type, page size, bar numbers, page template set
    get_option(doc, "Violin I", "barNumberLayoutOptions/barNumberFrequency")
    set_option(doc, "Violin I", "barNumberLayoutOptions/barNumberFrequency", "kEveryBar")  # then doc.save(new)
    set_page_size(doc, "Full score", "A3")
    headers(doc, "Full score")                     # text frames of the layout's page templates, tokens resolved
    project_info(doc) / set_info(doc, "composer", "...", flow=None)

Layout options are the Layout Options dialog, stored per layout under layouts/array/layout/layoutOptions with
the dialog's option names (barNumberLayoutOptions, pageSizeAndMarginOptions, pageNumberOptions, ...).
Enum values are names (kEveryBar). Page sizes are in points, as Dorico rounds them (A4 = 594 x 841).
Tokens ({@flowTitle@}) are resolved from Project Info: {@projectX@} -> kScore/info/x, {@flowX@} ->
flows/flow/flowInfo/x; plus layout, player and page tokens. Date/time and other tokens are listed as
unresolved, and kept as they are.
"""
import re

PAGE_SIZES = {"A4": (594, 841), "A3": (841, 1189), "A5": (419, 594), "B4": (708, 1000),
              "Letter": (612, 792), "Tabloid": (792, 1224), "Concert": (648, 864)}
SYMBOLS = {"flat": "♭", "sharp": "♯", "natural": "♮"}
TOKEN = re.compile(r"\{@([^{}@]*)@\}")


def _layout(d, name):
    for l in d.find("layout"):
        if d.get(l, "layoutName") == name:
            return l
    raise KeyError("no layout %r; layouts: %s" % (name, ", ".join(d.get(l, "layoutName") for l in d.find("layout"))))


def _node(d, start, path):
    n = start
    for part in path.strip("/").split("/"):
        nxt = d.child(n, part)
        if nxt is None:
            have = ", ".join(d.name(c) for c in d.children(n))
            raise KeyError("no %r under %s (there: %s)" % (part, d.name(n), have[:600]))
        n = nxt
    return n


def layouts(d):
    out = []
    for l in d.find("layout"):
        lo = d.child(l, "layoutOptions")
        ps = d.child(lo, "pageSizeAndMarginOptions")
        bn = d.child(lo, "barNumberLayoutOptions")
        w, h = (int(float(d.get(ps, "pageWidth"))), int(float(d.get(ps, "pageHeight")))) if ps else (None, None)
        size = next((k for k, v in PAGE_SIZES.items() if v == (w, h) or v == (h, w)), "custom")
        out.append({"name": d.get(l, "layoutName"), "type": d.get(l, "layoutType"), "number": d.get(l, "layoutNumber"),
                    "page": "%s %sx%s%s" % (size, w, h, " landscape" if w and h and w > h else ""),
                    "space_size": d.get(lo, "defaultSpaceSize"),
                    "bar_numbers": "%s%s" % (d.get(bn, "barNumberFrequency"),
                                             " /%s" % d.get(bn, "barNumberInterval") if bn and d.get(bn, "barNumberFrequency") == "kEveryNBars" else "")
                    if bn else None,
                    "page_template_set": d.get(lo, "pagePairSetEntityID")})
    return out


def get_option(d, layout, path=""):
    """An option value, or {name: value | {...}} for a group (path '' = all options of the layout)."""
    n = _node(d, d.child(_layout(d, layout), "layoutOptions"), path) if path else d.child(_layout(d, layout), "layoutOptions")
    return _tree(d, n)


def _tree(d, n, depth=0):
    if n[0] == "a":
        return d.val(n)
    if n[0] == "e" or depth > 6:
        return {} if n[0] == "e" else "..."
    if n[0] == "l":
        return [_tree(d, c, depth + 1) for c in d.children(n)]
    return {d.name(c): _tree(d, c, depth + 1) for c in d.children(n)}


def set_option(d, layout, path, value):
    """Change an existing option value. Layouts: a name, a list of names, or '*' / 'kPartLayout' for groups.
    Returns [(layout, old, new)]."""
    names = _select(d, layout)
    out = []
    for name in names:
        n = _node(d, d.child(_layout(d, name), "layoutOptions"), path)
        if n[0] != "a":
            raise ValueError("%s is a group, not a value; options there: %s" % (path, ", ".join(d.name(c) for c in d.children(n))))
        old = d.val(n)
        value = str(value)
        if (old.startswith("k") and (old[1:2].isupper() or old[1:2].isdigit())
                and not (value.startswith("k") and (value[1:2].isupper() or value[1:2].isdigit()))):
            raise ValueError("%s takes a Dorico enum name such as %s, not %r" % (path, old, value))
        if old in ("true", "false") and value not in ("true", "false"):
            raise ValueError("%s takes true or false" % path)
        n[2] = d.value(value)
        out.append((name, old, value))
    return out


def _select(d, layout):
    if isinstance(layout, (list, tuple)):
        return list(layout)
    allx = [(d.get(l, "layoutName"), d.get(l, "layoutType")) for l in d.find("layout")]
    if layout in ("*", "all"):
        return [n for n, _ in allx]
    if layout in ("kFullScoreLayout", "kPartLayout", "kCustomScoreLayout"):
        return [n for n, t in allx if t == layout]
    return [x.strip() for x in layout.split(",")]


def set_page_size(d, layout, size, landscape=False):
    """size: a name from PAGE_SIZES or 'WxH' in points, or 'WxHmm'. Returns [(layout, old, new)]."""
    if size in PAGE_SIZES:
        w, h = PAGE_SIZES[size]
    else:
        m = re.fullmatch(r"([\d.]+)x([\d.]+)(mm)?", size)
        if not m:
            raise ValueError("page size: %s, WxH (points) or WxHmm" % ", ".join(PAGE_SIZES))
        f = 72 / 25.4 if m.group(3) else 1
        w, h = int(float(m.group(1)) * f), int(float(m.group(2)) * f)
    if landscape:
        w, h = max(w, h), min(w, h)
    a = set_option(d, layout, "pageSizeAndMarginOptions/pageWidth", w)
    b = set_option(d, layout, "pageSizeAndMarginOptions/pageHeight", h)
    return [(n, "%sx%s" % (o1, o2), "%sx%s" % (w, h)) for (n, o1, _), (_, o2, _) in zip(a, b)]


# ---------------------------------------------------------------------- Project Info

def project_info(d):
    """{'project': {field: value}, 'flows': [{field: value}, ...]} (non-empty fields)."""
    info = next((n for n in d.find("info") if d.child(n, "title") is not None), None)
    proj = {d.name(c): d.val(c) for c in d.children(info) if c[0] == "a" and d.val(c)} if info else {}
    flows = []
    for f in d.find("flow"):
        fi = d.child(f, "flowInfo")
        if fi is not None:
            flows.append({d.name(c): d.val(c) for c in d.children(fi) if c[0] == "a" and d.val(c)})
    return {"project": proj, "flows": flows}


def set_info(d, field, value, flow=None):
    """Set a Project Info field of the project (flow=None) or of flow number `flow` (1-based)."""
    if flow is None:
        n = next(n for n in d.find("info") if d.child(n, "title") is not None)
    else:
        n = d.child(d.find("flow")[int(flow) - 1], "flowInfo")
    if d.child(n, field) is None or d.child(n, field)[0] != "a":
        raise KeyError("no field %r; fields: %s" % (field, ", ".join(d.name(c) for c in d.children(n) if c[0] == "a")))
    old = d.get(n, field)
    d.set(n, field, value)
    return old


# ---------------------------------------------------------------------- page templates and tokens

def _page_sets(d):
    return {d.get(s, "entityID"): s for s in d.find("PagePairDefinitionSetDefinition")}


def _frame_text(d, chain):
    cs = d.child(chain, "contentSource")
    dc = d.child(cs, "defaultContent") if cs else None
    paras = d.child(dc, "paragraphs") if dc else None
    out = []
    for p in d.children(paras) if paras else []:
        frs = d.child(p, "fragments")
        text = "".join(d.get(f, "content") or "" for f in d.children(frs)) if frs else (d.get(p, "content") or "")
        out.append((d.get(p, "paragraphStyleID"), text))
    return out


def resolve(text, info, flow_info=None, layout=None, players=None, flow_number=None):
    """(resolved text, [unresolved tokens]). Empty fields resolve to ''."""
    unresolved = []
    low = {k.lower(): v for k, v in info.items()}
    flow_low = {k.lower(): v for k, v in (flow_info or {}).items()}

    def one(m):
        t = m.group(1)
        k = t.lower()
        if k.startswith("project") and k[7:] in low:
            return low[k[7:]]
        if k.startswith("flow") and k[4:] in flow_low:
            return flow_low[k[4:]]
        if k.startswith("project") and k[7:] in PROJECT_FIELDS or k.startswith("flow") and k[4:] in PROJECT_FIELDS:
            return ""
        if k == "flownumber" and flow_number:
            return str(flow_number)
        if k == "layoutname" and layout:
            return layout["name"]
        if k == "layoutnumber" and layout:
            return str(layout.get("number") or "")
        if k in ("playernames", "playerlist") and players is not None:
            return ", ".join(players)
        if k in ("page", "pagecount"):
            return "#"
        if k in SYMBOLS:
            return SYMBOLS[k]
        unresolved.append(t)
        return m.group(0)
    return TOKEN.sub(one, text), unresolved


PROJECT_FIELDS = {"title", "subtitle", "dedication", "composer", "arranger", "lyricist", "artist", "copyist",
                  "publisher", "editor", "copyright", "worknumber", "composerdates", "compositionyear", "otherinfo"}


def headers(d, layout_name, flow=1):
    """Text frames of the layout's page template set: [{frame, style, text, shown, unresolved}]."""
    l = _layout(d, layout_name)
    lay = next(x for x in layouts(d) if x["name"] == layout_name)
    sets = _page_sets(d)
    sid = lay["page_template_set"]
    s = sets.get(sid)
    info = project_info(d)
    fi = info["flows"][flow - 1] if info["flows"] and flow else {}
    players = [d.get(p, "displayName") for p in d.find("scorePlayer")] if lay["type"] == "kFullScoreLayout" else [layout_name]
    out = []
    seen = set()
    while s is not None and sid not in seen:          # own frames first, then inherited ones
        seen.add(sid)
        fcd = d.child(s, "frameChainDefinitions")
        tfc = d.child(fcd, "textFrameChains") if fcd else None
        for ch in d.children(tfc) if tfc else []:
            cid = d.get(ch, "frameChainDefinitionID")
            if any(o["frame"] == cid for o in out):
                continue
            for style, text in _frame_text(d, ch):
                shown, un = resolve(text, info["project"], fi, lay, players, flow)
                out.append({"set": d.get(s, "name"), "frame": cid, "style": style, "text": text, "shown": shown,
                            "unresolved": un})
        sid = d.get(s, "parentEntityID")
        s = sets.get(sid)
    return out


def tokens_used(d):
    """Every token in the project's text frames, with how often it occurs."""
    found = {}
    for ch in (x for x in d.walk() if x[0] == "l" and d.name(x) == "textFrameChains"):
        for c in d.children(ch):
            for _, text in _frame_text(d, c):
                for t in TOKEN.findall(text):
                    found[t] = found.get(t, 0) + 1
    return found


# ---------------------------------------------------------------------- export folder (KNOWLEDGE LIVE-24)

EXPORT_FOLDER_TAGS = re.compile(
    rb"(<GraphicDestinationFolder>\s*<value>)[^<]*(</value>)|(<defaultgraphicdestinationdirectory>)[^<]*"
    rb"(</defaultgraphicdestinationdirectory>)|(<folderpathforexportedfiles>)[^<]*(</folderpathforexportedfiles>)")


def copy_with_export_folder(src, dst, folder):
    """Copy project `src` to `dst` with every PDF/graphics export folder set to `folder` (a path as Dorico sees
    it). Dorico stores these per layout as absolute paths, so a plain copy exports into the original's folder.
    Returns how many entries were changed."""
    import zipfile
    import os
    tmp = dst + ".tmp"
    n = 0
    with zipfile.ZipFile(src) as zi, zipfile.ZipFile(tmp, "w") as zo:
        for i in zi.infolist():
            data = zi.read(i)
            if i.filename == "supplementary_data/workspace/workspace.xml":
                def rep(m):
                    g = [x for x in m.groups() if x is not None]
                    return g[0] + folder.encode("utf-8") + g[1]
                data, n = EXPORT_FOLDER_TAGS.subn(rep, data)
            zo.writestr(i, data)
    os.replace(tmp, dst)
    return n
