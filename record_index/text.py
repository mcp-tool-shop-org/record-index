"""Generic markdown and text mechanism. Nothing here is a fact about a repo.

Everything in this file was classified GENERIC by measurement, not by reading:
each was run against a second record repo unchanged. The dash class, the ISO
date, the markdown heading and list shapes, the stopword list and the GitHub
slug algorithm are conventions of markdown and of English, not of any record.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Sequence

from .mechanism import DEFAULT

#: em dash, en dash, hyphen - a record's prose uses all three, and a class that
#: tolerates only one silently loses rows written with the others.
DASH: str = "[—–-]"

BOLD_LEAD: re.Pattern[str] = re.compile(r"^\*\*")
DATE_RE: re.Pattern[str] = re.compile(r"(\d{4}-\d{2}-\d{2})")
SECTION_HDR: re.Pattern[str] = re.compile(r"^(#{2,3}) +(.*)$")
NUM_RULE: re.Pattern[str] = re.compile(r"^(\d+)\. +\*\*")
LIST_ITEM: re.Pattern[str] = re.compile(r"^(?:\d+\.|[-*]) +")
LIST_LAW: re.Pattern[str] = re.compile(r"^(?:\d+\.|[-*]) +\*\*")
RELEASED_RE: re.Pattern[str] = re.compile(r"^## \[\d+\.\d+\.\d+\]")
AMBIGUOUS_SUFFIX: re.Pattern[str] = re.compile(
    r"\+\s*the\s+close|\bso far\b|\bat least\b|\bor so\b"
)
COMMIT_RE: re.Pattern[str] = re.compile(r"`([0-9a-f]{7,40})`")

# Precompiled patterns for hot text-normalization and tokenization paths.
_WS_RE: re.Pattern[str] = re.compile(r"\s+")
_CODE_SPAN_RE: re.Pattern[str] = re.compile(r"`([^`]*)`")
_BOLD_RE: re.Pattern[str] = re.compile(r"\*\*([^*]*)\*\*")
_ITALIC_RE: re.Pattern[str] = re.compile(r"\*([^*]*)\*")
_LINK_RE: re.Pattern[str] = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_SLUG_STRIP_RE: re.Pattern[str] = re.compile(r"[^\w\s-]", flags=re.UNICODE)
WORD_RE: re.Pattern[str] = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.'-]*")

#: Ordinary English function words. Measured on a real corpus before they were
#: removed: "the" appeared in 94.9% of indexed rows, "is" in 77.9%, "not" in
#: 62.2%, so an OR query carrying them matches nearly everything and the
#: discriminating term is one weak signal among many. GENERIC by construction -
#: not derived from any question in any seeded set.
STOPWORDS: frozenset[str] = frozenset("""
a an and are as at be been but by can did do does for from had has have how i if in
into is it its of on or our so than that the their them then there these they this
to was we were what when where which who why will with would you your not no nor
""".split())


def one_line(text: str, limit: int | None = None) -> str:
    """Collapse to a single line. Holdings are quoted in query output."""
    limit = DEFAULT.ONE_LINE_LIMIT if limit is None else limit
    if limit <= 0:
        return ""
    t = _WS_RE.sub(" ", text).strip()
    t = t.strip(" .")
    if len(t) > limit:
        t = t[: limit - 1].rstrip() + "…"
    return t


def strip_md(text: str) -> str:
    """Remove the markup that would otherwise be indexed as words."""
    t = _CODE_SPAN_RE.sub(r"\1", text)
    t = _BOLD_RE.sub(r"\1", t)
    t = _ITALIC_RE.sub(r"\1", t)
    t = _LINK_RE.sub(r"\1", t)
    return t.replace(">", " ")


def github_slug(heading: str) -> str:
    """GitHub's heading anchor algorithm, for `#`-headings only."""
    s = unicodedata.normalize("NFKD", heading)
    s = strip_md(s).strip().lower()
    s = _SLUG_STRIP_RE.sub("", s)
    return _WS_RE.sub("-", s)


def find_date(text: str) -> str | None:
    m = DATE_RE.search(text)
    return m.group(1) if m else None


def paragraphs(
    block_lines: Sequence[str],
    start_line: int,
) -> list[tuple[int, list[str]]]:
    """Split a run of lines into (start_line_number, [lines]) paragraphs.

    A paragraph boundary is a blank line. This is the discriminator that keeps a
    wrapped `**word**` mid-sentence from being read as a bold-lead heading.
    """
    out: list[tuple[int, list[str]]] = []
    cur: list[str] = []
    cur_start = start_line
    for i, ln in enumerate(block_lines):
        if ln.strip() == "":
            if cur:
                out.append((cur_start, cur))
                cur = []
            cur_start = start_line + i + 1
        else:
            if not cur:
                cur_start = start_line + i
            cur.append(ln)
    if cur:
        out.append((cur_start, cur))
    return out


def bold_lead_title(par_lines: Sequence[str]) -> tuple[str | None, str | None]:
    """Return (title, rest) for a paragraph opening with `**`, else (None, None).

    The bold run may span several wrapped lines, so the closing `**` is searched
    across the whole paragraph. An opener with no closer returns (None, None)
    rather than swallowing the rest of the document as a title.
    """
    text = "\n".join(par_lines)
    if not text.startswith("**"):
        return None, None
    end = text.find("**", 2)
    if end < 0:
        return None, None
    return text[2:end], text[end + 2:]


def list_items(par: list[str]) -> list[list[str]]:
    """Split a paragraph wherever a list item OPENS IN BOLD - the law shape.

    Two properties of a law corpus make a plain blank-line splitter lose most of
    it, and both were measured rather than assumed: lists carry no blank line
    between items, so ten numbered rules read as one block and only the first is
    captured; and an item may itself CONTAIN a blank line, after which later
    items sit in a block that no longer starts with a marker.

    Requiring the `**` immediately after the marker keeps prose that merely
    begins a line with `- ` from being cut into phantom laws.
    """
    if not any(LIST_LAW.match(ln) for ln in par):
        return [par]
    out: list[list[str]] = []
    cur: list[str] = []
    for ln in par:
        if LIST_LAW.match(ln) and cur:
            out.append(cur)
            cur = [ln]
        else:
            cur.append(ln)
    if cur:
        out.append(cur)
    return out


def fts_terms(phrase: str) -> list[str]:
    """Content words of a query phrase, lowercased, stopwords dropped."""
    words = [w.lower() for w in WORD_RE.findall(phrase) if len(w) > 1]
    kept = [w for w in words if w not in STOPWORDS]
    return kept or words          # never return an empty query


def fts_or(phrase: str) -> str:
    return " OR ".join('"%s"' % w for w in fts_terms(phrase))


def artifact_pattern(extensions: Sequence[str]) -> re.Pattern[str]:
    """The path-shaped-token pattern, over a DECLARED extension set.

    A record writes Windows paths with backslashes and shell fragments with
    variable prefixes; both are matched, and `$`/`%` are excluded from the
    lookbehind so a variable prefix is not swallowed into the path (which would
    mint a phantom artifact called `j/inpainted.png`).

    The extension alternation is declared rather than built in: it is the set of
    things a particular pipeline produces, and one pipeline's is not another's.
    """
    # Concatenated, NOT %-formatted: the lookbehind contains a literal `%` (to
    # keep a shell variable prefix out of the path) and %-formatting reads it as
    # a conversion. Caught on the first build against a real record.
    if not extensions:
        return re.compile(r"(?!)")
    alternation = "|".join(re.escape(e) for e in extensions)
    return re.compile(
        r"(?<![\w/\\.$%-])((?:[A-Za-z0-9_][A-Za-z0-9_.\-]*[/\\])*"
        r"[A-Za-z0-9_][A-Za-z0-9_.\-]*"
        r"\.(?:" + alternation + r"))(?![\w])")


def supersede_patterns(
    verbs: Sequence[str],
    objects: Sequence[str] = ("Ruling", "Amendment"),
) -> tuple[re.Pattern[str], re.Pattern[str]]:
    """(explicit, title-form) correction patterns over DECLARED verbs.

    Conservative by design: a phrase these do not match is under-counted, never
    mis-attributed. The title form requires ADJACENCY between the number and the
    verb, which is what keeps a correction from being attributed to whichever
    number appeared earlier in the sentence.
    """
    if not verbs:
        never = re.compile(r"(?!)")
        return never, never
    verb_alt = "|".join(verbs)
    obj_alt = "|".join(objects)
    explicit = re.compile(
        r"(?:%s)\s+(\d+[a-z]?)(?:'s [^.;:]{0,60}?)?\s+"
        r"(?:is\s+|are\s+)?(?:now\s+)?"
        r"(?:%s)\b" % (obj_alt, verb_alt))
    title = re.compile(
        r"\b(\d+[a-z]?)\s+(?:is\s+)?"
        r"(?:corrected in place|CORRECTED IN PLACE|withdrawn|WITHDRAWN)")
    return explicit, title
