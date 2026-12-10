"""Read / patch MetaHuman DNA files of the chunked 2.x layout UE 5.8 writes (generation 2, version 5 head / 8 body), which Epic's public
dna / dnacalib Python modules (1.3.1, DNA 2.1 only) refuse. Characters round 5: face shape edits past the Creator's identity model.

Layout found by inspection: "DNA" + u16 generation + u16 version + u32 section count, then per section tag[4] u16 u16 u32 offset u32 size
(big-endian): desc, defn, bhvr, geom, mlbh, rbfb, rbfe, jbmd, twsw (+ mlbe, dsce on body DNAs). Inside the sections the arrays are the
classic terse layout: u32 BE count + count big-endian values; vectors of 3 = three such arrays back to back (xs, ys, zs).
This module does not parse the sections field by field: it finds the "x/y/z" array triples by their signature (three length-prefixed
float32 arrays of the same count, back to back) and patches values IN PLACE (same sizes), so everything else stays byte-identical.

    from dna25 import DNA
    d = DNA(path); d.sections; d.triples("geom") -> [(offset, count)]; d.get(offset, count) -> (count, 3) float32 array
    d.set(offset, values); d.save(path)
"""
import struct

import numpy as np


class DNA:
    def __init__(self, path):
        self.path = path
        self.b = bytearray(open(path, "rb").read())
        b = self.b
        if b[:3] != b"DNA":
            raise ValueError("not a DNA file")
        self.generation, self.version = struct.unpack(">HH", b[3:7])
        n = struct.unpack(">I", b[7:11])[0]
        self.sections = {}
        p = 11
        for _ in range(n):
            tag = b[p:p + 4].decode("latin1")
            off, size = struct.unpack(">II", b[p + 8:p + 16])
            self.sections[tag] = (off, size)
            p += 16

    def u32_all(self, lo, hi):
        """u32 big-endian value starting at every byte offset in [lo, hi)."""
        a = np.frombuffer(bytes(self.b[lo:hi + 3]), np.uint8).astype(np.uint32)
        return (a[:-3] << 24) | (a[1:-2] << 16) | (a[2:-1] << 8) | a[3:]

    def triples(self, section, nmin=2, nmax=400000, keep=None):
        """(offset of the first count, count) of every xs/ys/zs triple of float32 arrays inside the section; keep(offset, n) filters
        candidates BEFORE overlapping matches are dropped (a false match must not swallow a real array)."""
        lo, size = self.sections[section]
        hi = lo + size
        u = self.u32_all(lo, hi)
        idx = np.nonzero((u >= nmin) & (u <= nmax))[0]
        out = []
        for i in idx:
            n = int(u[i])
            j, k = i + 4 + 4 * n, i + 8 + 8 * n
            if k + 4 + 4 * n > len(u) + 3:
                continue
            if u[j] == n and u[k] == n:
                if keep is None or keep(lo + int(i), n):
                    out.append((lo + int(i), n))
        # drop matches that start inside another accepted triple
        res, end = [], -1
        for o, n in out:
            if o >= end:
                res.append((o, n)); end = o + 12 + 12 * n
        return res

    def get(self, off, n):
        c = []
        for a in range(3):
            p = off + a * (4 + 4 * n)
            if struct.unpack(">I", self.b[p:p + 4])[0] != n:
                raise ValueError(f"no array of {n} at {p}")
            c.append(np.frombuffer(bytes(self.b[p + 4:p + 4 + 4 * n]), ">f4").astype(np.float32))
        return np.stack(c, 1)

    def set(self, off, v):
        v = np.asarray(v, np.float32)
        n = len(v)
        for a in range(3):
            p = off + a * (4 + 4 * n)
            if struct.unpack(">I", self.b[p:p + 4])[0] != n:
                raise ValueError(f"no array of {n} at {p}")
            self.b[p + 4:p + 4 + 4 * n] = v[:, a].astype(">f4").tobytes()

    def strings(self, section, minlen=3):
        """(offset, text) of the u32-length-prefixed ASCII strings in a section (names of meshes, joints, controls ...)."""
        lo, size = self.sections[section]
        u = self.u32_all(lo, lo + size)
        out = []
        for i in np.nonzero((u >= minlen) & (u <= 128))[0]:
            n = int(u[i]); s = bytes(self.b[lo + i + 4:lo + i + 4 + n])
            if len(s) == n and all(32 < c < 127 for c in s):
                out.append((lo + int(i), s.decode()))
        return out

    def save(self, path):
        open(path, "wb").write(self.b)
