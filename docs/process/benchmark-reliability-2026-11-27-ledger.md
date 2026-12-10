# Benchmark reliability execution ledger

## Objective and baseline

Repair the three findings from the November stress and analyzer campaigns and
prepare fresh controlled paired, stress, and analyzer runs for the operator.
The acceptance objective is exit status zero for those runs with their declared
work actually performed. Partial or missing coverage, failed stages, and invalid
measurements must remain visible; changing a status label alone is not a fix.
The fresh campaigns will be run outside the sandbox by the operator, so their
eventual results cannot be claimed by this implementation ledger.

Baseline evidence (immutable):

- `.artifacts/benchmarks/test-material/pending-index-stress-main-20261114-r1/runs/fresh-20261121-duckdb-stream-r1/summary.json`:
  execution complete, six failed stages, incomplete coverage, exit 1.
- `.artifacts/benchmarks/test-material/analyzer-main-20261127-r1/runs/analyzer-20261127-r2/summary.json`:
  execution complete, one failed stage, incomplete coverage, exit 1.
- Both recorded Codira 2.5.3 at `e03e734f`; preserve their raw evidence and use
  fresh run identities for all subsequent campaign executions.

## Work and acceptance criteria

1. **DuckDB LLVM bulk import.** Reproduce and minimize the relationship-row CSV
   failure using actual or representative input, identify its cause, repair the
   serialization/import boundary, and test lossless data and rollback. Qualify
   the repaired path against bounded real LLVM input where feasible. A failed
   index is never treated as a completed timing.
2. **Large queries and measurement freshness.** Investigate the two 300-second
   LLVM architecture timeouts and the `symlist` query that automatically indexed.
   Remove demonstrated avoidable work and correct any freshness or harness defect
   at its source; preserve query semantics and invalidate contaminated timings.
   Verify with targeted tests and bounded real-index checks where feasible.
3. **Coverage and campaign outcomes.** Classify retained coverage findings by
   cause, distinguishing invalid test fixtures and unsupported formats from real
   missed or failed analysis. Fix demonstrated defects and make the benchmark's
   expected-input policy explicit and auditable, without concealing unexpected
   failures or claiming complete coverage from partial data. Validate zero and
   nonzero exit cases with targeted tests, including unexpected failures.
4. **Delivery and handoff.** Update user-facing documentation and this ledger;
   run focused tests, quality preflight, fresh index and the repository's full
   validation gate. Prepare independent, reproducible campaign commands and
   verify their admission/dry-run contracts. Commit the validated changes and
   install and verify the resulting version. The operator runs the long campaigns.

### Original qualification sequence

1. Qualify the corrected DuckDB relationship import over a fresh LLVM index;
   the retained input batch from the original failure was deleted, but the
   reproduction below exercises the same error on real LLVM relationship data.
   Verify that a failed batch publishes no partial index.
2. Resolve the unexpected `symlist` refresh using preserved fingerprints and
   failed-file hashes, then compare the same query with and without refresh on
   an unchanged index. For architecture, measure extraction and rendering
   separately and test any optimization against equivalent artifacts; the
   larger deadline alone does not qualify this item as a performance fix.
3. Inventory raw `cov` evidence once per distinct input and analyzer, including
   overlapping diagnostics and stable file identities. Verify deliberate
   malformed fixtures and unsupported formats against pinned inputs; investigate
   include capture, parser recovery and remaining unknown diagnostics as actual
   limitations. Add source-oracle regression tests for demonstrated defects.
   Any explicit corpus exclusion must identify its path, reason and pinned source
   and must not imply complete coverage of excluded content. A run is not green
   merely because its partial labels were reclassified.
4. Prove all required operations completed with valid measurements and the
   declared coverage policy before expecting exit 0. Run the full repository
   gate and prepare immutable, distinct paired, stress and analyzer plans. The
   operator's later campaign results remain the final test of exit status.

### Operator clarification

The operator requires the benchmark to cover every valid source file in
languages with an available analyzer. Verified deliberately erroneous fixtures
must remain recorded as expected cases and must not cause a nonzero exit.
Valid supported-language files and unexpected analysis failures must not be
excluded merely to obtain a zero exit. Classification must be bound to pinned
source bytes and distinguish an expected invalid fixture from a valid file with
an analyzer defect or incomplete dependency context. New or changed failures
must remain nonzero. The implementation after checkpoint `b9e372d` binds the
policy to verified fixture bytes and preserves nonzero results for other gaps.

The former JSON analyzer accepted only selected document families, so the CLDR negative corpus
contains valid JSON that its `supports_path` declines. The operator's rule
requires an explicit, truthful treatment of such valid files; a suffix or
`supports_path` filter alone cannot establish that they were analyzed. The
pinned CLDR checkout contains 28,973 tracked `.json` files; the old SQLite
analyzer index attempted 85 files in that repository across selected analyzers.
Expanding routing therefore materially increases expected time and storage.
JSON with comments is a separate format: two tracked `.vscode/*.json` files in
this checkout contain JSONC. The JSONC parser distinguishes
valid JSONC from both valid strict JSON and malformed input without excluding
all files merely because they live in `.vscode`. Focused tests include rejection
of malformed empty-container commas. The analyzer discovers `.json` and `.jsonc`, accepts
strict JSON and a separately labeled JSONC grammar, and reports malformed
inputs. It imposes no new arbitrary file-size cutoff; parsing materializes each
document in memory. Focused tests include valid documents over 32 MiB and
malformed empty-container comma cases.
A read-only census of all 36 pinned analyzer corpus checkouts examined 34,221
tracked `.json` paths: Python's strict JSON decoder accepted 33,816 and rejected
405 (341 in Zed, 27 in Nest and 20 in LLVM). The parser allowed a UTF-8 BOM;
these are parser outcomes, not proof of deliberate invalidity or JSONC. The
source revisions, paths, hashes and counts are retained at
`.artifacts/analysis/benchmark-reliability-20261128-r1/json-syntax-census.json`.
Applying the JSONC parser to those 405 strict-parser failures
accepted 75 as JSONC and left 330 unresolved; no remaining failure was
automatically identified as deliberate. The second receipt is
`.artifacts/analysis/benchmark-reliability-20261128-r1/jsonc-census.json`.
Of the 330 unresolved files, 307 are in Zed. The inspected
`crates/vim/test_data/test_a.json` is a sequence of newline-delimited JSON
objects, rather than a single JSON or JSONC document. Its extension alone
does not establish that it is a deliberately malformed fixture; JSONL detection
and the remaining files need separate, evidence-based handling.
The pinned Zed source `crates/vim/src/test/neovim_connection.rs:477` constructs
these `.json` paths, reads them line by line with `serde_json::from_str`, and
writes one JSON value per line. Any `.json`-as-JSONL handling must be explicitly
scoped to reviewed inputs; generic fallback would also accept intentionally
invalid concatenated JSON documents.
The analyzer adds explicit `.jsonl` discovery and a path-configured JSONL
fallback for `.json`; generated benchmark configurations bind the Zed path.
An additional tracked-file inventory found 338 paths with common supported
language suffixes beneath `fixtures`, `build`, or `dist` across the 36 analyzer
repositories; the current repository-scope policy excludes those trees. These
are candidate inputs, not 338 files proven valid. Benchmark inclusion must keep
Git metadata and virtual-environment boundaries intact. The same inventory
found 61 tracked symlinks with common supported suffixes; all resolve to
regular, tracked targets within their repositories, but target indexing and
path-specific semantics still require verification. Links escaping the root or
forming loops must never be followed as benchmark source inputs.
One candidate alias, `shell-official-images/test/tests/ruby-nonroot/real-run.sh`,
points through another symlink before reaching its tracked in-root target.
The opt-in supports safe tracked symlink chains. The
scoped-path predicate was checked against that pinned checkout: the
tracked alias resolves through the chain to `test/tests/run-sh-in-container.sh`
and is admitted when tracked file aliases are enabled. This is a path-policy
check, not an end-to-end index of the full corpus.
Opt-in, fingerprinted repository-scope settings cover tracked excluded-tree
prefixes and safe tracked file aliases; fresh plans pin these settings.
A bounded native full-index probe with tracked Python and C++ file symlinks and
their targets indexed four distinct logical paths without failures on each of
SQLite and DuckDB. Relative-root alias handling and consistent canonical,
fallback and daemon traversal were reviewed: the relative-root rejection was
fixed with a regression. Canonical traversal and daemon event filtering now
honor the opt-in; non-Git fallback fails closed for tracked-only scope. These
changes were subject to independent review and focused validation.
Independent review then found a bytes/text error in the canonical Git fallback
and an overbroad coverage fallback on unrelated Git errors. Both were corrected;
the focused scanner suite passed 13 tests. These do not replace the full gate.

The five retained failure witnesses below are candidate expected-invalid cases,
not blanket exclusions. CPython's `Lib/test/test_tokenize.py` asserts
`SyntaxError` for the two bad-coding files; `Lib/test/test_utf8source.py`
exercises the bad-PEP-3120 file. Django's
`tests/test_runner/test_discover_runner.py` explicitly imports the syntax-error
fixture to test failure handling. LLVM's `shtest-encoding.py` identifies its
non-decodable bytes in a source comment. Source-byte SHA-256 identities:

| Corpus-relative file | SHA-256 |
| --- | --- |
| CPython `Lib/test/tokenizedata/bad_coding.py` | `ffd93515dbe0bc61779aafb3cdf11e4c32d229e120139bfc38d3ea54b95a76e3` |
| CPython `Lib/test/tokenizedata/bad_coding2.py` | `8cf248d2b943c380e0f50a3b80293de6d739f8a6a7ebfc182d81ee7663e04aa1` |
| CPython `Lib/test/tokenizedata/badsyntax_pep3120.py` | `8d39a6286aca58ab1a43ffd9f84e0758243334f579c6a7e3c082cf55a96a9f6d` |
| Django `tests/test_runner_apps/tagged/tests_syntax_error.py` | `4c2711a05b298e58d205a524b13175da984cc4bf94d7056d50836fb4eb6aba52` |
| LLVM `llvm/utils/lit/tests/shtest-encoding.py` | `5efbc4d48882e997bb1e7f3d9f1a71c1c925f96f2868078fa25520e3e7a6d15e` |

An independent Python `compile()` check of the pinned bytes raises
`SyntaxError` for each of these five files. This confirms the failure shape but
does not, by itself, prove intent; intent is supported by the upstream test
references and fixture comment above.

### Implementation checkpoint

- Generic JSON and JSONC routing, tracked-source scope, and exact
  expected-invalid handling have been implemented. An earlier combined focused
  run passed 168 tests; a later JSON-only run passed 39. Ruff and format checks
  passed, the quality-policy tests passed after updating moved suppression
  locations, and targeted mypy passed for the scanner, scope, configuration
  and runner modules. The full gate recorded below applies only to
  checkpoint commit `b9e372d`, not to the later implementation.
- Two plan-only preparations are retained under
  `.artifacts/benchmarks/test-material/expected-invalid-analyzer-20261128-r1/`
  and `.artifacts/benchmarks/test-material/expected-invalid-stress-20261128-r1/`.
  They include the five and four applicable Python fixtures respectively,
  source-scope settings and provenance. **Do not run them yet:** runner
  eligibility still lacks reliable analyzer inventory at index time, and
  additional parser/JSON findings remain unclassified.
  The retained `cov --json` output has per-analyzer `discovery_globs`; the
  ordinary `caps --json` and index responses do not. `_run_coverage` invokes
  the source audit and reads an existing generation when present. A fresh
  pre-index coverage probe is a candidate, but its behavior, cost and exact
  active-config provenance need a targeted test before integration.
- The plain-text analyzer advertises `*.txt` but applies a documentation-only
  path policy. A read-only inventory of the 36 pinned repositories found 6,277
  tracked `.txt` paths, of which the default text path policy accepts 804 and
  declines 5,473, before repository-scope filtering. These counts are not an
  assertion that every text file is source code. Any all-analyzer coverage
  claim must explicitly account for the text analyzer's narrower contract.
- A read-only tracked-file census found extensionless shebang candidates across
  the 36 analyzer corpora: 493 shell, 63 Python, seven JavaScript/Node and 44
  other interpreters. The benchmark scope enumerates tracked paths
  and offers recognizable extensionless shell, Python and Node shebangs to the
  corresponding analyzers. These are candidates, not files proven valid; a
  shebang alone does not establish correctness.
- The new tracked-scope opt-in was tested on Python/C++ symlink aliases and both
  backends. Canonical traversal and daemon events now honor it, while non-Git
  fallback fails closed. The fresh-index
  automatic-refresh trigger from the historical stress run remains unproven.
- No new stress, analyzer or paired benchmark has been executed.

The detailed retained analyzer triage contains 5,424 parser-recovery
path/reason pairs under a directory named `test`, `tests`, or `fixtures`, and
2,356 elsewhere. A test-directory name does not establish that a file is
deliberately invalid; each candidate needs its own evidence and changed bytes
must invalidate any expectation.

### Earlier exit-status alternatives

The existing runner contract and the request for exit 0 leave a material
choice for intentional limitations in the unchanged full corpus:

- **Keep strict complete coverage.** Keep exit 2 for all partial coverage and
  continue analyzer and dependency-context work. This preserves current meaning
  and full-corpus comparability; a zero exit and completion date are not assured.
- **Approve a precise expected-diagnostic policy.** Keep all corpus inputs and
  raw diagnostics, but permit exit 0 only when every observed limitation matches
  an explicitly reviewed, manifest-bound source/configuration/reason identity;
  unknown or changed findings and failed stages remain nonzero. The report must
  still say coverage is incomplete. Preparing and reviewing that baseline is
  substantial work and accepting it does not repair omitted source facts.
- **Use a reduced declared corpus.** Pin and document selected inputs and omit
  identified unsupported or invalid cases before execution. Exit 0 would apply
  to that narrower scope and would not be directly comparable to the old full
  corpus. No scope reduction is authorized or implemented by this ledger.

## Progress

- The latest LLVM SQLite `cov` receipt reports 24,117 entries for missing
  include dependencies, 13,456 combining that limitation with parser recovery,
  and 5,248 parser-recovery-only entries. These counts are diagnostic rows, not
  proven independent bugs. Do not mark them expected merely to force exit 0.
- The failed DuckDB LLVM full-index samples all report a CSV parser state error;
  the temporary input was removed, so its specific offending row is unknown.
  The `symlist` measurement was invalidated after an automatic refresh; two
  architecture stages timed out at 300 seconds. These are separate problems.
- A minimized call-record batch containing a bare carriage return reproduces
  DuckDB's CSV parser state error when newline detection is automatic. Pinning
  the reader to the CSV writer's CRLF record delimiter repairs that reproducer;
  regressions cover relationship rows, reference scans, and malformed-input
  atomicity. A read-only scan of retained SQLite LLVM call records then found
  a real failing row at offset 2,825,000: the original reader detected LF and
  raised the same parser error as the campaign, while the corrected reader
  round-tripped the row and its containing 25,000-row batch. A digest-only
  receipt is retained at `.artifacts/analysis/benchmark-reliability-20261128-r1/llvm-csv-reproduction.json`.
  A synthetic LF-first regression also fails with the previous reader and passes
  with the corrected reader.
  The original deleted batch cannot be proven byte-identical; a fresh LLVM
  DuckDB index remains necessary to qualify the complete path.
- A fresh-plan profile selector now supports a paired ONNX/exact SQLite and
  DuckDB preparation without modifying the source manifest; a preparation and
  syntax-only dry run passed on the 12-repository stress inputs. This is not a
  benchmark execution or a semantic-parity result.
- Offline model-admission probes for the SQLite ONNX and Sentence Transformers
  configurations both passed a native encoding and asset fingerprint check.
  Their receipts are in `.artifacts/analysis/benchmark-reliability-20261128-r1/model-readiness.json`;
  final campaign admission must still use the committed and installed runtime.
- LLVM's completed architecture sample spent 56 seconds extracting and 170
  seconds rendering SVG, taking 296 seconds overall; two others exhausted the
  300-second outer limit. The fresh-run default is now 600 seconds while the
  inner SVG limit remains 180 seconds. This gives optional rendering time to
  finish or fall back; it is not a speed improvement or proof that all inputs
  finish within the new limit. The old auto-refresh receipt did not distinguish
  the analysis fingerprint from a failed-source change, and the pre-refresh
  generation was overwritten. The diagnostic now names the triggering category;
  targeted SQLite/DuckDB regressions cover both cases. The historical trigger
  remains unknown. A separate synthetic SQLite/Sentence Transformers probe with
  a failed UTF-8 file retained the same partial generation and fingerprint across
  full deferred indexing, embeddings-only indexing and `symlist`; the query did
  not refresh. The synthetic inputs and stage receipt are retained at
  `.artifacts/analysis/benchmark-reliability-20261128-r1/refresh-probe.json`.
  This narrows the cause but does not reproduce the LLVM event.
  No end-to-end speedup has been established.
- Both structural backends now filter call and reference rows without module
  destinations at the architecture snapshot boundary; those rows cannot form
  architecture edges. On the retained SQLite LLVM index, a read-only diagnostic
  of the call query read 2,479,599 rows in 24.03 seconds before the filter and
  7,767 rows in 0.38 seconds after it, in that order on the same connection. This
  is a single, cache-order-confounded query diagnostic, not a paired end-to-end
  benchmark. The dual-backend regression compares the final architecture model
  with the legacy path, including unresolved calls and references; it passes for
  both backends.
- `scripts/triage_test_material_coverage.py` inventories the immutable `cov`
  outputs with their SHA-256 digests and separates overlapping diagnostic tags
  from primary groups, without accepting any finding or changing exit status.
  Its optional detail output groups individual path/reason pairs and preserves
  observation counts. Against the latest analyzer receipt it reported 61,110
  distinct pairs and 90,719 observations, including repeated samples. Its
  focused tests pass; classification and repair of the underlying individual
  findings remain open.
- The current runner returns 2 for partial coverage even when commands succeed;
  it can return 0 with explicitly excluded stages while its summary still marks
  `complete` and `coverage_complete` false. The existing broad LLVM input has
  documented uncaptured external and generated headers, in addition to parser
  findings. Thus the original full-corpus plan cannot presently be expected to
  return 0 under the current strict partial-coverage rule. A smaller declared
  scope or a manifest-bound, exact diagnostic acceptance policy would change
  what a zero exit means. This describes the checkpoint before the exact
  expected-invalid policy recorded above was implemented; it does not waive
  any other partial-coverage finding.
- A bounded include investigation found that four C++ inih files resolve their
  local headers but report uncaptured system headers, consistent with the
  documented repository-bound include contract. LLVM's campaign configuration
  also omitted repository include roots, so at least some local headers were
  unresolved; adding roots can improve evidence but does not resolve generated
  or system headers. No general dismissal of these diagnostics is justified.
  In four bounded LLVM source probes, candidate repository roots reduced direct
  unresolved internal includes from 5, 1, 33 and 19 to zero, respectively,
  while the captured header counts rose from 0/0/0/2 to 15/36/178/335. Three
  sampled files retained the same extracted function/declaration hashes and all
  remained partial for uncaptured external or generated headers. These are
  targeted probes, not corpus-wide coverage or performance qualification. Do
  not apply these roots to a full campaign without measuring the extra header
  traversal and qualifying the resulting facts and frozen input configuration.
  The candidate roots were `llvm/include`, `clang/include`, `lldb/include`,
  `lldb/source` and `bolt/include`; the four files were `llvm/ADT/ArrayRef.h`,
  `bolt/Core/AddressMap.h`, `clang/AST/ASTContext.h` and LLDB's
  `Plugins/Process/elf-core/ProcessElfCore.cpp` under their respective roots.
- Valid scoped `__has_cpp_attribute` operands caused C++ parser recovery and
  suppressed symbol indexing. A coordinate-preserving parser view handles one
  valid scoped attribute without selecting a conditional branch; malformed
  operands remain partial. In a direct probe of LLVM's retained
  `llvm/include/llvm/Demangle/DemangleConfig.h`, the old analyzer reported
  `grammar_error` and withheld indexing, while the corrected analyzer removed
  that error and allowed indexing; the separate `include_context` limitation
  remains. The sampled header yielded no classes or functions in either probe.
  After the malformed-input cases were added, the analyzer package suite passed
  1,005 tests with two skips.
- Independent review identified two further cases, now fixed: benchmark
  manifests may omit the optional `limitations` field, and valid scoped
  attribute operands may contain C-style comments. Targeted regressions pass;
  native Clang also accepts the comment-bearing operand.
- Focused runner, triage and CSV tests passed; partial-index refresh tests passed
  on SQLite and DuckDB (4). Architecture/backend targeted tests passed (31),
  followed by two explicit unresolved-call parity checks. The combined SQLite,
  DuckDB and architecture suites then passed 120 tests. A broader combined run
  passed 1,196 tests with two skips. The latest workflow quality preflight
  passed all checks using the prescribed `.Temp` tool-state root. An earlier
  preflight was stopped after its Semgrep process remained idle; the cause is
  unproven, and the later pass does not establish why that attempt stalled.
  The full repository gate then exited 0: 3,517 passed, 10 skipped and 87%
  coverage; its fresh index had no failed files and reported two C++
  include-context issues. These checks do not establish campaign completion.
- No fresh full campaign has been run, and no exit-zero outcome is established.
- The subsequent source-scope and expected-invalid changes passed 129 focused
  configuration, scanner, daemon, architecture and JSON tests, plus 72 runner
  tests. Plan-only analyzer, paired and stress preparations under the distinct
  `expected-invalid-*-final-20261129-r1` identities validated their generated
  configurations and source bindings. They did not execute a campaign; the
  five reviewed invalid fixtures are not an exhaustive classification, and
  unexpected or unverified findings remain nonzero. The first repository-wide
  gate for this batch found seven stale test/catalog expectations after 3,565
  tests passed and 10 were skipped. The stale test expectations and generated
  installer catalog were corrected, and the affected focused rerun passed 17 tests.
- Independent review found that a resumed full-index checkpoint did not restore
  verified-fixture eligibility, and that incremental indexing could inherit it
  despite a newly reported coverage issue. The checkpoint now restores the
  recorded eligibility; inheritance requires an explicit zero issue count.
  Unknown or new issues remain partial and nonzero. The runner and hygiene
  focused suites passed 75 tests after the corrections.
- The final workflow preflight passed, including Semgrep and the fresh-index
  docstring audit. The full repository gate exited 0 with 3,573 tests passed,
  10 skipped and 87% coverage. Its fresh index had no failed files and retained
  two C++ include-context issues. These results validate the implementation,
  not the outcome or semantic coverage of the unrun campaigns.
- The 2026-12-10 paired/stress follow-up and bounded profiling are recorded in
  [the follow-up report](stress-paired-reliability-followup-2026-12-10.md).
  The earlier paired campaign completed execution with partial coverage; the
  stress campaign was stopped by its memory scope after retaining 46 of 72
  full-index results. Neither establishes complete semantic coverage or a
  resolved full-LLVM memory failure. No new full campaign has been run.
  The follow-up preflight passed. Its first repository gate found three
  capability-schema failures (3,580 passed, 10 skipped); adding the optional
  plugin fingerprint field to the schema fixed all 15 focused capability and
  runtime-identity tests. The repeated full repository gate exited 0 with
  3,583 passed and 10 skipped; its fresh index retained two C++ include-context
  issues. These results validate the changes, not future campaign outcomes.
