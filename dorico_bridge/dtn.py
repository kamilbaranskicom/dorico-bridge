"""
Read, edit and write the binary tree inside Dorico project files (score.dtn, scorelibrary.dtn).

Library part of dorico-file-format/reference/dorico_dtn.py. The format is described, property by
property, in the dorico-file-format repository (SPEC.md); comments here cite its property ids.
Unofficial; not affiliated with Steinberg.
"""
import struct
import sys
import zipfile

# ---------------------------------------------------------------- low level

def read_uleb(buf, p):
    """Unsigned LEB128 -> (value, new_position)."""
    v = shift = 0
    while True:
        b = buf[p]
        p += 1
        v |= (b & 0x7F) << shift
        shift += 7
        if b < 0x80:
            return v, p


def write_uleb(n):
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def read_string_table(buf, p):
    """u32 little-endian count, then that many NUL-terminated UTF-8 strings."""
    n = struct.unpack_from("<I", buf, p)[0]
    p += 4
    out = []
    for _ in range(n):
        e = buf.index(b"\0", p)
        out.append(buf[p:e].decode("utf-8"))
        p = e + 1
    return out, p


def parse(buf):
    """
    Returns (header, keys, values, records, node_type_byte).
    records: list indexed by record id (0 = root); each record is one of
        ['a', key_index, value_index]                 attribute
        ['e', key_index, 0]                           empty node / empty list
        ['n', key_index, 0, [child_ids...]]           node (named children)
        ['l', key_index, 0, [child_ids...]]           list (ordered children)
    """
    header = buf[:8]
    keys, p = read_string_table(buf, 8)
    values, p = read_string_table(buf, p)
    count = struct.unpack_from("<I", buf, p)[0]
    p += 4
    N = buf[p]                    # type byte of the root record = "node"; differs per file
    A, E, L = (N - 2) & 0xFF, (N - 1) & 0xFF, (N + 1) & 0xFF
    recs = []
    while p < len(buf):
        t = buf[p]
        k, p = read_uleb(buf, p + 1)
        if t == A:
            v, p = read_uleb(buf, p)
            recs.append(["a", k, v])
        elif t == E:
            z, p = read_uleb(buf, p)
            recs.append(["e", k, z])
        elif t in (N, L):
            z, p = read_uleb(buf, p)
            n, p = read_uleb(buf, p)
            kids = []
            for _ in range(n):
                c, p = read_uleb(buf, p)
                kids.append(c)
            recs.append(["n" if t == N else "l", k, z, kids])
        else:
            raise ValueError("unknown record type 0x%02x at offset %d (record %d)" % (t, p, len(recs)))
    if len(recs) != count:
        raise ValueError("record count mismatch: header %d, parsed %d" % (count, len(recs)))
    return header, keys, values, recs, N


def serialize(header, keys, values, recs, N):
    A, E, L = (N - 2) & 0xFF, (N - 1) & 0xFF, (N + 1) & 0xFF
    out = bytearray(header)
    for table in (keys, values):
        out += struct.pack("<I", len(table))
        for s in table:
            out += s.encode("utf-8") + b"\0"
    out += struct.pack("<I", len(recs))
    for r in recs:
        if r[0] == "a":
            out += bytes([A]) + write_uleb(r[1]) + write_uleb(r[2])
        elif r[0] == "e":
            out += bytes([E]) + write_uleb(r[1]) + write_uleb(r[2])
        else:
            out += bytes([N if r[0] == "n" else L]) + write_uleb(r[1]) + write_uleb(r[2])
            out += write_uleb(len(r[3])) + b"".join(write_uleb(c) for c in r[3])
    return bytes(out)

# ---------------------------------------------------------------- tree editing

class Doc:
    """
    In-memory tree of one .dtn member. Nodes are Python lists:
        ['a', key_index, value_index] / ['e', key_index, 0] / ['n'|'l', key_index, 0, [child nodes]]
    Children are node objects (not ids), so records can be inserted or removed freely;
    ids are reassigned in depth-first pre-order on save, which is how Dorico numbers them.
    """

    # kScore/idGenerators holds the NEXT free id of each kind (SPEC.md, TREE-4)
    ID_GENERATORS = {
        "instrument": ("instrumentID",), "player": ("playerID",), "layout": ("layoutID",),
        "flow": ("flowID",), "event": ("eventID",), "eventStream": ("streamID",),
        "blockInstance": ("blockInstanceID",), "block": ("blockID",), "stave": ("staveID",),
    }

    def __init__(self, path, member="score.dtn"):
        self.path, self.member = path, member
        self.raw = zipfile.ZipFile(path).read(member)
        self.header, self.K, self.V, recs, self.N = parse(self.raw)
        self.Ki = {k: i for i, k in enumerate(self.K)}
        self.Vi = {}
        for i, v in enumerate(self.V):
            self.Vi.setdefault(v, i)
        nodes = [list(r[:3]) + ([None] if r[0] in "nl" else []) for r in recs]
        for i, r in enumerate(recs):
            if r[0] in "nl":
                nodes[i][3] = [nodes[c] for c in r[3]]
        self.root = nodes[0]

    # names and values
    def name(self, n):
        return self.K[n[1]]

    def val(self, n):
        return self.V[n[2]]

    def key(self, s):
        if s not in self.Ki:
            self.Ki[s] = len(self.K)
            self.K.append(s)
        return self.Ki[s]

    def value(self, s):
        if s not in self.Vi:
            self.Vi[s] = len(self.V)
            self.V.append(s)
        return self.Vi[s]

    # navigation
    def children(self, n):
        return n[3] if n[0] in "nl" else []

    def child(self, n, name):
        for c in self.children(n):
            if self.K[c[1]] == name:
                return c
        return None

    def get(self, n, name):
        c = self.child(n, name)
        return self.V[c[2]] if c is not None and c[0] == "a" else None

    def set(self, n, name, value):
        self.child(n, name)[2] = self.value(str(value))

    def walk(self, start=None):
        stack = [start or self.root]
        while stack:
            x = stack.pop()
            yield x
            if x[0] in "nl":
                stack.extend(reversed(x[3]))

    def find(self, name, start=None):
        return [x for x in self.walk(start) if x[0] == "n" and self.K[x[1]] == name]

    def list_of(self, n, name):
        """Child list `name` of n, turning an empty ('e') record into a list first."""
        c = self.child(n, name)
        if c[0] == "e":
            c[0] = "l"
            c.append([])
        return c[3]

    # construction
    def A(self, k, v):
        return ["a", self.key(k), self.value(str(v))]

    def E(self, k):
        return ["e", self.key(k), 0]

    def Node(self, k, kids, as_list=False):
        return ["l" if as_list else "n", self.key(k), 0, kids]

    def clone(self, n, remap=None):
        """Deep copy; remap = {attribute_name: {old_value: new_value}}."""
        if n[0] == "a":
            v = self.V[n[2]]
            k = self.K[n[1]]
            if remap and k in remap:
                v = remap[k].get(v, v)
            return ["a", n[1], self.value(v)]
        if n[0] == "e":
            return ["e", n[1], 0]
        return [n[0], n[1], 0, [self.clone(c, remap) for c in n[3]]]

    # ids
    def max_id(self, attr):
        best = -1
        for x in self.walk():
            if x[0] == "a" and self.K[x[1]] == attr:
                v = self.V[x[2]]
                if v.lstrip("-").isdigit():
                    best = max(best, int(v))
        return best

    def bump_id_generators(self):
        """Keep every kScore/idGenerators counter above the highest id in use."""
        if self.member != "score.dtn":
            return {}
        gen = self.child(self.root, "idGenerators")
        if gen is None:
            return {}
        changed = {}
        for c in self.children(gen):
            g = self.K[c[1]]
            if c[0] != "a" or g not in self.ID_GENERATORS or not self.V[c[2]].isdigit():
                continue
            top = max(self.max_id(a) for a in self.ID_GENERATORS[g])
            if int(self.V[c[2]]) <= top:
                changed[g] = (self.V[c[2]], str(top + 1))
                c[2] = self.value(str(top + 1))
        return changed

    # output
    def to_bytes(self):
        flat, stack = [], [self.root]
        while stack:
            x = stack.pop()
            flat.append(x)
            if x[0] in "nl":
                stack.extend(reversed(x[3]))
        ids = {id(x): i for i, x in enumerate(flat)}
        recs = [list(x[:3]) + ([[ids[id(c)] for c in x[3]]] if x[0] in "nl" else []) for x in flat]
        return serialize(self.header, self.K, self.V, recs, self.N)

    def save(self, out_path, *others):
        """Write a new .dorico: this member (and members of `others`) replaced, everything else copied."""
        self.bump_id_generators()
        data = {d.member: d.to_bytes() for d in (self,) + others}
        import os
        tmp = str(out_path) + ".part"     # never write over the file being read (out_path may be self.path)
        with zipfile.ZipFile(self.path) as zin, zipfile.ZipFile(tmp, "w") as zout:
            for info in zin.infolist():
                zout.writestr(info, data.get(info.filename) or zin.read(info.filename),
                              compress_type=info.compress_type)
        os.replace(tmp, out_path)

