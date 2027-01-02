"""The parsers. One per convention, all of them reading a declaration.

THIS FILE NEVER WRITES TO A RECORD. It parses by the record's own declared
conventions and reports what it could not parse. A builder that "fixes" a source
document while parsing it has failed - malformed-by-convention text is a report
item, never an edit.

WHAT CHANGED IN THE EXTRACTION, and why each change is here rather than in a
caller:

  * every value that was a fact about one repo is read from `self.conv`;
  * a DECLARED corpus that is absent is SKIPPED AND REPORTED, never raised on
    (S02 step-2 ruling, answer 5) - three parsers used to raise
    FileNotFoundError on a file list belonging to a different repo, which is how
    the extraction found out the lists were repo-specific in the first place;
  * an UNDECLARED corpus that exists is reported too, because only reporting
    both directions makes the declaration auditable;
  * ruling headers are a LIST of patterns, since the convention is plural in
    practice;
  * `experiment` is derived beside `arc` - grouping beside identity;
  * every vocabulary counts what it did not recognise.
"""
from __future__ import annotations

import io
import json
import os
import re
from bisect import bisect_right
from contextlib import contextmanager
from typing import Any, Iterable, Iterator, NotRequired, Sequence, TypedDict

from . import text as T
from .conventions import Conventions, ConventionsError, contain_path
from .mechanism import DEFAULT, Mechanism
from .vocab import (
    PROBE_ARTIFACT,
    PROBE_PHENOMENON,
    PROBE_RULING_HEADER,
    PROBE_VERDICT,
    VocabReport,
)


class RulingRow(TypedDict):
    arc: str
    experiment: str | None
    number: str
    parent: str | None
    kind: str
    date: str | None
    holding: str
    body: str
    file: str
    anchor: str
    locator: str
    line: int
    sort_num: int
    sort_letter: str
    supersedes: NotRequired[str | None]
    superseded_by: NotRequired[str | None]


class LawRow(TypedDict):
    statement: str
    kind: str
    section: str
    paid_for_by: str | None
    body: str
    file: str
    anchor: str
    locator: str
    line: int


class ExperimentRow(TypedDict):
    id: str
    question: str | None
    status: str
    verdict: str | None
    spec_file: str | None
    report_file: str | None
    body: str
    file: str
    anchor: str
    locator: str
    line: int


class HandoffRow(TypedDict):
    arc: str
    experiment: str | None
    number: int
    date: str | None
    outcome: str
    commits: str | None
    superseded: int
    body: str
    file: str
    anchor: str
    locator: str
    line: int


class ArtifactRow(TypedDict):
    path: str
    kind: str
    status: str | None
    mentions: int
    provenance_ruling: str | None
    body: str
    file: str
    anchor: str
    locator: str
    line: int


class PhenomenonRow(TypedDict):
    name: str
    marker: str
    statement: str
    instances: str
    body: str
    file: str
    anchor: str
    locator: str
    line: int


class DecisionRow(TypedDict):
    subject: str
    tool: str
    key: str
    value: str
    status: str
    ruling: str | None
    why: str | None
    body: str
    file: str
    anchor: str
    locator: str
    line: int


class ProseRow(TypedDict):
    title: str
    body: str
    file: str
    anchor: str
    locator: str
    line: int


_EXP_ROW_RE: re.Pattern[str] = re.compile(
    r"^\| \[?(E\d\d)\]?(?:\([^)]*\))? \| (.*?) \| (.*?) \|\s*$"
)
_DASH_PREFIX_RE: re.Pattern[str] = re.compile(r"^\s*" + T.DASH + r"\s*")
_PAREN_DASH_PREFIX_RE: re.Pattern[str] = re.compile(
    r"^\(([^)]*)\)\s*" + T.DASH + r"\s*"
)
_SUB_CLOSURE_PREFIX_RE: re.Pattern[str] = re.compile(r"^\d+[a-z]-[A-Z-]+\s*:?\s*")
_SUB_RULING_PREFIX_RE: re.Pattern[str] = re.compile(
    r"^\d+[a-z]\s*" + T.DASH + r"\s*"
)
_E_TOKEN_RE: re.Pattern[str] = re.compile(r"\bE\d\d\b")
_PROBE_VERDICT_RE: re.Pattern[str] = re.compile(PROBE_VERDICT)
_PROBE_PHENOMENON_RE: re.Pattern[str] = re.compile(PROBE_PHENOMENON)
_JSON_KEY_RE: re.Pattern[str] = re.compile(r'"((?:[^"\\]|\\.)*)"\s*:')
_UNSET: object = object()


class Record:
    """One record repo: its root, its declaration, its tuning, its findings."""

    CLASS_LABEL: re.Pattern[str] = re.compile(
        r"^([A-Z][A-Z0-9 /_-]{3,44})(?=[:,.(—-]|\s+-\s)"
    )

    def __init__(
        self,
        root: str,
        conventions: Conventions,
        mechanism: Mechanism | None = None,
    ) -> None:
        self.root: str = root
        self.conv: Conventions = conventions
        self.mech: Mechanism = mechanism or DEFAULT
        self.vocab: VocabReport = VocabReport()
        self.corpus_findings: list[tuple[str, str, str]] = []
        self.skipped_crossrefs: list[tuple[str, int, str]] = []
        self.artifact_re: re.Pattern[str] = T.artifact_pattern(
            self.conv.artifact_extensions
        )
        self.supersede_re, self.supersede_title_re = T.supersede_patterns(
            self.conv.supersede_verbs
        )
        self._verdict_res: list[tuple[str, re.Pattern[str]]] = [
            (w, re.compile(r"\b%s\b" % re.escape(w))) for w in self.conv.verdicts
        ]
        self._verdicts_set: frozenset[str] = frozenset(self.conv.verdicts)
        self._status_word_res: list[tuple[str, re.Pattern[str]]] = [
            (name, re.compile(pat)) for name, pat in self.conv.status_words
        ]
        self._phenomenon_marker_res: list[tuple[str, re.Pattern[str]]] = [
            (name, re.compile(pat)) for name, pat in self.conv.phenomenon_markers
        ]
        self._spec_fragment_res: list[re.Pattern[str]] = [
            re.compile(frag) for frag in self.conv.spec_file_fragments
        ]
        self._sources: dict[str, str] | None = None
        self._raw_sources: dict[str, bytes] | None = None
        self._real_root: str | None = None
        self._contained_paths: dict[str, str] | None = None
        self._record_markdown_cache: list[str] | None = None
        self._experiment_dir_cache: list[str] | None = None

    # -- reading ------------------------------------------------------------

    def _get_real_root(self) -> str:
        if self._real_root is None:
            self._real_root = os.path.realpath(self.root)
        return self._real_root

    def path(self, rel: str) -> str:
        if self._contained_paths is not None:
            cached = self._contained_paths.get(rel)
            if cached is not None:
                return cached
        resolved = contain_path(
            self.root,
            rel,
            preserve_join=True,
            real_root=self._get_real_root(),
        )
        if self._contained_paths is not None:
            self._contained_paths[rel] = resolved
        return resolved

    def exists(self, rel: str) -> bool:
        return os.path.exists(self.path(rel))

    @contextmanager
    def snapshot_reads(self) -> Iterator[None]:
        """Share text, raw bytes, and contained paths across parsers, never across builds."""
        if self._sources is not None:
            yield
            return
        self._sources = {}
        self._raw_sources = {}
        self._contained_paths = {}
        self._record_markdown_cache = None
        self._experiment_dir_cache = None
        try:
            yield
        finally:
            self._sources = None
            self._raw_sources = None
            self._contained_paths = None
            self._record_markdown_cache = None
            self._experiment_dir_cache = None

    def read_bytes(self, rel: str) -> bytes:
        if self._raw_sources is not None and rel in self._raw_sources:
            return self._raw_sources[rel]
        with io.open(self.path(rel), "rb") as fh:
            raw = fh.read()
        if self._raw_sources is not None:
            self._raw_sources[rel] = raw
        return raw

    def read(self, rel: str) -> str:
        if self._sources is not None and rel in self._sources:
            return self._sources[rel]
        if self._raw_sources is not None:
            raw = self.read_bytes(rel)
            text = raw.decode("utf-8").replace("\r\n", "\n")
        else:
            with io.open(self.path(rel), encoding="utf-8") as fh:
                text = fh.read().replace("\r\n", "\n")
        if self._sources is not None:
            self._sources[rel] = text
        return text

    def lines_of(self, rel: str) -> list[str]:
        return self.read(rel).split("\n")

    def declared_files(self, rels: Sequence[str], what: str) -> list[str]:
        """Declared paths that exist. Absent ones become findings, not raises."""
        out: list[str] = []
        for rel in rels:
            if self.exists(rel):
                out.append(rel)
            else:
                self.corpus_findings.append(
                    ("declared-but-absent", what, rel))
        return out

    # -- discovery ----------------------------------------------------------

    def _experiment_dir_files(self) -> list[str]:
        if self._experiment_dir_cache is not None:
            return list(self._experiment_dir_cache)
        d = self.path(self.conv.experiments_dir)
        if not os.path.isdir(d):
            self.corpus_findings.append(
                ("declared-but-absent", "corpora.experiments_dir",
                 self.conv.experiments_dir))
            return []
        entries = sorted(os.listdir(d))
        real_root = self._get_real_root()
        for fn in entries:
            rel = self.conv.experiments_dir + "/" + fn
            full = os.path.join(d, fn)
            if os.path.islink(full):
                contain_path(
                    self.root,
                    rel,
                    field="corpora.experiments_dir",
                    real_root=real_root,
                )
            elif self._contained_paths is not None:
                self._contained_paths[rel] = full
        if self._sources is not None:
            self._experiment_dir_cache = list(entries)
        return entries

    def ruling_documents(self) -> list[tuple[str, str | None, str]]:
        """(arc, experiment, path) for every ruling document, sorted.

        ⚑ `arc` is IDENTITY and stays stem-derived; `experiment` is GROUPING and
        is the `E\\d\\d` prefix. Measured before this was settled: keyed on the
        prefix alone, two of facet's ruling documents merge and collide on seven
        primary keys. The schema carries both rather than picking one.
        """
        out: list[tuple[str, str | None, str]] = []
        for fn in self._experiment_dir_files():
            if not self.conv.ruling_doc_re.match(fn):
                continue
            out.append((self.conv.arc_of_ruling_doc(fn),
                        self.conv.experiment_of(fn),
                        self.conv.experiments_dir + "/" + fn))
        return out

    def handoff_documents(self) -> list[tuple[str, str | None, str]]:
        """(arc, experiment, path) for every kickoff document, sorted."""
        out: list[tuple[str, str | None, str]] = []
        for fn in self._experiment_dir_files():
            if not self.conv.kickoff_doc_re.match(fn):
                continue
            out.append((self.conv.arc_of_kickoff_doc(fn),
                        self.conv.experiment_of(fn),
                        self.conv.experiments_dir + "/" + fn))
        return out

    def assert_no_undiscovered_handoffs(
        self,
        discovered: Sequence[tuple[str, str | None, str]],
    ) -> None:
        """THE INVERSE GUARD: a parsed handoff row in an UNDISCOVERED file fails.

        A discovery rule that only reports what it found cannot report what it
        missed. This asks the opposite question - does any file in the record
        carry a handoff header the glob did not reach. It RAISES rather than
        asserts: a gate deleted by `python -O` is not a gate.
        """
        known = {rel for _, _, rel in discovered}
        stray: list[str] = []
        for fn in self._experiment_dir_files():
            rel = self.conv.experiments_dir + "/" + fn
            if not fn.endswith(".md") or rel in known:
                continue
            for ln in self.lines_of(rel):
                if any(h.match(ln) for h in self.conv.handoff_hdrs):
                    stray.append("%s :: %s" % (rel, ln.rstrip()[:70]))
                    break
        if stray:
            raise AssertionError(
                "ANDON: %d file(s) carry a session-handoff header that the "
                "kickoff glob (%s) does not reach, so their dispatches would be "
                "invisible to the handoffs table and to verify's counts:\n  %s"
                % (len(stray), self.conv.kickoff_doc_re.pattern,
                   "\n  ".join(stray)))

    def _walk_markdown(self, base: str, field: str) -> list[str]:
        out: list[str] = []
        real_root = self._get_real_root()
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames.sort()
            for dn in dirnames:
                dp = os.path.join(dirpath, dn)
                if os.path.islink(dp):
                    drel = os.path.relpath(dp, self.root).replace("\\", "/")
                    contain_path(self.root, drel, field=field, real_root=real_root)
            for fn in sorted(filenames):
                if fn.endswith(".md"):
                    p = os.path.join(dirpath, fn)
                    rel = os.path.relpath(p, self.root).replace("\\", "/")
                    if os.path.islink(p):
                        contain_path(self.root, rel, field=field, real_root=real_root)
                    elif self._contained_paths is not None:
                        self._contained_paths[rel] = p
                    out.append(rel)
        return out

    def record_markdown(self) -> list[str]:
        """Every markdown file of the record, by a sorted walk."""
        if self._record_markdown_cache is not None:
            return list(self._record_markdown_cache)
        out: list[str] = []
        for rel in self.conv.record_top_files:
            if self.exists(rel):
                out.append(rel)
            else:
                self.corpus_findings.append(
                    ("declared-but-absent", "corpora.record_top_files", rel))
        for root in self.conv.record_roots:
            base = self.path(root)
            if not os.path.isdir(base):
                self.corpus_findings.append(
                    ("declared-but-absent", "corpora.record_roots", root))
                continue
            out.extend(self._walk_markdown(base, "corpora.record_roots"))
        result = sorted(set(out))
        if self._sources is not None:
            self._record_markdown_cache = list(result)
        return result

    def sweep_markdown(self) -> list[str]:
        """Every markdown file the claims sweep reads. A superset of the above."""
        out = list(self.record_markdown())
        for rel in self.conv.sweep_extra_files:
            if self.exists(rel):
                out.append(rel)
        for root in self.conv.sweep_extra_dirs:
            base = self.path(root)
            if not os.path.isdir(base):
                continue
            out.extend(self._walk_markdown(base, "corpora.sweep_extra_dirs"))
        return sorted(set(out))

    # -- rulings ------------------------------------------------------------

    def _header_blocks(
        self,
        ls: Sequence[str],
        patterns: Sequence[re.Pattern[str]],
    ) -> Iterator[tuple[re.Match[str], int, list[str]]]:
        """(match, line_no, body) for every header any pattern matches.

        Patterns are a LIST. Hits from all of them are merged and sorted by line,
        so a record whose ruling documents drifted into two header forms indexes
        both. Every pattern's contract is the same: group(1) is the number,
        group(2) is the tail.
        """
        hits: list[tuple[int, re.Match[str]]] = []
        for i, ln in enumerate(ls):
            for pat in patterns:
                m = pat.match(ln)
                if m:
                    hits.append((i, m))
                    break
        for k, (i, m) in enumerate(hits):
            end = hits[k + 1][0] if k + 1 < len(hits) else len(ls)
            for j in range(i + 1, end):
                if ls[j].startswith("## "):
                    end = j
                    break
            yield m, i, list(ls[i + 1:end])

    def _count_header_vocab(
        self,
        rel: str,
        ls: Sequence[str],
        patterns: Sequence[re.Pattern[str]],
    ) -> None:
        """Headings that LOOK numbered but no declared pattern reads.

        ⚑ This is the counter that would have caught a second record's
        `## N. RULING -` documents on their first build instead of leaving three
        of them silently at zero rows.
        """
        v = self.vocab.get("ruling headers", PROBE_RULING_HEADER)
        for i, ln in enumerate(ls):
            if not v.in_population(ln):
                continue
            if any(p.match(ln) for p in patterns):
                v.hit()
            else:
                v.miss(ln.strip()[:56], "%s:%d" % (rel, i + 1))

    def parse_rulings(self) -> list[RulingRow]:
        rows: list[RulingRow] = []
        for arc, experiment, rel in self.ruling_documents():
            ls = self.lines_of(rel)
            self._count_header_vocab(rel, ls, self.conv.ruling_hdrs)
            rows.extend(self._parse_numbered(arc, experiment, rel, ls,
                                             self.conv.ruling_hdrs,
                                             "ruling", "Ruling"))
            if self.conv.addenda_hdrs:
                rows.extend(self._parse_numbered(arc, experiment, rel, ls,
                                                 self.conv.addenda_hdrs,
                                                 "addendum",
                                                 "Post-ingest addenda"))
            if self.conv.amendment_hdrs:
                rows.extend(self._parse_amendments(arc, experiment, rel, ls))
        rows.sort(key=lambda r: (r["arc"], r["sort_num"], r["sort_letter"],
                                 r["kind"]))
        return rows

    def _parse_numbered(
        self,
        arc: str,
        experiment: str | None,
        rel: str,
        ls: Sequence[str],
        patterns: Sequence[re.Pattern[str]],
        kind: str,
        label: str,
    ) -> list[RulingRow]:
        out: list[RulingRow] = []
        for m, i, body in self._header_blocks(ls, patterns):
            num = m.group(1) or "1"     # a first addendum may carry no digit
            tail = m.group(2)
            title = _DASH_PREFIX_RE.sub("", tail).strip()
            title = _PAREN_DASH_PREFIX_RE.sub("", title).strip()
            anchor = "%s %s" % (label, num)
            subs = self._parse_subs(arc, experiment, rel, num, kind, body,
                                    i + 1, T.find_date(m.group(0)))
            # a parent must NOT re-index its sub-rulings' prose: every sub is its
            # own row, so including their text makes the parent compete with its
            # own children and dilutes bm25's length normalisation for both.
            own = _minus_sub_paragraphs(body, i + 1, subs)
            out.append({
                "arc": arc,
                "experiment": experiment,
                "number": num,
                "parent": None,
                "kind": kind,
                "date": T.find_date(m.group(0)) or T.find_date("\n".join(body[:6])),
                "holding": (
                    T.one_line(T.strip_md(title), self.mech.ONE_LINE_LIMIT)
                    or T.one_line(T.strip_md(tail), self.mech.ONE_LINE_LIMIT)
                ),
                "body": T.strip_md(own),
                "file": rel,
                "anchor": anchor,
                "locator": ls[i].rstrip(),
                "line": i + 1,
                "sort_num": int(num),
                "sort_letter": "",
            })
            out.extend(subs)
        return out

    def _parse_subs(
        self,
        arc: str,
        experiment: str | None,
        rel: str,
        parent_num: str,
        parent_kind: str,
        body: Sequence[str],
        body_start: int,
        parent_date: str | None,
    ) -> list[RulingRow]:
        out: list[RulingRow] = []
        for start, par in T.paragraphs(body, body_start):
            first = par[0]
            m = self.conv.sub_ruling_re.match(first)
            closure = None if m else self.conv.sub_closure_re.match(first)
            if m is not None:
                g = m
            elif closure is not None:
                g = closure
            else:
                continue
            num, letter = g.group(1), g.group(2)
            if num != parent_num:
                # a lettered marker numbered for a DIFFERENT ruling is a
                # cross-reference opening a paragraph, not this ruling's own sub.
                self.skipped_crossrefs.append((rel, start + 1, first[:70]))
                continue
            title, _rest = T.bold_lead_title(par)
            if title is None:
                continue
            matched_prefix = g.group(0).lstrip("*")
            if closure:
                suffix = "-" + g.group(3)
                number = num + letter + suffix
                anchor = "Ruling %s%s%s" % (num, letter, suffix)
                locator = g.group(0)
                kind = "sub-%s-closure" % parent_kind
                if title.startswith(matched_prefix):
                    title = title[len(matched_prefix):].lstrip(" :")
                else:
                    title = _SUB_CLOSURE_PREFIX_RE.sub("", title)
            else:
                number = num + letter
                anchor = "Ruling %s%s" % (num, letter)
                locator = g.group(0)
                kind = "sub-" + parent_kind
                if title.startswith(matched_prefix):
                    title = title[len(matched_prefix):].lstrip()
                else:
                    title = _SUB_RULING_PREFIX_RE.sub("", title)
            out.append({
                "arc": arc,
                "experiment": experiment,
                "number": number,
                "parent": num,
                "kind": kind,
                "date": (T.find_date(g.group(0)) or T.find_date(title)
                         or parent_date),
                "holding": T.one_line(T.strip_md(title), self.mech.ONE_LINE_LIMIT),
                "body": T.strip_md("\n".join(par)),
                "file": rel,
                "anchor": anchor,
                "locator": locator,
                "line": start + 1,
                "sort_num": int(num),
                "sort_letter": letter,
            })
        return out

    def _parse_amendments(
        self,
        arc: str,
        experiment: str | None,
        rel: str,
        ls: Sequence[str],
    ) -> list[RulingRow]:
        out: list[RulingRow] = []
        for m, i, body in self._header_blocks(ls, self.conv.amendment_hdrs):
            num = m.group(1)
            tail = m.group(2)
            author = tail.split(")")[0]
            title = tail.split(")", 1)[1] if ")" in tail else tail
            title = _DASH_PREFIX_RE.sub("", title).strip()
            out.append({
                "arc": arc,
                "experiment": experiment,
                "number": "A" + num,
                "parent": None,
                "kind": "amendment",
                "date": T.find_date(author),
                "holding": T.one_line(T.strip_md(title), self.mech.ONE_LINE_LIMIT),
                "body": T.strip_md("\n".join(body)),
                "file": rel,
                "anchor": "Amendment %s" % num,
                "locator": "Amendment %s (" % num,
                "line": i + 1,
                "sort_num": int(num),
                "sort_letter": "",
            })
        return out

    def classify(self, holding: str) -> tuple[str | None, str]:
        """(verdict, authority) from the record's own capitalised marks.

        THE CAPITALS ARE THE CONVENTION AND MUST NOT BE NORMALISED AWAY. A
        verdict is what a ruling DOES and the record shouts it; the same word in
        lower case is an adjective describing an artifact. An earlier version
        upper-cased the holding first and so marked three rulings ACCEPTED that
        accept nothing. Match case-sensitively.
        """
        v = self.vocab.get("verdicts", PROBE_VERDICT)
        verdict: str | None = None
        for w, pat in self._verdict_res:
            if pat.search(holding):
                verdict = w
                break
        if v.in_population(holding):
            if verdict:
                v.hit()
            else:
                # the shouted verb this holding announces that no declared
                # verdict claims - named, so the reader can decide whether the
                # vocabulary is short or the sentence is not a verdict
                shouted = sorted(set(_PROBE_VERDICT_RE.findall(holding)))
                for tok in shouted[:2]:
                    v.miss(tok, holding[:48])
        authority = (self.conv.authority_named
                     if self.authority_hit(holding) else self.conv.authority_default)
        return verdict, authority

    def authority_hit(self, holding: str) -> bool:
        return bool(self.conv.authority_re.search(holding))

    def link_supersessions(self, rulings: list[RulingRow]) -> None:
        """Populate supersedes / superseded_by from EXPLICIT verbs only.

        A lower bound by construction: a record also corrects by narrative, which
        no pattern reads without guessing. The report states the coverage rather
        than implying completeness.

        Keyed by `(arc, kind, number)` — matching the `rulings` primary key — so
        ruling vs addendum number collisions never corrupt links and cross-kind
        supersessions (e.g. an addendum superseding a same-numbered ruling) are
        preserved.
        """
        by_key: dict[tuple[str, str, str], RulingRow] = {}
        supersedes_map: dict[tuple[str, str, str], list[str]] = {}
        superseded_by_map: dict[tuple[str, str, str], list[str]] = {}
        for r in rulings:
            key = (r["arc"], r["kind"], r["number"])
            by_key[key] = r
            supersedes_map[key] = []
            superseded_by_map[key] = []

        def resolve_target(
            arc: str,
            raw_num: str,
            obj_hint: str | None = None,
        ) -> tuple[str, str, str] | None:
            candidates: list[tuple[str, str, str]] = []
            if obj_hint == "Amendment" or raw_num.startswith("A"):
                anum = raw_num if raw_num.startswith("A") else "A" + raw_num
                candidates.append((arc, "amendment", anum))
                candidates.append((arc, "amendment", raw_num))
            elif raw_num[-1:].isalpha():
                candidates.append((arc, "sub-ruling", raw_num))
                candidates.append((arc, "sub-addendum", raw_num))
            else:
                candidates.append((arc, "ruling", raw_num))
                candidates.append((arc, "addendum", raw_num))
            for cand in candidates:
                if cand in by_key:
                    return cand
            return None

        for r in rulings:
            key = (r["arc"], r["kind"], r["number"])
            own_body = re.split(
                r"(?:>\s*)*(?:###\s+)?Amendment\s+\d+\s*\(",
                r["body"],
                maxsplit=1,
            )[0]
            hay = r["holding"] + " \n " + own_body[:self.mech.SUPERSEDE_BODY_SCAN]
            resolved: set[tuple[str, str, str]] = set()
            for m in self.supersede_re.finditer(hay):
                hint = "Amendment" if m.group(0).startswith("Amendment") else "Ruling"
                tgt = resolve_target(r["arc"], m.group(1), obj_hint=hint)
                if tgt is not None:
                    resolved.add(tgt)
            for raw_t in self.supersede_title_re.findall(r["holding"]):
                tgt = resolve_target(r["arc"], raw_t)
                if tgt is not None:
                    resolved.add(tgt)
            for tgt_key in sorted(resolved):
                if tgt_key == key:
                    continue
                tgt_num = tgt_key[2]
                if tgt_num not in supersedes_map[key]:
                    supersedes_map[key].append(tgt_num)
                if r["number"] not in superseded_by_map[tgt_key]:
                    superseded_by_map[tgt_key].append(r["number"])
        for r in rulings:
            key = (r["arc"], r["kind"], r["number"])
            r["supersedes"] = ",".join(sorted(supersedes_map[key])) or None
            r["superseded_by"] = ",".join(sorted(superseded_by_map[key])) or None

    # -- laws ---------------------------------------------------------------

    def parse_laws(self) -> list[LawRow]:
        """The law corpus. Three forms, all a law book's own: bold-lead
        paragraphs, numbered role rules and bulleted constraints."""
        rows: list[LawRow] = []
        for rel in self.declared_files(self.conv.law_files, "corpora.law_files"):
            ls = self.lines_of(rel)
            heads = [(i, ln) for i, ln in enumerate(ls) if ln.startswith("## ")]
            bounds: list[tuple[str, int, int]] = []
            for k, (i, ln) in enumerate(heads):
                end = heads[k + 1][0] if k + 1 < len(heads) else len(ls)
                bounds.append((ln[3:].strip(), i, end))
            for section, s, e in bounds:
                for start, block in T.paragraphs(ls[s + 1:e], s + 1):
                    offset = 0
                    for par in T.list_items(block):
                        line = start + offset
                        offset += len(par)
                        first = par[0]
                        title: str | None = None
                        kind: str | None = None
                        if T.BOLD_LEAD.match(first):
                            title, _ = T.bold_lead_title(par)
                            kind = "law"
                        elif T.LIST_ITEM.match(first):
                            inner = "\n".join(par).split("**", 2)
                            # the bold must OPEN the item: anything between the
                            # marker and the `**` means it is mid-sentence
                            if (len(inner) >= 3
                                    and not T.LIST_ITEM.sub("", inner[0]).strip()):
                                title = inner[1]
                                kind = "rule" if T.NUM_RULE.match(first) else "law"
                        if title is None or kind is None:
                            continue
                        stmt = T.one_line(T.strip_md(title), self.mech.ONE_LINE_LIMIT)
                        if len(stmt) < self.mech.MIN_LAW_STATEMENT:
                            continue
                        body = T.strip_md("\n".join(par))
                        paid = self._paid_for_by(body)
                        rows.append({
                            "statement": stmt,
                            "kind": kind,
                            "section": section,
                            "paid_for_by": paid,
                            "body": body,
                            "file": rel,
                            "anchor": "%s · %s" % (section, stmt[:60]),
                            "locator": first.rstrip(),
                            "line": line + 1,
                        })
        return rows

    def _paid_for_by(self, body: str) -> str | None:
        """Which experiments paid for a law, per the repo's declared pattern.

        ⚑ This is one of the two SILENT failures the extraction was halted over:
        a repo whose declared range does not match its own arcs gets NULL on
        every law and no error anywhere. The vocabulary counter below is what
        makes that visible - the population is a law body that mentions any
        experiment-shaped token at all.
        """
        if self.conv.paid_for_by_re is None:
            return None
        v = self.vocab.get("law paid_for_by", r"\bE\d\d\b")
        mentions = bool(_E_TOKEN_RE.search(body))
        paid = sorted(set(self.conv.paid_for_by_re.findall(body)))
        if mentions:
            if paid:
                v.hit()
            else:
                for tok in sorted(set(_E_TOKEN_RE.findall(body)))[:2]:
                    v.miss(tok, "law body")
        return ",".join(paid) or None

    # -- experiments --------------------------------------------------------

    def parse_experiments(self) -> list[ExperimentRow]:
        """Experiments from the authored table, supplemented by the filesystem.

        The table is the authored source and is STALE by construction. An
        experiment present on disk but absent from the table enters with status
        `not in the README table` - a reported finding, never a silent fill.

        A repo that declares NO experiments table is not an error: the rows come
        from disk alone and the absence is reported.
        """
        rows: dict[str, ExperimentRow] = {}
        rel = self.conv.experiments_table
        if rel and self.exists(rel):
            first_seen: dict[str, tuple[int, str]] = {}
            for i, ln in enumerate(self.lines_of(rel)):
                m = _EXP_ROW_RE.match(ln)
                if not m:
                    continue
                eid, question, status = m.group(1), m.group(2), m.group(3)
                line_no, locator = first_seen.setdefault(
                    eid, (i + 1, ln[:40].rstrip())
                )
                rows[eid] = {
                    "id": eid,
                    "question": T.one_line(T.strip_md(question), 400),
                    "status": T.one_line(T.strip_md(status), 400),
                    "verdict": self._experiment_verdict(status),
                    "spec_file": None,
                    "report_file": None,
                    "body": T.strip_md(question + " " + status),
                    "file": rel,
                    "anchor": "the experiment table · %s" % eid,
                    "locator": locator,
                    "line": line_no,
                }
        elif rel:
            self.corpus_findings.append(
                ("declared-but-absent", "corpora.experiments_table", rel))

        files = sorted(
            (f for f in self._experiment_dir_files()
             if self.conv.experiment_file_re.match(f)),
            key=lambda f: (0 if f.endswith(".md") else 1, f))
        for f in files:
            eid = self.conv.experiment_of(f) or f[:3]
            r = rows.get(eid)
            if r is None:
                rel_f = self.conv.experiments_dir + "/" + f
                head, head_line = self._first_heading(rel_f)
                r = rows[eid] = {
                    "id": eid,
                    "question": None,
                    "status": "not in the README table",
                    "verdict": None,
                    "spec_file": None,
                    "report_file": None,
                    "body": "",
                    "file": rel_f,
                    "anchor": "files on disk · %s" % eid,
                    "locator": head,
                    "line": head_line,
                }
            rp = self.conv.experiments_dir + "/" + f
            if r["spec_file"] is None and self._is_spec_file(f):
                r["spec_file"] = rp
            if (r["report_file"] is None
                    and self.conv.report_file_fragment in f):
                r["report_file"] = rp
        return [rows[k] for k in sorted(rows)]

    def _is_spec_file(self, filename: str) -> bool:
        """⚑ LIFTED from a function body. This was an inline alternation of one
        repo's own experiment filename fragments - `-cover-`, `-paint-`,
        `-cull-`, `-atlas-`, `-facial-` - with no constant name, so a
        parameterisation that moved only the named constants would have carried
        it into this package invisibly.

        ⚑ THE FRAGMENTS ARE PATTERNS, NOT SUBSTRINGS, and that is not a
        stylistic choice. The original alternation carried `-E\\d`, which is a
        regex and matches `E08-E3-predictions.md`. Declaring the fragments as
        literal substrings dropped it silently and moved one experiment's
        `spec_file` from `E08-E3-predictions.md` to `E08-canon-spec-proposal.md`
        - a one-row perturbation that the pre/post build diff caught and nothing
        else would have. Matching with `re.search` preserves the original
        semantics exactly.
        """
        return any(pat.search(filename) for pat in self._spec_fragment_res)

    def _experiment_verdict(self, status: str) -> str | None:
        """⚑ LIFTED. A SECOND verdict vocabulary, distinct from `verdicts` and
        previously an inline tuple inside a helper."""
        v = self.vocab.get("experiment status", r"\S")
        s = status.upper()
        for word in self.conv.experiment_status:
            if word in s:
                v.hit()
                return word
        if status.strip():
            v.miss(T.one_line(status, 40), "experiments table")
        return None

    def _first_heading(self, rel: str) -> tuple[str, int]:
        ls = self.lines_of(rel)
        for i, ln in enumerate(ls):
            if ln.startswith("#"):
                return ln.rstrip(), i + 1
        for i, ln in enumerate(ls):
            if ln.strip():
                return ln.rstrip()[:60], i + 1
        return "", 1

    # -- handoffs -----------------------------------------------------------

    def parse_handoffs(self) -> list[HandoffRow]:
        rows: list[HandoffRow] = []
        docs = self.handoff_documents()
        self.assert_no_undiscovered_handoffs(docs)
        for arc, experiment, rel in docs:
            ls = self.lines_of(rel)
            for m, i, body in self._header_blocks(ls, self.conv.handoff_hdrs):
                num = m.group(1) or "1"
                tail = m.group(2)
                date = T.find_date(tail)
                title = tail.split(")", 1)[1] if ")" in tail else tail
                title = _DASH_PREFIX_RE.sub("", title).strip()
                txt = "\n".join(body)
                rows.append({
                    "arc": arc,
                    "experiment": experiment,
                    "number": int(num),
                    "date": date,
                    "outcome": T.one_line(T.strip_md(title), 300),
                    "commits": ",".join(sorted(set(T.COMMIT_RE.findall(txt)))) or None,
                    "superseded": 1 if "SUPERSEDED" in ls[i] else 0,
                    "body": T.strip_md(txt),
                    "file": rel,
                    "anchor": "Session handoff %s (%s)" % (num, arc),
                    "locator": ls[i].rstrip()[:60],
                    "line": i + 1,
                })
        rows.sort(key=lambda r: (r["arc"], r["number"]))
        return rows

    # -- decisions ----------------------------------------------------------

    def parse_decisions(self) -> list[DecisionRow]:
        """An INDEX over a profiles registry. The profile stays canonical.

        A repo that declares no profile files gets zero rows and no error - the
        conventions gate no longer forces this corpus to exist (S02 step-2
        ruling, answer 5).
        """
        rows: list[DecisionRow] = []
        for rel in self.declared_files(self.conv.profile_files,
                                       "corpora.profile_files"):
            raw = self.read(rel)
            try:
                prof: Any = json.loads(raw)
            except ValueError as exc:
                self.corpus_findings.append(
                    ("malformed-profile", "corpora.profile_files", rel))
                raise ConventionsError(
                    "profile file %s is not readable JSON: %s" % (rel, exc),
                    hint="fix the JSON syntax error in %s" % rel,
                ) from exc
            if not isinstance(prof, dict):
                self.corpus_findings.append(
                    ("malformed-profile", "corpora.profile_files", rel))
                raise ConventionsError(
                    "profile file %s must be a JSON object; got %s"
                    % (rel, type(prof).__name__),
                    hint="replace the root JSON value in %s with a JSON object" % rel,
                )
            subject = str(prof.get("name") or os.path.basename(rel))
            lines = raw.split("\n")
            key_lines: dict[str, int] = {}
            for i, ln in enumerate(lines, 1):
                for m in _JSON_KEY_RE.finditer(ln):
                    key_lines.setdefault('"%s"' % m.group(1), i)

            def line_for(
                k: str,
                _key_lines: dict[str, int] = key_lines,
                _lines: list[str] = lines,
            ) -> int:
                needle = '"%s"' % k
                return _key_lines.get(needle) or _line_of(_lines, needle)

            suspended = prof.get("_still_suspended")
            if isinstance(suspended, dict):
                for key in sorted(suspended):
                    note = str(suspended[key])
                    rows.append({
                        "subject": subject,
                        "tool": "_still_suspended",
                        "key": key,
                        "value": T.one_line(note, 200),
                        "status": self._decision_status(note),
                        "ruling": None,
                        "why": T.one_line(note, 400),
                        "body": T.strip_md("%s %s" % (key, note)),
                        "file": rel,
                        "anchor": "%s · _still_suspended · %s" % (subject, key),
                        "locator": '"%s"' % key,
                        "line": line_for(key),
                    })
            tools = prof.get("tools")
            if isinstance(tools, dict):
                for tool in sorted(tools):
                    block = tools[tool]
                    if not isinstance(block, dict):
                        continue
                    for key in sorted(block):
                        ent = block[key]
                        if key.startswith("_"):
                            rows.append({
                                "subject": subject,
                                "tool": tool,
                                "key": key,
                                "value": T.one_line(str(ent), 200),
                                "status": "marker",
                                "ruling": None,
                                "why": None,
                                "body": T.strip_md("%s %s" % (key, ent)),
                                "file": rel,
                                "anchor": "%s · %s · %s" % (subject, tool, key),
                                "locator": '"%s"' % key,
                                "line": line_for(key),
                            })
                            continue
                        if not isinstance(ent, dict) or "value" not in ent:
                            continue
                        why = str(ent.get("why", ""))
                        ruling_ref = ent.get("from")
                        rows.append({
                            "subject": subject,
                            "tool": tool,
                            "key": key,
                            "value": T.one_line(json.dumps(ent["value"],
                                                           ensure_ascii=False), 200),
                            "status": self._decision_status(why),
                            "ruling": (str(ruling_ref)
                                       if ruling_ref is not None else None),
                            "why": T.one_line(why, 400),
                            "body": T.strip_md("%s %s %s %s"
                                               % (key, ent["value"], why,
                                                  ent.get("from", ""))),
                            "file": rel,
                            "anchor": "%s · %s · %s" % (subject, tool, key),
                            "locator": '"%s"' % key,
                            "line": line_for(key),
                        })
        return rows

    def _decision_status(self, why: str) -> str:
        """The entry's class, read ONLY from a capitalised label at the head.

        Anywhere ELSE in the prose the same words are narrative about the past,
        and reading them as status inverts their meaning: an earlier version
        scanned the whole string and labelled three entries UNDECIDED whose
        `why` says the opposite.
        """
        m = self.CLASS_LABEL.match(why.strip())
        if m:
            label = m.group(1).strip()
            if len(label.split()) <= 6:
                return label
        return "decided"

    # -- artifacts and phenomena -------------------------------------------

    def parse_artifacts(self, ruling_index: Iterable[RulingRow]) -> list[ArtifactRow]:
        """Meshes, renders, sidecars and sheets, extracted by path shape.

        A RECORD HAS NO CONVENTION FOR THESE - they are paths in prose. So this
        is extraction, not parsing, and `provenance_ruling` is a locality
        heuristic labelled as one.
        """
        # Preserve the first anchor for ties on the same line.
        anchors: dict[str, dict[int, str]] = {}
        for ruling in ruling_index:
            anchors.setdefault(ruling["file"], {}).setdefault(
                ruling["line"], ruling["anchor"])
        v = self.vocab.get("artifact kinds", PROBE_ARTIFACT)
        seen: dict[str, ArtifactRow] = {}
        for rel in self.record_markdown():
            by_line = anchors.get(rel, {})
            numbers = sorted(by_line)
            ls = self.lines_of(rel)
            for start, par in T.paragraphs(ls, 0):
                body = "\n".join(par)
                status: str | None | object = _UNSET
                for m in self.artifact_re.finditer(body):
                    raw = m.group(1)
                    tok = raw.replace("\\", "/")
                    ext = tok.rsplit(".", 1)[-1] if "." in tok else ""
                    kind = self.conv.artifact_kinds.get(ext)
                    if kind is None:
                        # ⚑ the silent drop, now counted. A repo whose pipeline
                        # emits an extension its declaration does not carry sees
                        # the number and the extension, instead of a shorter
                        # table it has no way to notice.
                        v.miss("." + ext, "%s:%d" % (rel, start + 1))
                        continue
                    v.hit()
                    if status is _UNSET:
                        found_status: str | None = None
                        for name, pat in self._status_word_res:
                            if pat.search(body):
                                found_status = name
                                break
                        status = found_status
                    resolved_status = status if isinstance(status, str) else None
                    rec = seen.get(tok)
                    if rec is None:
                        pos = bisect_right(numbers, start + 1)
                        rec = seen[tok] = {
                            "path": tok,
                            "kind": kind,
                            "status": resolved_status,
                            "mentions": 0,
                            "provenance_ruling": (
                                by_line[numbers[pos - 1]] if pos else None
                            ),
                            "body": "",
                            "file": rel,
                            "anchor": "first mentioned in %s" % rel,
                            "locator": raw,
                            "line": start + 1,
                        }
                    rec["mentions"] += 1
                    if rec["status"] is None and resolved_status is not None:
                        rec["status"] = resolved_status
                    if len(rec["body"]) < self.mech.ARTIFACT_BODY_CAP:
                        rec["body"] = (rec["body"] + " "
                                       + T.one_line(T.strip_md(body), 400)).strip()
        return [seen[k] for k in sorted(seen)]

    def parse_phenomena(self, rulings: Sequence[RulingRow]) -> list[PhenomenonRow]:
        """The named measured effects.

        ALSO CONVENTIONLESS, and named with several different verbs. A
        phenomenon named without one of the declared verbs is invisible here,
        and the vocabulary counter states how often that happened rather than
        leaving it as an honest-sounding boundary nobody can size.
        """
        if not self._phenomenon_marker_res:
            return []
        v = self.vocab.get("phenomenon markers", PROBE_PHENOMENON)
        rows: list[PhenomenonRow] = []
        for r in rulings:
            body = r["holding"] + "\n" + r["body"]
            hit: str | None = None
            for name, pat in self._phenomenon_marker_res:
                if pat.search(body):
                    hit = name
                    break
            # THE RESIDUAL POPULATION: an announcement the VERDICT vocabulary
            # already claims is not a phenomenon this tool failed to recognise -
            # it is a verdict, recognised next door. Subtracting them is what
            # keeps this counter from reporting every `is ACCEPTED` as a miss.
            shouted = set(_PROBE_PHENOMENON_RE.findall(r["holding"]))
            residual = shouted - self._verdicts_set
            if hit:
                v.hit()
            elif residual:
                v.miss(sorted(residual)[0], r["anchor"])
            if hit is None:
                continue
            rows.append({
                "name": T.one_line(r["holding"], 140),
                "marker": hit,
                "statement": T.one_line(r["holding"], 300),
                "instances": r["arc"],
                "body": r["body"][:self.mech.PHENOMENON_BODY_CAP],
                "file": r["file"],
                "anchor": r["anchor"],
                "locator": r["locator"],
                "line": r["line"],
            })
        rows.sort(key=lambda x: (x["file"], x["line"]))
        return rows

    # -- prose --------------------------------------------------------------

    def parse_prose(
        self,
        structured_files: Iterable[str] | None = None,
    ) -> list[ProseRow]:
        """Every prose section no structured table already owns.

        Sections a structured table owns are skipped so a holding is not indexed
        twice under two identities. A `##` block owned by a table owns its `###`
        children too - otherwise a dispatch's task list is indexed twice and the
        two compete in the ranking.
        """
        owned_hdr = (list(self.conv.ruling_hdrs) + list(self.conv.addenda_hdrs)
                     + list(self.conv.handoff_hdrs))
        structured = set(structured_files or ())
        files = list(self.declared_files(self.conv.prose_files,
                                         "corpora.prose_files"))
        files += [rel for _, rel in self.conv.topical_ruling_files
                  if self.exists(rel)]
        files += [rel for _, _, rel in self.handoff_documents()]
        files += [f for f in self.record_markdown()
                  if f.startswith(self.conv.experiments_dir + "/")
                  and f not in files]
        rows: list[ProseRow] = []
        for rel in sorted(set(files)):
            if rel in structured:
                continue
            ls = self.lines_of(rel)
            heads: list[tuple[int, re.Match[str]]] = []
            for i, ln in enumerate(ls):
                m = T.SECTION_HDR.match(ln)
                if m is not None:
                    heads.append((i, m))
            if not heads:
                body = T.strip_md("\n".join(ls))
                if len(body.strip()) < self.mech.MIN_PROSE_BODY:
                    continue
                head, hl = self._first_heading(rel)
                rows.append({
                    "title": T.one_line(T.strip_md(head).lstrip("# "), 200),
                    "body": body,
                    "file": rel,
                    "anchor": "(whole document)",
                    "locator": head,
                    "line": hl,
                })
                continue
            owned_spans: list[tuple[int, int]] = []
            h2 = [i for i, _ in heads if ls[i].startswith("## ")]
            for k, i in enumerate(h2):
                if any(h.match(ls[i]) for h in owned_hdr):
                    owned_spans.append((i, h2[k + 1] if k + 1 < len(h2) else len(ls)))

            def is_owned(
                line_no: int,
                spans: Sequence[tuple[int, int]] = owned_spans,
            ) -> bool:
                return any(a <= line_no < b for a, b in spans)

            pre = T.strip_md("\n".join(ls[:heads[0][0]]))
            if len(pre.strip()) >= self.mech.MIN_PROSE_BODY:
                head, hl = self._first_heading(rel)
                rows.append({
                    "title": T.one_line(T.strip_md(head).lstrip("# "), 200),
                    "body": pre,
                    "file": rel,
                    "anchor": "(preamble)",
                    "locator": head,
                    "line": hl,
                })
            for k, (i, m) in enumerate(heads):
                end = heads[k + 1][0] if k + 1 < len(heads) else len(ls)
                if is_owned(i):
                    continue
                title = T.strip_md(m.group(2)).strip()
                body = T.strip_md("\n".join(ls[i + 1:end]))
                if len(body.strip()) < self.mech.MIN_PROSE_BODY:
                    continue
                rows.append({
                    "title": T.one_line(title, 200),
                    "body": body,
                    "file": rel,
                    "anchor": title[:80],
                    "locator": ls[i].rstrip()[:70],
                    "line": i + 1,
                })
        rows.sort(key=lambda r: (r["file"], r["line"]))
        return rows

    # -- the declaration's own audit ----------------------------------------

    def audit_declaration(self) -> list[tuple[str, str, str]]:
        """Both directions: declared-but-absent, and undeclared-but-present.

        Only reporting both makes a declaration auditable. A declaration that
        can report what it named and not what it missed is the hardcoded-list
        defect wearing a different hat.
        """
        found = list(self.corpus_findings)
        declared = set(self.conv.prose_files) | set(self.conv.law_files)
        declared |= {rel for _, rel in self.conv.topical_ruling_files}
        declared |= set(self.conv.record_top_files)
        if self.conv.experiments_table:
            declared.add(self.conv.experiments_table)
        known_dirs = tuple([self.conv.experiments_dir + "/"]
                           + [d.rstrip("/") + "/" for d in self.conv.record_roots
                              if d not in (".", "")])
        for rel in self.record_markdown():
            if rel in declared:
                continue
            if rel.startswith(known_dirs):
                continue
            found.append(("undeclared-but-present", "corpora", rel))
        return found


def _minus_sub_paragraphs(
    body: Sequence[str],
    body_start: int,
    subs: Sequence[RulingRow],
) -> str:
    """The parent's own prose: the block minus every paragraph a sub owns."""
    owned: set[int] = set()
    for s in subs:
        first = s["line"] - 1 - body_start
        n = len(s["body"].split("\n"))
        for k in range(first, first + n + 1):
            owned.add(k)
    return "\n".join(ln for k, ln in enumerate(body) if k not in owned)


def _line_of(lines: Sequence[str], needle: str) -> int:
    for i, ln in enumerate(lines):
        if needle in ln:
            return i + 1
    return 0
