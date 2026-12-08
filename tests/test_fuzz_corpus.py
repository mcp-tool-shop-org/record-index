"""Cross-platform deterministic fuzz corpus tests (no native atheris wheel required)."""

import copy
import json
import os
import sqlite3

import pytest

from fuzz.fuzz_record_index import _BASE_CONVENTIONS_DOC, TestOneInput
from record_index import Binding, certificate, index, text
from record_index.conventions import Conventions, ConventionsError


@pytest.mark.parametrize(
    "sample",
    [
        b"",
        b"\x00",
        b"\x00**bold** and [link](url) 2026-08-11\n\n1. **rule** text",
        b"\x00\xff\xfe\xfd?!@#$\x00",
        b"\x01" + b'{"schema":"record-index-conventions/1","headers":{"ruling":["["]}}',
        b"\x01[invalid-regex",
        b"\x01" + b"[]",
        b"\x02## Ruling 1 (2026-08-11) - **Something is ACCEPTED**\n\n**1a - sub.** body\n",
        b"\x02" + b'{"_still_suspended": null, "tools": "not-a-dict"}',
        b"\x03the depth pass",
        b"\x03AND OR NOT NEAR * ^ : \"'",
        b"\x03?!.",
        b"\x04" + b'{"schema":"record-index-certificate/1","state":"PASSED","db":null,"corpus":{}}',
        b"\x04" + b'{"schema":"record-index-certificate/1","state":"PASSED","db":{},"corpus":null}',
        b"\x04{corrupt json",
        b"\x05depth pass --limit 2",
        b"\x05--unknown-flag",
        b"\x05",
    ],
)
def test_fuzz_corpus_smoke(sample):
    TestOneInput(sample)


def test_fuzz_corpus_deterministic_sweep():
    payloads = [
        b"## Ruling 1 (2026-08-11) - Director ACCEPTED\n\n**1a - Sub.** text\n",
        b"1. **First law.** E01 paid for this.\n2. **Second law.** text\n",
        b'{"name": "alpha", "tools": {"t": {"k": {"value": 1, "why": "DECIDED"}}}}',
        b"query AND OR NOT \"quoted\" $var/a.png",
        b"\x80\x81\xff\xfe\x00\n\r\t",
    ]
    for mode in range(6):
        for payload in payloads:
            TestOneInput(bytes([mode]) + payload)


def test_certificate_health_rejects_malformed_db_and_corpus_metadata(tmp_path):
    conv = Conventions(copy.deepcopy(_BASE_CONVENTIONS_DOC))
    with open(os.path.join(tmp_path, "CLAUDE.md"), "w", encoding="utf-8") as fh:
        fh.write("# Laws\n")
    os.makedirs(os.path.join(tmp_path, "docs", "experiments"), exist_ok=True)
    db_path = str(tmp_path / "test.db")
    binding = Binding(str(tmp_path), conv)
    binding.build(db_path, quiet=True)

    for bad_doc in (
        {"schema": certificate.CERT_SCHEMA, "state": "PASSED", "db": None, "corpus": {}},
        {"schema": certificate.CERT_SCHEMA, "state": "PASSED", "db": {}, "corpus": {}},
        {
            "schema": certificate.CERT_SCHEMA,
            "state": "PASSED",
            "db": {"sha256": "abc"},
            "corpus": None,
        },
        {
            "schema": certificate.CERT_SCHEMA,
            "state": "PASSED",
            "db": {"sha256": "abc"},
            "corpus": {"id": "x", "manifest": "bad"},
        },
    ):
        with open(certificate.cert_path(db_path), "w", encoding="utf-8") as fh:
            json.dump(bad_doc, fh)
        h = certificate.health(binding, db_path)
        assert h["state"] == "INDEX_NEVER_VERIFIED"
        assert h["serving"] is False


def test_conventions_invalid_regex_raises_conventions_error():
    doc = copy.deepcopy(_BASE_CONVENTIONS_DOC)
    doc["headers"]["ruling"] = ["[unclosed"]
    with pytest.raises(ConventionsError):
        Conventions(doc)


def test_query_handles_empty_punctuation_and_nonpositive_limit():
    con = sqlite3.connect(":memory:")
    try:
        con.executescript(index.SCHEMA)
        assert index.query(con, "?!.", limit=8) == []
        assert index.query(con, "ruling", limit=0) == []
        assert index.query(con, "ruling", limit=-3) == []
    finally:
        con.close()


def test_text_edge_cases_zero_limit_and_empty_extensions():
    assert text.one_line("hello world", limit=0) == ""
    assert text.one_line("hello world", limit=-5) == ""
    rx = text.artifact_pattern([])
    assert rx.search("foo.") is None
