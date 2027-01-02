---
title: Known defects
description: Resolution record of the five originally pinned strict-xfail defects, plus three behaviours pinned as measured rather than as approved.
sidebar:
  order: 5
---

Five contract defects were originally reproduced and pinned in-tree as `xfail(strict=True)`
tests in v0.1.0 so they could not be hidden or quietly fixed without updating both the suite
and this page. **All five are now resolved on `main`** and converted into passing regression
tests. Three measured-not-approved behaviours remain explicitly pinned below.

---

## Resolved original strict-xfail defects (5 of 5)

| # | Original defect | Resolution | Regression test |
|---|---|---|---|
| 1 | `verify()` doubled diagnostic counts in `REPORT ONLY` sections | Leg 1 runs its second determinism build on a fresh `Record` (`record_index/index.py`) | `test_the_transcript_reports_the_corpus_counts_not_twice_the_corpus_counts` |
| 2 | `claims.ARC_RE` assumed `E`-numbered arcs (`\bE(\d\d)\b`) | Derived from `discovery.experiment_prefix` (`record_index/claims.py`) | `test_a_repo_whose_arcs_are_not_e_numbered_can_still_attribute_a_claim` |
| 3 | Sub-ruling and sub-closure locators hardcoded `**%s%s ` | Derived directly from the matched declared header marker (`record_index/parse.py`) | `test_a_declared_sub_ruling_marker_produces_a_findable_locator` |
| 4 | Four fields refused declared-emptiness (`[]`) | Added `sweep.current_state_dirs`, `sweep.historical_dirs`, `headers.handoff`, `vocabularies.supersede_verbs` to `MAY_BE_EMPTY` (`25` of `52` fields) | `test_a_repo_with_no_current_state_directory_can_declare_that` |
| 5 | Rootless `Binding.db_default()` exited `2` (`RUNTIME_ERROR`) | `Binding.db_default()` raises `RootNotFound`, exiting `4` (`REFUSED`) with `--db` / env-var hint | `test_a_rootless_binding_on_a_db_verb_refuses_rather_than_erroring` |

---

## Pinned as measured, not as approved

Three behaviours are pinned by ordinary tests that say, in their own docstrings, that they
record what the tool *does* rather than what it *should* do. They are not defects and not
endorsements; they are the places where a reader should know the answer was measured rather
than designed.

## A `count_checks` leg naming an absent file exits 2, not 4

A **declared corpus** that is absent is skipped and reported — that is the ruled behaviour,
and the parse suite covers it. A `verify.count_checks` leg naming an absent file is a
different path: it goes through `rec.lines_of` and raises `FileNotFoundError`, which the CLI
reports as a **runtime error (exit 2)** rather than as a **refusal (exit 4)**.

Measured through a subprocess: `rc == EXIT_RUNTIME`, `RUNTIME_ERROR` and `FileNotFoundError`
both present in stderr, and no raw `Traceback` — the structured report holds. With
`--debug`, the traceback appears and the code stays 2.

Tests: `test_a_count_check_naming_an_absent_file_raises_rather_than_failing_a_leg`,
`test_an_unexpected_break_exits_runtime_through_a_subprocess`.

## A resolved root with no declaration refuses at import time

An **unresolvable root** is a legal state: `bind` returns a binding with `root = None`, the
command surface stays alive, and every field describing a document raises `RootNotFound`
naming the field and naming `--db` as the way out.

A **resolved root carrying no declaration** is a different case, and it raises
`ConventionsError` out of `bind` — which means out of a consuming adapter's *import*. The
refusal names the file it looked for. Through the CLI contract that surfaces as `REFUSED`,
exit 4.

Test: `test_a_resolved_root_with_no_declaration_refuses_at_bind_time`.

## `health()` collapses three conditions into `INDEX_NEVER_VERIFIED`

One state name is returned for three distinct situations:

1. **No certificate** beside the index.
2. **An unusable certificate** — unreadable bytes, not a JSON object, missing any of
   `schema` / `state` / `db` / `corpus`, or carrying a schema id the reader does not accept.
3. **A certificate describing a different index** — its recorded `db.sha256` does not match
   the file on disk.

The `why` string distinguishes all three, and the suite pins each separately. The **state
name** does not distinguish them, so a caller branching on `state` alone cannot tell "you
never verified this" from "someone edited the database after you did."

Tests: `test_an_index_with_no_certificate_never_serves`,
`test_an_unreadable_certificate_does_not_serve`,
`test_a_certificate_missing_a_required_key_does_not_serve`,
`test_an_unknown_certificate_schema_does_not_serve`,
`test_a_certificate_beside_a_different_index_is_detected`.
