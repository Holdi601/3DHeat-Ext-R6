"""
What a recording holds that is not read yet: counted by kind, and kept whole.

A round is cut into pieces that together are the whole recording: the header,
the snapshot region, every packet of the object stream, every block of the
other sections. `<match>.packets.parquet` holds them all, one row a piece in
the recording's own order, so the round can be put together again byte for
byte (`rebuild`) and read by a later version of this program (`--again`)
after the replay itself is gone.

Each piece is counted once (`count`), in `selfCheck.completeness` of the match
document:

    decoded   everything in it is in the tables
    partial   something in it was read, not all
    raw       kept, nothing in it read yet
    lost      neither read nor kept (compressed data that does not unpack)

The online profile ids stand in the header and the snapshot as text. They are
replaced by zeros in what is kept, as the tables leave them out too.
"""

from __future__ import annotations

import json
import re
import struct
import sys
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from . import loadout
from .rec import Rec, _walk_sections, position

PROFILE = re.compile(rb"[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}")
NO_PROFILE = b"00000000-0000-0000-0000-000000000000"
_PRIVATE = ("profileid", "recordingprofileid")

SCHEMA = pa.schema([
    ("round", pa.int16()), ("section", pa.int16()), ("block", pa.int32()), ("tick", pa.uint32()),
    ("object", pa.uint64()), ("kind", pa.dictionary(pa.int32(), pa.string())), ("payload", pa.binary()),
])
#: What the pieces of a recording are called, in the sidecar's `kind` and in the counts.
VERBS = {b"\x60\x73\x85\xfe": "update", b"\x61\x73\x85\xfe": "create", b"\x62\x73\x85\xfe": "spawn",
         b"\x63\x73\x85\xfe": "remove"}
SUFFIX = ".packets.parquet"
HEAD = 33  # a section's head


def _blank(data: bytes) -> bytes:
    return PROFILE.sub(NO_PROFILE, data)


def _header(rec: Rec) -> bytes:
    return json.dumps({
        "file": rec.path.name, "chunked": rec.chunked, "frames": rec.frames, "broken": rec.broken, "packet_head": rec.packet_head,
        "header": {k: v for k, v in rec.header.items() if k not in _PRIVATE},
        "players": [{k: v for k, v in p.items() if k not in _PRIVATE} for p in rec.header_players],
        "gm_settings": rec.gm_settings,
    }, ensure_ascii=False).encode("utf-8")


def kind_of(head: bytes) -> str:
    """A packet's kind: what it does, and for an update the component it is about (`rec.UPDATE`)."""
    verb = VERBS.get(head[:4])
    if verb is None:
        return "packet other"
    return f"update {head[5]}" if verb == "update" and len(head) > 5 else verb


def pieces(rec: Rec):
    """
    Every piece of a recording in its order: (section, block, tick, object, kind, start, end) with the
    offsets in the body. Section -1 is what stands outside the sections. A stream block whose packets do
    not fill it is one piece ("stream block").
    """
    b = rec.body
    if not rec.sections:
        yield -1, -1, None, None, "body", 0, len(b)
        return
    yield -1, -1, None, None, "snapshot", 0, rec.snapshot_end
    h, fmt = rec.packet_head, "<I" if rec.packet_head == 12 else "<H"
    blocks = iter(enumerate(rec.blocks))
    i, blk = next(blocks, (0, None))
    for s in rec.sections:
        yield s.index, -1, None, None, "section", s.start, s.start + HEAD
        at = s.start + HEAD
        while blk is not None and blk.section == s.index:
            whole = True
            cut: list[tuple[int, int, int]] = []
            if s.index == 0:
                q, n = blk.start + 2, struct.unpack_from("<H", b, blk.start)[0] if blk.end - blk.start >= 2 else 0
                for _ in range(n):
                    if q + h > blk.end:
                        break
                    size = struct.unpack_from(fmt, b, q + 8)[0]
                    if q + h + size > blk.end:
                        break
                    cut.append((q, q + h, q + h + size))
                    q += h + size
                whole = not (cut and len(cut) == n and q == blk.end)
            if whole:
                yield s.index, i, blk.tick, None, "stream block" if s.index == 0 else "block", blk.start, blk.end
            else:
                for q, d, e in cut:
                    obj, aux = struct.unpack_from("<II", b, q)
                    yield s.index, i, blk.tick, (aux << 32) | obj, kind_of(b[d : d + 6]), d, e
            at = blk.end
            i, blk = next(blocks, (i, None))
        if at < s.end:  # the empty block that ends it
            yield s.index, -1, None, None, "section end", at, s.end
    end = rec.sections[-1].end
    if end < len(b):
        yield -1, -1, None, None, "tail", end, len(b)


def _names(rec: Rec) -> dict[int, str]:
    """What the sections after the object stream hold, as far as known."""
    out = {s.index: f"section {s.index}" for s in rec.sections}
    if len(rec.sections) > 1:
        out[loadout._event_section(rec)] = "events"
        from .impacts import _section

        marks = _section(rec)
        if marks is not None:
            out[marks] = "surface marks"
    return out


def count(r) -> tuple[dict[str, dict[str, int]], int]:
    """({kind: seen, decoded, partial, raw}, lost) of a round that was read (`round.read_round`)."""
    rec = r.rec
    b = rec.body
    marks = sorted(rec.marks)
    own = {o for p in r.players for o in p.objects}
    names = _names(rec)
    events = next((i for i, n in names.items() if n == "events"), None)
    used = {u.tick for u in r.uses} | {e.tick for e in r.events if e.tick is not None}
    types: dict[str, Counter] = {"header": Counter(seen=1, partial=1)}
    k = 0
    for section, _block, tick, obj, kind, start, end in pieces(rec):
        if kind in ("section", "section end"):  # only the frame around the blocks
            continue
        while k < len(marks) and marks[k] < start:
            k += 1
        read = k < len(marks) and marks[k] < end
        if kind == "block":
            kind = names[section]
            state = "partial" if read or (section == events and tick in used) else "raw"
        elif kind == "snapshot":
            state = "partial"
        elif kind == "remove" and obj in own:
            state = "decoded"
        elif read or (kind == "create" and obj in own) or position(b, start, end - start) is not None:
            state = "partial"
        else:
            state = "raw"
        c = types.setdefault(kind, Counter())
        c["seen"] += 1
        c[state] += 1
    return {n: {k: c[k] for k in ("seen", "decoded", "partial", "raw")} for n, c in types.items()}, rec.broken


def completeness(rounds: list, skipped: list[str] | None, kept: bool) -> dict[str, Any]:
    """`selfCheck.completeness`: the counts of all rounds. Without the sidecar they do not say "nothing lost"."""
    total: dict[str, Counter] = {}
    lost = len(skipped or [])  # a round that could not be read is neither read nor kept
    for r in rounds:
        types, broken = count(r)
        lost += broken
        for n, c in types.items():
            total.setdefault(n, Counter()).update(c)
    types = {n: {k: c[k] for k in ("seen", "decoded", "partial", "raw")}
             for n, c in sorted(total.items(), key=lambda x: -x[1]["raw"])}
    if not kept:  # what was not read is gone with the replay: the verdict must not call that safe
        return {"kept": False, "notKept": types}
    return {"kept": True, "lost": lost, "types": types}


def _table(rec: Rec, number: int) -> pa.Table:
    cols: dict[str, list] = {n: [] for n in SCHEMA.names}

    def row(section, block, tick, obj, kind, payload) -> None:
        for n, v in zip(SCHEMA.names, (number, section, block, tick, obj, kind, payload)):
            cols[n].append(v)

    row(-1, -1, None, None, "header", _header(rec))
    b = rec.body
    for section, block, tick, obj, kind, start, end in pieces(rec):
        data = b[start:end]
        row(section, block, tick, obj, kind, _blank(data) if kind in ("snapshot", "body", "tail") else data)
    return pa.table({f.name: (pa.array(cols[f.name], f.type.value_type).dictionary_encode()
                              if pa.types.is_dictionary(f.type) else pa.array(cols[f.name], f.type))
                     for f in SCHEMA}, schema=SCHEMA)


def write(rounds: list, path: Path, match: str) -> bool:
    """
    `<match>.packets.parquet`: every piece of every round. Each round is put together again from it; False, and no
    file, where that does not give the recording back.
    """
    meta = {"heat3d": json.dumps({"kind": "r6-replay-packets", "match": match})}
    with pq.ParquetWriter(path, SCHEMA.with_metadata(meta), compression="zstd", compression_level=12,
                          use_dictionary=["kind", "round", "section"], data_page_size=16 << 20) as w:
        for i, r in enumerate(rounds):
            t = _table(r.rec, r.number or i + 1)
            if _body(t, r.rec.packet_head) != _blank(r.rec.body):
                print(f"  {r.rec.path.name}: what was kept is not the recording; not kept", file=sys.stderr)
                break
            w.write_table(t.replace_schema_metadata(meta), row_group_size=1 << 20)
        else:
            return True
    path.unlink()
    return False


def _body(t: pa.Table, head: int) -> bytes:
    """The body the pieces were cut from."""
    cols = [t.column(n).to_pylist() for n in ("section", "block", "tick", "object", "kind", "payload")]
    out = bytearray()
    packets: list[tuple[int, bytes]] = []
    now: tuple[int, int] | None = None  # the stream block being filled: (block, tick)

    def close() -> None:
        nonlocal now
        if now is None:
            return
        body = bytearray(struct.pack("<H", len(packets)))
        for obj, data in packets:
            body += struct.pack("<QI" if head == 12 else "<QH", obj, len(data)) + data
        out.extend(struct.pack("<III", now[1], len(body), 0) + body)
        packets.clear()
        now = None

    for _section, block, tick, obj, kind, data in zip(*cols):
        if kind == "header":
            continue
        if obj is not None:
            if now is not None and now[0] != block:
                close()
            now = (block, tick)
            packets.append((obj, data))
            continue
        close()
        if kind in ("block", "stream block"):
            out += struct.pack("<III", tick, len(data), 0)
        out += data
    close()
    return bytes(out)


def find(paths: list[str]) -> list[Path]:
    """The converted matches under `paths`: containers, and the kept data of matches in separate files."""
    out: list[Path] = []
    for p in map(Path, paths):
        out += [f for f in (sorted(p.rglob("*")) if p.is_dir() else [p]) if f.name.endswith((".3dheat", SUFFIX))]
    return out


def rebuild(path: str | Path) -> tuple[list[Rec], list[str]]:
    """
    The rounds a converted match kept, as if read from their files, and the round files the first conversion could
    not read. `path`: a `.3dheat` or a `.packets.parquet`. ValueError where nothing is kept in it.
    """
    path = Path(path)
    source: Any = path
    skipped: list[str] = []
    if path.suffix == ".3dheat":
        with zipfile.ZipFile(path) as z:
            name = next((n for n in z.namelist() if n.endswith(SUFFIX)), None)
            if name is None:
                raise ValueError("this match does not hold its recording")
            source = pa.BufferReader(z.read(name))
            doc = next((n for n in z.namelist() if n.endswith(".match.json")), None)
            skipped = (json.loads(z.read(doc)).get("skipped_files") or []) if doc else []
    else:
        doc = path.with_name(path.name[: -len(SUFFIX)] + ".match.json")
        skipped = (json.loads(doc.read_text(encoding="utf-8")).get("skipped_files") or []) if doc.is_file() else []
    f = pq.ParquetFile(source)
    if b"r6-replay-packets" not in (f.schema_arrow.metadata or {}).get(b"heat3d", b""):
        raise ValueError("not a Rainbow Six Siege match")
    out = []
    t = None
    for g in range(f.num_row_groups):  # a round is one row group, or more of them after each other
        part = f.read_row_group(g)
        if t is not None and part.column("kind")[0].as_py() != "header":
            t = pa.concat_tables([t, part])
            continue
        if t is not None:
            out.append(_rec(t))
        t = part
    if t is not None:
        out.append(_rec(t))
    return out, skipped


def _rec(t: pa.Table) -> Rec:
    head = json.loads(t.column("payload")[0].as_py())
    rec = Rec(Path(head["file"]), head["header"], head["players"], head["gm_settings"], _body(t, head["packet_head"]),
              head["chunked"], head["frames"], packet_head=head["packet_head"], broken=head["broken"])
    kinds = t.column("kind").to_pylist()
    if "snapshot" in kinds:
        rec.snapshot_end = len(t.column("payload")[kinds.index("snapshot")].as_py())
        rec.sections, rec.blocks = _walk_sections(rec.body, rec.snapshot_end)
        rec._starts = [b.start for b in rec.blocks]
    return rec
