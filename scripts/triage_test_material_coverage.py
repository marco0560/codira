"""Summarize retained test-material coverage diagnostics without adjudication."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

type JsonObject = dict[str, object]

_CORPUS_ROOT_NAME = "Test_material_codira"
_REASON_MARKERS = {
    "failed": ("analysis failed:",),
    "unsupported": (
        "no registered analyzer accepts this file type/content combination",
    ),
    "include_capture_limited": (
        "one or more include dependencies could not be captured",
    ),
    "parser_recovery": ("tree-sitter recovered from a syntax error",),
    "parser_syntax_error": (
        "tree-sitter reported error syntax",
        "python parser reported error syntax",
    ),
    "declared_target_version_limited": (
        "requires python 3.10 but the declared target includes older versions",
        "requires python 3.12 but the declared target includes older versions",
    ),
    "conditional_owner_ambiguous": ("matches multiple conditional class occurrences",),
    "callable_macro_limited": ("source-defined callable macros were not expanded",),
    "conditional_coverage_limited": (
        "not all independent conditional combinations were enumerated",
        "some written conditional alternatives are not representable",
    ),
}
_PRIMARY_PRECEDENCE = (
    "failed",
    "unsupported",
    "include_capture_limited",
    "parser_recovery",
    "parser_syntax_error",
    "declared_target_version_limited",
    "conditional_owner_ambiguous",
    "callable_macro_limited",
    "conditional_coverage_limited",
)


def classify_reason(reason: str) -> tuple[str, list[str]]:
    """Classify explicit failure and known diagnostic markers.

    Parameters
    ----------
    reason : str
        Raw coverage reason from Codira's ``cov`` JSON output.

    Returns
    -------
    tuple[str, list[str]]
        One mutually exclusive primary category and every matching diagnostic
        tag. Unknown prose remains ``other_unclassified``.
    """
    normalized = reason.casefold()
    tags = [
        category
        for category, markers in _REASON_MARKERS.items()
        if any(marker in normalized for marker in markers)
    ]
    primary = next(
        (category for category in _PRIMARY_PRECEDENCE if category in tags),
        "other_unclassified",
    )
    return primary, tags


def _load_json(path: Path) -> JsonObject:
    """Read one JSON object from a retained campaign artifact.

    Parameters
    ----------
    path : pathlib.Path
        Artifact path to read.

    Returns
    -------
    dict[str, object]
        Parsed JSON object.

    Raises
    ------
    TypeError
        If the JSON root is not an object.
    """
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        message = f"JSON root is not an object: {path}"
        raise TypeError(message)
    return value


def _sha256(path: Path) -> str:
    """Return the SHA-256 digest of a retained file.

    Parameters
    ----------
    path : pathlib.Path
        File to hash.

    Returns
    -------
    str
        Lowercase SHA-256 digest.
    """
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _corpus_for_path(raw_path: object) -> str:
    """Map a diagnostic path to its two-component test-material corpus name.

    Parameters
    ----------
    raw_path : object
        Diagnostic path as recorded by the coverage command.

    Returns
    -------
    str
        Corpus key, or ``unmapped`` when the retained path is outside the
        expected test-material root.
    """
    if not isinstance(raw_path, str):
        return "unmapped"
    parts = Path(raw_path).parts
    try:
        root_index = parts.index(_CORPUS_ROOT_NAME)
    except ValueError:
        return "unmapped"
    if len(parts) <= root_index + 2:
        return "unmapped"
    return "/".join(parts[root_index + 1 : root_index + 3])


def triage_run(run_root: Path, *, include_findings: bool = False) -> JsonObject:
    """Build a provenance-bound, non-adjudicating coverage inventory.

    Parameters
    ----------
    run_root : pathlib.Path
        Immutable benchmark run directory containing identity, summary, and
        ``stages/**/cov/attempt-*/*.stdout`` artifacts.
    include_findings : bool, optional
        Include individual path and reason pairs with their observation counts.

    Returns
    -------
    dict[str, object]
        Deterministic diagnostic counts, raw-file hashes, run provenance, and
        explicit unknowns. The result never treats a category as accepted or
        declares coverage complete.

    Raises
    ------
    FileNotFoundError
        If the run identity, summary, or coverage outputs are missing.
    TypeError
        If retained JSON evidence has an unexpected shape.
    """
    run_root = run_root.resolve()
    identity_path = run_root / "identity.json"
    summary_path = run_root / "summary.json"
    identity = _load_json(identity_path)
    summary = _load_json(summary_path)
    coverage_paths = sorted(run_root.glob("stages/**/cov/attempt-*/*.stdout"))
    if not coverage_paths:
        message = f"no coverage outputs under {run_root}"
        raise FileNotFoundError(message)

    primary_counts: Counter[str] = Counter()
    tag_counts: Counter[str] = Counter()
    corpus_counts: dict[str, Counter[str]] = defaultdict(Counter)
    reason_counts: Counter[str] = Counter()
    unknown_reasons: Counter[str] = Counter()
    distinct_by_category: dict[str, set[tuple[str, str]]] = defaultdict(set)
    findings: Counter[tuple[str, str, str, str]] = Counter()
    issue_observation_count = 0
    raw_provenance: list[JsonObject] = []
    coverage_scopes: set[str] = set()

    for stdout_path in coverage_paths:
        payload = _load_json(stdout_path)
        results = payload.get("results")
        if not isinstance(results, list):
            message = f"coverage results are not a list: {stdout_path}"
            raise TypeError(message)
        cov_dir = stdout_path.parent.parent
        stage_dir = cov_dir.parent
        stage_record_path = cov_dir / "result.json"
        stage_key = str(stage_dir.relative_to(run_root / "stages"))
        stage_record = (
            _load_json(stage_record_path) if stage_record_path.exists() else {}
        )
        coverage = stage_record.get("index_coverage")
        if isinstance(coverage, dict) and isinstance(coverage.get("scope"), str):
            coverage_scopes.add(str(coverage["scope"]))
        raw_provenance.append(
            {
                "stage": stage_key,
                "path": str(stdout_path),
                "sha256": _sha256(stdout_path),
                "issue_rows": len(results),
            }
        )
        for item in results:
            if not isinstance(item, dict):
                message = f"coverage result is not an object: {stdout_path}"
                raise TypeError(message)
            raw_reason = item.get("reason")
            reason = raw_reason if isinstance(raw_reason, str) else ""
            primary, tags = classify_reason(reason)
            raw_path = item.get("path")
            corpus = _corpus_for_path(raw_path)
            primary_counts[primary] += 1
            issue_observation_count += 1
            corpus_counts[corpus][primary] += 1
            reason_counts[reason] += 1
            for tag in tags:
                tag_counts[tag] += 1
            if primary == "other_unclassified":
                unknown_reasons[reason or "<missing reason>"] += 1
            if isinstance(raw_path, str):
                distinct_by_category[primary].add((corpus, raw_path))
            if include_findings:
                path = raw_path if isinstance(raw_path, str) else "<missing path>"
                findings[(corpus, path, reason, primary)] += 1

    results = summary.get("results")
    if not isinstance(results, list):
        message = f"summary results are not a list: {summary_path}"
        raise TypeError(message)
    excluded_stages = summary.get("excluded_stages")
    stage_status_counts = Counter(
        str(item.get("status", "unknown")) for item in results if isinstance(item, dict)
    )
    report: JsonObject = {
        "schema_version": 1,
        "run_root": str(run_root),
        "provenance": {
            "codira_commit": identity.get("codira_commit"),
            "manifest_sha256": identity.get("manifest_sha256"),
            "runtime": identity.get("runtime"),
            "packages": identity.get("packages"),
            "identity_sha256": _sha256(identity_path),
            "summary_sha256": _sha256(summary_path),
            "coverage_outputs": raw_provenance,
        },
        "campaign_outcome": {
            "execution_complete": summary.get("execution_complete"),
            "complete": summary.get("complete"),
            "coverage_complete": summary.get("coverage_complete"),
            "failed_stages": summary.get("failed_stages", []),
            "excluded_stage_count": len(excluded_stages)
            if isinstance(excluded_stages, list)
            else None,
            "stage_status_counts": dict(sorted(stage_status_counts.items())),
        },
        "coverage_scope": sorted(coverage_scopes),
        "classification_policy": {
            "primary_category_precedence": list(_PRIMARY_PRECEDENCE)
            + ["other_unclassified"],
            "tag_counts_are_overlapping": True,
            "no_category_is_accepted_or_excluded_by_this_report": True,
            "no_coverage_completeness_claim": True,
            "issue_rows_are_stage_observations_and_may_repeat_paths": True,
        },
        "counts": {
            "stage_issue_observations": issue_observation_count,
            "primary_categories": dict(sorted(primary_counts.items())),
            "diagnostic_tags": dict(sorted(tag_counts.items())),
            "distinct_corpus_path_pairs_by_primary_category": {
                key: len(value) for key, value in sorted(distinct_by_category.items())
            },
            "by_corpus": {
                corpus: dict(sorted(counts.items()))
                for corpus, counts in sorted(corpus_counts.items())
            },
        },
        "reason_counts": [
            {"reason": reason, "count": count}
            for reason, count in sorted(
                reason_counts.items(), key=lambda pair: (-pair[1], pair[0])
            )
        ],
        "unknown_reasons": [
            {"reason": reason, "count": count}
            for reason, count in sorted(
                unknown_reasons.items(), key=lambda pair: (-pair[1], pair[0])
            )
        ],
    }
    if include_findings:
        report["findings"] = [
            {
                "corpus": corpus,
                "path": path,
                "reason": reason,
                "primary_category": category,
                "diagnostic_tags": classify_reason(reason)[1],
                "observations": count,
            }
            for (corpus, path, reason, category), count in sorted(findings.items())
        ]
    return report


def main() -> int:
    """Run the coverage triage command.

    Parameters
    ----------
    None

    Returns
    -------
    int
        Process status; malformed or incomplete evidence returns nonzero.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_root", type=Path, help="immutable benchmark run directory")
    parser.add_argument(
        "--include-findings", action="store_true", help="include individual paths"
    )
    args = parser.parse_args()
    try:
        report = triage_run(args.run_root, include_findings=args.include_findings)
    except (OSError, TypeError, ValueError, json.JSONDecodeError) as error:
        parser.error(str(error))
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
