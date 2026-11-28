"""Contract tests for the test-material coverage triage helper."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from scripts.triage_test_material_coverage import classify_reason, triage_run

if TYPE_CHECKING:
    from pathlib import Path


def _write_json(path: Path, payload: dict[str, object]) -> None:
    """Write one JSON fixture.

    Parameters
    ----------
    path : pathlib.Path
        Destination fixture path.
    payload : dict[str, Any]
        JSON object to serialize.

    Returns
    -------
    None
        The fixture is available at ``path``.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


def test_classify_reason_preserves_overlapping_diagnostic_tags() -> None:
    """Expose include capture and parser recovery as separate dimensions.

    Parameters
    ----------
    None

    Returns
    -------
    None
        The primary category and overlapping tags remain explicit.
    """
    primary, tags = classify_reason(
        "Tree-sitter recovered from a syntax error; "
        "One or more include dependencies could not be captured; "
        "their declarations and macros may affect name lookup."
    )

    assert primary == "include_capture_limited"
    assert tags == ["include_capture_limited", "parser_recovery"]


def test_classify_reason_names_parser_errors_and_target_limits() -> None:
    """Keep syntax errors and declared-target limits visible as distinct types.

    Parameters
    ----------
    None

    Returns
    -------
    None
        Recognized diagnostics do not fall into the unknown bucket.
    """
    assert classify_reason("Python parser reported error syntax")[0] == (
        "parser_syntax_error"
    )
    assert (
        classify_reason(
            "type_alias_statement requires Python 3.12 but the declared target includes older versions"
        )[0]
        == "declared_target_version_limited"
    )
    assert (
        classify_reason(
            "Out-of-class method owner 'D' matches multiple conditional class occurrences"
        )[0]
        == "conditional_owner_ambiguous"
    )


def test_triage_run_keeps_failures_unsupported_and_unknowns_distinct(
    tmp_path: Path,
) -> None:
    """Group raw issues without declaring expectedness or completeness.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Isolated campaign fixture directory.

    Returns
    -------
    None
        Provenance, classifications, duplicate-stage observations, and
        unknown reasons remain reportable.
    """
    run_root = tmp_path / "run"
    _write_json(
        run_root / "identity.json",
        {
            "codira_commit": "abc123",
            "manifest_sha256": "manifest-digest",
            "runtime": {"version": "2.5.3"},
            "packages": {"codira": "2.5.3"},
        },
    )
    _write_json(
        run_root / "summary.json",
        {
            "execution_complete": True,
            "complete": False,
            "coverage_complete": False,
            "failed_stages": ["duckdb-structural/cpp-llvm-project/index-full"],
            "excluded_stages": [],
            "results": [
                {"status": "partial"},
                {"status": "failed"},
            ],
        },
    )
    rows = [
        {
            "path": "/corpus/Test_material_codira/cpp/llvm-project/a.cpp",
            "reason": "One or more include dependencies could not be captured; "
            "their declarations and macros may affect name lookup.",
        },
        {
            "path": "/corpus/Test_material_codira/cpp/llvm-project/b.txt",
            "reason": "no registered analyzer accepts this file type/content combination",
        },
        {
            "path": "/corpus/Test_material_codira/cpp/llvm-project/c.py",
            "reason": "analysis failed: invalid UTF-8",
        },
        {"path": "/outside/repo/file", "reason": "new diagnostic wording"},
    ]
    for stage in (
        "sqlite-structural/cpp-llvm-project",
        "duckdb-structural/cpp-llvm-project",
    ):
        cov_dir = run_root / "stages" / stage / "cov"
        _write_json(
            cov_dir / "result.json",
            {
                "key": f"{stage}/cov",
                "index_coverage": {
                    "scope": "selected analyzer-supported files",
                    "complete": False,
                },
            },
        )
        _write_json(
            cov_dir / "attempt-1" / "0.stdout",
            {"status": "incomplete", "results": rows},
        )

    report = triage_run(run_root)

    assert report["provenance"]["codira_commit"] == "abc123"  # type: ignore[index]
    assert report["coverage_scope"] == ["selected analyzer-supported files"]
    assert report["campaign_outcome"]["execution_complete"] is True  # type: ignore[index]
    assert report["campaign_outcome"]["complete"] is False  # type: ignore[index]
    assert report["classification_policy"][
        "no_category_is_accepted_or_excluded_by_this_report"
    ]  # type: ignore[index]
    counts = report["counts"]
    assert counts["stage_issue_observations"] == 8  # type: ignore[index]
    assert counts["primary_categories"] == {  # type: ignore[index]
        "failed": 2,
        "include_capture_limited": 2,
        "other_unclassified": 2,
        "unsupported": 2,
    }
    assert counts["diagnostic_tags"] == {  # type: ignore[index]
        "failed": 2,
        "include_capture_limited": 2,
        "unsupported": 2,
    }
    assert counts["distinct_corpus_path_pairs_by_primary_category"] == {  # type: ignore[index]
        "failed": 1,
        "include_capture_limited": 1,
        "other_unclassified": 1,
        "unsupported": 1,
    }
    assert report["unknown_reasons"] == [
        {"reason": "new diagnostic wording", "count": 2}
    ]
    assert len(report["provenance"]["coverage_outputs"]) == 2  # type: ignore[index]
    assert "findings" not in report
    detail = triage_run(run_root, include_findings=True)
    findings = detail["findings"]
    assert isinstance(findings, list)
    assert len(findings) == 4
    assert all(item["observations"] == 2 for item in findings)
    assert any(item["path"] == "/outside/repo/file" for item in findings)
