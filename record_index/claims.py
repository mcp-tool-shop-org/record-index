"""The stale-claim sweep. REPORT-ONLY BY RULING, never a gate.

The diagnostic-vs-gate law is the grounds: this sweep swings on phrasing and on
document class, and neither may decide an exit code. It exits 0 whatever it
finds. Stale sites are an advisor's to rule, never a tool's to fix.

It reads the INDEX's measurements rather than re-deriving them from the record -
the index already did that derivation under the ratified verify legs, and a
second derivation here would be a second authority.
"""
from __future__ import annotations

import os
import re
import sqlite3
from typing import TypedDict

from . import text as T
from .index import open_readonly
from .parse import Record

ARC_RE: re.Pattern[str] = re.compile(r"\bE(\d\d)\b")
_DIGITS_RE: re.Pattern[str] = re.compile(r"(\d+)")

#: Anything count-claim-SHAPED. What this matches and no family parses is
#: reported as unparseable rather than guessed at.
#:
#: A RANGE IS ONLY A COUNT-CLAIM IF IT STARTS AT 1. `Rulings 1-30` asserts thirty
#: exist; `Rulings 21-23` names three of them and asserts nothing about the
#: total. An earlier pattern did not distinguish them and reported 35 such
#: references as unparseable - noise that would have buried the rows that matter.
CLAIM_SHAPED: re.Pattern[str] = re.compile(
    r"\b\d+\s+(?:rulings|amendments|addenda|handoffs|experiments)\b"
    r"|\b(?:Rulings?|Amendments?|Handoffs?|Addenda)\s+1\s*[–—-]\s*\d+"
    r"|\bE01\s*[–—-]\s*E?\d\d\b", re.IGNORECASE)

_UNSET: object = object()


class MeasurementEntry(TypedDict):
    count: int
    max: int | None


class ClaimRow(TypedDict):
    file: str
    line: int
    fam: str
    arc: str
    kind: str
    unit: str
    claimed: int
    measured: int | None
    cls: str
    why: str
    verdict: str
    text: str
    tail: str


def _banner_line(rec: Record, rel: str) -> int | None:
    for i, ln in enumerate(rec.lines_of(rel), 1):
        if rec.conv.banner_re.search(ln):
            return i
    return None


def _first_released_line(rec: Record, rel: str) -> int | None:
    for i, ln in enumerate(rec.lines_of(rel), 1):
        if T.RELEASED_RE.match(ln):
            return i
    return None


def _classify_document(
    rec: Record,
    rel: str,
    line: int,
    banner_line: int | None | object = _UNSET,
    released_line: int | None | object = _UNSET,
) -> tuple[str, str]:
    conv = rec.conv
    if conv.bannered and rel == conv.bannered:
        if banner_line is _UNSET:
            b = _banner_line(rec, rel) if rec.exists(rel) else None
        else:
            b = banner_line if isinstance(banner_line, int) else None
        if b is None:
            return "current-state", "the bannered document, no banner found"
        if line < b:
            return "current-state", "bannered document, above the banner at L%d" % b
        return "historical", "bannered document, below the banner at L%d" % b
    if conv.split_at_release and rel == conv.split_at_release:
        if released_line is _UNSET:
            v = _first_released_line(rec, rel) if rec.exists(rel) else None
        else:
            v = released_line if isinstance(released_line, int) else None
        if v is None:
            return "current-state", "the changelog, no released heading found"
        if line < v:
            return "current-state", "changelog, above the first release at L%d" % v
        return "historical", "changelog, inside a released entry (from L%d)" % v
    if rel in conv.current_state_extra:
        return "current-state", conv.current_state_extra[rel]
    if rel in conv.historical_extra:
        return "historical", conv.historical_extra[rel]
    if rel in conv.current_state_files or rel.startswith(conv.current_state_dirs):
        return "current-state", "on the declared current-state list"
    if rel.startswith(conv.historical_dirs):
        return "historical", "a kickoff / spec / report - states its counts as of writing"
    return "unclassified", "on neither list - reported, not assigned"


def classify_document(rec: Record, rel: str, line: int) -> tuple[str, str]:
    """(class, why) for a claim at `rel:line`. Printed with every row."""
    return _classify_document(rec, rel, line)


def _arc_pattern_for(rec: Record) -> re.Pattern[str]:
    """Derive a word-bounded arc matcher from the repo's declared experiment_prefix."""
    inner = rec.conv.experiment_prefix_re.pattern.removeprefix("^").removesuffix("$")
    return re.compile(r"\b(?:" + inner + r")\b")


def measurements(con: sqlite3.Connection) -> dict[tuple[str, str], MeasurementEntry]:
    """Every count this sweep can check, read from the index."""
    m: dict[tuple[str, str], MeasurementEntry] = {}
    for kind in ("ruling", "amendment", "addendum"):
        for arc, n, mx in con.execute(
                "SELECT arc, COUNT(*), MAX(CAST(replace(number,'A','') AS INTEGER)) "
                "FROM rulings WHERE kind=? GROUP BY arc", (kind,)):
            m[(arc, kind)] = {"count": n, "max": mx}
    for arc, n, mx in con.execute(
            "SELECT arc, COUNT(*), MAX(number) FROM handoffs GROUP BY arc"):
        m[(arc, "handoff")] = {"count": n, "max": mx}
    exp_ids = [r[0] for r in con.execute("SELECT id FROM experiments")]
    exp_nums = [
        int(dm.group(1))
        for eid in exp_ids
        if (dm := _DIGITS_RE.search(eid))
    ]
    m[("*", "experiment")] = {
        "count": len(exp_ids),
        "max": max(exp_nums) if exp_nums else None,
    }
    return m


def claims(rec: Record, db_path: str) -> int:
    conv = rec.conv
    con = open_readonly(db_path)
    try:
        meas = measurements(con)
    finally:
        con.close()
    rows: list[ClaimRow] = []
    unparseable: list[tuple[str, int, str, str]] = []
    families_seen: dict[str, list[str]] = {}

    arc_re = _arc_pattern_for(rec)
    with rec.snapshot_reads():
        banner_line = (
            _banner_line(rec, conv.bannered)
            if conv.bannered and rec.exists(conv.bannered)
            else None
        )
        released_line = (
            _first_released_line(rec, conv.split_at_release)
            if conv.split_at_release and rec.exists(conv.split_at_release)
            else None
        )
        for rel in rec.sweep_markdown():
            # ⚑ LIFTED from a function body: this was an inline
            # `startswith("E15-")`, one repo's own self-reference exclusion with no
            # constant name. Documents that QUOTE these counts as data would
            # otherwise flag the sweep's own subject matter.
            if any(os.path.basename(rel).startswith(p)
                   for p in conv.self_reference_exclude):
                continue
            for i, ln in enumerate(rec.lines_of(rel), 1):
                consumed: list[tuple[int, int]] = []
                for fam, kind, unit, rx in conv.claim_families:
                    for m in rx.finditer(ln):
                        consumed.append((m.start(), m.end()))
                        families_seen.setdefault(fam, []).append("%s:%d" % (rel, i))
                        claimed = int(m.group(1))
                        arc: str | None
                        if kind == "experiment":
                            arc = "*"
                        else:
                            pre = [am.group(0) for am in arc_re.finditer(ln[:m.end()])]
                            if pre:
                                arc = pre[-1]
                            else:
                                arc = conv.experiment_of(os.path.basename(rel))
                        if arc is None:
                            unparseable.append((rel, i, m.group(0),
                                                "no arc attributable on this line"))
                            continue
                        key = (arc, kind)
                        if key not in meas:
                            unparseable.append((rel, i, m.group(0),
                                                "no measurement for %s %s" % (arc, kind)))
                            continue
                        entry = meas[key]
                        real = entry["count"] if unit == "count" else entry["max"]
                        cls, why = _classify_document(
                            rec, rel, i,
                            banner_line=banner_line,
                            released_line=released_line,
                        )
                        tail = ln[m.end():m.end() + 40]
                        amb = bool(T.AMBIGUOUS_SUFFIX.search(tail))
                        if amb:
                            verdict = "AMBIGUOUS"
                        elif claimed == real:
                            verdict = "ok"
                        elif cls == "current-state":
                            verdict = "STALE"
                        else:
                            verdict = "as-of-writing"
                        rows.append({
                            "file": rel,
                            "line": i,
                            "fam": fam,
                            "arc": arc,
                            "kind": kind,
                            "unit": unit,
                            "claimed": claimed,
                            "measured": real,
                            "cls": cls,
                            "why": why,
                            "verdict": verdict,
                            "text": m.group(0).strip(),
                            "tail": tail.strip()[:34],
                        })
                for m in CLAIM_SHAPED.finditer(ln):
                    if any(s <= m.start() < e for s, e in consumed):
                        continue
                    unparseable.append((rel, i, m.group(0).strip(),
                                        "count-claim-shaped; no family parses it"))

    print("=" * 78)
    print("record_index claims - the stale-claim sweep (REPORT-ONLY; always exits 0)")
    print("=" * 78)
    print("\nMeasured, from the index:")
    for (arc_k, kind_k) in sorted(meas, key=lambda k: (k[0], k[1])):
        v = meas[(arc_k, kind_k)]
        print("   %-16s %-10s count %-4s max %s" % (arc_k, kind_k, v["count"], v["max"]))

    order = {"STALE": 0, "AMBIGUOUS": 1, "ok": 2, "as-of-writing": 3}
    rows.sort(key=lambda r: (order.get(r["verdict"], 9), r["file"], r["line"]))
    print("\n%-14s %-14s %-11s %-11s %s"
          % ("verdict", "class", "claims", "measured", "file:line"))
    print("-" * 78)
    for r in rows:
        print("%-14s %-14s %-11s %-11s %s:%d"
              % (r["verdict"], r["cls"], "%s %d" % (r["unit"], r["claimed"]),
                 "%s %s" % (r["unit"], r["measured"]), r["file"], r["line"]))
        print("%-14s   %s - %s - %s" % ("", r["fam"], r["arc"], r["why"]))

    stale = [r for r in rows if r["verdict"] == "STALE"]
    amb_rows = [r for r in rows if r["verdict"] == "AMBIGUOUS"]
    print("\n" + "-" * 78)
    print("STALE (current-state documents disagreeing with the record): %d" % len(stale))
    for r in stale:
        print("   %s:%d  claims %s %d, record has %s %s  [%s]"
              % (r["file"], r["line"], r["unit"], r["claimed"], r["unit"],
                 r["measured"], r["fam"]))
    print("\nAMBIGUOUS (a modifier makes the assertion unresolvable): %d" % len(amb_rows))
    for r in amb_rows:
        print("   %s:%d  \"%s %s\"  - reported, not resolved to a number"
              % (r["file"], r["line"], r["text"], r["tail"]))
    print("\nUNPARSEABLE (count-claim-shaped, no family): %d" % len(unparseable))
    for rel, i, txt, why in unparseable:
        print("   %s:%d  \"%s\"  - %s" % (rel, i, txt, why))

    print("\nPhrasing families found on the record: %d" % len(families_seen))
    for fam in sorted(families_seen):
        sites = families_seen[fam]
        print("   %-20s %2d site(s)   e.g. %s" % (fam, len(sites), sites[0]))
    missing = [f[0] for f in conv.claim_families if f[0] not in families_seen]
    if missing:
        print("   families with no site on the current record: %s" % ", ".join(missing))

    print("\nHealthy state is zero STALE rows. This verb never gates: exit 0.")
    return 0
