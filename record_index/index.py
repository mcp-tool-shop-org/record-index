"""Schema, build, verify, query, claims, and the console entry point.

DETERMINISM IS A CONTRACT, NOT AN ASPIRATION. Two builds from an unchanged
record must be byte-identical. Everything that could vary is pinned: every
traversal is sorted(), every insert order is fixed, the whole build is ONE
transaction, and no timestamp or random value is ever written. `verify` tests
this rather than trusting it, with a pre-registered `.dump` fallback if SQLite's
own file header defeats byte equality.

ANCHORS COME IN TWO FORMS AND THAT IS DELIBERATE. `anchor` is the human label a
session reads and cites ("Ruling 25c"). `locator` is the exact string findable
in the file ("**25c —"), because GitHub mints anchors for `#`-headings only and
a bold lead is not one. The dangling-pointer gate checks `locator`; the query
output prints `anchor`.

⚑ THE TRANSCRIPT IS A CONTRACT. Other tools parse verify's output into a
certificate, and the LAST NON-EMPTY LINE is the verdict. Anything added to this
transcript is printed BEFORE the verdict block; the vocabulary report added by
the extraction obeys that, and a test in this package pins it.
"""
from __future__ import annotations

import os
import re
import sqlite3
import sys
from typing import Protocol, TextIO

from . import text as T
from .conventions import (
    FTS_TABLES,
    SCHEMA_TABLES,
    TABLE_COLUMNS,
    parse_count_where,
)
from .mechanism import DEFAULT, Mechanism
from .parse import Record


class _TextWriter(Protocol):
    def write(self, s: str, /) -> int: ...

__all__ = [
    "EXIT_OK", "EXIT_USER", "EXIT_RUNTIME", "EXIT_PARTIAL", "EXIT_REFUSED",
    "SCHEMA", "SCHEMA_TABLES", "FTS_TABLES", "TABLE_COLUMNS",
    "open_readonly", "build", "query", "verify", "survivable_stdout",
]

EXIT_OK: int = 0
EXIT_USER: int = 1          # the operator's invocation was wrong
EXIT_RUNTIME: int = 2       # the tool broke on something it did not expect
EXIT_PARTIAL: int = 3       # declared and deliberately unused
EXIT_REFUSED: int = 4       # the tool ran correctly and is telling you not to proceed

QueryRow = tuple[str, str, str, int, str, float]

SCHEMA: str = """
CREATE TABLE rulings (
  arc TEXT NOT NULL, number TEXT NOT NULL, parent TEXT, kind TEXT NOT NULL,
  experiment TEXT,
  date TEXT, verdict TEXT, authority TEXT NOT NULL,
  holding TEXT NOT NULL, file TEXT NOT NULL, anchor TEXT NOT NULL,
  locator TEXT NOT NULL, line INTEGER NOT NULL,
  supersedes TEXT, superseded_by TEXT,
  PRIMARY KEY (arc, number, kind)
) WITHOUT ROWID;

CREATE TABLE laws (
  statement TEXT NOT NULL, kind TEXT NOT NULL, section TEXT, paid_for_by TEXT,
  file TEXT NOT NULL, anchor TEXT NOT NULL, locator TEXT NOT NULL,
  line INTEGER NOT NULL
);

CREATE TABLE experiments (
  id TEXT PRIMARY KEY, question TEXT, status TEXT, verdict TEXT,
  spec_file TEXT, report_file TEXT,
  file TEXT NOT NULL, anchor TEXT NOT NULL, locator TEXT NOT NULL,
  line INTEGER NOT NULL
) WITHOUT ROWID;

CREATE TABLE handoffs (
  arc TEXT NOT NULL, number INTEGER NOT NULL, experiment TEXT,
  date TEXT, outcome TEXT,
  commits TEXT, superseded INTEGER NOT NULL,
  file TEXT NOT NULL, anchor TEXT NOT NULL, locator TEXT NOT NULL,
  line INTEGER NOT NULL,
  PRIMARY KEY (arc, number)
) WITHOUT ROWID;

CREATE TABLE artifacts (
  path TEXT PRIMARY KEY, kind TEXT NOT NULL, status TEXT, mentions INTEGER NOT NULL,
  provenance_ruling TEXT,
  file TEXT NOT NULL, anchor TEXT NOT NULL, locator TEXT NOT NULL,
  line INTEGER NOT NULL
) WITHOUT ROWID;

CREATE TABLE phenomena (
  name TEXT NOT NULL, marker TEXT NOT NULL, statement TEXT NOT NULL,
  instances TEXT,
  file TEXT NOT NULL, anchor TEXT NOT NULL, locator TEXT NOT NULL,
  line INTEGER NOT NULL
);

CREATE TABLE decisions (
  subject TEXT NOT NULL, tool TEXT NOT NULL, key TEXT NOT NULL,
  value TEXT, status TEXT NOT NULL, ruling TEXT, why TEXT,
  file TEXT NOT NULL, anchor TEXT NOT NULL, locator TEXT NOT NULL,
  line INTEGER NOT NULL,
  PRIMARY KEY (subject, tool, key)
) WITHOUT ROWID;

-- `title` is the SEARCH surface: a concatenation tuned for retrieval. `disp` is
-- what a reader sees. They are separate because optimising one degrades the
-- other: a search title packed with arc and verdict tokens reads as noise.
CREATE VIRTUAL TABLE fts USING fts5(
  title, body,
  tbl UNINDEXED, key UNINDEXED, file UNINDEXED, anchor UNINDEXED,
  locator UNINDEXED, line UNINDEXED, disp UNINDEXED,
  tokenize = 'unicode61 remove_diacritics 2'
);
"""


def _sqlite_ro_uri(db_path: str) -> str:
    """Build a SQLite read-only file: URI using string escaping only."""
    abs_path = os.path.abspath(db_path).replace("\\", "/")
    encoded = abs_path.replace("%", "%25").replace("?", "%3F").replace("#", "%23")
    if encoded.startswith("//"):
        return "file:" + encoded + "?mode=ro"
    if encoded.startswith("/"):
        return "file://" + encoded + "?mode=ro"
    return "file:///" + encoded + "?mode=ro"


def open_readonly(db_path: str) -> sqlite3.Connection:
    """Open an existing index database in read-only mode without creating files."""
    if not os.path.isfile(db_path):
        raise FileNotFoundError("index database not found: %s" % db_path)
    return sqlite3.connect(_sqlite_ro_uri(db_path), uri=True)


def _is_fts_syntax_error(exc: sqlite3.OperationalError) -> bool:
    """Return True only for FTS5 query-syntax rejections, never storage/schema errors."""
    msg = str(exc).lower()
    return (
        "fts5: syntax error" in msg
        or "unterminated string" in msg
        or "malformed match expression" in msg
    )


def _populate(con: sqlite3.Connection, rec: Record) -> dict[str, int]:
    """Parse `rec` and populate `con` in a deterministic transaction + VACUUM."""
    with rec.snapshot_reads():
        rulings = rec.parse_rulings()
        rec.link_supersessions(rulings)
        laws = rec.parse_laws()
        experiments = rec.parse_experiments()
        handoffs = rec.parse_handoffs()
        decisions = rec.parse_decisions()
        artifacts = rec.parse_artifacts(rulings)
        phenomena = rec.parse_phenomena(rulings)
        prose = rec.parse_prose({r["file"] for r in rulings})

    con.execute("PRAGMA page_size=4096")
    con.execute("PRAGMA journal_mode=DELETE")
    con.execute("PRAGMA synchronous=OFF")
    con.execute("PRAGMA temp_store=MEMORY")
    # executescript commits pending work before running SQL. Begin inside
    # the script so the data transaction also commits the schema.
    con.executescript("BEGIN;\n" + SCHEMA)
    fts: list[tuple[str, str, str, str, str, str, str, int, str]] = []

    def add_fts(
        tbl: str,
        key: str,
        title: str | None,
        body: str | None,
        file: str,
        anchor: str,
        locator: str,
        line: int,
        disp: str | None = None,
    ) -> None:
        fts.append((title or "", body or "", tbl, key, file, anchor, locator,
                    line, disp if disp is not None else (title or "")))

    with con:
        for r in rulings:
            verdict, authority = rec.classify(r["holding"])
            con.execute(
                "INSERT INTO rulings VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (r["arc"], r["number"], r["parent"], r["kind"], r["experiment"],
                 r["date"], verdict, authority, r["holding"],
                 r["file"], r["anchor"], r["locator"], r["line"],
                 r.get("supersedes"), r.get("superseded_by")))
            add_fts("rulings", "%s %s" % (r["arc"], r["anchor"]),
                    "%s %s %s %s %s" % (r["arc"], r["anchor"], authority,
                                        verdict or "", r["holding"]),
                    r["body"], r["file"], r["anchor"], r["locator"], r["line"],
                    disp=r["holding"])
        for law in laws:
            con.execute("INSERT INTO laws VALUES (?,?,?,?,?,?,?,?)",
                        (law["statement"], law["kind"], law["section"],
                         law["paid_for_by"], law["file"], law["anchor"],
                         law["locator"], law["line"]))
            add_fts("laws", law["statement"][:60], law["statement"], law["body"],
                    law["file"], law["anchor"], law["locator"], law["line"],
                    disp=law["statement"])
        for exp in experiments:
            con.execute("INSERT INTO experiments VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (exp["id"], exp["question"], exp["status"], exp["verdict"],
                         exp["spec_file"], exp["report_file"],
                         exp["file"], exp["anchor"], exp["locator"], exp["line"]))
            add_fts("experiments", exp["id"],
                    "%s %s" % (exp["id"], exp["question"] or ""),
                    exp["body"], exp["file"], exp["anchor"], exp["locator"],
                    exp["line"], disp=exp["question"] or exp["status"])
        for ho in handoffs:
            con.execute("INSERT INTO handoffs VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                        (ho["arc"], ho["number"], ho["experiment"], ho["date"],
                         ho["outcome"], ho["commits"], ho["superseded"],
                         ho["file"], ho["anchor"], ho["locator"], ho["line"]))
            add_fts("handoffs", "%s handoff %d" % (ho["arc"], ho["number"]),
                    "%s handoff %d %s" % (ho["arc"], ho["number"], ho["outcome"]),
                    ho["body"], ho["file"], ho["anchor"], ho["locator"], ho["line"],
                    disp=ho["outcome"])
        for art in artifacts:
            con.execute("INSERT INTO artifacts VALUES (?,?,?,?,?,?,?,?,?)",
                        (art["path"], art["kind"], art["status"], art["mentions"],
                         art["provenance_ruling"], art["file"], art["anchor"],
                         art["locator"], art["line"]))
            add_fts("artifacts", art["path"], art["path"], art["body"],
                    art["file"], art["anchor"], art["locator"], art["line"],
                    disp="%s [%s%s] %d mentions"
                         % (art["path"], art["kind"],
                            "/" + art["status"] if art["status"] else "",
                            art["mentions"]))
        for ph in phenomena:
            con.execute("INSERT INTO phenomena VALUES (?,?,?,?,?,?,?,?)",
                        (ph["name"], ph["marker"], ph["statement"], ph["instances"],
                         ph["file"], ph["anchor"], ph["locator"], ph["line"]))
            add_fts("phenomena", ph["anchor"], ph["statement"], ph["body"],
                    ph["file"], ph["anchor"], ph["locator"], ph["line"],
                    disp=ph["statement"])
        for dec in decisions:
            con.execute("INSERT INTO decisions VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                        (dec["subject"], dec["tool"], dec["key"], dec["value"],
                         dec["status"], dec["ruling"], dec["why"], dec["file"],
                         dec["anchor"], dec["locator"], dec["line"]))
            add_fts("decisions", "%s %s %s" % (dec["subject"], dec["tool"], dec["key"]),
                    "%s %s %s %s" % (dec["subject"], dec["tool"], dec["key"],
                                     dec["value"]),
                    dec["body"], dec["file"], dec["anchor"], dec["locator"],
                    dec["line"],
                    disp="%s = %s [%s]" % (dec["key"], dec["value"], dec["status"]))
        for pr in prose:
            add_fts("prose", "%s · %s" % (pr["file"], pr["title"]),
                    pr["title"], pr["body"], pr["file"], pr["anchor"],
                    pr["locator"], pr["line"], disp=pr["title"])
        con.executemany(
            "INSERT INTO fts (title, body, tbl, key, file, anchor, locator, line, disp) "
            "VALUES (?,?,?,?,?,?,?,?,?)", fts)
    con.execute("VACUUM")       # fixed final layout, so two builds compare byte-wise
    qc = con.execute("PRAGMA quick_check").fetchone()
    if qc != ("ok",):
        raise sqlite3.DatabaseError("SQLite quick_check failed after build: %r" % (qc,))

    return {
        "rulings": len(rulings),
        "laws": len(laws),
        "experiments": len(experiments),
        "handoffs": len(handoffs),
        "artifacts": len(artifacts),
        "phenomena": len(phenomena),
        "decisions": len(decisions),
        "prose_sections": len(prose),
        "fts": len(fts),
    }


def build(rec: Record, db_path: str, quiet: bool = False) -> dict[str, int]:
    """Atomically build the index into a temp file and promote on success."""
    d = os.path.dirname(db_path)
    if d and not os.path.isdir(d):
        os.makedirs(d)          # scripts create their own output directories

    tmp_path = "%s.tmp.%d.%s" % (db_path, os.getpid(), os.urandom(8).hex())
    try:
        con = sqlite3.connect(tmp_path)
        try:
            counts = _populate(con, rec)
        finally:
            con.close()
        os.replace(tmp_path, db_path)
    except BaseException:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        raise

    if not quiet:
        print("[build] %s" % db_path)
        for k in sorted(counts):
            print("  %-16s %6d" % (k, counts[k]))
    return counts


# ---------------------------------------------------------------------------
# query
# ---------------------------------------------------------------------------

def query(
    con: sqlite3.Connection,
    phrase: str,
    limit: int = 8,
    mech: Mechanism | None = None,
) -> list[QueryRow]:
    """Two-stage retrieval: exact phrase first, then bm25 scaled by coverage.

    Why not bm25 alone: a record repeats its vocabulary across arcs, so a
    disjunction ranks a row matching a few common terms alongside one matching
    every term. Why coverage SCALES bm25 rather than overriding it: overriding
    was tried and FALSIFIED - coordination level as primary sort scored 9/14
    against bm25's 12/14, because it discards length normalisation and long
    prose sections trivially contain every term. Ranking by title-coverage first
    scored 11/14. Scaling keeps length normalisation and reached 13/14. Every
    variant is a generic retrieval mechanism; none knows about a document.
    """
    if limit <= 0:
        return []
    mech = mech or DEFAULT
    sql = ("SELECT file, anchor, disp, line, tbl, "
           "bm25(fts, %s, %s) AS r, title || ' ' || body "
           "FROM fts WHERE fts MATCH ? ORDER BY r, file, line LIMIT ?"
           % (mech.BM25_TITLE_WEIGHT, mech.BM25_BODY_WEIGHT))
    out: list[QueryRow] = []
    seen: set[tuple[str, str]] = set()

    # STAGE 1 - the exact adjacent phrase, over the FULL word run with stopwords
    # KEPT, because a phrase is adjacency and dropping "the"/"is" breaks it.
    words = [w.lower() for w in T.WORD_RE.findall(phrase) if len(w) > 1]
    if len(words) > 1:
        try:
            for f, a, t, line, tbl, r, _ in con.execute(
                    sql, ('"%s"' % " ".join(words), mech.PHRASE_SLOTS)).fetchall():
                if (f, a) not in seen:
                    seen.add((f, a))
                    out.append((f, a, t, line, tbl, r))
        except sqlite3.OperationalError as exc:
            if not _is_fts_syntax_error(exc):
                raise

    # STAGE 2 - relaxed: content words OR'd, bm25 scaled by term coverage
    ts = T.fts_terms(phrase)
    if not ts:
        return out[:limit]
    try:
        rows = con.execute(
            sql, (" OR ".join('"%s"' % w for w in ts), mech.CANDIDATES)).fetchall()
    except sqlite3.OperationalError as exc:
        if not _is_fts_syntax_error(exc):
            raise
        return out[:limit]
    scored: list[tuple[float, str, int, QueryRow]] = []
    for f, a, t, line, tbl, r, hay in rows:
        low = hay.lower()
        cover = sum(1 for w in ts if w in low)
        # bm25 is negative-better; scaling a negative score by a fraction < 1
        # moves it toward zero, i.e. demotes it. Floor at one term.
        scored.append((r * (max(cover, 1) / float(len(ts))), f, line,
                       (f, a, t, line, tbl, r)))
    scored.sort(key=lambda s: (s[0], s[1], s[2]))
    for row in (s[3] for s in scored):
        if (row[0], row[1]) not in seen:
            seen.add((row[0], row[1]))
            out.append(row)
    return out[:limit]


# ---------------------------------------------------------------------------
# verify - four legs, non-zero exit on any failure
# ---------------------------------------------------------------------------

def _grep_count(rec: Record, rel: str, pattern: str) -> int:
    rx = re.compile(pattern)
    return sum(1 for ln in rec.lines_of(rel) if rx.match(ln))


def _sequence_numbers(con: sqlite3.Connection, arc: str, kind: str) -> list[int]:
    rows = con.execute(
        "SELECT number FROM rulings WHERE arc=? AND kind=?", (arc, kind)).fetchall()
    have: set[int] = set()
    for (n,) in rows:
        m = re.match(r"^A?(\d+)$", n)
        if m:
            have.add(int(m.group(1)))
    return sorted(have)


def _sequence_gaps(
    con: sqlite3.Connection,
    arc: str,
    kind: str,
    lo: int,
    hi: int,
) -> list[int]:
    return sorted(set(range(lo, hi + 1)) - set(_sequence_numbers(con, arc, kind)))


def verify(
    rec: Record,
    db_path: str,
    top_n: int = 3,
    *,
    stream: _TextWriter | TextIO | None = None,
    first_build_path: str | None = None,
) -> int:
    """The four legs, plus the declaration audit and the vocabulary report.

    Legs 1-4 GATE. The two sections the extraction added are REPORT ONLY and
    are labelled with that phrase: which unrecognised inputs matter is a
    judgement about a record, not a property of one, and a report-only
    diagnostic and a gate are different objects.
    """
    if not os.path.isfile(db_path):
        raise FileNotFoundError("index database not found: %s" % db_path)

    out_stream = sys.stdout if stream is None else stream

    def emit(line: str = "") -> None:
        out_stream.write(line + "\n")

    conv = rec.conv
    fails: list[str] = []
    emit("=" * 78)
    emit("record_index verify - four legs")
    emit("=" * 78)

    # ---- leg 1: determinism -------------------------------------------------
    emit("\n[leg 1] determinism - two builds from an unchanged record")
    if first_build_path is None:
        con_a = sqlite3.connect(":memory:")
        con_b = sqlite3.connect(":memory:")
        try:
            _populate(con_a, rec)
            _populate(con_b, Record(rec.root, rec.conv, rec.mech))
            ba = con_a.serialize()
            bb = con_b.serialize()
            if ba == bb:
                emit("  BYTE-IDENTICAL   %d bytes, both builds" % len(ba))
                det_leg = "byte-identity"
            else:
                da = "\n".join(con_a.iterdump())
                db_ = "\n".join(con_b.iterdump())
                if da == db_:
                    first = next((i for i in range(min(len(ba), len(bb)))
                                  if ba[i] != bb[i]), -1)
                    emit("  byte-identity FAILED (first differing offset %d of %d/%d bytes)"
                         % (first, len(ba), len(bb)))
                    emit("  .DUMP-IDENTICAL  %d chars - logical determinism holds"
                         % len(da))
                    det_leg = ".dump-identity (pre-registered fallback)"
                else:
                    emit("  FAIL - neither byte- nor .dump-identical")
                    fails.append("determinism: two builds differ logically")
                    det_leg = "NEITHER"
        finally:
            con_a.close()
            con_b.close()
    else:
        tmp_b = "%s.det_b.%d.%s" % (db_path, os.getpid(), os.urandom(8).hex())
        try:
            with open(first_build_path, "rb") as fh:
                ba = fh.read()
            build(rec, tmp_b, quiet=True)
            with open(tmp_b, "rb") as fh:
                bb = fh.read()
            if ba == bb:
                emit("  BYTE-IDENTICAL   %d bytes, both builds" % len(ba))
                det_leg = "byte-identity"
            else:
                ca = open_readonly(first_build_path)
                try:
                    da = "\n".join(ca.iterdump())
                finally:
                    ca.close()
                cb = open_readonly(tmp_b)
                try:
                    db_ = "\n".join(cb.iterdump())
                finally:
                    cb.close()
                if da == db_:
                    first = next((i for i in range(min(len(ba), len(bb)))
                                  if ba[i] != bb[i]), -1)
                    emit("  byte-identity FAILED (first differing offset %d of %d/%d bytes)"
                         % (first, len(ba), len(bb)))
                    emit("  .DUMP-IDENTICAL  %d chars - logical determinism holds"
                         % len(da))
                    det_leg = ".dump-identity (pre-registered fallback)"
                else:
                    emit("  FAIL - neither byte- nor .dump-identical")
                    fails.append("determinism: two builds differ logically")
                    det_leg = "NEITHER"
        finally:
            if os.path.exists(tmp_b):
                os.remove(tmp_b)

    con = open_readonly(db_path)
    try:
        # ---- the discovered corpus, printed so the glob's misses are visible ----
        emit("\n[corpus] ruling documents discovered by the sorted glob")
        docs = rec.ruling_documents()
        for arc, _experiment, rel in docs:
            n = con.execute("SELECT COUNT(*) FROM rulings WHERE file=?",
                            (rel,)).fetchone()[0]
            emit("  %-46s arc %-18s %s"
                 % (rel.replace(conv.experiments_dir + "/", ""), arc,
                    "%d rows" % n if n else "0 rows - prose only"))
        emit("  %d documents matched %s" % (len(docs), conv.ruling_doc_re.pattern))
        indexed = {r[0] for r in con.execute("SELECT DISTINCT file FROM rulings")}
        orphans = sorted(indexed - {rel for _, _, rel in docs})
        if orphans:
            emit("  ROWS FROM UNDISCOVERED FILES: %s" % orphans)
            fails.append("rulings from files the glob does not discover: %s" % orphans)

        emit("\n[corpus] kickoff documents discovered by the sorted glob")
        kdocs = rec.handoff_documents()
        for arc, _experiment, rel in kdocs:
            n = con.execute("SELECT COUNT(*) FROM handoffs WHERE file=?",
                            (rel,)).fetchone()[0]
            emit("  %-46s arc %-18s %s"
                 % (rel.replace(conv.experiments_dir + "/", ""), arc,
                    "%d rows" % n if n else "0 rows - prose only"))
        emit("  %d documents matched %s" % (len(kdocs), conv.kickoff_doc_re.pattern))
        k_indexed = {r[0] for r in con.execute("SELECT DISTINCT file FROM handoffs")}
        k_orphans = sorted(k_indexed - {rel for _, _, rel in kdocs})
        if k_orphans:
            emit("  ROWS FROM UNDISCOVERED FILES: %s" % k_orphans)
            fails.append("handoffs from files the glob does not discover: %s" % k_orphans)

        # ---- leg 2: counts against the record's own numbering ------------------
        emit("\n[leg 2] counts - the verifier's own grep against the DB")
        for name, rel, pattern, table, where in conv.count_checks:
            g = _grep_count(rec, rel, pattern)
            sql_count, sql_params = parse_count_where(table, where)
            d = con.execute(sql_count, sql_params).fetchone()[0]
            ok = (g == d)
            emit("  %-28s grep %4d   db %4d   %s"
                 % (name, g, d, "ok" if ok else "MISMATCH"))
            if not ok:
                fails.append("count %s: grep %d != db %d" % (name, g, d))

        # Ranges as DECLARED, not as measured. They are pre-registered bounds; the
        # record carrying more than a bound prints as a completeness note rather than
        # silently widening the gate.
        for arc, kind, lo, hi in conv.sequences:
            gaps = _sequence_gaps(con, arc, kind, lo, hi)
            emit("  %-28s %s %d-%d gaps: %s"
                 % (arc + " sequence", kind, lo, hi, gaps if gaps else "none"))
            if gaps:
                fails.append("%s %s sequence gaps %s" % (arc, kind, gaps))
            above = [n for n in _sequence_numbers(con, arc, kind) if n > hi]
            if above:
                # States ONLY what it measured. An earlier version editorialised
                # about a document it does not read, and was true when written and
                # false eight hours later.
                emit("  %-28s ABOVE the declared bound of %d: %s  <- measured; the "
                     "bound stays as declared" % ("  ^ completeness", hi, above))

        hc = conv.handoff_coverage
        if hc:
            hg = sorted(r[0] for r in con.execute(
                "SELECT number FROM handoffs WHERE arc=?", (hc["arc"],)).fetchall())
            missing = sorted(set(range(hc["lo"], hc["hi"] + 1)) - set(hg))
            emit("  %-28s present %s   missing %s"
                 % ("%s handoffs %d-%d" % (hc["arc"], hc["lo"], hc["hi"]), hg,
                    missing if missing else "none"))
            if missing != list(hc["expect_missing"]):
                fails.append("%s handoff coverage unexpected: missing %s"
                             % (hc["arc"], missing))

        ec = conv.experiment_coverage
        if ec:
            exp = sorted(r[0] for r in con.execute(
                "SELECT id FROM experiments").fetchall())
            want = ["%s%02d" % (ec.get("prefix", "E"), i)
                    for i in range(ec["lo"], ec["hi"] + 1)]
            miss = [e for e in want if e not in exp]
            emit("  %-28s have %d, missing %s"
                 % ("experiments %s-%s" % (want[0], want[-1]), len(exp),
                    miss if miss else "none"))
            if miss:
                fails.append("experiments missing %s" % miss)

        # ---- leg 3: zero dangling pointers -------------------------------------
        emit("\n[leg 3] pointers - every row's file exists and its locator is findable")
        cache: dict[str, str | None] = {}
        dangling = 0
        checked = 0
        for table in SCHEMA_TABLES:
            rows = con.execute("SELECT file, anchor, locator FROM %s" % table).fetchall()
            bad = 0
            for f, _a, loc in rows:
                checked += 1
                if f not in cache:
                    cache[f] = rec.read(f) if rec.exists(f) else None
                src = cache[f]
                if src is None or loc not in src:
                    bad += 1
            dangling += bad
            emit("  %-12s %5d rows   dangling %d" % (table, len(rows), bad))
            if bad:
                fails.append("%s: %d dangling pointers" % (table, bad))
        fts_bad = 0
        for f, loc in con.execute("SELECT file, locator FROM fts").fetchall():
            if f not in cache:
                cache[f] = rec.read(f) if rec.exists(f) else None
            src = cache[f]
            if src is None or loc not in src:
                fts_bad += 1
        emit("  %-12s %5d rows   dangling %d"
             % ("fts", con.execute("SELECT COUNT(*) FROM fts").fetchone()[0], fts_bad))
        if fts_bad:
            fails.append("fts: %d dangling pointers" % fts_bad)
        emit("  total checked %d, dangling %d" % (checked, dangling + fts_bad))

        # ---- leg 4: the seeded question set ------------------------------------
        emit("\n[leg 4] the seeded question set - target within the top %d" % top_n)
        hits = 0
        for question, phrase, seeded_want in conv.seeded:
            # the bare-pair / list-of-pairs shape is the declaration's, and it is
            # normalised HERE rather than at load - see Conventions.seeded
            targets = seeded_want if isinstance(seeded_want, list) else [seeded_want]
            qrows = query(con, phrase, limit=top_n, mech=rec.mech)
            got: int | None = None
            for rank, (f, a, _t, _line, _tbl, _r) in enumerate(qrows, 1):
                if any(f == wf and (wa is None or a == wa) for wf, wa in targets):
                    got = rank
                    break
            ok = got is not None
            hits += 1 if ok else 0
            tgt = " | ".join(
                "%s · %s" % (wf, wa or "(any anchor)") for wf, wa in targets
            )
            emit("  %-34s %-8s %s"
                 % (question[:34], "rank %d" % got if got is not None else "MISS", tgt))
            if not ok:
                for rank, (f, a, _t, _line, tbl, _r) in enumerate(qrows, 1):
                    emit("        got %d. %s:%s [%s]" % (rank, f, a, tbl))
                fails.append("seeded question MISS: %s" % question)
        emit("  %d / %d" % (hits, len(conv.seeded)))

        # ---- the declaration audit (REPORT ONLY) -------------------------------
        emit("\n[declaration] corpora declared vs corpora present  (REPORT ONLY)")
        findings = rec.audit_declaration()
        if findings:
            for kind, field, rel in findings[:40]:
                emit("  %-24s %-32s %s" % (kind, field, rel))
            if len(findings) > 40:
                emit("  ... and %d more" % (len(findings) - 40))
        else:
            emit("  every declared corpus is present and every present corpus is "
                 "declared or under a declared root")
        emit("  %d finding(s)" % len(findings))

        # ---- the vocabulary report (REPORT ONLY) -------------------------------
        emit("")
        emit(rec.vocab.render())
        emit("  %s" % rec.mech.calibration_note())
    finally:
        # CLOSE THE HANDLE. Harmless in a CLI - the process ends a millisecond later
        # - but a long-lived server calls verify and then build in one interpreter,
        # and build replaces db_path. On Windows a replacement fails while any
        # handle is open.
        con.close()

    emit("\n" + "=" * 78)
    emit("determinism leg that held: %s" % det_leg)
    if fails:
        emit("VERIFY FAILED - %d" % len(fails))
        for f in fails:
            emit("  X %s" % f)
        return EXIT_REFUSED
    emit("VERIFY PASSED - all four legs")
    return EXIT_OK


def survivable_stdout() -> None:
    """Make an unencodable character degrade instead of killing the verifier.

    The loud half of what this tool prints is the RECORD, not its own prose, and
    a record carries characters cp1252 cannot encode. Folding the DATA to ASCII
    is the wrong fix - this tool quotes the record. So the console's encoding is
    kept and only the errors handler is relaxed: a verifier whose FAILURE report
    cannot print is a check that cannot fail.
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(errors="backslashreplace")
            except (AttributeError, ValueError):
                pass
