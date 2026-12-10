# Paired and stress benchmark reliability follow-up — 2026-12-10

## Evidence and scope

The operator-run paired campaign at commit `f2e35780` finished execution with
exit 2: 682 measured stages, no failed command stages, 10 exclusions, and
incomplete coverage. The stress campaign at the same commit was terminated by
the kernel at its 32 GiB RAM / 4 GiB swap scope limit after about four days; 46
of 72 planned full-index results had been retained. Both inputs and results
remain under `.artifacts/benchmarks/test-material/expected-invalid-*-final-20261129-r1/`;
the corresponding launcher logs and status receipts remain under
`.artifacts/benchmarks/test-material/operator-launch-20261129-r1/`.

LLVM's SQLite ONNX full index reported 77,340 attempted files, 14 failed files,
and 48,732 coverage issues. Of the issues, 42,221 mention uncaptured includes
and 21,200 mention parser recovery; these counts overlap. These findings do not
establish that every source is deliberately invalid, and remain partial until
the individual cause is established. The paired profiles differ in both their
structural and vector backends; their timings are partial-coverage measurements,
not an isolated backend comparison or semantic-quality grade.

The paired campaign's LLVM SQLite and DuckDB embedding stages took about 20.6
and 25.0 hours, respectively; its daemon full index took about 22.2 hours. These
are single observed stages under the old runtime, not predicted future times.
Resource profiling and graph-only comparisons are retained at
`.artifacts/analysis/llvm-duckdb-memory-20261208-r1/summary.md`.
An additional isolated, guarded 566-file comparison is retained at
`.artifacts/analysis/llvm-duckdb-memory-20261210-r1/report.md`. With a 1 GiB
DuckDB buffer-manager limit versus no explicit limit, sampled cgroup peaks were
1,445,888,000 and 1,454,813,184 bytes, respectively; both indexed the same 566
files and retained 553 coverage issues. The single comparison does not support
claiming a material memory reduction or a speedup, and does not qualify LLVM at
full scale. No new DuckDB memory limit is selected from that experiment.
One offline ONNX probe of 64 texts measured 32.12 texts/s at batch size 4 and
29.66 at batch size 16; this is insufficient evidence to change batching.

## Changes and boundaries

- The DuckDB graph rebuild resolves raw records in bounded pages, writes each
  page to transactional staging, and deduplicates across pages before replacing
  derived tables. Exact identities and rollback are regression-tested. Lookup
  maps, DuckDB's final `DISTINCT`/sort, and write-transaction memory remain
  potentially proportional to the corpus. A synthetic graph-only comparison
  of 671,040 edges found 1.63 versus 1.45 GiB sampled group peaks and 10.3
  versus 13.0 seconds for the old and paged versions, respectively; one
  synthetic pair does not establish full-LLVM memory fit or overall speed.
- Empty files in explicitly configured JSON Lines paths represent zero records;
  ordinary empty JSON is still invalid. The new LLVM rule is limited to the
  pinned `origin.json` fixture and verifies both source reader and record bytes.
  Five empty nvm path-marker fixtures are declared only with their exact pinned
  bytes, diagnostics, upstream evidence and retained failure receipts.
- Analyzer inventories are recorded under each prepared profile. Only complete
  evidence that every reported unsupported path lies outside all active
  analyzer discovery rules qualifies the supported-source scope. Raw coverage
  issues remain visible in a distinct `out_of_scope_policy` cohort; unmatched
  parser recovery, failures, absent evidence, and unknown paths remain partial.
  Incremental, embedding-only, and coverage-audit results inherit eligibility
  only after their applicable generation or issue evidence is checked.
- Runtime receipts fingerprint the actual installed first-party plugin sources
  and resources as well as the core. Fresh snapshots guard resume and execution
  boundaries; detected drift stops the campaign and leaves a failed integrity
  receipt. These checks do not prove that a file was not modified and restored
  entirely between snapshots.

Long campaigns are operator-run outside the sandbox with fresh immutable
identities. Passing local tests and plan-only admission does not prove that the
campaigns will complete, that all valid supported sources are covered, or that
the historical LLVM memory failure is eliminated.
