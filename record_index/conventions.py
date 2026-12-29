"""What a record repo DECLARES about its own documents.

CONVENTIONS ARE A FULL DECLARATION, NOT OVERRIDES (S02 step-2 ruling, answer 4).
There is deliberately no "if the repo did not say, use facet's value" branch in
this file. An overrides model ships one repo's history as every other repo's
silent default, and a second repo then inherits a first repo's past by omission
- which is the exact defect the extraction was halted to fix. So: every field
below is required, absence is an error that names the field, and the error is
raised at load time rather than surfacing as an empty table six steps later.

MECHANISM IS THE OPPOSITE and lives in mechanism.py: defaults with overrides,
each carrying the corpus and date it was calibrated on. You must declare what
your repo MEANS; you may inherit how the search is TUNED.

WHAT LIVES HERE THAT USED TO LIVE IN A FUNCTION BODY. Twelve facet-specific
sites carried no constant name at all - nine hardcoded arc bounds inside
verify(), an experiment span, a list of facet's own filename fragments, a
`startswith("E15-")` self-reference exclusion - and a parameterisation that
moved only the named constants would have carried every one of them into this
package invisibly. They are declared fields now. The list of what moved is in
docs/lifted-sites.md, keyed to the line it came from.

ARC vs EXPERIMENT (S02 step-3 ruling, Ruling 3). `arc` is IDENTITY - it is part
of `rulings`' primary key, and `E10` and `E10-offsurface` are two ruling series
that both number from 1, so collapsing them collides on seven keys. `experiment`
is GROUPING - the `E\\d\\d` prefix, a non-key column, so "every ruling for E02"
is one WHERE clause. The schema says both rather than picking one.
"""
from __future__ import annotations

import io
import json
import os
import re
from typing import Any, TypedDict


CONVENTIONS_SCHEMA: str = "record-index-conventions/1"

#: The seven SQLite schema tables and their allowlisted column names.
SCHEMA_TABLES: tuple[str, ...] = (
    "rulings", "laws", "experiments", "handoffs",
    "artifacts", "phenomena", "decisions",
)

#: The eight queryable FTS `tbl` values (all seven tables plus `prose`).
FTS_TABLES: tuple[str, ...] = SCHEMA_TABLES + ("prose",)

TABLE_COLUMNS: dict[str, frozenset[str]] = {
    "rulings": frozenset({
        "arc", "number", "parent", "kind", "experiment", "date", "verdict",
        "authority", "holding", "file", "anchor", "locator", "line",
        "supersedes", "superseded_by",
    }),
    "laws": frozenset({
        "statement", "kind", "section", "paid_for_by",
        "file", "anchor", "locator", "line",
    }),
    "experiments": frozenset({
        "id", "question", "status", "verdict", "spec_file", "report_file",
        "file", "anchor", "locator", "line",
    }),
    "handoffs": frozenset({
        "arc", "number", "experiment", "date", "outcome", "commits",
        "superseded", "file", "anchor", "locator", "line",
    }),
    "artifacts": frozenset({
        "path", "kind", "status", "mentions", "provenance_ruling",
        "file", "anchor", "locator", "line",
    }),
    "phenomena": frozenset({
        "name", "marker", "statement", "instances",
        "file", "anchor", "locator", "line",
    }),
    "decisions": frozenset({
        "subject", "tool", "key", "value", "status", "ruling", "why",
        "file", "anchor", "locator", "line",
    }),
}

_IDENT_RE: re.Pattern[str] = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_INT_RE: re.Pattern[str] = re.compile(r"-?\d+")
_IS_NULL_RE: re.Pattern[str] = re.compile(r"IS\s+(NOT\s+)?NULL\b", re.IGNORECASE)
_AND_RE: re.Pattern[str] = re.compile(r"AND(?=\s)", re.IGNORECASE)
_DRIVE_PREFIX_RE: re.Pattern[str] = re.compile(r"^[A-Za-z]:")


class ArcRuleDict(TypedDict, total=False):
    strip_from: str
    leading: bool


class AuthorityDict(TypedDict):
    pattern: str
    named: str
    default: str


class ClaimFamilyDict(TypedDict):
    label: str
    kind: str
    unit: str
    pattern: str


class HandoffCoverageDict(TypedDict):
    arc: str
    lo: int
    hi: int
    expect_missing: list[int]


class ExperimentCoverageDict(TypedDict, total=False):
    prefix: str
    lo: int
    hi: int


SeededTarget = tuple[str, str | None] | list[tuple[str, str | None]]
SeededEntry = tuple[str, str, SeededTarget]
CountCheck = tuple[str, str, str, str, str]
SequenceBound = tuple[str, str, int, int]
ClaimFamily = tuple[str, str, str, re.Pattern[str]]

# Every declared field, as a dotted path. A repo's file must carry all of them.
# Written as an explicit list rather than derived from a sample declaration,
# because a schema derived from one repo's file is that repo's file wearing a
# schema's clothes.
REQUIRED_FIELDS: tuple[str, ...] = (
    "repo.name", "repo.db_rel", "repo.db_env",
    "markers",
    "corpora.experiments_dir", "corpora.record_roots", "corpora.record_top_files",
    "corpora.law_files", "corpora.prose_files", "corpora.profile_files",
    "corpora.experiments_table", "corpora.sweep_extra_files",
    "corpora.sweep_extra_dirs",
    "discovery.ruling_doc", "discovery.kickoff_doc", "discovery.ruling_arc",
    "discovery.kickoff_arc", "discovery.experiment_prefix",
    "discovery.experiment_file", "discovery.spec_file_fragments",
    "discovery.report_file_fragment", "discovery.topical_ruling_files",
    "headers.ruling", "headers.addenda", "headers.amendment", "headers.handoff",
    "headers.sub_ruling", "headers.sub_closure",
    "vocabularies.verdicts", "vocabularies.authority",
    "vocabularies.experiment_status", "vocabularies.status_words",
    "vocabularies.artifact_kinds", "vocabularies.artifact_extensions",
    "vocabularies.phenomenon_markers", "vocabularies.supersede_verbs",
    "laws.paid_for_by",
    "sweep.current_state_files", "sweep.current_state_dirs",
    "sweep.historical_dirs", "sweep.bannered", "sweep.banner",
    "sweep.split_at_release", "sweep.current_state_extra",
    "sweep.historical_extra", "sweep.self_reference_exclude",
    "sweep.claim_families",
    "verify.count_checks", "verify.sequences", "verify.handoff_coverage",
    "verify.experiment_coverage", "verify.seeded",
)

# Fields that may be declared EMPTY but must still be declared. Being explicit
# about "this repo has no profiles registry" is a different statement from
# leaving the key out, and only one of them is a declaration.
MAY_BE_EMPTY: frozenset[str] = frozenset((
    "corpora.prose_files", "corpora.profile_files", "corpora.sweep_extra_files",
    "corpora.sweep_extra_dirs", "corpora.experiments_table",
    "discovery.topical_ruling_files", "discovery.spec_file_fragments",
    "laws.paid_for_by", "sweep.current_state_extra", "sweep.historical_extra",
    "sweep.self_reference_exclude", "sweep.bannered", "sweep.split_at_release",
    "verify.count_checks", "verify.sequences", "verify.handoff_coverage",
    "verify.experiment_coverage", "verify.seeded", "vocabularies.phenomenon_markers",
    "headers.addenda", "headers.amendment",
))


class ConventionsError(Exception):
    """A repo's declaration is missing, unreadable, or incomplete.

    Raised at LOAD time and naming the field, because the alternative is what
    the extraction measured: a declaration gap surfacing as an empty table at a
    call site with nothing to point at.
    """

    def __init__(self, message: str, *, hint: str | None = None) -> None:
        super().__init__(message)
        self.hint: str | None = hint


def validate_rel_path(value: Any, field: str, *, allow_dot: bool = False) -> str:
    """Validate that a declared relative path stays lexically inside the root."""
    if not isinstance(value, str):
        raise ConventionsError(
            "%s must be a relative path string; got %s" % (field, type(value).__name__),
            hint="set %s to a relative path inside the record root" % field,
        )
    if "\x00" in value:
        raise ConventionsError(
            "%s contains a NUL byte: %r" % (field, value),
            hint="remove control characters from %s in conventions.json" % field,
        )
    if (
        value.startswith("/")
        or value.startswith("\\")
        or _DRIVE_PREFIX_RE.match(value)
        or os.path.isabs(value)
        or os.path.splitdrive(value)[0]
    ):
        raise ConventionsError(
            "%s must be relative to the record root, not absolute: %r" % (field, value),
            hint="replace the absolute path in %s with a path relative to the record root"
            % field,
        )
    norm = value.replace("\\", "/")
    parts = [p for p in norm.split("/") if p]
    if ".." in parts:
        raise ConventionsError(
            "%s must not traverse outside the record root ('..'): %r" % (field, value),
            hint="remove '..' path segments from %s in conventions.json" % field,
        )
    if not allow_dot and (not parts or all(p == "." for p in parts)):
        raise ConventionsError(
            "%s must name a path under the record root: %r" % (field, value),
            hint="set %s to a relative file or directory path inside the record root"
            % field,
        )
    return value


def contain_path(
    root: str,
    rel: str,
    *,
    field: str = "path",
    allow_dot: bool = True,
    preserve_join: bool = False,
) -> str:
    """Resolve `rel` under `root` and refuse any lexical or symlink escape."""
    validate_rel_path(rel, field, allow_dot=allow_dot)
    real_root = os.path.realpath(root)
    joined = os.path.join(root, rel.replace("/", os.sep))
    real_target = os.path.realpath(joined)
    try:
        common = os.path.commonpath([real_root, real_target])
    except ValueError as exc:
        raise ConventionsError(
            "%s %r escapes record root %s" % (field, rel, real_root),
            hint="keep all declared paths and symlinks inside the record root",
        ) from exc
    if common != real_root:
        raise ConventionsError(
            "%s %r resolves outside record root %s" % (field, rel, real_root),
            hint="keep all declared paths and symlinks inside the record root",
        )
    return joined if preserve_join else real_target


def parse_count_where(table: str, where: str) -> tuple[str, tuple[str | int, ...]]:
    """Validate `table` and parse `where` into parameterized SQL.

    Only allowlisted schema tables, allowlisted column names, and simple
    `col='val'`, `col=123`, `col IS [NOT] NULL` predicates joined by `AND`
    are accepted.
    """
    if not isinstance(table, str) or table not in TABLE_COLUMNS:
        raise ConventionsError(
            "verify.count_checks references unknown table %r; expected one of: %s"
            % (table, ", ".join(SCHEMA_TABLES)),
            hint="use one of the seven schema tables in verify.count_checks",
        )
    if not isinstance(where, str) or not where.strip():
        raise ConventionsError(
            "verify.count_checks requires a non-empty WHERE predicate",
            hint=(
                "write column equality predicates joined by AND, "
                "e.g. \"arc='E01' AND kind='ruling'\""
            ),
        )
    cols = TABLE_COLUMNS[table]
    n = len(where)
    pos = 0
    clauses: list[str] = []
    params: list[str | int] = []

    def skip_ws() -> None:
        nonlocal pos
        while pos < n and where[pos].isspace():
            pos += 1

    while True:
        skip_ws()
        m_col = _IDENT_RE.match(where, pos)
        if not m_col:
            raise ConventionsError(
                "verify.count_checks has invalid WHERE clause %r (expected column at offset %d)"
                % (where, pos),
                hint=(
                    "only allowlisted column equality or IS [NOT] NULL "
                    "predicates joined by AND are permitted"
                ),
            )
        col = m_col.group(0)
        if col not in cols:
            raise ConventionsError(
                "verify.count_checks references unknown column %r on table %r"
                % (col, table),
                hint="use a valid column of table %r in verify.count_checks" % table,
            )
        pos = m_col.end()
        skip_ws()
        if pos < n and where[pos] == "=":
            pos += 1
            skip_ws()
            if pos < n and where[pos] == "'":
                pos += 1
                chars: list[str] = []
                closed = False
                while pos < n:
                    ch = where[pos]
                    if ch == "'":
                        if pos + 1 < n and where[pos + 1] == "'":
                            chars.append("'")
                            pos += 2
                        else:
                            pos += 1
                            closed = True
                            break
                    else:
                        chars.append(ch)
                        pos += 1
                if not closed:
                    raise ConventionsError(
                        "verify.count_checks has unterminated string literal in WHERE clause %r"
                        % (where,),
                        hint="close single-quoted string literals in verify.count_checks",
                    )
                clauses.append("%s = ?" % col)
                params.append("".join(chars))
            else:
                m_int = _INT_RE.match(where, pos)
                if not m_int:
                    raise ConventionsError(
                        "verify.count_checks expects a single-quoted string or "
                        "integer literal after '=' in %r" % (where,),
                        hint="quote string values with single quotes in verify.count_checks",
                    )
                clauses.append("%s = ?" % col)
                params.append(int(m_int.group(0)))
                pos = m_int.end()
        else:
            m_null = _IS_NULL_RE.match(where, pos)
            if not m_null:
                raise ConventionsError(
                    "verify.count_checks has disallowed operator in WHERE clause %r at offset %d"
                    % (where, pos),
                    hint="only '=', 'IS NULL', and 'IS NOT NULL' joined by AND are permitted",
                )
            clauses.append(
                "%s IS NOT NULL" % col if m_null.group(1) else "%s IS NULL" % col
            )
            pos = m_null.end()

        skip_ws()
        if pos >= n:
            break
        m_and = _AND_RE.match(where, pos)
        if not m_and:
            raise ConventionsError(
                "verify.count_checks has disallowed SQL syntax in WHERE clause %r at offset %d"
                % (where, pos),
                hint="only allowlisted column predicates joined by AND are permitted",
            )
        pos = m_and.end()

    return "SELECT COUNT(*) FROM %s WHERE %s" % (table, " AND ".join(clauses)), tuple(params)


def _dig(doc: Any, path: str) -> tuple[Any, bool]:
    cur = doc
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None, False
        cur = cur[part]
    return cur, True


class Conventions:
    """One repo's declaration, validated, with its patterns compiled once."""

    doc: dict[str, Any]
    source: str | None
    name: str
    db_rel: str
    db_env: str
    markers: tuple[str, ...]
    experiments_dir: str
    record_roots: list[str]
    record_top_files: list[str]
    law_files: list[str]
    prose_files: list[str]
    profile_files: list[str]
    experiments_table: str | None
    sweep_extra_files: list[str]
    sweep_extra_dirs: list[str]
    ruling_doc_re: re.Pattern[str]
    kickoff_doc_re: re.Pattern[str]
    ruling_arc: ArcRuleDict
    kickoff_arc: ArcRuleDict
    experiment_prefix_re: re.Pattern[str]
    experiment_file_re: re.Pattern[str]
    spec_file_fragments: list[str]
    report_file_fragment: str
    topical_ruling_files: list[tuple[str, str]]
    ruling_hdrs: list[re.Pattern[str]]
    addenda_hdrs: list[re.Pattern[str]]
    amendment_hdrs: list[re.Pattern[str]]
    handoff_hdrs: list[re.Pattern[str]]
    sub_ruling_re: re.Pattern[str]
    sub_closure_re: re.Pattern[str]
    verdicts: list[str]
    authority_re: re.Pattern[str]
    authority_named: str
    authority_default: str
    experiment_status: list[str]
    status_words: list[tuple[str, str]]
    artifact_kinds: dict[str, str]
    artifact_extensions: list[str]
    phenomenon_markers: list[tuple[str, str]]
    supersede_verbs: list[str]
    paid_for_by_re: re.Pattern[str] | None
    current_state_files: set[str]
    current_state_dirs: tuple[str, ...]
    historical_dirs: tuple[str, ...]
    bannered: str | None
    banner_re: re.Pattern[str]
    split_at_release: str | None
    current_state_extra: dict[str, str]
    historical_extra: dict[str, str]
    self_reference_exclude: tuple[str, ...]
    claim_families: list[ClaimFamily]
    count_checks: list[CountCheck]
    sequences: list[SequenceBound]
    handoff_coverage: HandoffCoverageDict | None
    experiment_coverage: ExperimentCoverageDict | None
    seeded: list[SeededEntry]

    def __init__(self, doc: Any, source: str | None = None) -> None:
        self.doc = doc
        self.source = source
        self._validate()
        active_field: list[str] = ["<root>"]
        try:
            self._compile(doc, active_field)
        except ConventionsError:
            raise
        except (re.error, TypeError, KeyError, IndexError, ValueError) as exc:
            where = " (%s)" % self.source if self.source else ""
            raise ConventionsError(
                "invalid conventions declaration at %s%s: %s"
                % (active_field[0], where, exc),
                hint="fix the invalid value for %s in conventions.json" % active_field[0],
            ) from exc

    def _compile(self, d: dict[str, Any], active_field: list[str]) -> None:
        active_field[0] = "repo.name"
        self.name = d["repo"]["name"]
        active_field[0] = "repo.db_rel"
        self.db_rel = validate_rel_path(d["repo"]["db_rel"], "repo.db_rel")
        active_field[0] = "repo.db_env"
        self.db_env = d["repo"]["db_env"]
        active_field[0] = "markers"
        self.markers = tuple(
            validate_rel_path(m, "markers") for m in d["markers"]
        )

        c = d["corpora"]
        active_field[0] = "corpora.experiments_dir"
        self.experiments_dir = validate_rel_path(
            c["experiments_dir"], "corpora.experiments_dir"
        )
        active_field[0] = "corpora.record_roots"
        self.record_roots = [
            validate_rel_path(p, "corpora.record_roots", allow_dot=True)
            for p in c["record_roots"]
        ]
        active_field[0] = "corpora.record_top_files"
        self.record_top_files = [
            validate_rel_path(p, "corpora.record_top_files")
            for p in c["record_top_files"]
        ]
        active_field[0] = "corpora.law_files"
        self.law_files = [
            validate_rel_path(p, "corpora.law_files")
            for p in c["law_files"]
        ]
        active_field[0] = "corpora.prose_files"
        self.prose_files = [
            validate_rel_path(p, "corpora.prose_files")
            for p in c["prose_files"]
        ]
        active_field[0] = "corpora.profile_files"
        self.profile_files = [
            validate_rel_path(p, "corpora.profile_files")
            for p in c["profile_files"]
        ]
        active_field[0] = "corpora.experiments_table"
        self.experiments_table = (
            validate_rel_path(c["experiments_table"], "corpora.experiments_table")
            if c["experiments_table"] else None
        )
        active_field[0] = "corpora.sweep_extra_files"
        self.sweep_extra_files = [
            validate_rel_path(p, "corpora.sweep_extra_files")
            for p in c["sweep_extra_files"]
        ]
        active_field[0] = "corpora.sweep_extra_dirs"
        self.sweep_extra_dirs = [
            validate_rel_path(p, "corpora.sweep_extra_dirs", allow_dot=True)
            for p in c["sweep_extra_dirs"]
        ]

        v = d["discovery"]
        active_field[0] = "discovery.ruling_doc"
        self.ruling_doc_re = re.compile(v["ruling_doc"])
        active_field[0] = "discovery.kickoff_doc"
        self.kickoff_doc_re = re.compile(v["kickoff_doc"])
        active_field[0] = "discovery.ruling_arc"
        self.ruling_arc = v["ruling_arc"]
        active_field[0] = "discovery.kickoff_arc"
        self.kickoff_arc = v["kickoff_arc"]
        active_field[0] = "discovery.experiment_prefix"
        self.experiment_prefix_re = re.compile(v["experiment_prefix"])
        active_field[0] = "discovery.experiment_file"
        self.experiment_file_re = re.compile(v["experiment_file"])
        active_field[0] = "discovery.spec_file_fragments"
        self.spec_file_fragments = list(v["spec_file_fragments"])
        for frag in self.spec_file_fragments:
            re.compile(frag)
        active_field[0] = "discovery.report_file_fragment"
        self.report_file_fragment = v["report_file_fragment"]
        active_field[0] = "discovery.topical_ruling_files"
        self.topical_ruling_files = []
        for entry in v["topical_ruling_files"]:
            arc_name, rel_path = entry
            self.topical_ruling_files.append(
                (arc_name, validate_rel_path(rel_path, "discovery.topical_ruling_files"))
            )

        h = d["headers"]
        # ⚑ A LIST, not a pattern (S02 step-2 ruling, answer 3). A shared tool
        # that hard-codes one ruling-header form breaks on the third repo as
        # surely as on the second, and the convention is plural in practice:
        # armature's early ruling documents write `## N. RULING -` and its
        # closing ones write `## Ruling N`.
        active_field[0] = "headers.ruling"
        self.ruling_hdrs = [re.compile(p) for p in h["ruling"]]
        active_field[0] = "headers.addenda"
        self.addenda_hdrs = [re.compile(p) for p in h["addenda"]]
        active_field[0] = "headers.amendment"
        self.amendment_hdrs = [re.compile(p) for p in h["amendment"]]
        active_field[0] = "headers.handoff"
        self.handoff_hdrs = [re.compile(p) for p in h["handoff"]]
        active_field[0] = "headers.sub_ruling"
        self.sub_ruling_re = re.compile(h["sub_ruling"])
        active_field[0] = "headers.sub_closure"
        self.sub_closure_re = re.compile(h["sub_closure"])

        b = d["vocabularies"]
        active_field[0] = "vocabularies.verdicts"
        self.verdicts = list(b["verdicts"])
        active_field[0] = "vocabularies.authority"
        self.authority_re = re.compile(b["authority"]["pattern"])
        self.authority_named = b["authority"]["named"]
        self.authority_default = b["authority"]["default"]
        active_field[0] = "vocabularies.experiment_status"
        self.experiment_status = list(b["experiment_status"])
        active_field[0] = "vocabularies.status_words"
        self.status_words = []
        for entry in b["status_words"]:
            sname, spat = entry
            re.compile(spat)
            self.status_words.append((sname, spat))
        active_field[0] = "vocabularies.artifact_kinds"
        self.artifact_kinds = dict(b["artifact_kinds"])
        active_field[0] = "vocabularies.artifact_extensions"
        self.artifact_extensions = list(b["artifact_extensions"])
        active_field[0] = "vocabularies.phenomenon_markers"
        self.phenomenon_markers = []
        for entry in b["phenomenon_markers"]:
            mname, mpat = entry
            re.compile(mpat)
            self.phenomenon_markers.append((mname, mpat))
        active_field[0] = "vocabularies.supersede_verbs"
        self.supersede_verbs = list(b["supersede_verbs"])

        active_field[0] = "laws.paid_for_by"
        self.paid_for_by_re = (
            re.compile(d["laws"]["paid_for_by"]) if d["laws"]["paid_for_by"] else None
        )

        s = d["sweep"]
        active_field[0] = "sweep.current_state_files"
        self.current_state_files = set(s["current_state_files"])
        active_field[0] = "sweep.current_state_dirs"
        self.current_state_dirs = tuple(s["current_state_dirs"])
        active_field[0] = "sweep.historical_dirs"
        self.historical_dirs = tuple(s["historical_dirs"])
        active_field[0] = "sweep.bannered"
        self.bannered = (
            validate_rel_path(s["bannered"], "sweep.bannered") if s["bannered"] else None
        )
        active_field[0] = "sweep.banner"
        self.banner_re = re.compile(s["banner"])
        active_field[0] = "sweep.split_at_release"
        self.split_at_release = (
            validate_rel_path(s["split_at_release"], "sweep.split_at_release")
            if s["split_at_release"] else None
        )
        active_field[0] = "sweep.current_state_extra"
        self.current_state_extra = dict(s["current_state_extra"])
        active_field[0] = "sweep.historical_extra"
        self.historical_extra = dict(s["historical_extra"])
        active_field[0] = "sweep.self_reference_exclude"
        self.self_reference_exclude = tuple(s["self_reference_exclude"])
        active_field[0] = "sweep.claim_families"
        self.claim_families = [
            (f["label"], f["kind"], f["unit"], re.compile(f["pattern"]))
            for f in s["claim_families"]
        ]

        y = d["verify"]
        active_field[0] = "verify.count_checks"
        self.count_checks = []
        for entry in y["count_checks"]:
            cname, crel, cpat, ctable, cwhere = entry
            validate_rel_path(crel, "verify.count_checks")
            re.compile(cpat)
            parse_count_where(ctable, cwhere)
            self.count_checks.append((cname, crel, cpat, ctable, cwhere))
        active_field[0] = "verify.sequences"
        self.sequences = [
            (arc, kind, int(lo), int(hi)) for arc, kind, lo, hi in y["sequences"]
        ]
        active_field[0] = "verify.handoff_coverage"
        self.handoff_coverage = y["handoff_coverage"] or None
        active_field[0] = "verify.experiment_coverage"
        self.experiment_coverage = y["experiment_coverage"] or None
        # ⚑ THE SHAPE IS PRESERVED, NOT NORMALISED. A seeded row is
        # (question, phrase, target) where `target` is a BARE (file, anchor)
        # tuple for the ordinary one-target case and a LIST of them where a
        # question legitimately has several. Callers unpack the bare form
        # directly - `_, _, (want_file, want_anchor) = SEEDED[0]` - so wrapping
        # every target in a list to make one loop tidier is a change to a public
        # surface, and it broke three tests that had bound to the original shape
        # before this comment was written. Normalising happens where the loop
        # is, not here.
        active_field[0] = "verify.seeded"
        self.seeded = []
        for r in y["seeded"]:
            tgt = r[2]
            multi = bool(tgt) and isinstance(tgt[0], (list, tuple))
            if multi:
                pairs: list[tuple[str, str | None]] = []
                for t in tgt:
                    if len(t) != 2:
                        raise ConventionsError(
                            "a seeded target is (file, anchor); got %r in row %r"
                            % (tuple(t), r[0]),
                            hint=(
                                "each verify.seeded target must be a "
                                "2-element [file, anchor] pair"
                            ),
                        )
                    pairs.append((validate_rel_path(t[0], "verify.seeded"), t[1]))
                value: SeededTarget = pairs
            else:
                pair = tuple(tgt)
                if len(pair) != 2:
                    raise ConventionsError(
                        "a seeded target is (file, anchor); got %r in row %r"
                        % (pair, r[0]),
                        hint="each verify.seeded target must be a 2-element [file, anchor] pair",
                    )
                value = (validate_rel_path(pair[0], "verify.seeded"), pair[1])
            self.seeded.append((r[0], r[1], value))

    # -- validation ---------------------------------------------------------

    def _validate(self) -> None:
        d = self.doc
        if not isinstance(d, dict):
            raise ConventionsError(
                "a conventions declaration is a JSON object; got %s"
                % type(d).__name__,
                hint="a conventions file must be a JSON object matching schema %r"
                % CONVENTIONS_SCHEMA,
            )
        got = d.get("schema")
        if got != CONVENTIONS_SCHEMA:
            raise ConventionsError(
                "conventions schema is %r, this tool reads %r%s"
                % (got, CONVENTIONS_SCHEMA,
                   " (%s)" % self.source if self.source else ""),
                hint='set "schema": %r in the repo\'s conventions.json'
                % CONVENTIONS_SCHEMA,
            )
        missing: list[str] = []
        empty: list[str] = []
        for path in REQUIRED_FIELDS:
            val, present = _dig(d, path)
            if not present:
                missing.append(path)
            elif val in ((), [], {}, "", None) and path not in MAY_BE_EMPTY:
                empty.append(path)
        if missing:
            raise ConventionsError(
                "the declaration is incomplete - %d field(s) not declared: %s. "
                "Conventions are a FULL declaration: there is no default for a "
                "field you did not state, because the default would be another "
                "repo's history." % (len(missing), ", ".join(sorted(missing))))
        if not d["headers"]["ruling"]:
            raise ConventionsError(
                "headers.ruling is empty - a record with no ruling-header form "
                "declared can carry no rulings, which is a declaration error "
                "rather than an empty table",
                hint="declare at least one ruling header regex in headers.ruling",
            )
        if empty:
            raise ConventionsError(
                "declared but empty, and these may not be empty: %s"
                % ", ".join(sorted(empty)),
                hint="provide non-empty values for the named field(s) in conventions.json",
            )

    # -- the derivations that used to be inline -----------------------------

    def arc_of_ruling_doc(self, filename: str) -> str:
        """The arc label - IDENTITY, part of the rulings primary key.

        ⚑ Stem-derived, and that is load-bearing rather than stylistic (S02
        step-3 ruling, Ruling 3). Measured before it was ruled: keyed on the
        E-number alone, facet's `E10-ruling.md` (rulings 1-12) and
        `E10-offsurface-ruling.md` (rulings 1-7) both become arc `E10` and
        collide on SEVEN primary keys, and build() raises IntegrityError. The
        grouping that made the prefix attractive is served by `experiment`
        below, which costs nothing because it is not part of any key.
        """
        rule = self.ruling_arc
        if "strip_from" in rule:
            return re.split(r"-?" + rule["strip_from"], filename,
                            maxsplit=1)[0].rstrip("-")
        if rule.get("leading"):
            return filename.split("-", 1)[0]
        raise ConventionsError(
            "discovery.ruling_arc declares no known rule: %r" % (rule,),
            hint='set discovery.ruling_arc to {"strip_from": "..."} or {"leading": true}',
        )

    def arc_of_kickoff_doc(self, filename: str) -> str:
        """Deliberately a DIFFERENT rule from the ruling one, and declared as
        such rather than hidden in a function body.

        Stripping from the keyword here would yield `E04-executor` and
        `E15-context-index` - labels the handoffs table has never used, which
        would break every existing anchor. The asymmetry is real; making it two
        declared fields is what stops it being a surprise.
        """
        rule = self.kickoff_arc
        if rule.get("leading"):
            return filename.split("-", 1)[0]
        if "strip_from" in rule:
            return re.split(r"-?" + rule["strip_from"], filename,
                            maxsplit=1)[0].rstrip("-")
        raise ConventionsError(
            "discovery.kickoff_arc declares no known rule: %r" % (rule,),
            hint='set discovery.kickoff_arc to {"strip_from": "..."} or {"leading": true}',
        )

    def experiment_of(self, filename: str) -> str | None:
        """The GROUPING key - the `E\\d\\d` prefix, a non-key column.

        None when the filename carries no prefix, which is reported rather than
        guessed at.
        """
        m = self.experiment_prefix_re.match(filename)
        return m.group(1) if m else None


def load(path: str) -> Conventions:
    """Read and validate one repo's declaration."""
    if not os.path.exists(path):
        raise ConventionsError(
            "no conventions declaration at %s. A record repo declares what its "
            "documents mean; this tool supplies no default for that." % path,
            hint="create %s with the repo's conventions declaration" % path,
        )
    with io.open(path, encoding="utf-8") as fh:
        try:
            doc = json.load(fh)
        except ValueError as exc:
            raise ConventionsError(
                "%s is not readable JSON: %s" % (path, exc),
                hint="fix the JSON syntax error in %s" % path,
            ) from exc
    return Conventions(doc, source=path)
