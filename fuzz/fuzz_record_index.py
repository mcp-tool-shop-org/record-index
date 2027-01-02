"""Atheris fuzz target for record-index CPU-only parsers, SQLite/FTS5 queries,
conventions validation, certificate health checks, and CLI parsing.

Run continuously on Linux:
    python fuzz/fuzz_record_index.py -max_total_time=60
"""

from __future__ import annotations

import contextlib
import copy
import io
import json
import os
import sqlite3
import sys
import tempfile

try:
    import atheris
except ImportError:  # Allows cross-platform corpus tests without native atheris wheel.
    atheris = None

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

if atheris is not None:
    with atheris.instrument_imports():
        from record_index import Binding, certificate, claims, cli, index, parse, text
        from record_index.conventions import CONVENTIONS_SCHEMA, Conventions, ConventionsError
else:
    from record_index import Binding, certificate, claims, cli, index, parse, text
    from record_index.conventions import CONVENTIONS_SCHEMA, Conventions, ConventionsError

_MAX_INPUT_BYTES = 16384

_BASE_CONVENTIONS_DOC = {
    "schema": CONVENTIONS_SCHEMA,
    "repo": {"name": "fuzz", "db_rel": "fuzz.db", "db_env": "FUZZ_INDEX_DB"},
    "markers": ["CLAUDE.md", "docs/experiments"],
    "corpora": {
        "experiments_dir": "docs/experiments",
        "record_roots": ["docs"],
        "record_top_files": ["CLAUDE.md"],
        "law_files": ["CLAUDE.md"],
        "prose_files": [],
        "profile_files": ["docs/profile.json"],
        "experiments_table": None,
        "sweep_extra_files": [],
        "sweep_extra_dirs": [],
    },
    "discovery": {
        "ruling_doc": r"^E\d\d-.*ruling\.md$",
        "kickoff_doc": r"^E\d\d-.*kickoff\.md$",
        "ruling_arc": {"strip_from": "ruling"},
        "kickoff_arc": {"leading": True},
        "experiment_prefix": r"^(E\d\d)\b",
        "experiment_file": r"^E\d\d-",
        "spec_file_fragments": ["-spec"],
        "report_file_fragment": "-report",
        "topical_ruling_files": [],
    },
    "headers": {
        "ruling": [r"^## Ruling (\d+)(.*)$"],
        "addenda": [],
        "amendment": [],
        "handoff": [r"^## Session handoff (\d+)(.*)$"],
        "sub_ruling": r"^\*\*(\d+)([a-z])\s*[—–-]",
        "sub_closure": r"^\*\*(\d+)([a-z])-([A-Z-]+)",
    },
    "vocabularies": {
        "verdicts": ["ACCEPTED", "REJECTED"],
        "authority": {"pattern": r"\bDirector\b", "named": "Director", "default": "Executor"},
        "experiment_status": ["COMPLETE", "OPEN"],
        "status_words": [["active", r"\bactive\b"]],
        "artifact_kinds": {"png": "image", "json": "data"},
        "artifact_extensions": ["png", "json"],
        "phenomenon_markers": [["drift", r"\bdrift\b"]],
        "supersede_verbs": ["CORRECTED", "corrected"],
    },
    "laws": {"paid_for_by": r"\bE\d\d\b"},
    "sweep": {
        "current_state_files": ["CLAUDE.md"],
        "current_state_dirs": ["docs"],
        "historical_dirs": ["docs/experiments"],
        "bannered": None,
        "banner": r"^>.*historical",
        "split_at_release": None,
        "current_state_extra": {},
        "historical_extra": {},
        "self_reference_exclude": [],
        "claim_families": [
            {
                "label": "N rulings",
                "kind": "ruling",
                "unit": "count",
                "pattern": r"\b(\d+)\s+rulings\b",
            }
        ],
    },
    "verify": {
        "count_checks": [],
        "sequences": [],
        "handoff_coverage": None,
        "experiment_coverage": None,
        "seeded": [],
    },
}


def _safe_text(payload: bytes) -> str:
    return payload.decode("utf-8", errors="replace").replace("\x00", "")


def _fuzz_text_primitives(payload: bytes) -> None:
    s = _safe_text(payload)
    lines = s.splitlines()
    limit = (payload[0] % 64) if payload else 0
    _ = text.one_line(s, limit=limit)
    _ = text.strip_md(s)
    _ = text.github_slug(s)
    _ = text.find_date(s)
    _ = text.paragraphs(lines, 1)
    _ = text.bold_lead_title(lines[:8])
    _ = text.list_items(lines[:8])
    _ = text.fts_terms(s)
    _ = text.fts_or(s)
    exts = [tok[:8] for tok in s.split()[:4] if tok]
    rx = text.artifact_pattern(exts)
    _ = rx.findall(s)
    verbs = [tok[:12] for tok in s.split()[:3] if tok.isalnum()] or ["CORRECTED"]
    exp, title = text.supersede_patterns(verbs)
    _ = exp.findall(s)
    _ = title.findall(s)


def _fuzz_conventions(payload: bytes) -> None:
    raw = _safe_text(payload)
    try:
        parsed = json.loads(raw)
    except (ValueError, RecursionError):
        parsed = None

    if parsed is not None:
        try:
            Conventions(parsed)
        except ConventionsError:
            pass

    mutated = copy.deepcopy(_BASE_CONVENTIONS_DOC)
    if payload:
        choice = payload[0] % 5
        if choice == 0:
            mutated["headers"]["ruling"] = [raw[:128]]
        elif choice == 1:
            mutated["discovery"]["ruling_doc"] = raw[:128]
        elif choice == 2:
            mutated["verify"]["seeded"] = [raw[:32]]
        elif choice == 3:
            mutated["sweep"]["claim_families"] = [raw[:32]]
        else:
            mutated["vocabularies"]["authority"] = raw[:32]
        try:
            Conventions(mutated)
        except ConventionsError:
            pass


def _fuzz_record_parsing(payload: bytes) -> None:
    s = _safe_text(payload)
    conv = Conventions(copy.deepcopy(_BASE_CONVENTIONS_DOC))
    with tempfile.TemporaryDirectory() as tmp:
        exp_dir = os.path.join(tmp, "docs", "experiments")
        os.makedirs(exp_dir, exist_ok=True)
        with open(os.path.join(tmp, "CLAUDE.md"), "w", encoding="utf-8") as fh:
            fh.write(s)
        with open(os.path.join(exp_dir, "E01-ruling.md"), "w", encoding="utf-8") as fh:
            fh.write(s)
        with open(os.path.join(exp_dir, "E01-kickoff.md"), "w", encoding="utf-8") as fh:
            fh.write(s)
        with open(os.path.join(tmp, "docs", "profile.json"), "w", encoding="utf-8") as fh:
            fh.write(s)

        rec = parse.Record(tmp, conv)
        rulings = rec.parse_rulings()
        rec.link_supersessions(rulings)
        _ = rec.parse_laws()
        _ = rec.parse_experiments()
        try:
            _ = rec.parse_handoffs()
        except AssertionError as exc:
            if "ANDON:" not in str(exc):
                raise
        try:
            _ = rec.parse_decisions()
        except ConventionsError:
            pass
        _ = rec.parse_artifacts(rulings)
        _ = rec.parse_phenomena(rulings)
        _ = rec.parse_prose({r["file"] for r in rulings})
        _ = rec.audit_declaration()


def _fuzz_sqlite_fts_query(payload: bytes) -> None:
    s = _safe_text(payload)
    limit = (payload[0] % 16) - 2 if payload else 8
    con = sqlite3.connect(":memory:")
    try:
        con.executescript(index.SCHEMA)
        with con:
            con.execute(
                "INSERT INTO rulings VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                ("E01", "1", None, "ruling", "E01", "2026-01-01", "ACCEPTED",
                 "Director", s[:200], "docs/experiments/E01-ruling.md",
                 "Ruling 1", "## Ruling 1", 1, None, None),
            )
            con.execute(
                "INSERT INTO fts (title, body, tbl, key, file, anchor, locator, line, disp) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                ("E01 Ruling 1 " + s[:80], s[:500], "rulings", "E01 Ruling 1",
                 "docs/experiments/E01-ruling.md", "Ruling 1", "## Ruling 1",
                 1, s[:80]),
            )
        _ = index.query(con, s, limit=limit)
        _ = claims.measurements(con)
    finally:
        con.close()


def _fuzz_certificate_health(payload: bytes) -> None:
    conv = Conventions(copy.deepcopy(_BASE_CONVENTIONS_DOC))
    with tempfile.TemporaryDirectory() as tmp:
        exp_dir = os.path.join(tmp, "docs", "experiments")
        os.makedirs(exp_dir, exist_ok=True)
        with open(os.path.join(tmp, "CLAUDE.md"), "w", encoding="utf-8") as fh:
            fh.write("# Laws\n")
        db_path = os.path.join(tmp, "fuzz.db")
        binding = Binding(tmp, conv)
        binding.build(db_path, quiet=True)
        cert_file = certificate.cert_path(db_path)
        with open(cert_file, "wb") as fh:
            fh.write(payload)
        h = certificate.health(binding, db_path)
        assert isinstance(h, dict) and "state" in h


def _fuzz_cli_surface(payload: bytes) -> None:
    s = _safe_text(payload)
    tokens = [tok[:64] for tok in s.split()[:6]]
    conv = Conventions(copy.deepcopy(_BASE_CONVENTIONS_DOC))
    with tempfile.TemporaryDirectory() as tmp:
        db_path = os.path.join(tmp, "fuzz.db")
        con = sqlite3.connect(db_path)
        try:
            con.executescript(index.SCHEMA)
        finally:
            con.close()
        binding = Binding(tmp, conv)
        argv = ["q"] + tokens + ["--db", db_path]
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            try:
                _ = cli.main(binding, argv)
            except SystemExit:
                pass


def TestOneInput(data: bytes) -> None:
    """Single Atheris / corpus fuzz entry point."""
    if not data:
        return
    data = data[:_MAX_INPUT_BYTES]
    mode = data[0] % 6
    payload = data[1:]

    if mode == 0:
        _fuzz_text_primitives(payload)
    elif mode == 1:
        _fuzz_conventions(payload)
    elif mode == 2:
        _fuzz_record_parsing(payload)
    elif mode == 3:
        _fuzz_sqlite_fts_query(payload)
    elif mode == 4:
        _fuzz_certificate_health(payload)
    else:
        _fuzz_cli_surface(payload)


def main() -> None:
    if atheris is None:
        raise RuntimeError("atheris is required to run fuzz_record_index.py")
    atheris.Setup(sys.argv, TestOneInput)
    atheris.Fuzz()


if __name__ == "__main__":
    main()
