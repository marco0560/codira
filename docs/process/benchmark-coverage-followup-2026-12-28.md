# Benchmark coverage follow-up: JSON Lines and sampled include diagnostics

This focused follow-up uses the retained analyzer run described in the
[handoff](benchmark-handoff-2026-12-27.md). It does not reclassify the full
corpus or qualify a new benchmark campaign.

## Django JSON Lines fixture

The SQLite analyzer run's
`.artifacts/benchmarks/test-material/reliability-analyzer-20261210-r1/runs/reliability-analyzer-20261210-r1/stages/sqlite-structural/python-django/cov/attempt-1/0.stdout`
reports `tests/fixtures_regress/fixtures/sequence_empty_lines_jsonl.jsonl` as
failed on a blank first line. Django's `test_loaddata_empty_lines_jsonl` loads
the fixture successfully. The operator approved accepting blank lines globally
for JSON Lines; the JSON analyzer now accepts them, including empty streams,
while validating every nonblank line as strict JSON. A direct analyzer call
on the retained corpus fixture returns the `json` and `jsonl` facets. This
addresses one distinct failed file, not Django's separate intentionally invalid
Python test fixture or the other reasons its index remains partial.

## Sampled C++ include finding

The same run's `stages/sqlite-structural/c-inih/cov/attempt-1/0.stdout` reports
uncaptured dependencies for `cpp/INIReader.h`. Replaying the include-context
capture on the corpus file identifies `map`, `string`, `cstdint`, `vector`,
and `set` as external standard-library includes. The analyzer's capture is
restricted to repository-contained inputs; missing declarations can affect
analysis, so the warning remains. This single sample does not classify the
other include issues or prove whether benchmark configuration, corpus setup,
or analyzer behavior is responsible for any particular one of them.

For LLVM, `bolt/include/bolt/Core/AddressMap.h` includes
`llvm/MC/MCSymbol.h`. The retained profiles have no configured C++ include
roots: the dependency is missing under that configuration, but resolves with
`llvm/include`. LLVM's `llvm/CMakeLists.txt` defines that source include root;
its build also has a generated include directory. A deterministic five-file
sample (seed 1, sorted retained LLVM `.h`/`.cpp` include-warning paths) shows
that the root is not a generally qualified remedy: for `llvm/tools/opt/optdriver.cpp`
the captured-header count rose from 1 to 314 and unresolved dependency entries
from 51 to 782; for `clang-tools-extra/clang-tidy/modernize/PassByValueCheck.cpp`
the respective counts rose from 9 to 79 and 50 to 298. These are include-context
entries, not file or benchmark-stage counts. Two other sampled files were
unchanged; the fifth gained three captured headers and twelve unresolved
entries. Recursive capture materially changes the workload and may expose more
missing inputs. Do not infer the result for all 42,221 LLVM paths with include
warnings or configure this root globally without qualifying input correctness
and resource impact.

## Prometheus line-oriented fixture

The retained analyzer run reports `tsdb/testdata/20kseries.json` as malformed
JSON for both structural profiles. At the pinned revision
`3dd2b7bfcf1a06e9a0092d7050a6b81004845ab3`, `model/labels/test_utils.go`
reads this fixture one line at a time; all 20,000 lines parse as JSON records.
New benchmark preparations pin that reader and fixture and configure the exact
fixture path as JSON Lines. Existing prepared inventories remain valid without
the new rule. A direct analyzer call with the rule accepts the retained fixture;
this fixes one distinct failed file, not the four `_ping.json` files or other
coverage issues. Past campaign manifests and results are unchanged.

## Python lazy import syntax

The pinned CPython corpus is a Python 3.16 development checkout; its
`Doc/whatsnew/3.15.rst` identifies lazy imports as Python 3.15 syntax. In the
retained analyzer run, 74 CPython files had Python parser error diagnostics. A
focused replay of those files with the previous parser found 114 syntax
diagnostics, including 102 whose exact source span was `lazy`. After adding
targeted recovery for valid lazy import statements, the same parse-only replay
has 66 files without syntax diagnostics and 18 diagnostics across the remaining
eight files, six pointing at `lazy`. Recovery remains conservative when other
syntax errors prevent a complete parse. These counts do not measure extraction
quality for the full files or constitute a new benchmark run. Python 3.15 as a
whole remains outside the advertised tested target matrix.

## Remaining work

The retained analyzer run had 72 partial full-index stages and no qualified
full-index timing pairs. The JSON Lines change has not been measured in a new
campaign and does not establish complete supported-source coverage. LLVM's
other failed fixtures, include and parser diagnostics, memory and rollback
qualification, and the historical reindex investigation remain open; see the
handoff for evidence and limitations. No full benchmark was rerun.
