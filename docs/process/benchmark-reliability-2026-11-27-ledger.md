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

### Remaining qualification sequence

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
excluded merely to obtain a zero exit. Implementing and validating this policy
remains future work; the changes below do not yet implement it.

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
  what a zero exit means; neither has been adopted by this ledger.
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
- Investigation and implementation in progress. No fresh full campaign has
  been run, and no exit-zero outcome is yet established.
