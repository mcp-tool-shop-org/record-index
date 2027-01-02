import type { DefaultSiteConfig } from '@mcptoolshop/site-theme';

// Every claim on this page traces to code in record_index/, to a test in tests/,
// or to README.md in this repo — or it says plainly that it has not happened yet.
// The counters are dated because they are measurements, not properties.

const REPO = 'https://github.com/mcp-tool-shop-org/record-index';

export const config: DefaultSiteConfig = {
  template: 'default',
  title: 'record-index — query the record instead of reading it',
  description:
    'A governed SQLite+FTS5 map over a markdown decision record. Per-repo conventions are declared, never inherited; the mechanism is supplied. Four-leg verify, certificate-paired, stdlib only.',
  logoBadge: 'RI',
  brandName: 'record-index',
  repoUrl: REPO,
  footerText:
    'MIT Licensed — built by <a href="https://github.com/mcp-tool-shop-org" style="color:var(--color-muted);text-decoration:underline">mcp-tool-shop-org</a>. Counters on this page are dated; the repo carries the live ones.',

  hero: {
    badge: 'v0.1.3 on PyPI · 2 consumers · stdlib only · 0 active xfails',
    headline: 'Query the record',
    headlineAccent: 'instead of reading it.',
    description:
      'A governed SQLite+FTS5 map over a markdown decision record, so a session reads the forty lines the query pointed at rather than the six hundred it would have skimmed.<br><br>The markdown stays canonical. The index is <strong>derived</strong>, regenerated on every fold, gated by a four-leg <code>verify</code>, and <strong>wrong by definition the day it is hand-edited</strong>.',
    primaryCta: { href: 'handbook/', label: 'Read the handbook' },
    secondaryCta: { href: REPO, label: 'The source' },
    previews: [
      {
        label: 'A repo declares what its documents mean',
        code: 'docs/index/conventions.json\n  52 required fields',
      },
      {
        label: 'A consumer binds in four lines',
        code: 'B = record_index.bind(__file__)\nglobals().update(B.exports())',
      },
      {
        label: 'Then asks the record',
        code: 'q "dangling pointers"\nverify   # four legs, all must pass',
      },
    ],
  },

  sections: [
    {
      kind: 'features',
      id: 'what-it-does',
      title: 'What it does',
      features: [
        {
          title: 'The record becomes queryable',
          desc: 'Rulings, laws, experiments, handoffs, artifacts, phenomena and decisions are parsed out of a repo\'s own markdown into SQLite with an FTS5 index over it. Every row carries the file, the line, a human anchor to cite, and a locator string findable in the source.',
        },
        {
          title: 'Conventions are declared, not guessed',
          desc: 'Which files carry rulings, which header forms open one, what the verdict vocabulary is, which corpora exist — a repo states all of it. There is no "if the repo did not say, use the first repo\'s value" branch anywhere in conventions.py, on purpose: that branch ships one repo\'s history as every other repo\'s silent default.',
        },
        {
          title: 'Every vocabulary reports what it dropped',
          desc: 'An empty table and a table that silently discarded six artifacts are indistinguishable at the call site, and only one of them is correct. Each vocabulary declares a probe defining its population, and counts the inputs inside it that matched no entry — reported, never gating.',
        },
      ],
    },

    {
      kind: 'data-table',
      id: 'numbers',
      title: 'The numbers, as measured',
      subtitle:
        'Measured against package v0.1.3, not estimated. Where a defect remains open, the row says so rather than leaving it off.',
      columns: ['Counter', 'Measured (v0.1.3)'],
      rows: [
        ['Package version', '0.1.3 — published on PyPI via OIDC Trusted Publishing (`v*` tags and `workflow_dispatch`)'],
        [
          'Interpreters in CI',
          '3.11 and 3.13 — the floor requires-python declares and the ceiling the classifiers claim, with ruff, strict mypy, and pytest -W error',
        ],
        [
          'Runtime dependencies',
          '0. sqlite3 + re + json, all stdlib — asserted twice, once against the project metadata and once by walking every module\'s import statements',
        ],
        ['Modules', '10, pinned by name so one added to the tree and not to the distribution is visible'],
        [
          'Fixture record-repos',
          '2 — alpha and beta, disagreeing on the markers, the corpus root, the word for a ruling, both arc rules, the verdict vocabulary, the header forms and the location of the declaration itself',
        ],
        ['Declared conventions fields', '52 required; 25 of them may be declared empty, 27 may not'],
        [
          'Consumers',
          '2 — facet, whose ~2,462 in-tree lines became a declaration plus an adapter, and armature, whose own index seeded 15/15 with 47 rulings',
        ],
        ['Known defects', '0 active xfail defects (all 5 originally pinned strict-xfail defects resolved)'],
      ],
    },

    {
      kind: 'features',
      id: 'declared-vs-supplied',
      title: 'What you declare, what the tool supplies',
      subtitle:
        'The whole design fits in one sentence: you must declare what your repo MEANS; you may inherit how the search is TUNED.',
      features: [
        {
          title: 'A repo declares its meaning — in full',
          desc: 'Every one of the 52 fields is required. Absence is an error that names the field and is raised at load time, rather than surfacing as an empty table six steps later. A repo states its own meaning; it never inherits another repo\'s history by omission.',
        },
        {
          title: 'The tool supplies the mechanism',
          desc: 'Parsing, ranking, determinism, the verify legs. Nobody adopting this has evidence to tune BM25 with, and inviting them to turn knobs they cannot evaluate is worse than a default.',
        },
        {
          title: 'Every tuning value carries its calibration',
          desc: 'bm25(8.0, 1.0), 400 candidates, 3 phrase slots — each annotated at the site with the corpus and month it was fit on. That is the difference between a default and a number somebody once measured somewhere: a reader who wants to know whether 400 means anything for their record can see that it does not yet.',
        },
        {
          title: 'Arc is identity; experiment is grouping',
          desc: 'The schema says both rather than picking one, because keying on the E-number alone collides on seven primary keys against a real corpus where one experiment ran two ruling series. That collision was measured before it was ruled on, and the extraction halted until it was.',
        },
      ],
    },

    {
      kind: 'features',
      id: 'verify',
      title: 'Four legs, and a certificate that names the bytes',
      subtitle:
        'Legs 1–4 gate; the declaration audit and the vocabulary report are labelled REPORT ONLY, because which unrecognised inputs matter is a judgement about a record and not a property of one.',
      features: [
        {
          title: '1 — Determinism',
          desc: 'Two builds from an unchanged record, compared byte for byte, with a pre-registered .dump-identity fallback for the case where SQLite\'s own file header defeats byte equality. The transcript names which leg held.',
        },
        {
          title: '2 — Counts against the record\'s own numbering',
          desc: 'Declared count checks grep the markdown and compare against the database; declared sequences report gaps in a numbered range. A record carrying more than a declared bound prints a completeness note — the bound stays as declared rather than silently widening.',
        },
        {
          title: '3 — Zero dangling pointers',
          desc: 'Every row in all seven tables plus the FTS index must name a file that exists and a locator string that occurs inside it. This is the leg that catches a pointer the tool invented.',
        },
        {
          title: '4 — The seeded question set',
          desc: 'A set of questions declared by the repo, each with the file and anchor that should answer it. The gate is that the target lands within the top N; a miss prints what came back instead.',
        },
        {
          title: 'The certificate is written by the same verb',
          desc: 'build_and_certify builds, verifies in-process, and writes the certificate from that verify\'s own transcript and exit code. There is no path that writes a database without writing a certificate for it — because build and verify as separate verbs let a fresh database sit beside a stale certificate indefinitely, reading as verified.',
        },
        {
          title: 'Staleness warns; it does not refuse',
          desc: 'The certificate carries the index\'s size and digest and a per-file manifest of both markdown and declared profile JSON files, so a certificate found beside a different index is detected rather than trusted. A corpus that has moved since the build reports STALE and keeps serving, because bounded staleness is the normal state of a fresh clone.',
        },
      ],
    },

    {
      kind: 'data-table',
      id: 'not-solved',
      title: 'Resolved defects & pinned observations',
      subtitle:
        'All five defects originally pinned as strict-xfail tests in v0.1.0 have been resolved and converted into passing regression tests. Three measured-not-approved behaviours remain explicitly pinned in the handbook.',
      columns: ['Original defect', 'Resolution', 'Where'],
      rows: [
        [
          'verify() reported its diagnostic counts twice',
          'Leg 1 now runs its second determinism build on a fresh Record so both REPORT-ONLY diagnostic sections match a single build\'s counts while all four gating legs remain green.',
          'index.py — verify() leg 1.',
        ],
        [
          'The claim-arc pattern assumed E-numbered arcs',
          'claims.py derives its word-bounded arc matcher from discovery.experiment_prefix and parses numeric experiment IDs via regex instead of assuming a single-letter E prefix.',
          'claims.py — _arc_pattern_for() & measurements().',
        ],
        [
          'The sub-ruling locator ignored the declared header form',
          'Sub-ruling and sub-closure rows now record the actual matched prefix from headers.sub_ruling / headers.sub_closure so verify leg 3 locates every row on non-default conventions.',
          'parse.py — _parse_subs().',
        ],
        [
          'Four fields refused declared-emptiness',
          'sweep.current_state_dirs, sweep.historical_dirs, headers.handoff, and vocabularies.supersede_verbs are now in MAY_BE_EMPTY (25 of 52 fields).',
          'conventions.py — MAY_BE_EMPTY.',
        ],
        [
          'A rootless Binding on a db verb exited 2, not 4',
          'Binding.db_default() raises RootNotFound when root is None, exiting REFUSED (4) with the documented --db / env-var hint.',
          '__init__.py — Binding.db_default().',
        ],
      ],
    },

    {
      kind: 'code-cards',
      id: 'surface',
      title: 'The surface a consumer takes on',
      subtitle:
        'No console script ships with this package, deliberately: the command a record repo runs is named after that repo, so the entry point belongs to the consumer and this package supplies the contract it runs under.',
      cards: [
        {
          title: 'The adapter a consuming repo writes',
          code: 'import record_index\nfrom record_index import cli as _cli\n\nBINDING = record_index.bind(__file__)\nglobals().update(BINDING.exports())\n\n\ndef main(argv=None):\n    return _cli.run_contract(\n        lambda a: _cli.main(BINDING, a), argv,\n        db_env=BINDING.conv.db_env)',
        },
        {
          title: 'The exit-code contract it runs under',
          code: '0  ok\n1  the operator\'s invocation was wrong\n2  the tool broke on something it did\n   not expect\n3  declared and DELIBERATELY UNUSED —\n   no verb has a partial-completion\n   path, and a code is not populated\n   by inventing a path for it\n4  the tool ran correctly and is\n   telling you not to proceed',
        },
      ],
    },
  ],
};
