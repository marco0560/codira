# Examine the results of the last two benchmark campaigns (stress test and analyzer test) and present me a report with bugs that have surfaced, differences in speed between the back ends, assorted pain points, and their respective fix plans

The two latest campaigns finished their schedules, but **neither passed**: both ended with incomplete coverage and exit code 1. The most actionable defect is a repeatable DuckDB persistence failure on LLVM. SQLite indexed LLVM with partial coverage, but some large-repository queries were too slow or contaminated by automatic reindexing.

The measurements also show a workload-dependent backend trade-off. On paired analyzer full indexes, DuckDB’s median time was **1.09× SQLite’s**. In the stress campaign, DuckDB was generally slower at full indexing but faster for the median paired context and embedding query. These are descriptive measurements from mostly partial indexes, not a conclusive backend ranking.

## Campaigns examined

| Campaign | Run | Outcome |
|---|---|---|
| Stress | [fresh-20261121-duckdb-stream-r1 summary](/home/marco/Personalia/Progetti/Software/Python/codira/.artifacts/benchmarks/test-material/pending-index-stress-main-20261114-r1/runs/fresh-20261121-duckdb-stream-r1/summary.json) | Execution complete; **6 failed stages, 1,468 partial, 14 excluded** |
| Analyzer | [analyzer-20261127-r2 summary](/home/marco/Personalia/Progetti/Software/Python/codira/.artifacts/benchmarks/test-material/analyzer-main-20261127-r1/runs/analyzer-20261127-r2/summary.json) | Execution complete; **1 failed stage, 979 partial, 6 excluded** |

Both ran Codira **2.5.3**, commit `e03e734`, on the same Gentoo host: i7-8700K, 12 logical CPUs, Python 3.13.13, with a 32 GiB cgroup memory limit. Their installed and generated Codira versions agreed. The stress run used embedding profiles; the analyzer run compared structural backends. Their workloads therefore should not be treated as interchangeable.

## Bugs and pain points

### 1. DuckDB cannot persist the LLVM index — highest priority

All three DuckDB configurations in the stress run and the DuckDB structural analyzer run failed during LLVM full indexing. The traceback reaches `_flush_call_record_rows`; DuckDB rejects its temporary CSV with **“CSV Parser state machine reached an invalid state.”** The analyzer failure occurred after 513 seconds; the three stress failures occurred after approximately 518–535 seconds. The failed temporary CSV was not retained, so the offending row and exact encoding defect are not yet established. [Analyzer failure evidence](/home/marco/Personalia/Progetti/Software/Python/codira/.artifacts/benchmarks/test-material/analyzer-main-20261127-r1/runs/analyzer-20261127-r2/stages/duckdb-structural/cpp-llvm-project/index-full/attempt-1/0.stderr)

**Fix plan:** Reproduce with a bounded LLVM input while retaining a safe diagnostic representation of the failing batch; isolate whether the writer, CSV dialect, field size or DuckDB reader causes the failure. Add a regression fixture for the actual offending data, repair the persistence boundary, and validate transactional rollback and successful reindexing. Then rerun the LLVM DuckDB slice before considering a full campaign. The early failed times **cannot** be compared with SQLite’s completed index time.

### 2. Large LLVM queries exceed practical limits

Two SQLite LLVM `arch` stages hit the configured **300-second timeout**. Another `symlist` returned successfully after **432 seconds**, but its measurement was invalid because the query triggered automatic indexing. The latter is evidence of a measurement problem and unexpected work during a query, not a valid query latency. [Stress summary](/home/marco/Personalia/Progetti/Software/Python/codira/.artifacts/benchmarks/test-material/pending-index-stress-main-20261114-r1/runs/fresh-20261121-duckdb-stream-r1/summary.json)

**Fix plan:** Profile the timed-out architecture query against a stable, already-built LLVM index, separating database access, graph construction and serialization. For `symlist`, determine why the supposedly warm index required reindexing; make the benchmark explicitly verify freshness before timing and record reindexing separately. Add a large-index regression check and repeat the affected queries with equivalent coverage.

### 3. Coverage is widely partial, obscuring both correctness and performance

SQLite’s LLVM structural index took **3,243 seconds** in the analyzer run and indexed **76,748 of 76,749** attempted files. The excluded file was `llvm/utils/lit/tests/shtest-encoding.py`; the index also recorded 48,736 coverage issues. Django and CPython likewise contain deliberately problematic test inputs, including a syntax-error fixture and files named `bad_coding.py` and `badsyntax_pep3120.py`. Their presence alone does **not** establish analyzer defects.

Other partial results arise from unsupported input families; for example, a Markdown dataset contains YAML workflow files for which no analyzer accepted the files. Coverage status propagates to dependent queries, accounting for many partial stage labels. These counts are not counts of independent bugs.

**Fix plan:** Classify coverage findings into expected negative fixtures, unsupported formats, actual parser failures and missing source facts. Preserve partial status, but summarize root causes and affected files separately from downstream stages. For real parser defects, create minimal fixtures and source-verifiable expected results; for intentional invalid files, document the expected outcome. Re-run targeted corpus slices before deciding whether any analyzer expansion is warranted.

### 4. Benchmark comparisons can mix different backend components

The stress manifest’s FAISS profiles combine components in ways their short names do not fully convey: the `sqlite-onnx-faiss-flat` profile uses a **DuckDB vector store**, while `duckdb-onnx-faiss-hnsw` uses a **SQLite vector store**. They also differ in FAISS index type. Their total times therefore cannot isolate the structural backend. [Stress manifest](/home/marco/Personalia/Progetti/Software/Python/codira/.artifacts/benchmarks/test-material/pending-index-stress-main-20261114-r1/manifest.json)

**Fix plan:** Display structural backend, vector store, embedding engine and similarity index as separate dimensions in reports. For future comparisons, change one component at a time and verify equivalent input and coverage. Keep FAISS flat-versus-HNSW and vector-store analysis separate from the SQLite-versus-DuckDB structural comparison.

## Speed comparison

The table uses paired repositories within each campaign. Ratios are **DuckDB time divided by SQLite time**; below 1 means DuckDB was faster. The stress comparisons use the ONNX/exact profiles, which pair SQLite with its vector store and DuckDB with its vector store. They therefore compare complete configurations, not the structural database in isolation.

| Workload | Paired repositories | Median DuckDB / SQLite | Interpretation |
|---|---:|---:|---|
| Analyzer: full structural index | 35 | **1.09×** | DuckDB slower in 25 cases, faster in 10 |
| Stress: full index | 11 | **1.22×** | DuckDB configuration generally slower |
| Stress: embedding population | 11 | **1.04×** | Similar median elapsed time |
| Stress: `ctx` | 11 | **0.50×** | DuckDB configuration faster at the median |
| Stress: `sym` | 11 | **1.09×** | SQLite configuration faster at the median |
| Stress: `calls` | 11 | **1.04×** | Similar median |
| Stress: `refs` | 11 | **1.10×** | SQLite configuration faster at the median |
| Stress: embedding query | 11 | **0.44×** | DuckDB configuration faster at the median |

For concrete analyzer examples, DuckDB took **41.29 s vs SQLite’s 24.74 s** on Catch2, and **105.88 s vs 65.44 s** on Django. LLVM is excluded from those paired comparisons because DuckDB failed.

These figures are individual observed samples, not confidence intervals. Most successful indexes have partial coverage, and query timings do not grade the quality or completeness of returned answers. No profiling evidence examined here establishes the cause of the observed speed differences.

## Recommended order

1. **Fix and reproduce the DuckDB LLVM CSV failure**, then validate rollback and a successful bounded LLVM index.
2. **Diagnose large-index query latency and unexpected reindexing**, with separate indexing and query measurements.
3. **Triage coverage by root cause**, prioritizing actual missing facts over intentional malformed fixtures and unsupported formats.
4. **Run a controlled paired benchmark** after those fixes: equal inputs and coverage, explicit component identities, warm-read checks, documented results and a `codira audit`. Weight frequent `ctx`, `calls`, `refs` and `sym` workflows alongside less frequent full and incremental indexes.

The existing runs establish the failures and measured behavior above; they do not establish that either backend is universally faster or that partial analyzer output is semantically correct.
