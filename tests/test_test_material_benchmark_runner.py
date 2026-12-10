"""Offline regressions for local runner outcome classification and checkpoints.

Parameters
----------
None

Returns
-------
None
    Tests validate retained outcomes and terminal progress without campaigns.
"""

from __future__ import annotations

import hashlib
import importlib
import importlib.metadata
import json
import platform
import subprocess
import tomllib
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, TextIO
from unittest.mock import Mock

import pytest

from scripts import run_test_material_benchmarks as RUNNER

if TYPE_CHECKING:
    from collections.abc import Callable


def test_stage_progress_numbers_measurements_and_prunes_exclusions(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Show pending counts and current timestamps without numbering skips.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Empty campaign root.
    capsys : pytest.CaptureFixture[str]
        Captured terminal output.
    monkeypatch : pytest.MonkeyPatch
        Supplies a clock that advances for each outcome.

    Returns
    -------
    None
        Numbered outcomes reach zero and similarly named groups stay separate.
    """
    instants = [
        datetime(2026, 10, 12, 12, 30, second, tzinfo=UTC) for second in range(4)
    ]
    clock = Mock(now=Mock(side_effect=instants))
    monkeypatch.setattr(RUNNER, "datetime", clock)
    timestamps = [
        instant.astimezone().isoformat(sep=" ", timespec="seconds")
        for instant in instants
    ]
    progress = RUNNER.StageProgress(
        {"a/index", "a/query", "ab/index", "plugins"}, tmp_path, False
    )
    progress.report("a/index", "failed")
    progress.omit("a", "unusable index")
    progress.report("a/queries", "excluded: unusable index", measured=False)
    progress.report("ab/index", "partial")
    progress.report("plugins", "passed")
    assert capsys.readouterr().out.splitlines() == [
        f"[1; 3; {timestamps[0]}] a/index failed",
        f"[skip; 2; {timestamps[1]}] a/query excluded: unusable index",
        f"[2; 1; {timestamps[2]}] ab/index partial",
        f"[3; 0; {timestamps[3]}] plugins passed",
    ]


@pytest.mark.parametrize("retry_failed", [False, True])
def test_stage_progress_resume_matches_checkpoint_policy(
    tmp_path: Path, retry_failed: bool
) -> None:
    """Count only stages that execution will actually retry on unchanged resume.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Retained stage evidence.
    retry_failed : bool
        Explicit operator retry option.

    Returns
    -------
    None
        Partial success stays retained and interrupted tests remain pending.
    """
    for status in (
        "passed",
        "empty",
        "partial",
        "partial_empty",
        "failed",
        "interrupted",
        "excluded",
    ):
        record = tmp_path / "stages" / status / "result.json"
        RUNNER.write(record, {"status": status})
    progress = RUNNER.StageProgress(
        {
            "passed",
            "empty",
            "partial",
            "partial_empty",
            "failed",
            "interrupted",
            "excluded",
            "new",
        },
        tmp_path,
        retry_failed,
    )
    expected = {"interrupted", "new"}
    if retry_failed:
        expected.update({"failed", "excluded"})
    assert progress.pending == expected
    assert progress.completed == 0


def test_resume_retained_mcp_omits_nested_evidence(tmp_path: Path) -> None:
    """Exclude child evidence when its retained MCP parent will not run.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Parent checkpoint with an interrupted evidence child.

    Returns
    -------
    None
        Explicit retry does not count a child bypassed by checkpoint reuse.
    """
    root = tmp_path / "run"
    RUNNER.write(root / "stages/member/mcp/result.json", {"status": "partial"})
    RUNNER.write(
        root / "stages/member/mcp/cli-evidence/result.json", {"status": "interrupted"}
    )
    progress = RUNNER.StageProgress(
        {"member/mcp", "member/mcp/cli-evidence"}, root, True
    )
    assert progress.pending == set()


@pytest.mark.parametrize("extended", [False, True])
def test_progress_inventory_matches_repository_execution_paths(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, extended: bool
) -> None:
    """Keep progress planning aligned with both profiles and stress schedulers.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Isolated fake manifest and symbol payload.
    monkeypatch : pytest.MonkeyPatch
        Replaces all measured invocations with deterministic outcomes.
    extended : bool
        Select analyzer-style or stress execution paths.

    Returns
    -------
    None
        Actual successful repository stage keys match the planned inventory.
    """
    profiles = [
        {"id": "sqlite", "embeddings": False},
        {"id": "duckdb", "embeddings": True},
    ]
    repo = {
        "label": "fixture",
        "path": str(tmp_path),
        "configs": {"sqlite": "config.toml", "duckdb": "config.toml"},
        "repetitions": 3,
        "query": "answer",
    }
    spec = {
        "temporary_root": str(tmp_path),
        "profiles": profiles,
        "repositories": [repo],
        "extended": extended,
        "daemon_repository": "fixture",
    }
    manifest = tmp_path / "manifest.json"
    RUNNER.write(manifest, spec)
    output = tmp_path / "symbols.json"
    RUNNER.write(output, {"symbols": [{"type": "function", "name": "answer"}]})
    campaign = RUNNER.Campaign(manifest, tmp_path / "run", False)
    actual: set[str] = set()

    def simulate(key: str, argv: list[str], *, repeats: int = 1) -> dict[str, Any]:
        """Collect stage identities without launching benchmark commands.

        Parameters
        ----------
        key : str
            Measured stage identity.
        argv : list of str
            Unexecuted argument vector.
        repeats : int, optional
            Requested samples within one stage.

        Returns
        -------
        dict
            Complete structural and embedding prerequisites plus symbol output.
        """
        actual.add(key)
        return {
            "key": key,
            "status": "passed",
            "usable": True,
            "embedding_complete": True,
            "index_coverage": {
                "attempted_file_count": 1,
                "indexed_file_count": 1,
                "failed_file_count": 0,
                "complete": True,
                "usable": True,
                "failed_paths": [],
            },
            "stdout": str(output),
        }

    monkeypatch.setattr(campaign, "command", simulate)
    planned = RUNNER.planned_stage_keys(spec)
    for profile in profiles:
        assert campaign.repository(repo, profile) is not None
        prefix = str(profile["id"]) + "/fixture/"
        expected = {key for key in planned if key.startswith(prefix)}
        if extended:
            expected.difference_update({prefix + "mcp", prefix + "mcp/cli-evidence"})
        assert {key for key in actual if key.startswith(prefix)} == expected
    assert ("family/mcp/cli-evidence" in planned) == extended
    assert ("daemons/fixture/foreground" in planned) == extended
    assert ("installer" in planned) == extended


@pytest.mark.parametrize(
    ("argv", "stdout", "stderr", "code", "status"),
    [
        (
            ["codira", "refs", "name", "--json"],
            '{"status":"no_matches","results":[]}',
            "",
            1,
            "empty",
        ),
        (
            ["codira", "calls", "name", "--tree", "--dot"],
            "No call edges found for caller: name\n",
            "",
            1,
            "empty",
        ),
        (
            ["codira", "refs", "name", "--json"],
            '{"status":"no_matches"}',
            "",
            2,
            "failed",
        ),
        (["codira", "sym", "name", "--json"], "broken JSON", "", 0, "failed"),
        (
            ["codira", "index", "--json"],
            '{"summary":{"failed":2},"failures":[{"reason":"duplicate stable_id"}],"index_coverage":{"usable":true,"partial":true,"complete":false}}',
            "",
            0,
            "partial",
        ),
        (["codira", "index", "--json"], '{"summary":{"failed":0}}', "", 0, "passed"),
        (["codira", "index", "--json"], '{"status":"ok"}', "", 0, "failed"),
        (
            ["codira", "ctx", "name", "--json"],
            '{"status":"ok","results":[]}',
            "[codira] Index stale — rebuilding...\n",
            0,
            "invalid_measurement",
        ),
        (["codira", "ctx", "name", "--json"], '{"status":"error"}', "", 0, "failed"),
    ],
)
def test_outcomes(
    argv: list[str], stdout: str, stderr: str, code: int, status: str
) -> None:
    """Distinguish legitimate absence, partial analysis and execution errors.

    Parameters
    ----------
    argv : list of str
        Recorded invocation shape.
    stdout, stderr : str
        Representative retained outputs.
    code : int
        Process exit status.
    status : str
        Required classification.

    Returns
    -------
    None
        Assertions reject incorrect promotion or failure labeling.
    """
    result = RUNNER.classify_sample(argv, stdout, stderr, code)
    assert result["status"] == status
    assert result["timing_valid"] == (status in {"passed", "empty"})


def test_expected_invalid_fixture_requires_pinned_source_and_diagnostic(
    tmp_path: Path,
) -> None:
    """Accept one exact deliberate syntax failure while retaining raw evidence.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Isolated source tree for the manifest-bound fixture.

    Returns
    -------
    None
        Exact identity passes; changed source, path, type, or diagnostic does not.
    """
    root = tmp_path / "cpython"
    source = root / "Lib/test/tokenizedata/bad_coding.py"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"# coding: uft-8\n")
    relative = "Lib/test/tokenizedata/bad_coding.py"
    reason = f"unknown encoding for '{source}': uft-8"
    fixture = {
        "path": relative,
        "sha256": RUNNER.digest(source),
        "analyzer_name": "python",
        "error_type": "SyntaxError",
        "diagnostic": "unknown encoding for '{repository}/Lib/test/tokenizedata/bad_coding.py': uft-8",
    }
    repo: dict[str, Any] = {
        "label": "cpython",
        "path": str(root),
        "expected_invalid_files": [fixture],
    }
    assert RUNNER.expected_invalid_fixtures(repo) == {relative: fixture}

    sample: dict[str, Any] = {
        "status": "partial",
        "analysis_failures": [
            {
                "path": str(source),
                "analyzer_name": "python",
                "error_type": "SyntaxError",
                "reason": reason,
            }
        ],
        "failed_files": 1,
        "index_coverage": {
            "usable": True,
            "partial": True,
            "complete": False,
            "failed_file_count": 1,
            "failed_paths": [relative],
            "issue_count": 17,
        },
    }
    RUNNER.accept_expected_invalid_index(sample, repo, root)
    assert sample["status"] == "partial"
    assert sample["expected_invalid_fixture_status"]["eligibility"] == "eligible"
    assert sample["expected_invalid_fixture_status"]["matched_failures"] == [
        {**fixture, "reason": reason}
    ]
    assert sample["analysis_failures"][0]["reason"] == reason
    assert sample["index_coverage"]["failed_file_count"] == 1
    assert sample["index_coverage"]["failed_paths"] == [relative]
    assert sample["index_coverage"]["partial"] is True
    assert sample["index_coverage"]["issue_count"] == 17

    alias = root / "Lib/test/tokenizedata/alias.py"
    alias.symlink_to(source)
    assert RUNNER.logical_repository_path(str(alias), root) == (
        "Lib/test/tokenizedata/alias.py"
    )
    outside = tmp_path / "outside.py"
    outside.write_bytes(source.read_bytes())
    escape = root / "Lib/test/tokenizedata/escape.py"
    escape.symlink_to(outside)
    assert RUNNER.logical_repository_path(str(escape), root) is None
    aliased: dict[str, Any] = {
        "status": "partial",
        "analysis_failures": [
            {
                "path": str(alias),
                "analyzer_name": "python",
                "error_type": "SyntaxError",
                "reason": reason,
            }
        ],
        "index_coverage": {
            "partial": True,
            "failed_file_count": 1,
            "failed_paths": ["Lib/test/tokenizedata/alias.py"],
        },
    }
    RUNNER.accept_expected_invalid_index(aliased, repo, root)
    assert "expected_invalid_fixture_status" not in aliased

    recovery_fixture = {
        **fixture,
        "error_type": "TreeSitterSyntaxRecovery",
        "diagnostic": "Tree-sitter recovered from a syntax error",
    }
    issue_payload = tmp_path / "index.json"
    RUNNER.write(
        issue_payload,
        {
            "coverage_issues": [
                {
                    "path": str(source),
                    "reason": "Tree-sitter recovered from a syntax error",
                }
            ]
        },
    )
    recovered: dict[str, Any] = {
        "status": "partial",
        "stdout": str(issue_payload),
        "analysis_failures": [],
        "index_coverage": {
            "partial": True,
            "complete": False,
            "failed_file_count": 0,
            "failed_paths": [],
            "issue_count": 1,
        },
    }
    RUNNER.accept_expected_invalid_index(
        recovered,
        {**repo, "expected_invalid_files": [recovery_fixture]},
        root,
    )
    assert recovered["status"] == "partial"
    assert "expected_invalid_fixture_status" not in recovered
    assert recovered["index_coverage"]["partial"] is True
    assert recovered["index_coverage"]["failed_file_count"] == 0

    unexpected: dict[str, Any] = {
        **recovered,
        "status": "partial",
        "index_coverage": {
            "partial": True,
            "failed_file_count": 0,
            "failed_paths": [],
        },
    }
    RUNNER.write(
        issue_payload,
        {
            "coverage_issues": [
                {"path": str(source), "reason": "a new parser diagnostic"}
            ]
        },
    )
    RUNNER.accept_expected_invalid_index(
        unexpected,
        {**repo, "expected_invalid_files": [recovery_fixture]},
        root,
    )
    assert unexpected["status"] == "partial"
    assert "expected_invalid_fixture_status" not in unexpected

    other_source = root / "Lib/test/tokenizedata/other.py"
    other_source.write_bytes(source.read_bytes())
    for field, value in (
        ("path", "Lib/test/tokenizedata/other.py"),
        ("analyzer_name", "javascript"),
        ("error_type", "ParserError"),
        ("diagnostic", "a different diagnostic"),
    ):
        changed = {
            **fixture,
            field: value,
            "sha256": RUNNER.digest(other_source)
            if field == "path"
            else fixture["sha256"],
        }
        mismatch_repo = {**repo, "expected_invalid_files": [changed]}
        mismatch: dict[str, Any] = {
            "status": "partial",
            "analysis_failures": sample["analysis_failures"],
            "index_coverage": {
                "partial": True,
                "failed_file_count": 1,
                "failed_paths": [relative],
            },
        }
        RUNNER.accept_expected_invalid_index(mismatch, mismatch_repo, root)
        assert mismatch["status"] == "partial"

    source.write_bytes(b"# coding: utf-8\n")
    with pytest.raises(ValueError, match="source digest mismatch"):
        RUNNER.expected_invalid_fixtures(repo)


def test_expected_invalid_cov_diagnostic_requires_exact_fixture_identity(
    tmp_path: Path,
) -> None:
    """Record parser recovery only for a declared byte-identical bad fixture.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Isolated source and retained coverage output.

    Returns
    -------
    None
        Exact diagnostics are annotated while nearby diagnostics stay raw.
    """
    root = tmp_path / "corpus"
    source = root / "tests/bad.py"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"def broken(:\n    pass\n")
    relative = "tests/bad.py"
    fixture = {
        "path": relative,
        "sha256": RUNNER.digest(source),
        "analyzer_name": "python",
        "error_type": "TreeSitterSyntaxRecovery",
        "diagnostic": "Tree-sitter recovered from a syntax error",
    }
    repo = {"label": "fixture", "path": str(root), "expected_invalid_files": [fixture]}
    output = tmp_path / "cov.json"
    RUNNER.write(
        output,
        {
            "results": [
                {
                    "path": str(source),
                    "reason": "Tree-sitter recovered from a syntax error",
                },
                {
                    "path": str(source),
                    "reason": "a different parser finding",
                },
            ]
        },
    )
    sample: dict[str, Any] = {"stdout": str(output), "status": "passed"}
    RUNNER.annotate_expected_cov_diagnostics(sample, repo, root)
    assert sample["expected_invalid_diagnostics"] == [fixture]
    assert sample["status"] == "passed"

    changed = {**fixture, "diagnostic": "an unrelated diagnostic"}
    mismatch: dict[str, Any] = {"stdout": str(output), "status": "passed"}
    RUNNER.annotate_expected_cov_diagnostics(
        mismatch, {**repo, "expected_invalid_files": [changed]}, root
    )
    assert "expected_invalid_diagnostics" not in mismatch


def test_realistic_index_schema_uses_config_bound_analyzer_glob_inventory(
    tmp_path: Path,
) -> None:
    """Fail closed when index evidence lacks analyzer globs for unsupported rows.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Isolated source, index receipt and run result.

    Returns
    -------
    None
    The retained index schema omits analyzer capabilities. A separate inventory
    collected under the generated config allows an unrelated unsupported suffix
    to be skipped while the raw index result remains partial.
    """
    root = tmp_path / "cpython"
    source = root / "Lib/test/tokenizedata/bad_coding.py"
    other = root / "Lib/test/fixture.txt"
    source.parent.mkdir(parents=True)
    other.parent.mkdir(parents=True, exist_ok=True)
    source.write_bytes(b"# coding: uft-8\n")
    other.write_text("def good():\n    return True\n")
    relative = "Lib/test/tokenizedata/bad_coding.py"
    reason = f"unknown encoding for '{source}': uft-8"
    fixture = {
        "path": relative,
        "sha256": RUNNER.digest(source),
        "analyzer_name": "python",
        "error_type": "SyntaxError",
        "diagnostic": "unknown encoding for '{repository}/Lib/test/tokenizedata/bad_coding.py': uft-8",
    }
    repo: dict[str, Any] = {
        "label": "cpython",
        "path": str(root),
        "expected_invalid_files": [fixture],
    }
    payload = {
        "schema_version": "2.0",
        "command": "index",
        "status": "ok",
        "summary": {"indexed": 1, "failed": 1},
        "failures": [
            {
                "path": str(source),
                "analyzer_name": "python",
                "error_type": "SyntaxError",
                "reason": reason,
            }
        ],
        "coverage_issues": [
            {
                "path": str(source),
                "suffix": ".py",
                "reason": "analysis failed: " + reason,
            },
            {
                "path": str(other),
                "suffix": ".txt",
                "reason": "no registered analyzer accepts this file type/content combination",
            },
        ],
        "index_coverage": {
            "usable": True,
            "partial": True,
            "complete": False,
            "failed_file_count": 1,
            "failed_paths": [relative],
        },
    }
    receipt = tmp_path / "index.stdout"
    RUNNER.write(receipt, payload)
    sample = RUNNER.classify_sample(
        ["codira", "index", "--full", "--json"],
        receipt.read_text(),
        "",
        0,
    )
    sample["stdout"] = str(receipt)
    raw_coverage = dict(sample["index_coverage"])
    expected_config_digest = "b" * 64
    inventory: dict[str, Any] = {
        "status": "passed",
        "revision": "a" * 40,
        "profile": "sqlite",
        "config_sha256": expected_config_digest,
        "sha256": "c" * 64,
        "analyzers": [
            {"name": "python", "version": "1", "discovery_globs": ["**/*.py"]}
        ],
    }
    repo["revision"] = "a" * 40
    repo["expected_invalid_fixture_context"] = {
        "plan_config_sha256": {"sqlite": expected_config_digest}
    }
    RUNNER.accept_expected_invalid_index(sample, repo, root, inventory)
    assert sample["status"] == "partial"
    assert sample["expected_invalid_fixture_status"]["eligibility"] == "eligible"
    assert (
        sample["expected_invalid_fixture_status"]["analyzer_inventory_sha256"]
        == "c" * 64
    )
    assert (
        sample["expected_invalid_fixture_status"]["matched_failures"][0]["path"]
        == relative
    )
    assert sample["index_coverage"] == raw_coverage

    missing_inventory = {**sample}
    missing_inventory.pop("expected_invalid_fixture_status")
    RUNNER.accept_expected_invalid_index(missing_inventory, repo, root)
    assert (
        missing_inventory["expected_invalid_fixture_status"]["eligibility"]
        == "ineligible"
    )
    assert missing_inventory["index_coverage"] == raw_coverage


@pytest.mark.parametrize(
    ("relative_path", "discovery_glob"),
    [
        ("package-lock.json", "package*.json"),
        ("archive.tar.gz", "*.tar.gz"),
        ("crates/vim/test_data/test_a.json", "**/crates/vim/test_data/*.json"),
    ],
)
def test_unsupported_issue_globs_match_actual_path_not_fabricated_suffix(
    tmp_path: Path, relative_path: str, discovery_glob: str
) -> None:
    """Keep name and compound-suffix issues unexpected when actual globs match.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Isolated repository root.
    relative_path, discovery_glob : str
        Actual issue path and declared analyzer glob.

    Returns
    -------
    None
        Matching paths stay unexpected, including root-relative ``**`` rules.
    """
    root = tmp_path / "repo"
    source = root / relative_path
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text("{}\n")
    matched = RUNNER.match_expected_coverage_diagnostics(
        [
            {
                "path": str(source),
                "suffix": source.suffix,
                "reason": "no registered analyzer accepts this file type/content combination",
            }
        ],
        [{"name": "json", "discovery_globs": [discovery_glob]}],
        {},
        root,
    )
    assert matched is None


def test_extensionless_unsupported_rows_check_active_interpreter_and_readability(
    tmp_path: Path,
) -> None:
    """Keep supported shebang routes and ambiguous reads ineligible.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Isolated repository containing extensionless candidates.

    Returns
    -------
    None
        Python shebang and unreadable rows fail closed; plain text is skippable.
    """
    root = tmp_path / "repo"
    script = root / "Tools/check"
    script.parent.mkdir(parents=True)
    script.write_text("#!/usr/bin/env -S python3 -I\nprint('ok')\n")
    analyzers = [
        {"name": "python", "discovery_globs": ["*.py"]},
        {"name": "bash", "discovery_globs": ["*.sh"]},
        {"name": "javascript", "discovery_globs": ["*.js"]},
    ]

    def check(path: Path) -> list[dict[str, str]] | None:
        return RUNNER.match_expected_coverage_diagnostics(
            [
                {
                    "path": str(path),
                    "suffix": path.suffix,
                    "reason": "no registered analyzer accepts this file type/content combination",
                }
            ],
            analyzers,
            {},
            root,
        )

    assert check(script) is None

    readme = root / "README"
    readme.write_text("Ordinary extensionless documentation.\n")
    assert check(readme) == []

    unreadable = root / "cannot-read"
    unreadable.mkdir()
    assert check(unreadable) is None


def test_analyzer_inventory_probe_binds_active_globs_to_config_and_revision(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Retain the authoritative analyzer profile without scanning corpus files.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Isolated generated config.
    monkeypatch : pytest.MonkeyPatch
        Provides a deterministic child probe response.

    Returns
    -------
    None
        Probe argv/environment, config digest, revision and analyzer data are bound.
    """
    config = tmp_path / "profile.toml"
    config.write_text("[repository_scope]\ninclude_tracked_paths = []\n")
    observed: dict[str, Any] = {}

    class Result:
        returncode = 0
        stdout = '[{"name":"python","version":"1.2","discovery_globs":["**/*.py"]}]'

    def fake_run(argv: list[str], **kwargs: Any) -> Result:
        observed["argv"] = argv
        observed["env"] = kwargs["env"]
        return Result()

    monkeypatch.setattr(subprocess, "run", fake_run)
    inventory = RUNNER.collect_active_analyzer_inventory(
        tmp_path,
        config,
        {"XDG_CONFIG_HOME": "/campaign/profile"},
        "d" * 40,
        "sqlite",
    )
    assert inventory["status"] == "passed"
    assert inventory["revision"] == "d" * 40
    assert inventory["profile"] == "sqlite"
    assert inventory["config_sha256"] == RUNNER.digest(config)
    assert inventory["analyzers"][0]["discovery_globs"] == ["**/*.py"]
    assert len(inventory["sha256"]) == 64
    assert observed["env"] == {"XDG_CONFIG_HOME": "/campaign/profile"}
    assert observed["argv"][-2:] == [str(tmp_path), str(config)]


def test_campaign_exit_accepts_only_explicitly_eligible_expected_fixture_partial() -> (
    None
):
    """Exclude eligible fixture-only partials from process failure status.

    Parameters
    ----------
    None

    Returns
    -------
    None
        Unverified partials remain nonzero.
    """
    accepted = {
        "key": "sqlite/repo/index-full",
        "status": "partial",
        "expected_invalid_fixture_status": {"eligibility": "eligible"},
    }
    unexpected = {"key": "sqlite/other/index-full", "status": "partial"}
    assert RUNNER.campaign_exit_status([accepted]) == 0
    assert RUNNER.campaign_exit_status([accepted, unexpected]) == 2


def test_runtime_drift_retains_failed_checkpoint_and_stops(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Stop a campaign when the installed plugin fingerprint changes.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Disposable manifest and campaign root.
    monkeypatch : pytest.MonkeyPatch
        Supplies fresh runtime snapshots without changing installed packages.

    Returns
    -------
    None
        Drift is recorded durably and cannot be reported as a successful run.
    """
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"temporary_root": str(tmp_path)}))
    root = tmp_path / "run"
    campaign = RUNNER.Campaign(manifest, root, False)
    expected: dict[str, object] = {"plugin_sources": {"duckdb": "old"}}
    monkeypatch.setattr(RUNNER, "runtime_identity_snapshot", lambda: expected)
    assert not RUNNER.stop_on_runtime_drift(campaign, root, expected)
    monkeypatch.setattr(
        RUNNER,
        "runtime_identity_snapshot",
        lambda: {"plugin_sources": {"duckdb": "new"}},
    )
    assert RUNNER.stop_on_runtime_drift(campaign, root, expected)
    receipt = json.loads(
        (root / "stages/runtime-integrity/check/result.json").read_text()
    )
    assert receipt["status"] == "failed"
    assert "plugin_sources" in receipt["reason"]
    summary = json.loads((root / "summary.json").read_text())
    assert summary["complete"] is False
    assert RUNNER.campaign_exit_status(summary["results"]) == 1

    campaign.expected_runtime = expected
    process = Mock()
    monkeypatch.setattr(subprocess, "Popen", process)
    with pytest.raises(RuntimeError, match="runtime changed before"):
        campaign.command("sqlite/repo/next", ["codira", "sym", "--json"])
    process.assert_not_called()


def test_runtime_drift_during_command_keeps_attempt_and_prevents_next_command(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Stop immediately after a measured command changes runtime identity.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Disposable manifest and campaign root.
    monkeypatch : pytest.MonkeyPatch
        Simulates a successful command and a subsequent plugin change.

    Returns
    -------
    None
        The first attempt and failed integrity checkpoint remain durable.
    """
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"temporary_root": str(tmp_path)}))
    root = tmp_path / "run"
    campaign = RUNNER.Campaign(manifest, root, False)
    expected: dict[str, object] = {"plugin_sources": {"duckdb": "old"}}
    campaign.expected_runtime = expected
    snapshot = Mock(side_effect=[expected, {"plugin_sources": {"duckdb": "new"}}])
    monkeypatch.setattr(RUNNER, "runtime_identity_snapshot", snapshot)

    def simulate(
        argv: list[str], *, stdout: TextIO, **options: object
    ) -> SimpleNamespace:
        """Emit one successful JSON command response.

        Parameters
        ----------
        argv : list of str
            Invocation arguments.
        stdout : TextIO
            Stage-owned output file.
        **options : object
            Other process options.

        Returns
        -------
        types.SimpleNamespace
            Simulated completed child process.
        """
        stdout.write('{"status":"ok"}')
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(subprocess, "Popen", simulate)
    monkeypatch.setattr(RUNNER, "wait_for_resources", lambda process, limit: 0)
    with pytest.raises(RuntimeError, match="runtime changed during"):
        campaign.command("sqlite/repo/first", ["codira", "caps", "--json"])
    assert (root / "stages/sqlite/repo/first/result.json").is_file()
    assert (root / "stages/runtime-integrity/check/result.json").is_file()
    assert RUNNER.campaign_exit_status(campaign.results) == 1


def test_out_of_scope_only_requires_pinned_inventory_and_complete_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Qualify only proven unsupported paths without hiding raw coverage.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Isolated source, manifest, and retained index response.
    monkeypatch : pytest.MonkeyPatch
        Supplies a controlled fresh-audit result for embedding propagation.

    Returns
    -------
    None
        Relevant, unknown, or incompletely evidenced gaps remain nonzero.
    """
    root = tmp_path / "source"
    root.mkdir()
    issue = {
        "path": str(root / "workflow.yaml"),
        "reason": "no registered analyzer accepts this file type/content combination",
    }
    stdout = tmp_path / "index.json"
    stdout.write_text(json.dumps({"coverage_issues": [issue]}))
    coverage = {
        "usable": True,
        "partial": False,
        "complete": False,
        "failed_file_count": 0,
        "failed_paths": [],
        "attempted_file_count": 3,
        "indexed_file_count": 3,
        "issue_count": 1,
    }
    repo = {
        "path": str(root),
        "revision": "a" * 40,
        "repository_scope_config_sha256": {"sqlite": "b" * 64},
    }
    inventory = {
        "status": "passed",
        "revision": "a" * 40,
        "profile": "sqlite",
        "config_sha256": "b" * 64,
        "sha256": "c" * 64,
        "analyzers": [{"name": "python", "discovery_globs": ["*.py"]}],
    }
    sample: dict[str, Any] = {
        "status": "partial",
        "index_coverage": coverage,
        "stdout": str(stdout),
    }
    RUNNER.accept_out_of_scope_index(sample, repo, root, inventory)
    assert sample["out_of_scope_coverage_status"]["eligibility"] == "eligible"
    assert sample["index_coverage"] == coverage
    assert "expected_invalid_fixture_status" not in sample
    assert RUNNER.campaign_exit_status([sample]) == 0
    incremental: dict[str, Any] = {
        "status": "partial",
        "index_coverage": {**coverage},
        "stdout": str(stdout),
    }
    RUNNER.annotate_expected_fixture_sample(
        incremental,
        {"repositories": [{**repo, "label": "repo"}]},
        "sqlite/repo/index-incremental",
        ["codira", "index", "--workspace", "member", "--json"],
        inventory,
    )
    assert RUNNER.supported_coverage_policy(incremental) is not None

    for changed_issue, changed_coverage, changed_inventory in (
        ({**issue, "path": str(root / "missed.py")}, coverage, inventory),
        (
            {**issue, "reason": "Tree-sitter recovered from a syntax error"},
            coverage,
            inventory,
        ),
        (issue, {**coverage, "issue_count": 2}, inventory),
        (issue, {**coverage, "failed_file_count": 1}, inventory),
        (issue, coverage, {**inventory, "config_sha256": "d" * 64}),
    ):
        stdout.write_text(json.dumps({"coverage_issues": [changed_issue]}))
        rejected = {
            "status": "partial",
            "index_coverage": changed_coverage,
            "stdout": str(stdout),
        }
        RUNNER.accept_out_of_scope_index(rejected, repo, root, changed_inventory)
        assert "out_of_scope_coverage_status" not in rejected
        assert RUNNER.campaign_exit_status([rejected]) == 2

    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"temporary_root": str(tmp_path)}))
    campaign = RUNNER.Campaign(manifest, tmp_path / "run", True)
    result = {"key": "sqlite/repo/read", "status": "partial", "samples": []}
    campaign.apply_coverage(result, coverage, sample["out_of_scope_coverage_status"])
    assert result["comparison_group"] == "out_of_scope_policy"
    assert "expected_invalid_fixture_status" not in result

    audit = {"status": "partial", "index_coverage": coverage, "stdout": str(stdout)}
    stdout.write_text(json.dumps({"results": [issue]}))
    RUNNER.qualify_coverage_command(
        audit, repo, root, inventory, sample["out_of_scope_coverage_status"]
    )
    assert RUNNER.supported_coverage_policy(audit) is not None
    stdout.write_text(
        json.dumps({"results": [{**issue, "path": str(root / "other.yaml")}]})
    )
    replaced_audit = {
        "status": "partial",
        "index_coverage": coverage,
        "stdout": str(stdout),
    }
    RUNNER.qualify_coverage_command(
        replaced_audit, repo, root, inventory, sample["out_of_scope_coverage_status"]
    )
    assert RUNNER.supported_coverage_policy(replaced_audit) is None
    stdout.write_text(json.dumps({"results": [issue]}))
    campaign.spec["repositories"] = [{**repo, "label": "repo"}]
    campaign.member_analyzer_inventory["member"] = inventory
    campaign.member_expected_invalid_fixture_status["member"] = sample[
        "out_of_scope_coverage_status"
    ]
    monkeypatch.setattr(campaign, "member_generation", lambda workspace: 3)
    measured_audit: dict[str, Any] = {
        "status": "partial",
        "index_coverage": coverage,
        "stdout": str(stdout),
    }
    campaign.annotate_command_sample(
        measured_audit, "sqlite/repo/cov", ["codira", "cov", "--workspace", "member"], 3
    )
    assert RUNNER.supported_coverage_policy(measured_audit) is not None
    changed_generation = {
        "status": "partial",
        "index_coverage": coverage,
        "stdout": str(stdout),
    }
    campaign.annotate_command_sample(
        changed_generation,
        "sqlite/repo/cov",
        ["codira", "cov", "--workspace", "member"],
        2,
    )
    assert RUNNER.supported_coverage_policy(changed_generation) is None
    stdout.write_text(
        json.dumps({"results": [{**issue, "path": str(root / "missed.py")}]})
    )
    unexpected_audit = {
        "status": "partial",
        "index_coverage": coverage,
        "stdout": str(stdout),
    }
    RUNNER.qualify_coverage_command(
        unexpected_audit, repo, root, inventory, sample["out_of_scope_coverage_status"]
    )
    assert RUNNER.supported_coverage_policy(unexpected_audit) is None
    read_result = {
        "key": "sqlite/repo/cov",
        "argv": ["codira", "cov"],
        "status": "partial",
        "samples": [unexpected_audit],
    }
    campaign.apply_coverage(
        read_result, coverage, sample["out_of_scope_coverage_status"]
    )
    assert RUNNER.campaign_exit_status([read_result]) == 2

    campaign.member_expected_invalid_fixture_status["member"] = sample[
        "out_of_scope_coverage_status"
    ]
    campaign.member_coverage["member"] = coverage
    embedding: dict[str, Any] = {"status": "partial", "index_coverage": {**coverage}}
    campaign.inherit_expected_fixture_status(
        embedding, ["codira", "index", "--workspace", "member", "--embeddings-only"]
    )
    assert RUNNER.supported_coverage_policy(embedding) is None
    monkeypatch.setattr(campaign, "probe_member_coverage_policy", lambda *args: True)
    campaign.inherit_expected_fixture_status(
        embedding, ["codira", "index", "--workspace", "member", "--embeddings-only"]
    )
    assert RUNNER.supported_coverage_policy(embedding) is not None
    embedding["index_coverage"]["indexed_file_count"] = 2
    embedding.pop("out_of_scope_coverage_status")
    campaign.inherit_expected_fixture_status(
        embedding, ["codira", "index", "--workspace", "member", "--embeddings-only"]
    )
    assert RUNNER.campaign_exit_status([embedding]) == 2

    mcp_result: dict[str, Any] = {"status": "partial"}
    responses = [
        {"response": {"provenance": {"generation": 1, "index_coverage": coverage}}}
    ]
    RUNNER.inherit_mcp_coverage_policy(
        mcp_result, responses, coverage, sample["out_of_scope_coverage_status"], 1
    )
    assert RUNNER.campaign_exit_status([mcp_result]) == 0
    missing_provenance: dict[str, Any] = {"status": "partial"}
    RUNNER.inherit_mcp_coverage_policy(
        missing_provenance,
        [*responses, {"response": {}}],
        coverage,
        sample["out_of_scope_coverage_status"],
        1,
    )
    assert RUNNER.campaign_exit_status([missing_provenance]) == 2
    changed = {**coverage, "indexed_file_count": 2}
    unexpected_mcp: dict[str, Any] = {"status": "partial"}
    RUNNER.inherit_mcp_coverage_policy(
        unexpected_mcp,
        [{"response": {"provenance": {"generation": 1, "index_coverage": changed}}}],
        coverage,
        sample["out_of_scope_coverage_status"],
        1,
    )
    assert RUNNER.campaign_exit_status([unexpected_mcp]) == 2
    stale_mcp: dict[str, Any] = {"status": "partial"}
    RUNNER.inherit_mcp_coverage_policy(
        stale_mcp, responses, coverage, sample["out_of_scope_coverage_status"], 2
    )
    assert RUNNER.campaign_exit_status([stale_mcp]) == 2
    new_issue_count = {**coverage, "issue_count": 99}
    unexpected_mcp = {"status": "partial"}
    RUNNER.inherit_mcp_coverage_policy(
        unexpected_mcp,
        [
            {
                "response": {
                    "provenance": {"generation": 1, "index_coverage": new_issue_count}
                }
            }
        ],
        coverage,
        sample["out_of_scope_coverage_status"],
        1,
    )
    assert RUNNER.campaign_exit_status([unexpected_mcp]) == 2

    embedding["index_coverage"] = {**coverage, "issue_count": 99}
    campaign.inherit_expected_fixture_status(
        embedding, ["codira", "index", "--workspace", "member", "--embeddings-only"]
    )
    assert RUNNER.campaign_exit_status([embedding]) == 2


def test_llvm_jsonl_scope_pins_reader_and_valid_records(tmp_path: Path) -> None:
    """Keep the LLVM JSON Lines rule tied to its exact reader and valid fixture.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Disposable LLVM-shaped source tree.

    Returns
    -------
    None
        Invalid records or changed reader evidence cannot generate the rule.
    """
    reader = tmp_path / "llvm/utils/llvm-original-di-preservation.py"
    fixture = (
        tmp_path / "llvm/test/tools/llvm-original-di-preservation/Inputs/origin.json"
    )
    reader.parent.mkdir(parents=True)
    fixture.parent.mkdir(parents=True)
    reader.write_text(
        "for json_object_line in json_objects_file:\n    loads(json_object_line)\n"
    )
    fixture.write_text('{"a":1}\n{"b":2}\n')
    record = RUNNER.llvm_jsonl_scope_record(tmp_path, "a" * 40)
    assert record["sample_sha256"] == RUNNER.digest(fixture)
    assert fixture.match(record["pattern"])
    fixture.write_text('{"a":1}\n{"broken":}\n')
    with pytest.raises(ValueError, match="invalid record"):
        RUNNER.llvm_jsonl_scope_record(tmp_path, "a" * 40)


def test_scope_audit_requires_same_generation_and_exact_issues(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Bind fresh coverage evidence to an unchanged structural generation.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Disposable workspace, generation and audit output.
    monkeypatch : pytest.MonkeyPatch
        Simulates the coverage subprocess and optional generation drift.

    Returns
    -------
    None
        Changed generations or same-count replacement issues are rejected.
    """
    root = tmp_path / "source"
    root.mkdir()
    state = tmp_path / "state"
    generation = state / ".codira/index-generation.json"
    generation.parent.mkdir(parents=True)
    generation.write_text(json.dumps({"state": "ready", "generation": 3}))
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"temporary_root": str(tmp_path)}))
    campaign = RUNNER.Campaign(manifest, tmp_path / "run", False)
    repo = {
        "path": str(root),
        "revision": "a" * 40,
        "repository_scope_config_sha256": {"sqlite": "b" * 64},
    }
    inventory = {
        "status": "passed",
        "revision": "a" * 40,
        "profile": "sqlite",
        "config_sha256": "b" * 64,
        "analyzers": [{"name": "python", "discovery_globs": ["*.py"]}],
    }
    issue = {
        "path": str(root / "unsupported.yaml"),
        "reason": "no registered analyzer accepts this file type/content combination",
    }
    coverage = {
        "usable": True,
        "partial": False,
        "complete": False,
        "indexed_file_count": 1,
        "attempted_file_count": 1,
        "failed_file_count": 0,
        "failed_paths": [],
    }
    policy: dict[str, Any] = {
        "classification": "out_of_scope_only",
        "eligibility": "eligible",
        "matched_failures": [],
        "coverage_issue_sha256": RUNNER.coverage_issue_digest([issue], root),
    }
    campaign.member_states["member"] = state
    campaign.member_repositories["member"] = repo
    campaign.member_analyzer_inventory["member"] = inventory
    sample: dict[str, Any] = {
        "stdout": str(tmp_path / "stage.stdout"),
        "coverage_policy_generation_before": 3,
    }
    current_issue = [issue]
    drift = False

    def simulate(
        argv: list[str], *, stdout: TextIO, **kwargs: object
    ) -> SimpleNamespace:
        """Return a retained coverage response for the test workspace.

        Parameters
        ----------
        argv : list of str
            Coverage command arguments.
        stdout : TextIO
            Owned output file.
        **kwargs : object
            Other subprocess settings.

        Returns
        -------
        types.SimpleNamespace
            Successful simulated command.
        """
        stdout.write(
            json.dumps(
                {
                    "status": "incomplete",
                    "index_coverage": coverage,
                    "results": current_issue,
                }
            )
        )
        if drift:
            generation.write_text(json.dumps({"state": "ready", "generation": 4}))
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(subprocess, "run", simulate)
    assert campaign.probe_member_coverage_policy("member", sample, policy)
    current_issue[:] = [{**issue, "path": str(root / "different.yaml")}]
    assert not campaign.probe_member_coverage_policy("member", sample, policy)
    current_issue[:] = [issue]
    drift = True
    assert not campaign.probe_member_coverage_policy("member", sample, policy)


def test_prepared_manifest_binds_reviewed_fixtures_to_revision_and_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Generate fixture declarations only from pinned receipts and source bytes.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Disposable repository, reference artifacts, declaration and output plan.
    monkeypatch : pytest.MonkeyPatch
        Redirects the reviewed declaration catalog to the synthetic fixture.

    Returns
    -------
    None
        Fresh manifest binds the fixture, corpus revision and generated config.
    """
    repository = tmp_path / "corpus"
    source = repository / "tests/bad.py"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"# coding: uft-8\n")
    revision = "a" * 40
    source_config = tmp_path / "reference/configs/sqlite.toml"
    source_config.parent.mkdir(parents=True)
    source_config.write_text("[plugins]\n")
    reference_manifest = tmp_path / "reference/manifest.json"
    RUNNER.write(
        reference_manifest,
        {
            "repositories": [
                {
                    "label": "fixture",
                    "revision": revision,
                    "path": str(repository),
                    "configs": {"sqlite": "configs/sqlite.toml"},
                }
            ]
        },
    )
    run_identity = tmp_path / "reference/identity.json"
    RUNNER.write(
        run_identity,
        {"configs": {"configs/sqlite.toml": RUNNER.digest(source_config)}},
    )
    reason = f"unknown encoding for '{source}': uft-8"
    receipt = tmp_path / "reference/index.stdout"
    RUNNER.write(
        receipt,
        {
            "failures": [
                {
                    "path": str(source),
                    "analyzer_name": "python",
                    "error_type": "SyntaxError",
                    "reason": reason,
                }
            ]
        },
    )
    fixture = {
        "repository": "fixture",
        "revision": revision,
        "path": "tests/bad.py",
        "sha256": RUNNER.digest(source),
        "analyzer_name": "python",
        "error_type": "SyntaxError",
        "diagnostic": "unknown encoding for '{repository}/tests/bad.py': uft-8",
        "upstream_evidence": ["tests/test_tokenize.py"],
        "observed_config": {
            "path": "configs/sqlite.toml",
            "sha256": RUNNER.digest(source_config),
        },
        "failure_receipt": {
            "path": str(receipt),
            "sha256": RUNNER.digest(receipt),
        },
    }
    catalog = tmp_path / "expected-invalid-v1.json"
    RUNNER.write(
        catalog,
        {
            "schema_version": 1,
            "reference_evidence": {
                "manifest": str(reference_manifest),
                "manifest_sha256": RUNNER.digest(reference_manifest),
                "run_identity": str(run_identity),
                "run_identity_sha256": RUNNER.digest(run_identity),
            },
            "fixtures": [fixture],
        },
    )
    monkeypatch.setattr(RUNNER, "EXPECTED_INVALID_FIXTURE_CATALOG", catalog)

    destination = tmp_path / "fresh-plan"
    destination.mkdir()
    target_config = destination / "configs/sqlite.toml"
    target_config.parent.mkdir()
    target_config.write_text("[plugins]\n")
    spec: dict[str, Any] = {
        "codira_root": str(tmp_path),
        "repositories": [
            {
                "label": "fixture",
                "revision": revision,
                "path": str(repository),
                "configs": {"sqlite": "configs/sqlite.toml"},
            }
        ],
    }
    RUNNER.prepare_expected_invalid_fixture_declarations(spec, destination)
    repo = spec["repositories"][0]
    assert repo["expected_invalid_files"] == [
        {
            key: fixture[key]
            for key in ("path", "sha256", "analyzer_name", "error_type", "diagnostic")
        }
    ]
    RUNNER.validate_expected_invalid_fixture_context(
        destination / "manifest.json", spec, repo
    )

    target_config.write_text("[plugins]\nchanged = true\n")
    with pytest.raises(ValueError, match="fixture context changed"):
        RUNNER.validate_expected_invalid_fixture_context(
            destination / "manifest.json", spec, repo
        )


def test_preparation_pins_tracked_source_scope_in_configs_and_receipt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Bind generated repository-scope settings to a tracked-path inventory.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Disposable prepared-manifest root.
    monkeypatch : pytest.MonkeyPatch
        Supplies deterministic tracked-path scope evidence.

    Returns
    -------
    None
        Each output config and the full tracked inventory are pinned and verified.
    """
    repo = {
        "label": "fixture",
        "path": str(tmp_path / "repo"),
        "revision": "b" * 40,
        "configs": {"sqlite": "configs/sqlite.toml"},
    }
    record = {
        "repository": "fixture",
        "revision": repo["revision"],
        "tracked_path_count": 2,
        "tracked_path_inventory_sha256": "c" * 64,
        "tracked_paths": ["src/main.py", "tests/fixtures/data.json"],
        "include_tracked_paths": ["tests/fixtures"],
        "include_tracked_file_symlinks": True,
        "include_all_tracked_analyzer_paths": True,
    }
    monkeypatch.setattr(
        RUNNER, "tracked_source_scope_record", lambda _repo: record.copy()
    )
    destination = tmp_path / "plan"
    destination.mkdir()
    spec: dict[str, Any] = {"repositories": [repo]}
    documents = {"configs/sqlite.toml": "[plugins]\n"}
    RUNNER.prepare_tracked_source_scope(spec, destination, documents)
    config_digest = hashlib.sha256(
        documents["configs/sqlite.toml"].encode()
    ).hexdigest()
    assert repo["repository_scope_config_sha256"] == {"sqlite": config_digest}
    assert (
        'include_tracked_paths = ["tests/fixtures"]' in documents["configs/sqlite.toml"]
    )
    assert "include_tracked_file_symlinks = true" in documents["configs/sqlite.toml"]
    assert (
        "include_all_tracked_analyzer_paths = true" in documents["configs/sqlite.toml"]
    )
    config_path = destination / "configs/sqlite.toml"
    config_path.parent.mkdir(parents=True)
    config_path.write_text(documents["configs/sqlite.toml"])
    RUNNER.validate_tracked_source_scope(destination / "manifest.json", spec)


def test_zed_jsonl_rule_is_narrow_and_provenance_bound(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Apply only the reviewed Zed test-data JSONL path rule to fresh configs.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Disposable plan output root.
    monkeypatch : pytest.MonkeyPatch
        Supplies the pinned source evidence record.

    Returns
    -------
    None
        Both profiles contain the narrow rule and provenance pins its source.
    """
    repo: dict[str, Any] = {
        "label": "rust-zed",
        "path": str(tmp_path / "zed"),
        "revision": "e" * 40,
        "configs": {"sqlite": "configs/sqlite.toml", "duckdb": "configs/duckdb.toml"},
    }
    pattern = "**/crates/vim/test_data/*.json"
    jsonl_scope: dict[str, str] = {
        "revision": repo["revision"],
        "pattern": pattern,
        "evidence_path": "crates/vim/src/test/neovim_connection.rs",
        "evidence_lines": "477-509",
        "evidence_sha256": "a" * 64,
        "sample_path": "crates/vim/test_data/test_a.json",
        "sample_sha256": "b" * 64,
    }
    record = {
        "repository": "rust-zed",
        "revision": repo["revision"],
        "tracked_path_count": 2,
        "tracked_path_inventory_sha256": "c" * 64,
        "tracked_paths": [jsonl_scope["evidence_path"], jsonl_scope["sample_path"]],
        "include_tracked_paths": [],
        "include_tracked_file_symlinks": True,
        "include_all_tracked_analyzer_paths": True,
        "jsonl_scope": jsonl_scope,
    }
    monkeypatch.setattr(
        RUNNER, "tracked_source_scope_record", lambda _repo: record.copy()
    )
    destination = tmp_path / "plan"
    destination.mkdir()
    spec: dict[str, Any] = {"repositories": [repo]}
    documents = {
        "configs/sqlite.toml": "[plugins]\n",
        "configs/duckdb.toml": "[plugins]\n",
    }
    RUNNER.prepare_tracked_source_scope(spec, destination, documents)
    assert not (tmp_path / "crates/vim/other.json").match(pattern)
    assert (tmp_path / jsonl_scope["sample_path"]).match(pattern)
    for content in documents.values():
        parsed = tomllib.loads(content)
        assert parsed["repository_scope"]["include_all_tracked_analyzer_paths"] is True
        assert parsed["plugins"]["analyzer-json"]["jsonl_paths"] == [pattern]
    saved = json.loads(
        (
            destination
            / spec["repository_scope_inventory"]["rust-zed"]["inventory_path"]
        ).read_text()
    )
    assert saved["jsonl_scope"] == jsonl_scope
    for relative, content in documents.items():
        path = destination / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
    RUNNER.validate_tracked_source_scope(destination / "manifest.json", spec)


def test_empty_checkpoint_resumes_without_process(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Reuse an empty-result checkpoint and retain every measured invocation.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Disposable test workspace.
    monkeypatch : pytest.MonkeyPatch
        Replaces process execution with retained-output simulation.
    capsys : pytest.CaptureFixture[str]
        Captured progress output.

    Returns
    -------
    None
        No Codira index or benchmark process is launched.
    """
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"temporary_root": str(tmp_path)}))
    campaign = RUNNER.Campaign(manifest, tmp_path / "run", False)
    campaign.progress = RUNNER.StageProgress({"refs"}, campaign.root, False)
    invocations = []

    def simulate(
        argv: list[str],
        *,
        env: dict[str, str],
        stdout: TextIO,
        stderr: TextIO,
        **options: object,
    ) -> SimpleNamespace:
        """Simulate a no-match CLI result without launching a child process.

        Parameters
        ----------
        argv : list of str
            Captured command.
        env : dict
            Child environment.
        stdout, stderr : object
            Open output streams.
        **options : object
            Process session and text mode options.

        Returns
        -------
        types.SimpleNamespace
            Exit status of the simulated process.
        """
        invocations.append(argv)
        stdout.write('{"status":"no_matches","results":[]}\n')
        return SimpleNamespace(returncode=1, wait=Mock(return_value=1))

    instant = datetime(2026, 10, 12, 12, 30, tzinfo=UTC)
    monkeypatch.setattr(RUNNER, "datetime", Mock(now=Mock(return_value=instant)))
    timestamp = instant.astimezone().isoformat(sep=" ", timespec="seconds")
    monkeypatch.setattr(subprocess, "Popen", simulate)
    argv = ["codira", "refs", "name", "--json"]
    first = campaign.command("refs", argv, repeats=3)
    second = campaign.command("refs", argv, repeats=3)
    assert first == second
    assert first["status"] == "empty"
    assert len(invocations) == 3
    assert len(first["samples"]) == 3
    assert all(Path(sample["stdout"]).is_file() for sample in first["samples"])
    assert capsys.readouterr().out == f"[1; 0; {timestamp}] refs empty (no matches)\n"


@pytest.mark.parametrize("extended", [False, True])
def test_unusable_partial_index_withholds_queries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, extended: bool
) -> None:
    """Block reads and embedding work when a full index silently skips files.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Disposable stage workspace.
    monkeypatch : pytest.MonkeyPatch
        Replaces every command with an outcome simulation.
    extended : bool
        Select the structural suite or local stress suite.

    Returns
    -------
    None
        Both suite variants exclude dependent queries without running Codira.
    """
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "temporary_root": str(tmp_path),
                "extended": extended,
                "profiles": [{"id": "primary"}],
            }
        )
    )
    campaign = RUNNER.Campaign(manifest, tmp_path / "run", False)
    invoked = []

    def simulate(key: str, argv: list[str], *, repeats: int = 1) -> dict[str, Any]:
        """Simulate a partially successful index and successful prerequisites.

        Parameters
        ----------
        key : str
            Stage identity.
        argv : list of str
            Captured CLI command.
        repeats : int, optional
            Requested measurement count.

        Returns
        -------
        dict
            Recorded status consumed by repository orchestration.
        """
        invoked.append(argv)
        result = {"key": key, "status": "partial" if "/index-full" in key else "passed"}
        campaign.results.append(result)
        return result

    monkeypatch.setattr(campaign, "command", simulate)
    repo = {
        "label": "fixture",
        "path": str(tmp_path),
        "configs": {"primary": "config.toml"},
        "repetitions": 3,
    }
    member = campaign.repository(repo, {"id": "primary", "embeddings": True})
    assert member is None
    assert not any(
        argv[1] in RUNNER.READ_COMMANDS or "--embeddings-only" in argv
        for argv in invoked
    )
    assert campaign.results[-1]["status"] == "excluded"
    assert campaign.results[-1]["reason"] == "full index is partial"


def test_missing_daemon_member_reports_retained_index_evidence_without_traceback(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Report the failed daemon prerequisite concisely and preserve its evidence.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Disposable run directory containing the failed index checkpoint.
    caplog : pytest.LogCaptureFixture
        Captures the concise prerequisite diagnostic.

    Returns
    -------
    None
        The message identifies its repository and retains the source result.
    """
    evidence = tmp_path / "stages/primary/fixture/index-full/result.json"
    evidence.parent.mkdir(parents=True)
    evidence.write_text(
        json.dumps({"key": "primary/fixture/index-full", "status": "failed"})
    )
    spec = {"daemon_repository": "fixture", "profiles": [{"id": "primary"}]}
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"temporary_root": str(tmp_path)}))

    with pytest.raises(RUNNER.MissingDaemonPrerequisite) as raised:
        RUNNER.missing_daemon_prerequisite(spec, tmp_path)
    campaign = RUNNER.Campaign(manifest, tmp_path, False)
    result = RUNNER.record_extension_failure(
        campaign, tmp_path, "daemons", raised.value
    )

    diagnostic = caplog.records[-1]
    assert "repository 'fixture'" in diagnostic.message
    assert "upstream index status is failed" in diagnostic.message
    assert str(evidence) in diagnostic.message
    assert diagnostic.exc_info is None
    assert json.loads(evidence.read_text())["status"] == "failed"
    assert campaign.results == [result]
    assert (
        json.loads((tmp_path / "stages/daemons/exception/result.json").read_text())
        == result
    )


def test_missing_daemon_member_tolerates_non_object_index_record(
    tmp_path: Path,
) -> None:
    """Keep the prerequisite diagnostic actionable for malformed JSON shape.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Disposable run directory containing an unexpected JSON value.

    Returns
    -------
    None
        A non-object record is reported as unreadable instead of crashing.
    """
    evidence = tmp_path / "stages/primary/fixture/index-full/result.json"
    evidence.parent.mkdir(parents=True)
    evidence.write_text("[]")
    spec = {"daemon_repository": "fixture", "profiles": [{"id": "primary"}]}

    with pytest.raises(RUNNER.MissingDaemonPrerequisite, match="status is unreadable"):
        RUNNER.missing_daemon_prerequisite(spec, tmp_path)


def test_unexpected_extension_failure_keeps_traceback(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Keep traceback diagnostics for faults outside expected prerequisites.

    Parameters
    ----------
    caplog : pytest.LogCaptureFixture
        Captures the unexpected extension failure diagnostic.

    Returns
    -------
    None
        The error remains logged with its traceback.
    """
    error = RuntimeError("unexpected runner fault")
    RUNNER.log_stage_failure(error)

    assert caplog.records[-1].exc_info is not None
    assert caplog.records[-1].message == "Benchmark stage failed; retaining checkpoint"


def test_architecture_timeout_stops_descendants(
    tmp_path: Path, assert_process_terminated: Callable[[int], None]
) -> None:
    """Bound a dummy rendering process and terminate its sleeping descendant.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Disposable workspace for dummy executable and logs.
    assert_process_terminated : collections.abc.Callable[[int], None]
        Bounded observer of owned descendant termination.

    Returns
    -------
    None
        A timeout checkpoint survives; no Codira or Graphviz workload is run.
    """
    import sys

    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"temporary_root": str(tmp_path)}))
    executable = tmp_path / "dummy-render"
    executable.write_text(
        "#!" + sys.executable + "\n"
        "import subprocess, sys, time\n"
        "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        "print(child.pid, flush=True)\n"
        "time.sleep(60)\n"
    )
    executable.chmod(0o700)
    campaign = RUNNER.Campaign(manifest, tmp_path / "run", False, 0.5)
    result = campaign.command("arch", [str(executable), "arch"], repeats=3)
    assert result["status"] == "timeout"
    assert len(result["samples"]) == 1
    assert result["samples"][0]["timing_valid"] is False
    assert result["samples"][0]["timeout_seconds"] == 0.5
    child_pid = int(Path(result["stdout"]).read_text().strip())
    assert_process_terminated(child_pid)
    assert (tmp_path / "run/stages/arch/result.json").is_file()


def test_interrupt_records_checkpoint_and_cleanup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Retain an interrupted stage and clean its group before propagating Ctrl-C.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Disposable checkpoint directory.
    monkeypatch : pytest.MonkeyPatch
        Replaces process launch, wait and group cleanup.

    Returns
    -------
    None
        No external workload is launched.
    """
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"temporary_root": str(tmp_path)}))
    campaign = RUNNER.Campaign(manifest, tmp_path / "run", False)
    process = Mock(returncode=-15)
    process.wait.side_effect = KeyboardInterrupt
    monkeypatch.setattr(subprocess, "Popen", Mock(return_value=process))
    cleanup = Mock()
    monkeypatch.setattr(RUNNER, "terminate_group", cleanup)
    with pytest.raises(KeyboardInterrupt):
        campaign.command("arch", ["dummy", "arch"])
    cleanup.assert_called_once_with(process)
    checkpoint = json.loads((tmp_path / "run/stages/arch/result.json").read_text())
    assert checkpoint["status"] == "interrupted"
    assert checkpoint["samples"][0]["timing_valid"] is False


def test_interrupted_checkpoint_retries_without_failed_flag(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Resume an unfinished checkpoint independently of completed-stage retries.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Disposable checkpoint directory.
    monkeypatch : pytest.MonkeyPatch
        Simulates a successful child process.

    Returns
    -------
    None
        The interrupted stage is retried without launching an external workload.
    """
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"temporary_root": str(tmp_path)}))
    campaign = RUNNER.Campaign(manifest, tmp_path / "run", False)
    record = tmp_path / "run/stages/arch/result.json"
    record.parent.mkdir(parents=True)
    record.write_text(json.dumps({"key": "arch", "status": "interrupted"}))
    process = Mock(returncode=0)
    monkeypatch.setattr(subprocess, "Popen", Mock(return_value=process))
    result = campaign.command("arch", ["dummy", "arch"])
    assert result["status"] == "passed"
    assert len(result["samples"]) == 1


@pytest.mark.parametrize("extended", [False, True])
@pytest.mark.parametrize("embedding_ready", [False, True])
@pytest.mark.parametrize("failed_source", [False, True])
@pytest.mark.parametrize("scheduler_embedding_complete", [False, True])
def test_queryable_partial_keeps_structural_queries(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    extended: bool,
    embedding_ready: bool,
    failed_source: bool,
    scheduler_embedding_complete: bool,
) -> None:
    """Separate source failures from coverage gaps in both suite paths.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Isolated fake stage receipts.
    monkeypatch : pytest.MonkeyPatch
        Prevents real command execution.
    extended : bool
        Analyzer-style or stress execution path.
    embedding_ready : bool
        Actual embedding population prerequisite.
    failed_source : bool
        Failed source attempt rather than unsupported-file coverage gaps.
    scheduler_embedding_complete : bool
        Whether the latest concurrency rebuild has complete embeddings.

    Returns
    -------
    None
        No corpus indexing or benchmark campaign is launched.
    """
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "temporary_root": str(tmp_path),
                "extended": extended,
                "profiles": [{"id": "primary"}],
            }
        )
    )
    campaign = RUNNER.Campaign(manifest, tmp_path / "run", False)
    invoked: list[list[str]] = []
    coverage = {
        "usable": True,
        "partial": failed_source,
        "complete": False,
        "attempted_file_count": 2,
        "indexed_file_count": 2 - int(failed_source),
        "failed_file_count": int(failed_source),
        "failed_paths": ["broken.py"] if failed_source else [],
    }
    output = tmp_path / "stdout.json"
    output.write_text(
        json.dumps(
            {
                "results": [
                    {
                        "type": "function",
                        "name": "answer",
                        "file": "valid.py",
                        "line": 1,
                    }
                ]
            }
        )
    )

    def simulate(key: str, argv: list[str], *, repeats: int = 1) -> dict[str, Any]:
        """Retain fake outputs with separate structural and embedding readiness.

        Parameters
        ----------
        key : str
            Stage identifier.
        argv : list[str]
            Invocation under test.
        repeats : int
            Requested sample count.

        Returns
        -------
        dict
            Simulated checkpoint.
        """
        invoked.append(argv)
        status = (
            "partial"
            if key.rsplit("/", 1)[-1]
            in {"index-full", "index-incremental", "index-process", "index-thread"}
            else "failed"
            if key.endswith("index-embeddings") and not embedding_ready
            else "passed"
        )
        result = {
            "key": key,
            "status": status,
            "usable": True,
            "index_coverage": coverage,
            "embedding_complete": (
                scheduler_embedding_complete
                if key.endswith(("index-process", "index-thread"))
                else embedding_ready
            ),
            "stdout": str(output),
        }
        campaign.results.append(result)
        return result

    monkeypatch.setattr(campaign, "command", simulate)
    member = campaign.repository(
        {
            "label": "fixture",
            "path": str(tmp_path),
            "configs": {"primary": "config.toml"},
            "repetitions": 2,
            "query": "answer",
        },
        {"id": "primary", "embeddings": True},
    )
    assert member is not None
    assert any(argv[1] == "cov" for argv in invoked)
    assert any(argv[1] == "refs" for argv in invoked)
    assert any("--embeddings-only" in argv for argv in invoked)
    semantic_ready = embedding_ready and (not extended or scheduler_embedding_complete)
    assert any(argv[1] == "docs" for argv in invoked) == semantic_ready
    assert any(argv[1] == "ctx" for argv in invoked) == semantic_ready
    assert sum(
        argv[1] == "index" and "--embeddings-only" not in argv for argv in invoked
    ) == (
        3
        if failed_source and extended
        else 1
        if failed_source
        else 4
        if extended
        else 2
    )
    assert (
        any(
            r["key"].endswith("/index-incremental") and r["status"] == "excluded"
            for r in campaign.results
        )
        == failed_source
    )
    assert not any(
        r["key"].endswith("/index-incremental/queries") for r in campaign.results
    )
    reads = [r for r in campaign.results if r["key"].endswith(("/cov", "/refs"))]
    assert all(
        r["status"] == "partial" and r["comparison_group"] == "partial_coverage"
        for r in reads
    )


@pytest.mark.parametrize("failed_source", [False, True])
def test_partial_checkpoint_resume_keeps_coverage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failed_source: bool
) -> None:
    """Retain partial samples and resume them even with failed-stage retry enabled.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Disposable fake checkpoint directory.
    monkeypatch : pytest.MonkeyPatch
        Simulates a successful read process.
    failed_source : bool
        Failed selected file or failure-free broader coverage gap.

    Returns
    -------
    None
        Partial coverage remains distinct from complete timing success.
    """
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"temporary_root": str(tmp_path)}))
    campaign = RUNNER.Campaign(manifest, tmp_path / "run", True)
    launches = Mock()

    def simulate(
        argv: list[str], *, stdout: TextIO, **options: object
    ) -> SimpleNamespace:
        """Write a partial response without launching a subprocess.

        Parameters
        ----------
        argv : list[str]
            Captured invocation.
        stdout : TextIO
            Retained output stream.
        **options : object
            Unused process options.

        Returns
        -------
        types.SimpleNamespace
            Successful simulated process.
        """
        launches(argv)
        stdout.write(
            json.dumps(
                {
                    "status": "ok",
                    "index_coverage": {
                        "usable": True,
                        "partial": failed_source,
                        "complete": False,
                    },
                }
            )
        )
        return SimpleNamespace(returncode=0, wait=Mock(return_value=0))

    monkeypatch.setattr(subprocess, "Popen", simulate)
    result = campaign.command("refs", ["codira", "refs", "answer", "--json"], repeats=2)
    resumed = campaign.command(
        "refs", ["codira", "refs", "answer", "--json"], repeats=2
    )
    assert result == resumed
    assert launches.call_count == 2
    assert result["status"] == "partial"
    assert all(
        not sample["timing_valid"] and sample["partial_timing_valid"]
        for sample in result["samples"]
    )
    assert Path(result["attempt_history"][0]).is_file()
    assert RUNNER.campaign_exit_status([resumed]) == 2


def test_resumed_full_index_restores_expected_fixture_eligibility(
    tmp_path: Path,
) -> None:
    """Restore verified fixture evidence before subsequent resumed stages.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Disposable campaign and checkpoint directory.

    Returns
    -------
    None
        Verified fixtures retain eligibility; unknown partial coverage does not.
    """
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"temporary_root": str(tmp_path)}))
    campaign = RUNNER.Campaign(manifest, tmp_path / "run", True)
    fixture_status = {
        "eligibility": "eligible",
        "matched_failures": [{"path": "tests/bad.py"}],
    }
    checkpoint = campaign.root / "stages" / "full" / "result.json"
    checkpoint.parent.mkdir(parents=True)
    checkpoint.write_text(
        json.dumps(
            {
                "key": "full",
                "status": "partial",
                "expected_invalid_fixture_status": fixture_status,
            }
        )
    )
    campaign.command("full", ["codira", "index", "--workspace", "member", "--full"])
    sample: dict[str, Any] = {
        "status": "partial",
        "index_coverage": {
            "failed_paths": ["tests/bad.py"],
            "failed_file_count": 1,
            "issue_count": 0,
        },
    }
    campaign.inherit_expected_fixture_status(
        sample, ["codira", "index", "--workspace", "member"]
    )
    assert sample["expected_invalid_fixture_status"] == fixture_status
    assert RUNNER.campaign_exit_status([*campaign.results, sample]) == 0
    sample["index_coverage"]["failed_paths"] = ["tests/unverified.py"]
    sample.pop("expected_invalid_fixture_status")
    campaign.inherit_expected_fixture_status(
        sample, ["codira", "index", "--workspace", "member"]
    )
    assert RUNNER.campaign_exit_status([*campaign.results, sample]) == 2
    sample["index_coverage"]["failed_paths"] = ["tests/bad.py"]
    sample["index_coverage"]["issue_count"] = 1
    campaign.inherit_expected_fixture_status(
        sample, ["codira", "index", "--workspace", "member"]
    )
    assert RUNNER.campaign_exit_status([*campaign.results, sample]) == 2


def test_unusable_retains_original_analysis_failure() -> None:
    """Keep zero-file indexing distinct from queryable partial analysis.

    Parameters
    ----------
    None

    Returns
    -------
    None
        Failed paths and diagnostic reasons remain structured.
    """
    failure = {"path": "broken.py", "reason": "SyntaxError"}
    result = RUNNER.classify_sample(
        ["codira", "index", "--json"],
        json.dumps(
            {
                "summary": {"failed": 1, "indexed": 0},
                "failures": [failure],
                "index_coverage": {"usable": False, "partial": True},
            }
        ),
        "",
        0,
    )
    assert result["status"] == "unusable"
    assert result["analysis_failures"] == [failure]
    assert result["partial_timing_valid"] is False


def test_exclusion_recovery_is_new_identity_and_preserves_evidence(
    tmp_path: Path,
) -> None:
    """Prepare explicit exclusions while retaining original raw failure evidence.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Disposable original and recovery directories.

    Returns
    -------
    None
        No executable or campaign is launched by recovery preparation.
    """
    config = tmp_path / "original.toml"
    config.write_text('[plugins.analyzer-python]\nexclude_paths = ["vendor"]\n')
    manifest = tmp_path / "original.json"
    manifest.write_text(
        json.dumps(
            {
                "codira_root": "original",
                "artifact_root": "original-runs",
                "repositories": [
                    {"label": "fixture", "configs": {"primary": "original.toml"}}
                ],
            }
        )
    )
    original = tmp_path / "original-run"
    original.mkdir()
    identity: dict[str, Any] = {
        "manifest_sha256": RUNNER.digest(manifest),
        "configs": {"original.toml": RUNNER.digest(config)},
    }
    RUNNER.write(original / "identity.json", identity)
    stdout = original / "stdout"
    stderr = original / "stderr"
    stdout.write_text('{"failures":[{"path":"broken.py"}]}')
    stderr.write_text("original SyntaxError")
    RUNNER.write(
        original / "stages/index/result.json",
        {
            "status": "partial",
            "samples": [{"stdout": str(stdout), "stderr": str(stderr)}],
        },
    )
    before = {
        str(path.relative_to(original)): RUNNER.digest(path)
        for path in original.rglob("*")
        if path.is_file()
    }
    prepared = RUNNER.prepare_recovery(
        manifest, original, tmp_path / "recovery", ["fixture:python:broken.py"]
    )
    spec = json.loads(prepared.read_text())
    recovered_config = prepared.parent / spec["repositories"][0]["configs"]["primary"]
    assert (
        '"broken.py"' in recovered_config.read_text()
        and '"vendor"' in recovered_config.read_text()
    )
    assert spec["artifact_root"] != "original-runs"
    assert spec["recovery"]["original_identity"] == identity
    assert spec["recovery"]["operator_exclusions"] == {
        "fixture": {"python": ["broken.py"]}
    }
    evidence = spec["recovery"]["failure_evidence"][0]
    assert (
        Path(evidence["outputs"][1]["snapshot"]).read_text() == "original SyntaxError"
    )
    assert before == {
        str(path.relative_to(original)): RUNNER.digest(path)
        for path in original.rglob("*")
        if path.is_file()
    }
    assert RUNNER.digest(config) == identity["configs"]["original.toml"]
    with pytest.raises(ValueError, match="exists"):
        RUNNER.prepare_recovery(manifest, original, tmp_path / "recovery", [])
    config.write_text("changed = true")
    with pytest.raises(ValueError, match="configuration differs"):
        RUNNER.prepare_recovery(manifest, original, tmp_path / "changed-recovery", [])
    assert not (tmp_path / "changed-recovery").exists()


def test_preparation_selects_profiles_without_changing_source(tmp_path: Path) -> None:
    """Freeze selected profiles and reject invalid selections before writing.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Disposable manifest and configurations.

    Returns
    -------
    None
        Profile selection preserves source inputs and records provenance.
    """
    for name in ("sqlite", "duckdb", "other"):
        (tmp_path / f"{name}.toml").write_text(f'name = "{name}"\n')
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "profiles": [{"id": name} for name in ("sqlite", "duckdb", "other")],
                "repositories": [
                    {
                        "label": "example",
                        "configs": {
                            name: f"{name}.toml"
                            for name in ("sqlite", "duckdb", "other")
                        },
                    }
                ],
            }
        )
    )
    source_digest = RUNNER.digest(manifest)
    prepared = RUNNER.prepare_recovery(
        manifest, None, tmp_path / "paired", [], ["sqlite", "duckdb"]
    )
    spec = json.loads(prepared.read_text())
    assert [profile["id"] for profile in spec["profiles"]] == ["sqlite", "duckdb"]
    assert set(spec["repositories"][0]["configs"]) == {"sqlite", "duckdb"}
    assert spec["recovery"]["selected_profiles"] == ["sqlite", "duckdb"]
    assert RUNNER.digest(manifest) == source_digest
    with pytest.raises(ValueError, match="selected profiles"):
        RUNNER.prepare_recovery(manifest, None, tmp_path / "invalid", [], ["missing"])
    assert not (tmp_path / "invalid").exists()
    with pytest.raises(ValueError, match="selected profiles"):
        RUNNER.prepare_recovery(
            manifest, None, tmp_path / "duplicate", [], ["sqlite", "sqlite"]
        )
    assert not (tmp_path / "duplicate").exists()


def test_baseline_preparation_and_resume_identity_guard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Prepare stress input offline and reject changed identity before execution.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Disposable source and run receipts.
    monkeypatch : pytest.MonkeyPatch
        Supplies a consistent version prerequisite and blocks process launch.

    Returns
    -------
    None
        A changed runner cannot silently resume old partial measurements.
    """
    import sys

    manifest = tmp_path / "source.json"
    manifest.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "name": "stress",
                "repositories": [],
                "profiles": [],
                "capabilities": [],
                "coverage_gaps": [],
                "limitations": [],
                "codira_root": "source",
                "artifact_root": "source-runs",
            }
        )
    )
    prepared = RUNNER.prepare_recovery(manifest, None, tmp_path / "fresh-plan", [])
    spec = json.loads(prepared.read_text())
    assert spec["recovery"]["original_run"] is None
    assert spec["recovery"]["failure_evidence"] == []
    run = Path(spec["artifact_root"]) / "partial-run"
    RUNNER.write(
        run / "identity.json", {"launcher_sha256": "old-runner", "partial": True}
    )
    monkeypatch.setattr(
        sys,
        "argv",
        ["runner", str(prepared), "--run", "--resume", "--run-id", "partial-run"],
    )
    monkeypatch.setattr(subprocess, "check_output", Mock(return_value="commit\n"))
    provenance = Mock(
        return_value={
            "distribution": "test-version",
            "generated": "test-version",
            "consistent": True,
        }
    )
    monkeypatch.setattr(RUNNER, "version_provenance", provenance)
    launch = Mock()
    monkeypatch.setattr(subprocess, "Popen", launch)
    with pytest.raises(ValueError, match="resume identity differs"):
        RUNNER.main()
    provenance.assert_called_once_with()
    launch.assert_not_called()
    assert json.loads((run / "identity.json").read_text())["partial"] is True


def test_profile_registries_accept_same_repository(tmp_path: Path) -> None:
    """Register a real repository independently for two benchmark profiles.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Disposable corpus, state directories and registries.

    Returns
    -------
    None
        Real CLI registrations and workspace reads succeed for both profiles.
    """
    repository = tmp_path / "repo"
    repository.mkdir()
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "temporary_root": str(tmp_path),
                "profiles": [{"id": "sqlite"}, {"id": "duckdb"}],
            }
        )
    )
    campaign = RUNNER.Campaign(manifest, tmp_path / "run", False)
    for profile in ("sqlite", "duckdb"):
        result = campaign.command(
            profile + "/fixture/workspace",
            [
                campaign.codira,
                "workspace",
                "add",
                profile + "-fixture",
                "--path",
                str(repository),
                "--state-root",
                str(tmp_path / profile),
            ],
        )
        assert result["status"] == "passed", Path(result["stderr"]).read_text()
        shown = campaign.command(
            profile + "/fixture/show",
            [
                campaign.codira,
                "workspace",
                "show",
                profile + "-fixture",
                "--json",
            ],
        )
        assert shown["status"] == "passed", Path(shown["stderr"]).read_text()
    assert campaign.environment_for_stage(
        "family/mcp"
    ) == campaign.environment_for_stage("sqlite/fixture/mcp")
    assert campaign.environment_for_stage(
        "daemons/fixture"
    ) == campaign.environment_for_stage("sqlite/fixture/workspace")
    assert (
        campaign.environment_for_stage("duckdb/fixture/mcp")["XDG_CONFIG_HOME"]
        != campaign.environment_for_stage("sqlite/fixture/mcp")["XDG_CONFIG_HOME"]
    )


def test_registration_failure_gates_configuration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Retain failed registration without launching dependent configuration.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Disposable manifest and stage receipts.
    monkeypatch : pytest.MonkeyPatch
        Substitutes one unsuccessful prerequisite command.

    Returns
    -------
    None
        Configuration and queries are explicitly excluded without execution.
    """
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"temporary_root": str(tmp_path)}))
    campaign = RUNNER.Campaign(manifest, tmp_path / "run", False)
    command = Mock(return_value={"status": "failed"})
    monkeypatch.setattr(campaign, "command", command)
    repo = {
        "label": "fixture",
        "path": str(tmp_path),
        "configs": {"sqlite": "config.toml"},
    }
    assert campaign.repository(repo, {"id": "sqlite"}) is None
    assert command.call_count == 1
    assert [result["key"] for result in campaign.results] == [
        "sqlite/fixture/config",
        "sqlite/fixture/queries",
    ]
    assert all(result["status"] == "excluded" for result in campaign.results)


@pytest.mark.parametrize("command", ["config", "index", "ctx"])
def test_error_classification_preserves_root_cause(command: str) -> None:
    """Keep command failures distinct from malformed successful output.

    Parameters
    ----------
    command : str
        Configuration, indexing or read operation.

    Returns
    -------
    None
        Exit status and underlying CLI diagnosis remain independently visible.
    """
    argv = ["codira", command, "--json"]
    stderr = "[codira] WorkspaceError: Workspace is not registered: missing\n"
    missing_output = RUNNER.classify_sample(argv, "", stderr, 2)
    assert missing_output["reason"] == "process exited unsuccessfully"
    assert missing_output["exit_code"] == 2
    assert missing_output["output_error"] == "malformed JSON output"
    assert "WorkspaceError" in missing_output["stderr_diagnostic"]
    error = {
        "type": "WorkspaceError",
        "message": "Workspace is not registered: missing",
    }
    structured = RUNNER.classify_sample(
        argv, json.dumps({"status": "error", "error": error}), stderr, 2
    )
    assert structured["error"] == error
    assert structured["reason"] == "command reported an error"
    assert "missing index summary" not in structured["reason"]
    malformed_success = RUNNER.classify_sample(argv, "broken", "", 0)
    assert malformed_success["reason"] == "malformed JSON output"


def test_scheduler_coverage_requires_complete_evidence() -> None:
    """Reject scheduler comparisons when required coverage counts are absent.

    Parameters
    ----------
    None

    Returns
    -------
    None
        Missing dimensions cannot be treated as matching measurements.
    """
    incomplete = {"index_coverage": {"usable": True}}
    assert not RUNNER.equivalent_index_coverage(incomplete, incomplete)


def test_cgroup_memory_guard_checks_ancestor_limits_and_fails_closed(
    tmp_path: Path,
) -> None:
    """Enforce inherited memory caps and reject unavailable accounting.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Isolated cgroup-v2 hierarchy and membership fixture.

    Returns
    -------
    None
        Guard checks accept enforced bounds and reject weaker or missing limits.
    """
    mount = tmp_path / "cgroup"
    parent = mount / "parent"
    child = parent / "child"
    child.mkdir(parents=True)
    membership = tmp_path / "membership"
    membership.write_text("0::/parent/child\n")
    (parent / "memory.max").write_text(str(32 * 1024 * 1024))
    (parent / "memory.swap.max").write_text("0")
    (child / "memory.max").write_text("max")
    (child / "memory.swap.max").write_text(str(1024 * 1024))
    (child / "memory.events").write_text("low 0\noom 8\noom_kill 3\n")
    limits = RUNNER.cgroup_memory_limits(membership, mount)
    assert limits == {"memory": 32 * 1024 * 1024, "swap": 0}
    assert RUNNER.cgroup_oom_kills(membership, mount) == 3
    RUNNER.require_cgroup_memory_limits(limits, 32, 0)
    (mount / "memory.max").write_text(str(16 * 1024 * 1024))
    (mount / "memory.swap.max").write_text("0")
    assert RUNNER.cgroup_memory_limits(membership, mount) == {
        "memory": 16 * 1024 * 1024,
        "swap": 0,
    }
    with pytest.raises(ValueError, match="memory limit"):
        RUNNER.require_cgroup_memory_limits(limits, 31, 0)
    with pytest.raises(ValueError, match="cannot verify"):
        RUNNER.require_cgroup_memory_limits(None, 32, 0)
    with pytest.raises(ValueError, match="requires"):
        RUNNER.require_cgroup_memory_limits(limits, 32, None)
    (child / "memory.swap.max").unlink()
    assert RUNNER.cgroup_memory_limits(membership, mount) is None


def test_guarded_command_records_oom_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Retain cgroup counter evidence when a child is killed during a stage.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Isolated campaign and stage records.
    monkeypatch : pytest.MonkeyPatch
        Injected cgroup event counter readings.

    Returns
    -------
    None
        A killed child is recorded as failed with the observed counter change.
    """
    import sys

    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"temporary_root": str(tmp_path)}))
    campaign = RUNNER.Campaign(manifest, tmp_path / "run", False)
    counts = iter((3, 4))
    monkeypatch.setattr(RUNNER, "cgroup_oom_kills", lambda: next(counts))
    result = campaign.command(
        "guarded",
        [
            sys.executable,
            "-c",
            "import os,signal; os.kill(os.getpid(), signal.SIGKILL)",
        ],
    )
    assert result["status"] == "failed"
    sample = result["samples"][0]
    assert sample["cgroup_oom_kills_before"] == 3
    assert sample["cgroup_oom_kills_after"] == 4
    assert "cgroup OOM counter increased" in sample["reason"]


def test_guarded_run_rejects_unavailable_cgroup_before_creating_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Fail closed before creating a campaign when limits cannot be checked.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Isolated manifest and prospective run root.
    monkeypatch : pytest.MonkeyPatch
        Replaces unrelated validation and cgroup discovery.

    Returns
    -------
    None
        No run directory or child process is created.
    """
    import sys

    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "name": "fixture",
                "repositories": [],
                "profiles": [],
                "capabilities": [],
                "coverage_gaps": [],
                "artifact_root": str(tmp_path / "runs"),
            }
        )
    )
    monkeypatch.setattr(RUNNER, "validate_plan", lambda *_args: None)
    monkeypatch.setattr(RUNNER, "verify_clang_external_inputs", lambda *_args: {})
    monkeypatch.setattr(RUNNER, "cgroup_memory_limits", lambda: None)
    launch = Mock()
    monkeypatch.setattr(subprocess, "Popen", launch)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "runner",
            str(manifest),
            "--run",
            "--run-id",
            "guarded",
            "--memory-limit-mib",
            "32",
            "--swap-limit-mib",
            "0",
        ],
    )
    with pytest.raises(ValueError, match="cannot verify"):
        RUNNER.main()
    assert not (tmp_path / "runs").exists()
    launch.assert_not_called()


def test_resume_rejects_changed_guard_limits(tmp_path: Path) -> None:
    """Require a new run identity when declared or effective caps change.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Isolated identity receipt.

    Returns
    -------
    None
        Both requested and effective resource changes are rejected.
    """
    receipt = tmp_path / "identity.json"
    original = {
        "memory_guard_mib": {"memory": 32, "swap": 0},
        "cgroup_memory_limits_bytes": {"memory": 32 * 1024 * 1024, "swap": 0},
    }
    RUNNER.write(receipt, original)
    RUNNER.guard_resume_identity(receipt, original)
    for key, value in (
        ("memory_guard_mib", {"memory": 64, "swap": 0}),
        ("cgroup_memory_limits_bytes", {"memory": 16 * 1024 * 1024, "swap": 0}),
    ):
        with pytest.raises(ValueError, match="resume identity differs"):
            RUNNER.guard_resume_identity(receipt, {**original, key: value})


@pytest.mark.skipif(
    not hasattr(__import__("os"), "wait4"), reason="per-command wait4 unavailable"
)
def test_peak_rss_is_per_command_without_time_binary(tmp_path: Path) -> None:
    """Measure independent subprocess peaks without accumulated child history.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Disposable command receipts.

    Returns
    -------
    None
        A later small command does not inherit an earlier large command's peak.
    """
    import sys

    assert RUNNER.measurement_capabilities()["collector"] == "wait4"
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"temporary_root": str(tmp_path)}))
    # Keep the fixture's pre-exec baseline independent of pytest's loaded plugins.
    script = """
import json, pathlib, sys
from scripts import run_test_material_benchmarks as runner
manifest = pathlib.Path(sys.argv[1])
campaign = runner.Campaign(manifest, manifest.parent / 'run', False)
results = [campaign.command('memory/' + str(size), [sys.executable, '-c',
    'payload = bytearray(' + str(size) + ' * 1024 * 1024); print(len(payload))'])
    for size in (80, 1)]
print(json.dumps(results))
"""
    completed = subprocess.run(
        [sys.executable, "-c", script, str(manifest)],
        cwd=Path(RUNNER.__file__).resolve().parents[1],
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    results = json.loads(completed.stdout.splitlines()[-1])
    large, small = [result["samples"][0]["peak_rss_kib"] for result in results]
    assert isinstance(large, int) and isinstance(small, int)
    assert large > small + 50 * 1024
    for result in results:
        sample = result["samples"][0]
        assert sample["memory_measurement"]["available"] is True
        assert sample["memory_measurement"]["collector"] == "wait4"
        assert sample["memory_measurement"]["unit"] == "KiB"
        assert sample["exit_code"] == 0
        assert not Path(sample["stderr"]).read_text()


def test_wait4_preserves_status_and_normalizes_darwin_units(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Retain the child status and convert Darwin bytes to reported KiB.

    Parameters
    ----------
    monkeypatch : pytest.MonkeyPatch
        Supplies deterministic child resource usage and platform identity.

    Returns
    -------
    None
        Exact-child accounting avoids process-wide cumulative usage.
    """
    import os

    process = Mock(pid=42)
    monkeypatch.setattr(platform, "system", lambda: "Darwin")
    wait = Mock(return_value=(42, 3 << 8, SimpleNamespace(ru_maxrss=1025)))
    monkeypatch.setattr(os, "wait4", wait)
    assert RUNNER.wait_for_resources(process, 0) == 2
    assert process.returncode == 3
    wait.assert_called_once_with(42, os.WNOHANG)
    process.wait.assert_not_called()


def test_version_provenance_rejects_disagreement(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reject inconsistent generated and installed versions before a campaign.

    Parameters
    ----------
    monkeypatch : pytest.MonkeyPatch
        Supplies package/build metadata without changing installed files.

    Returns
    -------
    None
        A mismatch requires environment synchronization, not invented identity.
    """
    monkeypatch.setattr(importlib.metadata, "version", lambda _name: "2.4.3")
    monkeypatch.setattr(
        importlib,
        "import_module",
        lambda _name: SimpleNamespace(version="2.4.2"),
    )
    with pytest.raises(ValueError, match="uv sync --offline"):
        RUNNER.version_provenance()
    monkeypatch.setattr(
        importlib,
        "import_module",
        lambda _name: SimpleNamespace(version="2.4.3"),
    )
    assert RUNNER.version_provenance()["consistent"] is True


def test_unavailable_rss_is_not_a_successful_memory_measurement() -> None:
    """Separate command completion from resource measurement availability.

    Parameters
    ----------
    None

    Returns
    -------
    None
        Null RSS remains unavailable, with the reason retained in the summary.
    """
    results = [
        {
            "key": "query",
            "status": "passed",
            "samples": [
                {
                    "peak_rss_kib": None,
                    "memory_measurement": {
                        "available": False,
                        "reason": "collector unavailable",
                    },
                },
                {"peak_rss_kib": 123, "memory_measurement": {"available": True}},
            ],
        }
    ]
    summary = RUNNER.memory_summary(results)
    assert summary["sample_count"] == 2
    assert summary["available_sample_count"] == 1
    assert summary["unavailable_samples"] == [
        {"key": "query", "sample": 0, "reason": "collector unavailable"}
    ]
