#!/usr/bin/env python3
"""Execute an operator-launched local corpus benchmark with durable checkpoints.

This shared developer launcher supports analyzer-style and local stress manifests. Without
--run it validates inputs and prints the plan; it never indexes the corpus.

Parameters
----------
None

Returns
-------
None
    Command-line entry points retain measured stages only when explicitly run.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import hashlib
import importlib
import importlib.metadata
import json
import logging
import os
import platform
import re
import shutil
import signal
import sqlite3
import subprocess
import sys
import time
import tomllib
import traceback
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any, NoReturn

import tomlkit

from codira.runtime_identity import runtime_identity_snapshot

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

LOGGER = logging.getLogger(__name__)
EXPECTED_INVALID_FIXTURE_CATALOG = (
    Path(__file__).resolve().parents[1]
    / "docs/process/test-material-expected-invalid-fixtures-v1.json"
)

ANALYZER_INVENTORY_PROBE = """
import json
import sys
from pathlib import Path
from codira.config import effective_config_cache, override_repo_config_path
from codira.registry import active_language_analyzers
root, config = Path(sys.argv[1]), Path(sys.argv[2])
with override_repo_config_path(config), effective_config_cache():
    analyzers = active_language_analyzers(root=root)
print(json.dumps([
    {"name": analyzer.name, "version": analyzer.version,
     "discovery_globs": list(analyzer.discovery_globs)}
    for analyzer in sorted(analyzers, key=lambda item: item.name)
], sort_keys=True))
"""

SUCCESS_STATUSES = frozenset({"passed", "empty"})
PARTIAL_STATUSES = frozenset({"partial", "partial_empty"})
QUERYABLE_STATUSES = SUCCESS_STATUSES | PARTIAL_STATUSES
READ_COMMANDS = frozenset(
    {
        "cov",
        "audit",
        "symlist",
        "sym",
        "calls",
        "refs",
        "ctx",
        "arch",
        "emb",
        "docs",
        "evidence",
    }
)


def command_failure(
    reason: str, exit_code: int, stderr: str, error: object = None
) -> dict[str, Any]:
    """Preserve the underlying diagnosis alongside command/output failures.

    Parameters
    ----------
    reason : str
        Operational or output-contract failure.
    exit_code : int
        Actual child status.
    stderr : str
        Original retained diagnostics.
    error : object, optional
        Structured CLI error detail when supplied.

    Returns
    -------
    dict
        Failed measurement with a compact diagnosis and original exit status.
    """
    lines = [line.strip() for line in stderr.splitlines() if line.strip()]
    diagnoses = [
        line
        for line in lines
        if line.startswith("[codira]") or re.match(r"\w+(?:Error|Exception):", line)
    ]
    return {
        "status": "failed",
        "reason": reason,
        "timing_valid": False,
        "exit_code": exit_code,
        "error": error,
        "stderr_diagnostic": (
            diagnoses[-1] if diagnoses else lines[-1] if lines else ""
        )[:1024],
    }


def measurement_capabilities() -> dict[str, str]:
    """Declare per-command RSS collection availability and its interpretation.

    Parameters
    ----------
    None

    Returns
    -------
    dict of str to str
        Collector, unit and scope binding measurement comparisons to controls.
    """
    collector = (
        "wait4"
        if callable(getattr(os, "wait4", None))
        and platform.system() in {"Linux", "Darwin"}
        else "gnu-time"
        if platform.system() == "Linux" and Path("/usr/bin/time").exists()
        else "unavailable"
    )
    return {
        "collector": collector,
        "unit": "KiB",
        "scope": "maximum lifetime process RSS, including pre-exec startup and waited descendants; not simultaneous process-tree RSS",
        "wall_clock": "time.perf_counter",
    }


def cgroup_mount_is_supported(mount: Path) -> bool:
    """Reject non-root cgroup mounts when membership mapping is ambiguous.

    Parameters
    ----------
    mount : pathlib.Path
        Cgroup mount to inspect; alternate paths are used by isolated tests.

    Returns
    -------
    bool
        Whether the production mount exposes the unified hierarchy root.
    """
    if mount != Path("/sys/fs/cgroup"):
        return True
    try:
        for line in Path("/proc/self/mountinfo").read_text().splitlines():
            fields = line.split()
            if len(fields) >= 10 and fields[4] == str(mount):
                separator = fields.index("-")
                return fields[3] == "/" and fields[separator + 1] == "cgroup2"
    except (OSError, ValueError, IndexError):
        return False
    return False


def cgroup_memory_limits(
    membership: Path = Path("/proc/self/cgroup"),
    mount: Path = Path("/sys/fs/cgroup"),
) -> dict[str, int | None] | None:
    """Read effective cgroup v2 memory and swap limits, including ancestors.

    Parameters
    ----------
    membership : pathlib.Path, optional
        Process cgroup membership file.
    mount : pathlib.Path, optional
        Cgroup v2 mount corresponding to that membership.

    Returns
    -------
    dict[str, int | None] or None
        Effective byte limits, with ``None`` for an unlimited resource; the
        whole result is ``None`` when a reliable reading is unavailable.
    """
    try:
        if not cgroup_mount_is_supported(mount):
            return None
        paths = [
            line[3:]
            for line in membership.read_text().splitlines()
            if line.startswith("0::")
        ]
        if len(paths) != 1 or not paths[0].startswith("/"):
            return None
        root = mount.resolve()
        current = (root / paths[0].lstrip("/")).resolve()
        if not current.is_relative_to(root):
            return None
        limits: dict[str, list[int]] = {"memory": [], "swap": []}
        while True:
            # The cgroup-v2 filesystem root lacks these controls, whereas a
            # delegated subtree mounted as the root can expose its own limits.
            if (
                current == root
                and not (current / "memory.max").exists()
                and not (current / "memory.swap.max").exists()
            ):
                break
            for key, filename in (
                ("memory", "memory.max"),
                ("swap", "memory.swap.max"),
            ):
                value = (current / filename).read_text().strip()
                if value != "max":
                    parsed = int(value)
                    if parsed < 0:
                        return None
                    limits[key].append(parsed)
            if current == root:
                break
            current = current.parent
        return {key: min(values) if values else None for key, values in limits.items()}
    except (OSError, ValueError):
        return None


def require_cgroup_memory_limits(
    actual: dict[str, int | None] | None, memory_mib: int | None, swap_mib: int | None
) -> None:
    """Reject a guarded run unless effective limits meet its declared bounds.

    Parameters
    ----------
    actual : dict[str, int | None] or None
        Effective cgroup v2 byte limits, or unavailable accounting.
    memory_mib : int or None
        Maximum permitted RAM in MiB, or no guard request.
    swap_mib : int or None
        Maximum permitted swap in MiB, or no guard request.

    Returns
    -------
    None
        Requested bounds are checked before the campaign can start.

    Raises
    ------
    ValueError
        If the requested pair is invalid, unavailable, or not enforced.
    """
    if memory_mib is None and swap_mib is None:
        return
    if memory_mib is None or swap_mib is None or memory_mib <= 0 or swap_mib < 0:
        reject("memory guard requires a positive RAM bound and nonnegative swap bound")
    if actual is None:
        reject("cannot verify cgroup v2 memory limits for guarded run")
    for key, bound in (("memory", memory_mib), ("swap", swap_mib)):
        limit = actual[key]
        if limit is None or limit > bound * 1024 * 1024:
            reject(f"effective cgroup {key} limit does not enforce the requested bound")


def cgroup_oom_kills(
    membership: Path = Path("/proc/self/cgroup"),
    mount: Path = Path("/sys/fs/cgroup"),
) -> int | None:
    """Read the current cgroup's hierarchical OOM-kill counter.

    Parameters
    ----------
    membership : pathlib.Path, optional
        Process cgroup membership file.
    mount : pathlib.Path, optional
        Cgroup v2 mount corresponding to that membership.

    Returns
    -------
    int or None
        Observed OOM-kill count, or ``None`` when it cannot be read.
    """
    try:
        if not cgroup_mount_is_supported(mount):
            return None
        paths = [
            line[3:]
            for line in membership.read_text().splitlines()
            if line.startswith("0::")
        ]
        if len(paths) != 1 or not paths[0].startswith("/"):
            return None
        root = mount.resolve()
        current = (root / paths[0].lstrip("/")).resolve()
        if not current.is_relative_to(root):
            return None
        for line in (current / "memory.events").read_text().splitlines():
            fields = line.split()
            if len(fields) == 2 and fields[0] == "oom_kill":
                count = int(fields[1])
                return count if count >= 0 else None
    except (OSError, ValueError):
        return None
    return None


def record_cgroup_oom_evidence(
    sample: dict[str, Any], before: int | None, after: int | None, exit_code: int | None
) -> None:
    """Attach cgroup OOM evidence to a killed command when counters changed.

    Parameters
    ----------
    sample : dict[str, Any]
        Sample outcome to update in place.
    before : int or None
        Cgroup OOM-kill count before command execution.
    after : int or None
        Cgroup OOM-kill count after command execution.
    exit_code : int or None
        Command exit status.

    Returns
    -------
    None
        Available counters and any supported failure diagnosis are retained.
    """
    if before is None or after is None:
        return
    sample["cgroup_oom_kills_before"] = before
    sample["cgroup_oom_kills_after"] = after
    if after > before and exit_code in {-signal.SIGKILL, 137}:
        sample.update(
            status="failed",
            reason="process was killed while the cgroup OOM counter increased",
            timing_valid=False,
        )


def wait_for_resources(process: subprocess.Popen[str], timeout: float) -> int | None:
    """Wait for one exact child and collect its independent resource usage.

    Parameters
    ----------
    process : subprocess.Popen
        Owned command whose status has not been reaped by another waiter.
    timeout : float
        Deadline in seconds; zero permits an unbounded wait.

    Returns
    -------
    int or None
        Per-command peak RSS in KiB, or unavailable resource accounting.

    Raises
    ------
    subprocess.TimeoutExpired
        If the command remains live after its deadline.
    """
    pid = getattr(process, "pid", None)
    if measurement_capabilities()["collector"] != "wait4" or not isinstance(pid, int):
        process.wait(timeout=timeout or None)
        return None
    deadline = time.monotonic() + timeout if timeout else None
    while True:
        waited_pid, status, usage = os.wait4(pid, os.WNOHANG)
        if waited_pid:
            process.returncode = os.waitstatus_to_exitcode(status)
            rss = int(usage.ru_maxrss)
            return (rss + 1023) // 1024 if platform.system() == "Darwin" else rss
        if deadline is not None and time.monotonic() >= deadline:
            raise subprocess.TimeoutExpired(process.args, timeout)
        time.sleep(0.01)


def version_provenance() -> dict[str, object]:
    """Retain installed and generated versions and reject known disagreements.

    Parameters
    ----------
    None

    Returns
    -------
    dict of str to object
        Distribution/build versions with explicit consistency state.

    Raises
    ------
    ValueError
        If generated and installed versions disagree before a new campaign.
    """
    installed = importlib.metadata.version("codira")
    try:
        generated = getattr(importlib.import_module("codira._version"), "version", None)
    except ModuleNotFoundError as error:
        if error.name != "codira._version":
            raise
        generated = None
    if isinstance(generated, str) and generated != installed:
        message = "Installed and generated Codira versions differ; run uv sync --offline before creating a campaign."
        raise ValueError(message)
    return {
        "distribution": installed,
        "generated": generated,
        "consistent": generated == installed if generated is not None else None,
    }


def native_acceleration_identity() -> dict[str, object]:
    """Capture optional FAISS acceleration from the native library itself.

    Parameters
    ----------
    None

    Returns
    -------
    dict[str, object]
        Actual SIMD configuration, or an explicit missing optional dependency.

    Raises
    ------
    ModuleNotFoundError
        An unrelated dependency of the optional plugin cannot be imported.
    """
    try:
        module = importlib.import_module("codira_similarity_index_faiss")
    except ModuleNotFoundError as error:
        if error.name not in {"codira_similarity_index_faiss", "faiss"}:
            raise
        return {"faiss": {"available": False, "reason": str(error)}}
    return {"faiss": module.runtime_diagnostics()}


def controlled_runtime_environment(environment: Mapping[str, str]) -> dict[str, str]:
    """Preserve explicit asset/profiling locations while isolating other controls.

    Parameters
    ----------
    environment : collections.abc.Mapping[str, str]
        Operator environment; unrelated CODIRA overrides are not forwarded.

    Returns
    -------
    dict[str, str]
        Normalized absolute model-root and profiling-directory controls only.

    Raises
    ------
    ValueError
        A supplied location is blank, relative or an existing non-directory.
    """
    controls = {}
    for name in ("CODIRA_MODEL_ROOT", "CODIRA_EMBEDDING_PROFILE_DIR"):
        if name not in environment:
            continue
        value = environment[name].strip()
        path = Path(value)
        if not value or not path.is_absolute() or (path.exists() and not path.is_dir()):
            reject(name + " must select a non-empty absolute directory")
        controls[name] = str(path.resolve())
    return controls


def coverage_is_partial(coverage: Mapping[str, object]) -> bool:
    """Recognize incomplete usable coverage in CLI or generation metadata.

    Parameters
    ----------
    coverage : collections.abc.Mapping[str, object]
        Coverage envelope or ready generation record. ``partial`` counts failed
        selected files; ``complete`` also accounts for unsupported/recovered input.

    Returns
    -------
    bool
        Whether known coverage gaps prevent complete-index comparisons.
    """
    if coverage.get("usable") is False:
        return False
    complete = coverage.get("complete", coverage.get("coverage_complete"))
    return bool(coverage.get("partial") or complete is False)


def classify_mcp_outcome(
    responses: list[dict[str, Any]], coverage: dict[str, Any]
) -> dict[str, Any]:
    """Classify protocol success separately from source coverage and usability.

    Parameters
    ----------
    responses : list of dict
        Retained MCP tool results and explicit prerequisite exclusions.
    coverage : dict
        Last reported generation coverage; all response coverage is also checked.

    Returns
    -------
    dict
        Operational status, comparison cohort and timing eligibility. Tool errors
        retain precedence over incomplete coverage.
    """
    payloads = [response.get("response") or {} for response in responses]
    envelopes = [
        coverage,
        *(
            payload.get("provenance", {}).get("index_coverage", {})
            for payload in payloads
        ),
    ]
    partial = any(coverage_is_partial(item) for item in envelopes) or any(
        payload.get("result", {}).get("status") == "partial" for payload in payloads
    )
    unusable = any(item.get("usable") is False for item in envelopes)
    status = (
        "failed"
        if any(response.get("is_error") for response in responses)
        else "unusable"
        if unusable
        else "partial"
        if partial
        else "passed"
    )
    return {
        "status": status,
        "usable": not unusable,
        "index_coverage": coverage,
        "comparison_group": "unusable_index"
        if unusable
        else "partial_coverage"
        if partial
        else "complete_index",
        "timing_valid": status == "passed",
        "partial_timing_valid": status == "partial",
    }


def inherit_mcp_coverage_policy(
    result: dict[str, Any],
    responses: list[dict[str, Any]],
    expected_coverage: dict[str, Any],
    policy: dict[str, Any] | None,
    expected_generation: int | None,
) -> None:
    """Qualify MCP coverage only when all reported generations match.

    Parameters
    ----------
    result : dict
        Classified MCP stage; its raw partial status remains visible.
    responses : list of dict
        Tool responses from the selected member workspace.
    expected_coverage : dict
        Structural coverage qualified for that workspace.
    policy : dict or None
        Verified source-scope or expected-fixture policy.
    expected_generation : int or None
        Generation attested by a successful fresh audit, or ``None``.

    Returns
    -------
    None
        A policy receipt is attached only with matching generation coverage.
    """
    if (
        result.get("status") != "partial"
        or expected_generation is None
        or not isinstance(policy, dict)
        or policy.get("eligibility") != "eligible"
    ):
        return
    keys = (
        "usable",
        "partial",
        "complete",
        "failed_file_count",
        "failed_paths",
        "indexed_file_count",
        "attempted_file_count",
    )
    if not all(key in expected_coverage for key in keys):
        return
    matched = False
    for response in responses:
        if response.get("excluded"):
            continue
        payload = response.get("response")
        if not isinstance(payload, dict):
            return
        tool_result = payload.get("result")
        if isinstance(tool_result, dict) and tool_result.get("status") == "partial":
            return
        provenance = payload.get("provenance")
        coverage = (
            provenance.get("index_coverage") if isinstance(provenance, dict) else None
        )
        if not isinstance(coverage, dict) or not coverage:
            return
        if (
            not isinstance(provenance, dict)
            or provenance.get("generation") != expected_generation
        ):
            return
        if not all(
            key in coverage and coverage[key] == expected_coverage[key] for key in keys
        ):
            return
        if "issue_count" in coverage and coverage[
            "issue_count"
        ] != expected_coverage.get("issue_count"):
            return
        matched = True
    if matched:
        result[supported_coverage_policy_key(policy)] = policy
        result["comparison_group"] = (
            "out_of_scope_policy"
            if policy.get("classification") == "out_of_scope_only"
            else "expected_invalid_fixture_policy"
        )


def mcp_error_details(responses: list[dict[str, Any]]) -> dict[str, str]:
    """Name actual tool errors without interpreting routine diagnostic prose.

    Parameters
    ----------
    responses : list of dict
        Retained tool responses carrying their protocol error flags.

    Returns
    -------
    dict[str, str]
        Failure reason when tool errors exist, otherwise an empty mapping.
    """
    names = [str(item["tool"]) for item in responses if item.get("is_error")]
    return {"reason": "MCP tool errors: " + ", ".join(names)} if names else {}


def classify_sample(
    argv: list[str], stdout: str, stderr: str, exit_code: int
) -> dict[str, Any]:
    """Classify process output without promoting partial or empty data to success.

    Parameters
    ----------
    argv : list of str
        Exact invocation before the timing wrapper.
    stdout : str
        Retained standard output.
    stderr : str
        Retained diagnostics.
    exit_code : int
        Actual process exit status.

    Returns
    -------
    dict
        Operational outcome and timing eligibility, with analysis failures.
    """
    operation = argv[1] if len(argv) > 1 else ""
    payload = {}
    if "--json" in argv:
        try:
            payload = json.loads(stdout)
            if not isinstance(payload, dict):
                failure = command_failure(
                    "process exited unsuccessfully"
                    if exit_code
                    else "invalid JSON envelope",
                    exit_code,
                    stderr,
                )
                failure["output_error"] = "invalid JSON envelope"
                return failure
        except ValueError:
            failure = command_failure(
                "process exited unsuccessfully"
                if exit_code
                else "malformed JSON output",
                exit_code,
                stderr,
            )
            failure["output_error"] = "malformed JSON output"
            return failure
    # These counts describe the current command's reported coverage scope.
    issues = (
        payload.get("results")
        if operation == "cov"
        else payload.get("coverage_issues")
        if operation == "index" and "--embeddings-only" not in argv
        else None
    )
    if isinstance(issues, list) and isinstance(payload.get("index_coverage"), dict):
        payload["index_coverage"] = {
            **payload["index_coverage"],
            "issue_count": len(issues),
        }
    if payload.get("status") in {"error", "failed", "invalid"}:
        return command_failure(
            "command reported an error", exit_code, stderr, payload.get("error")
        )
    if operation == "index":
        outcome = classify_index(payload, exit_code)
        if outcome is not None:
            return outcome
    empty = operation in READ_COMMANDS and (
        payload.get("status") == "no_matches"
        or (
            operation in {"calls", "refs"}
            and stdout.startswith(
                ("No call edges found", "No callable references found")
            )
        )
    )
    if exit_code not in ({0, 1} if empty else {0}):
        return command_failure("process exited unsuccessfully", exit_code, stderr)

    if operation in READ_COMMANDS and re.search(
        r"\[codira\] (?:Index (?:stale|missing|outdated|schema changed|not found)|Failed source or analysis configuration changed)",
        stderr,
    ):
        return {
            "status": "invalid_measurement",
            "reason": "query triggered automatic indexing",
            "timing_valid": False,
        }
    coverage = payload.get(
        "index_coverage", payload.get("provenance", {}).get("index_coverage", {})
    )
    if coverage.get("usable") is False:
        return {
            "status": "unusable",
            "usable": False,
            "timing_valid": False,
            "partial_timing_valid": False,
            "comparison_group": "unusable_index",
            "index_coverage": coverage,
        }
    partial = bool(
        coverage_is_partial(coverage)
        or "[codira] Partial index:" in stderr
        or payload.get("result", {}).get("status") == "partial"
    )
    if partial:
        return {
            "status": "partial_empty" if empty else "partial",
            "usable": coverage.get("usable", True),
            "index_coverage": coverage,
            "timing_valid": False,
            "partial_timing_valid": True,
            "comparison_group": "partial_coverage",
            "embedding_complete": payload.get("summary", {}).get(
                "embedding_complete", False
            ),
        }
    return {
        "status": "empty" if empty else "passed",
        "timing_valid": True,
        "comparison_group": "complete_index",
        "usable": True,
        "index_coverage": coverage,
        "embedding_complete": payload.get("summary", {}).get(
            "embedding_complete", False
        ),
    }


def has_analysis_failures(indexed: dict[str, Any]) -> bool:
    """Identify failed source attempts independently of coverage gaps.

    Parameters
    ----------
    indexed : dict
        Structural stage result with retained coverage and failure diagnostics.

    Returns
    -------
    bool
        Whether explicit indexing would retry a recorded source failure.
    """
    fixture_status = supported_coverage_policy(indexed)
    if (
        isinstance(fixture_status, dict)
        and fixture_status.get("eligibility") == "eligible"
    ):
        return False
    coverage = indexed.get("index_coverage", {})
    return bool(
        coverage.get("partial")
        or coverage.get("failed_file_count")
        or coverage.get("failed_paths")
        or indexed.get("analysis_failures")
        or indexed.get("failed_files")
    )


def supported_coverage_policy(result: dict[str, Any]) -> dict[str, Any] | None:
    """Return verified source-scope or expected-fixture eligibility evidence.

    Parameters
    ----------
    result : dict
        Retained index or measurement result.

    Returns
    -------
    dict or None
        Policy receipt, retaining its original classification.
    """
    for key in ("expected_invalid_fixture_status", "out_of_scope_coverage_status"):
        value = result.get(key)
        if isinstance(value, dict) and value.get("eligibility") == "eligible":
            return value
    return None


def supported_coverage_policy_key(status: dict[str, Any]) -> str:
    """Select the retained result field for one coverage-policy receipt.

    Parameters
    ----------
    status : dict
        Verified policy receipt.

    Returns
    -------
    str
        Stable field that distinguishes unsupported scope from fixtures.
    """
    return (
        "out_of_scope_coverage_status"
        if status.get("classification") == "out_of_scope_only"
        else "expected_invalid_fixture_status"
    )


class RuntimeDriftError(RuntimeError):
    """Signal a retained runtime integrity failure at a stage boundary.

    Parameters
    ----------
    boundary : str
        Boundary at which the mismatch was observed.
    """

    def __init__(self, boundary: str) -> None:
        """Initialize an actionable runtime-drift diagnostic.

        Parameters
        ----------
        boundary : str
            Boundary at which the mismatch was observed.

        Returns
        -------
        None
            The exception carries the retained boundary diagnosis.
        """
        super().__init__(f"runtime changed {boundary} benchmark stage")


def audit_clang_frontend_database(
    database: Path,
    backend: str,
    repository: Path,
    source_hashes: dict[Path, str],
    validated_profile_ids: dict[Path, str] | None = None,
) -> dict[str, Any]:
    """Classify every C/C++ source as Clang-proven or explicitly held.

    Parameters
    ----------
    database : pathlib.Path
        Closed backend database produced by the just-completed index stage.
    backend : str
        Backend name, either ``sqlite`` or ``duckdb``.
    repository : pathlib.Path
        Exact indexed corpus root.
    source_hashes : dict[pathlib.Path, str]
        Translation units and headers mapped to their captured source digests.
    validated_profile_ids : dict[pathlib.Path, str] or None
        Exact profile identities independently validated before preparation.

    Returns
    -------
    dict[str, Any]
        Machine-readable exact Clang counts, held paths and infrastructure
        failures. Fallback is accounted as held and never as Clang evidence.
    """
    expected = {path.resolve(): digest for path, digest in source_hashes.items()}
    rows: list[tuple[Any, ...]] = []
    connection: Any
    database_errors: tuple[type[BaseException], ...] = (
        ImportError,
        OSError,
        sqlite3.Error,
    )
    try:
        if backend == "sqlite":
            connection = sqlite3.connect(f"file:{database.resolve()}?mode=ro", uri=True)
        elif backend == "duckdb":
            import duckdb

            database_errors = (*database_errors, duckdb.Error)
            connection = duckdb.connect(str(database.resolve()), read_only=True)
        else:
            return {"passed": False, "reason": f"unsupported backend: {backend}"}
        try:
            rows = connection.execute(
                "SELECT files.path, files.hash, files.analyzer_name, "
                "analysis_status.grammar, analysis_status.target_contract, "
                "analysis_status.coverage_state, analysis_status.omitted_categories "
                "FROM files LEFT JOIN analysis_status ON files.path = analysis_status.path"
            ).fetchall()
        finally:
            connection.close()
    except database_errors as error:
        return {"passed": False, "reason": f"backend status read failed: {error}"}
    observed: dict[Path, tuple[Any, ...]] = {}
    failures: list[dict[str, str]] = []
    for row in rows:
        path = Path(str(row[0])).resolve()
        if path in observed:
            failures.append(
                {"path": str(path), "reason": "duplicate persisted file row"}
            )
        observed[path] = row
    held_sources: list[dict[str, str]] = []
    tree_sitter_fallbacks = 0
    clang_rows = 0
    for path, source_hash in expected.items():
        persisted_row = observed.get(path)
        if persisted_row is None:
            held_sources.append({"path": str(path), "reason": "no persisted file row"})
            continue
        classification, reason, is_fallback, row_failures = _classify_clang_status_row(
            path,
            source_hash,
            persisted_row,
            (validated_profile_ids or {}).get(path),
        )
        failures.extend(row_failures)
        if is_fallback:
            tree_sitter_fallbacks += 1
        if classification == "clang":
            clang_rows += 1
        elif not row_failures:
            held_sources.append(
                {"path": str(path), "reason": reason or "Clang status unavailable"}
            )
    return {
        "passed": not failures and clang_rows + len(held_sources) == len(expected),
        "coverage_complete": not failures
        and clang_rows == len(expected)
        and not held_sources,
        "database_path": str(database.resolve()),
        "backend": backend,
        "repository": str(repository.resolve()),
        "expected_source_count": len(expected),
        "clang_proven_count": clang_rows,
        "held_source_count": len(held_sources),
        "held_sources": held_sources,
        "tree_sitter_fallback_count": tree_sitter_fallbacks,
        "failures": failures,
    }


def _classify_clang_status_row(
    path: Path,
    expected_hash: str,
    row: tuple[Any, ...],
    expected_profile_identity: str | None,
) -> tuple[str, str | None, bool, list[dict[str, str]]]:
    """Classify one persisted source row without upgrading fallback evidence.

    Parameters
    ----------
    path : pathlib.Path
        Expected corpus source path.
    expected_hash : str
        Captured exact source digest.
    row : tuple[Any, ...]
        Joined file and analysis-status columns from the backend.
    expected_profile_identity : str or None
        Preparation-bound unique profile identity for this source.

    Returns
    -------
    tuple
        Classification, hold reason, fallback marker, and integrity failures.
    """
    (
        _stored_path,
        stored_hash,
        analyzer_name,
        grammar,
        target_json,
        state,
        omitted_json,
    ) = row
    failures: list[dict[str, str]] = []
    if stored_hash != expected_hash:
        failures.append({"path": str(path), "reason": "persisted source hash differs"})
    suffix = path.suffix.lower()
    expected_analyzer = (
        "c" if suffix == ".c" else "cpp" if suffix in {".cc", ".cpp", ".cxx"} else None
    )
    if expected_analyzer is not None and analyzer_name != expected_analyzer:
        failures.append(
            {
                "path": str(path),
                "reason": f"persisted analyzer is {analyzer_name}, expected {expected_analyzer}",
            }
        )
    if grammar is None and target_json is None and state is None:
        return "held", "persisted analysis status is absent", False, failures
    try:
        target = json.loads(str(target_json))
        omitted = json.loads(str(omitted_json))
    except (TypeError, json.JSONDecodeError):
        failures.append(
            {"path": str(path), "reason": "persisted status JSON is invalid"}
        )
        return "invalid", None, False, failures
    if not isinstance(target, dict) or not isinstance(omitted, list):
        failures.append(
            {"path": str(path), "reason": "persisted status shape is invalid"}
        )
        return "invalid", None, False, failures
    fallback = target.get("selected_frontend") == "tree-sitter" or str(
        grammar
    ).startswith("tree-sitter-")
    expected_language = (
        "c"
        if grammar == "clang-c-frontend"
        else "cpp"
        if grammar == "clang-cpp-frontend"
        else None
    )
    status_ok = (
        expected_language is not None
        and target.get("frontend") == "clang"
        and target.get("language") == expected_language
        and target.get("requested_source_path") == str(path)
        and target.get("requested_source_sha256") == expected_hash
        and isinstance(target.get("profile_identity"), str)
        and target.get("profile_identity") == expected_profile_identity
        and isinstance(target.get("compilation_context"), dict)
        and state == "complete"
        and not omitted
        and target.get("selected_frontend") != "tree-sitter"
    )
    if failures:
        return "invalid", None, fallback, failures
    if status_ok:
        return "clang", None, False, []
    if fallback:
        return "held", "Tree-sitter fallback", True, []
    if expected_profile_identity is None:
        return "held", "no uniquely validated captured profile was selected", False, []
    if target.get("profile_identity") != expected_profile_identity:
        return (
            "held",
            "persisted profile identity differs from selected profile",
            False,
            [],
        )
    return "held", f"Clang status unavailable or partial: {state}", False, []


def verify_clang_external_inputs(spec: dict[str, Any]) -> dict[str, Any]:
    """Recheck every immutable Clang context input named by the manifest.

    Parameters
    ----------
    spec : dict[str, Any]
        Validated benchmark manifest with Clang context bindings.

    Returns
    -------
    dict[str, Any]
        Toolchain identity re-read from the exact helper build receipt.

    Raises
    ------
    ValueError
        An input is absent, malformed, changed, or the live Clang toolchain
        differs from the manifest-bound identity.
    """
    if spec.get("require_clang_frontend_status") is not True:
        return {}
    unique = _checked_clang_external_paths(spec.get("clang_external_inputs"))
    expected_identity = spec.get("clang_toolchain")
    if not isinstance(expected_identity, dict):
        reject("Clang manifest lacks its toolchain identity")
    helper_value = expected_identity.get("helper_path")
    receipt_value = expected_identity.get("build_receipt_path")
    if not isinstance(helper_value, str) or not isinstance(receipt_value, str):
        reject("Clang manifest toolchain paths are malformed")
    helper_path = Path(helper_value).resolve()
    receipt_path = Path(receipt_value).resolve()
    if helper_path not in unique or receipt_path not in unique:
        reject("Clang toolchain paths are not included in external input bindings")
    try:
        from codira_clang_frontend import ClangFrontend, __version__

        frontend = ClangFrontend(helper_path, receipt_path, package_version=__version__)
        identity = frontend._load_toolchain_identity()
    except (ImportError, OSError, ValueError, json.JSONDecodeError) as error:
        reject("live Clang toolchain validation failed: " + str(error))
    actual_identity = {
        "helper_path": str(identity.helper_path),
        "helper_sha256": identity.helper_sha256,
        "build_receipt_path": str(identity.build_receipt_path),
        "build_receipt_sha256": identity.build_receipt_sha256,
        "compiler_path": str(identity.compiler_path),
        "compiler_sha256": identity.compiler_sha256,
        "compiler_version": identity.compiler_version,
        "resource_dir": str(identity.resource_dir),
        "resource_probe_sha256": identity.resource_probe_sha256,
        "frontend_package_version": identity.package_version,
    }
    if expected_identity != actual_identity:
        reject("live Clang toolchain identity differs from the manifest")
    return actual_identity


def _checked_clang_external_paths(bindings: object) -> dict[Path, str]:
    """Validate exact external profile, helper and receipt files.

    Parameters
    ----------
    bindings : object
        Manifest value expected to map repositories and languages to files.

    Returns
    -------
    dict[pathlib.Path, str]
        Unique canonical paths bound to their expected digest.
    """
    if not isinstance(bindings, dict) or not bindings:
        reject("Clang stress manifest lacks external input bindings")
    unique: dict[Path, str] = {}
    for repository, language_rows in bindings.items():
        if not isinstance(repository, str) or not isinstance(language_rows, dict):
            reject("Clang external input binding is malformed")
        for language, inputs in language_rows.items():
            if language not in {"c", "cpp"} or not isinstance(inputs, list):
                reject("Clang external input language binding is malformed")
            for item in inputs:
                if not isinstance(item, dict):
                    reject("Clang external input row is malformed")
                path_value = item.get("path")
                expected = item.get("sha256")
                if not isinstance(path_value, str) or not isinstance(expected, str):
                    reject("Clang external input path or digest is malformed")
                path = Path(path_value).resolve()
                if not path.is_file() or digest(path) != expected:
                    reject("Clang external input changed: " + str(path))
                previous = unique.setdefault(path, expected)
                if previous != expected:
                    reject("Clang external input has conflicting digests: " + str(path))
    return unique


def _clang_source_hash_inventory(
    repository: Path, analyzer_loc: dict[str, Any]
) -> tuple[dict[Path, str], list[str], list[dict[str, object]], list[str]]:
    """Hash the C/C++ source and header paths selected by manifest coverage.

    Parameters
    ----------
    repository : pathlib.Path
        Pinned corpus repository root.
    analyzer_loc : dict[str, Any]
        Manifest analyzer LOC declaration.

    Returns
    -------
    tuple[dict[pathlib.Path, str], list[str], list[dict[str, object]], list[str]]
        Exact inventoried hashes, held symlink directories, held source/header
        symlinks, and inventory failures such as an unavailable source root.
    """
    suffixes: set[str] = set()
    if int(analyzer_loc.get("c", 0)) > 0:
        suffixes.update({".c", ".h"})
    if int(analyzer_loc.get("cpp", 0)) > 0:
        suffixes.update({".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp", ".hxx", ".ipp"})
    expected: dict[Path, str] = {}
    failures: list[str] = []
    held_directories: list[str] = []
    held_symlink_files: list[dict[str, object]] = []
    if not repository.is_dir():
        return (
            expected,
            held_directories,
            held_symlink_files,
            ["source repository is absent"],
        )
    repository_root = repository.resolve()
    for directory, dirnames, filenames in os.walk(repository, followlinks=False):
        current = Path(directory)
        retained: list[str] = []
        for name in sorted(dirnames):
            candidate = current / name
            if name in {".git", ".codira", ".artifacts"}:
                continue
            if candidate.is_symlink():
                held_directories.append(str(candidate.resolve()))
                continue
            retained.append(name)
        dirnames[:] = retained
        for name in filenames:
            path = current / name
            if path.suffix.lower() in suffixes:
                if path.is_symlink():
                    target = path.resolve()
                    held_symlink_files.append(
                        {
                            "path": str(path.absolute()),
                            "target": str(target),
                            "outside_repository": not target.is_relative_to(
                                repository_root
                            ),
                        }
                    )
                    continue
                resolved = path.resolve()
                expected[resolved] = digest(resolved)
    return expected, held_directories, held_symlink_files, failures


def classify_index(payload: dict[str, Any], exit_code: int) -> dict[str, Any] | None:
    """Separate queryable analysis failure from unusable structural state.

    Parameters
    ----------
    payload : dict
        Original indexing response.
    exit_code : int
        Original process exit status.

    Returns
    -------
    dict or None
        Partial, failed or unusable outcome; otherwise continue classification.
    """
    summary = payload.get("summary", {})
    if "summary" not in payload:
        return {
            "status": "failed",
            "reason": "missing index summary",
            "timing_valid": False,
        }
    coverage = payload.get("index_coverage", {})
    failures = payload.get("failures", [])
    usable = bool(
        coverage.get("usable", summary.get("indexed", 0) + summary.get("reused", 0) > 0)
    )
    if summary.get("failed", 0) or failures:
        return {
            "status": "failed" if exit_code else "partial" if usable else "unusable",
            "reason": "index skipped failed files" if usable else "index is unusable",
            "analysis_failures": failures,
            "failed_files": summary.get("failed", len(failures)),
            "usable": usable,
            "index_coverage": coverage
            or {"partial": True, "complete": False, "usable": usable},
            "embedding_complete": summary.get("embedding_complete", False),
            "comparison_group": "partial_coverage",
            "timing_valid": False,
            "partial_timing_valid": usable and exit_code == 0,
        }
    if coverage and not usable:
        return {
            "status": "unusable",
            "usable": False,
            "index_coverage": coverage,
            "timing_valid": False,
        }
    return None


def expected_invalid_fixtures(repo: dict[str, Any]) -> dict[str, dict[str, str]]:
    """Map declared invalid fixtures by their corpus-relative source path.

    Parameters
    ----------
    repo : dict
        Pinned repository manifest entry.

    Returns
    -------
    dict[str, dict[str, str]]
        Fixture declarations keyed by normalized relative path.
    """
    entries = repo.get("expected_invalid_files", [])
    if not isinstance(entries, list):
        reject(f"expected_invalid_files must be a list for {repo.get('label', '?')}")
    fixtures: dict[str, dict[str, str]] = {}
    root = Path(repo["path"]).resolve()
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) != {
            "path",
            "sha256",
            "analyzer_name",
            "error_type",
            "diagnostic",
        }:
            reject("invalid expected-invalid fixture declaration")
        relative = entry["path"]
        if (
            not isinstance(relative, str)
            or not relative
            or "\\" in relative
            or Path(relative).is_absolute()
            or ".." in Path(relative).parts
            or relative in fixtures
        ):
            reject(
                "expected-invalid fixture path must be unique and repository-relative"
            )
        source = root / relative
        if (
            source.is_symlink()
            or not source.is_file()
            or not source.resolve().is_relative_to(root)
        ):
            reject(
                f"expected-invalid fixture is not a regular repository file: {relative}"
            )
        expected_digest = entry["sha256"]
        if (
            not isinstance(expected_digest, str)
            or not re.fullmatch(r"[0-9a-f]{64}", expected_digest)
            or digest(source) != expected_digest
        ):
            reject(f"expected-invalid fixture source digest mismatch: {relative}")
        if not all(
            isinstance(entry[field], str) and entry[field]
            for field in ("analyzer_name", "error_type", "diagnostic")
        ):
            reject(
                f"expected-invalid fixture requires analyzer, error type and diagnostic: {relative}"
            )
        fixtures[relative] = entry
    return fixtures


def load_expected_invalid_fixture_catalog() -> tuple[dict[str, Any], str]:
    """Load and verify reviewed fixture declarations against retained receipts.

    Parameters
    ----------
    None

    Returns
    -------
    tuple[dict, str]
        Parsed v1 declaration and its SHA-256 digest.

    Raises
    ------
    ValueError
        If the declaration, source manifest, config, receipt or failure differs.
    """
    catalog_path = EXPECTED_INVALID_FIXTURE_CATALOG
    catalog = json.loads(catalog_path.read_text())
    if catalog.get("schema_version") != 1:
        reject("unsupported expected-invalid fixture declaration schema")
    reference = catalog.get("reference_evidence", {})
    repo_root = Path(__file__).resolve().parents[1]
    reference_manifest = repo_root / reference.get("manifest", "")
    run_identity = repo_root / reference.get("run_identity", "")
    if digest(reference_manifest) != reference.get("manifest_sha256") or digest(
        run_identity
    ) != reference.get("run_identity_sha256"):
        reject("expected-invalid reference manifest or run identity changed")
    reference_spec = json.loads(reference_manifest.read_text())
    identity = json.loads(run_identity.read_text())
    for fixture in catalog.get("fixtures", []):
        repo = next(
            (
                item
                for item in reference_spec["repositories"]
                if item["label"] == fixture["repository"]
            ),
            None,
        )
        if repo is None or repo["revision"] != fixture["revision"]:
            reject("expected-invalid fixture corpus revision changed")
        config_path = fixture["observed_config"]["path"]
        config_digest = fixture["observed_config"]["sha256"]
        if (
            identity.get("configs", {}).get(config_path) != config_digest
            or digest(reference_manifest.parent / config_path) != config_digest
        ):
            reject("expected-invalid fixture reference configuration changed")
        receipt = repo_root / fixture["failure_receipt"]["path"]
        if digest(receipt) != fixture["failure_receipt"]["sha256"]:
            reject("expected-invalid fixture failure receipt changed")
        payload = json.loads(receipt.read_text())
        source_root = Path(repo["path"]).resolve()
        source = source_root / fixture["path"]
        if (
            source.is_symlink()
            or not source.is_file()
            or digest(source) != fixture["sha256"]
        ):
            reject(f"expected-invalid fixture source changed: {fixture['path']}")
        matching_failure = next(
            (
                failure
                for failure in payload.get("failures", [])
                if isinstance(failure, dict)
                and failure.get("path")
                == str((source_root / fixture["path"]).resolve())
            ),
            None,
        )
        if (
            matching_failure is None
            or matching_failure.get("analyzer_name") != fixture["analyzer_name"]
            or matching_failure.get("error_type") != fixture["error_type"]
            or normalized_fixture_diagnostic(
                str(matching_failure.get("reason", "")), source_root
            )
            != fixture["diagnostic"]
        ):
            reject(f"expected-invalid fixture receipt mismatch: {fixture['path']}")
    return catalog, digest(catalog_path)


def tracked_source_scope_record(
    repo: dict[str, Any], *, include_prometheus_jsonl: bool = True
) -> dict[str, Any]:
    """Derive tracked excluded-tree prefixes and pin the full Git path inventory.

    Parameters
    ----------
    repo : dict
        Pinned repository manifest entry.
    include_prometheus_jsonl : bool, optional
        Include the reviewed Prometheus rule for newly prepared campaigns.
        Disable it when validating an older inventory without that rule.

    Returns
    -------
    dict
        Scope prefixes, tracked-path inventory, revision and inventory digest.
    """
    from codira.repository_scope import discover_tracked_source_scope

    root = Path(repo["path"]).resolve()
    git = shutil.which("git") or "/usr/bin/git"
    head = subprocess.check_output(
        [git, "-C", str(root), "rev-parse", "HEAD"], text=True
    ).strip()
    if head != repo["revision"]:
        reject(f"repository scope revision mismatch: {repo['label']}")
    if subprocess.check_output(
        [git, "-C", str(root), "status", "--porcelain", "--untracked-files=all"],
        text=True,
    ).strip():
        reject(f"repository scope requires a clean pinned checkout: {repo['label']}")
    tracked_bytes = subprocess.check_output(
        [git, "-C", str(root), "ls-files", "--cached", "-z"]
    )
    try:
        tracked_paths = [
            path.decode("utf-8") for path in tracked_bytes.split(b"\0") if path
        ]
    except UnicodeDecodeError as error:
        reject(f"tracked path inventory is not UTF-8 for {repo['label']}: {error}")
    scope = discover_tracked_source_scope(root, include_tracked_file_symlinks=True)
    record = {
        "repository": repo["label"],
        "revision": head,
        "tracked_path_count": len(tracked_paths),
        "tracked_path_inventory_sha256": hashlib.sha256(tracked_bytes).hexdigest(),
        "tracked_paths": tracked_paths,
        "include_tracked_paths": list(scope.include_tracked_paths),
        "include_tracked_file_symlinks": scope.include_tracked_file_symlinks,
        "include_all_tracked_analyzer_paths": True,
    }
    if repo["label"] == "rust-zed":
        record["jsonl_scope"] = zed_jsonl_scope_record(root, head)
    elif repo["label"] == "cpp-llvm-project":
        record["jsonl_scope"] = llvm_jsonl_scope_record(root, head)
    elif repo["label"] == "go-prometheus" and include_prometheus_jsonl:
        record["jsonl_scope"] = prometheus_jsonl_scope_record(root, head)
    return record


def prometheus_jsonl_scope_record(root: Path, revision: str) -> dict[str, str]:
    """Pin the Prometheus line-oriented reader and its JSON-record fixture.

    Parameters
    ----------
    root : pathlib.Path
        Pinned Prometheus checkout.
    revision : str
        Manifest-pinned Git revision.

    Returns
    -------
    dict of str to str
        Exact fixture rule and source evidence digests.
    """
    evidence_path = "model/labels/test_utils.go"
    sample_path = "tsdb/testdata/20kseries.json"
    pattern = "**/" + sample_path
    evidence = root / evidence_path
    sample = root / sample_path
    text = evidence.read_text(encoding="utf-8")
    if not all(
        marker in text
        for marker in ("func ReadLabels(", "scanner.Scan()", "scanner.Text()")
    ):
        reject(
            "pinned Prometheus JSON Lines evidence no longer matches the reviewed reader"
        )
    if not sample.match(pattern) or not sample.is_file():
        reject(
            "pinned Prometheus JSON Lines fixture does not match its configured path rule"
        )
    count = 0
    try:
        with sample.open(encoding="utf-8") as stream:
            for line in stream:
                json.loads(line)
                count += 1
    except ValueError as exc:
        reject(
            f"pinned Prometheus JSON Lines fixture contains an invalid record: {exc}"
        )
    if count < 2:
        reject("pinned Prometheus JSON Lines fixture no longer has multiple records")
    return {
        "revision": revision,
        "pattern": pattern,
        "evidence_path": evidence_path,
        "evidence_sha256": digest(evidence),
        "sample_path": sample_path,
        "sample_sha256": digest(sample),
    }


def llvm_jsonl_scope_record(root: Path, revision: str) -> dict[str, str]:
    """Pin the LLVM line-oriented reader and its valid JSON Lines fixture.

    Parameters
    ----------
    root : pathlib.Path
        Pinned LLVM checkout.
    revision : str
        Manifest-pinned Git revision.

    Returns
    -------
    dict of str to str
        Exact fixture rule and source evidence digests.
    """
    evidence_path = "llvm/utils/llvm-original-di-preservation.py"
    sample_path = "llvm/test/tools/llvm-original-di-preservation/Inputs/origin.json"
    pattern = "**/" + sample_path
    evidence = root / evidence_path
    sample = root / sample_path
    text = evidence.read_text(encoding="utf-8")
    if "for json_object_line in json_objects_file" not in text or (
        "loads(json_object_line)" not in text
    ):
        reject("pinned LLVM JSON Lines evidence no longer matches the reviewed reader")
    if not sample.match(pattern) or not sample.is_file():
        reject("pinned LLVM JSON Lines sample does not match its configured path rule")
    lines = sample.read_text(encoding="utf-8").splitlines()
    if len(lines) < 2:
        reject("pinned LLVM JSON Lines sample no longer has multiple records")
    try:
        for line in lines:
            json.loads(line)
    except ValueError as exc:
        reject(f"pinned LLVM JSON Lines sample contains an invalid record: {exc}")
    return {
        "revision": revision,
        "pattern": pattern,
        "evidence_path": evidence_path,
        "evidence_sha256": digest(evidence),
        "sample_path": sample_path,
        "sample_sha256": digest(sample),
    }


def zed_jsonl_scope_record(root: Path, revision: str) -> dict[str, str]:
    """Verify the pinned Zed line-record reader and its matching fixture path.

    Parameters
    ----------
    root : pathlib.Path
        Pinned Zed checkout.
    revision : str
        Manifest-pinned Git revision.

    Returns
    -------
    dict of str to str
        Narrow path rule and source/sample digests that justify it.
    """
    evidence_path = "crates/vim/src/test/neovim_connection.rs"
    sample_path = "crates/vim/test_data/test_a.json"
    pattern = "**/crates/vim/test_data/*.json"
    evidence = root / evidence_path
    sample = root / sample_path
    lines = evidence.read_text(encoding="utf-8").splitlines()
    cited_lines = "\n".join(lines[476:509])
    if (
        "for line in json.lines()" not in cited_lines
        or "serde_json::from_str(line)" not in cited_lines
    ):
        reject("pinned Zed JSON Lines evidence no longer matches the reviewed reader")
    if not sample.match(pattern) or not sample.is_file():
        reject("pinned Zed JSON Lines sample does not match its configured path rule")
    return {
        "revision": revision,
        "pattern": pattern,
        "evidence_path": evidence_path,
        "evidence_lines": "477-509",
        "evidence_sha256": digest(evidence),
        "sample_path": sample_path,
        "sample_sha256": digest(sample),
    }


def prepare_tracked_source_scope(
    spec: dict[str, Any], destination: Path, documents: dict[str, str]
) -> None:
    """Pin tracked-source scope and enable it in every generated profile config.

    Parameters
    ----------
    spec : dict
        Fresh campaign manifest being prepared.
    destination : pathlib.Path
        Output directory for the manifest and inventory receipts.
    documents : dict[str, str]
        Mutable profile configuration contents keyed by output-relative path.

    Returns
    -------
    None
        Configs and manifest carry source revision and complete inventory hashes.
    """
    if not all(
        isinstance(repo.get("path"), str) and isinstance(repo.get("revision"), str)
        for repo in spec["repositories"]
    ):
        return
    inventory: dict[str, dict[str, Any]] = {}
    for repo in spec["repositories"]:
        record = tracked_source_scope_record(repo)
        paths = record.pop("tracked_paths")
        inventory_path = Path("source-scope") / f"{repo['label']}.json"
        inventory_payload = {**record, "tracked_paths": paths}
        content = json.dumps(inventory_payload, indent=2, sort_keys=True) + "\n"
        write(destination / inventory_path, inventory_payload)
        record["inventory_path"] = inventory_path.as_posix()
        record["inventory_sha256"] = hashlib.sha256(content.encode()).hexdigest()
        config_digests: dict[str, str] = {}
        for profile, relative in repo["configs"].items():
            document = tomlkit.parse(documents[relative])
            scope = document.setdefault("repository_scope", tomlkit.table())
            scope["include_tracked_paths"] = record["include_tracked_paths"]
            scope["include_tracked_file_symlinks"] = record[
                "include_tracked_file_symlinks"
            ]
            scope["include_all_tracked_analyzer_paths"] = record[
                "include_all_tracked_analyzer_paths"
            ]
            jsonl_scope = record.get("jsonl_scope")
            if isinstance(jsonl_scope, dict):
                plugins = document.setdefault("plugins", tomlkit.table())
                json_config = plugins.setdefault("analyzer-json", tomlkit.table())
                jsonl_paths = list(json_config.get("jsonl_paths", []))
                json_config["jsonl_paths"] = sorted(
                    set(jsonl_paths + [jsonl_scope["pattern"]])
                )
            serialized = tomlkit.dumps(document)
            documents[relative] = serialized
            config_digests[profile] = hashlib.sha256(
                serialized.encode("utf-8")
            ).hexdigest()
        repo["repository_scope_config_sha256"] = config_digests
        inventory[repo["label"]] = record
    spec["repository_scope_inventory"] = inventory


def validate_tracked_source_scope(manifest: Path, spec: dict[str, Any]) -> None:
    """Verify pinned tracked-source inventories and generated scope settings.

    Parameters
    ----------
    manifest : pathlib.Path
        Prepared campaign manifest.
    spec : dict
        Parsed manifest contents.

    Returns
    -------
    None
        Changed revisions, path inventories, prefixes or config hashes are rejected.
    """
    inventory = spec.get("repository_scope_inventory")
    if inventory is None:
        return
    for repo in spec["repositories"]:
        record = inventory.get(repo["label"])
        if not isinstance(record, dict):
            reject(f"missing tracked-source scope inventory: {repo['label']}")
        path = manifest.parent / record["inventory_path"]
        if digest(path) != record.get("inventory_sha256"):
            reject(f"tracked-source inventory digest mismatch: {repo['label']}")
        saved = json.loads(path.read_text())
        if repo["label"] == "go-prometheus" and "jsonl_scope" not in saved:
            current = tracked_source_scope_record(repo, include_prometheus_jsonl=False)
        else:
            current = tracked_source_scope_record(repo)
        if (
            saved != {**current, "tracked_paths": current.pop("tracked_paths")}
            or record.get("revision") != repo["revision"]
            or record.get("tracked_path_inventory_sha256")
            != saved.get("tracked_path_inventory_sha256")
            or repo.get("repository_scope_config_sha256")
            != {
                profile: digest(manifest.parent / config)
                for profile, config in repo["configs"].items()
            }
        ):
            reject(f"tracked-source scope changed: {repo['label']}")
        for config_path in repo["configs"].values():
            config = tomllib.loads((manifest.parent / config_path).read_text())
            scope = config.get("repository_scope", {})
            if (
                scope.get("include_tracked_paths") != record["include_tracked_paths"]
                or scope.get("include_tracked_file_symlinks")
                is not record["include_tracked_file_symlinks"]
                or scope.get("include_all_tracked_analyzer_paths")
                is not record["include_all_tracked_analyzer_paths"]
            ):
                reject(f"tracked-source scope config mismatch: {repo['label']}")
            jsonl_scope = record.get("jsonl_scope")
            if isinstance(jsonl_scope, dict) and jsonl_scope[
                "pattern"
            ] not in config.get("plugins", {}).get("analyzer-json", {}).get(
                "jsonl_paths", []
            ):
                reject(f"reviewed JSON Lines path rule missing: {repo['label']}")


def prepare_expected_invalid_fixture_declarations(
    spec: dict[str, Any], destination: Path
) -> None:
    """Bind applicable reviewed fixture declarations to a fresh manifest.

    Parameters
    ----------
    spec : dict
        New campaign manifest being prepared.
    destination : pathlib.Path
        Directory containing the new manifest and copied configurations.

    Returns
    -------
    None
        Matching fixture records and plan configuration digests are added.
    """
    catalog, catalog_digest = load_expected_invalid_fixture_catalog()
    codira_root = Path(
        spec.get("codira_root", Path(__file__).resolve().parents[1])
    ).resolve()
    try:
        catalog_relative_path = EXPECTED_INVALID_FIXTURE_CATALOG.resolve().relative_to(
            codira_root
        )
    except ValueError:
        catalog_relative_path = EXPECTED_INVALID_FIXTURE_CATALOG.resolve()
    spec["expected_invalid_fixture_catalog"] = {
        "path": str(catalog_relative_path),
        "sha256": catalog_digest,
        "schema_version": catalog["schema_version"],
    }
    for repo in spec["repositories"]:
        cases = [
            fixture
            for fixture in catalog["fixtures"]
            if fixture["repository"] == repo["label"]
        ]
        if not cases:
            continue
        if any(fixture["revision"] != repo["revision"] for fixture in cases):
            reject(f"expected-invalid fixture revision mismatch: {repo['label']}")
        declarations = [
            {
                key: fixture[key]
                for key in (
                    "path",
                    "sha256",
                    "analyzer_name",
                    "error_type",
                    "diagnostic",
                )
            }
            for fixture in cases
        ]
        existing = repo.get("expected_invalid_files", [])
        if existing and existing != declarations:
            reject(f"conflicting expected-invalid declarations: {repo['label']}")
        repo["expected_invalid_files"] = declarations
        repo["expected_invalid_fixture_context"] = {
            "schema_version": catalog["schema_version"],
            "catalog_sha256": catalog_digest,
            "corpus_revision": repo["revision"],
            "plan_config_sha256": {
                profile: digest(destination / relative)
                for profile, relative in repo["configs"].items()
            },
        }


def validate_expected_invalid_fixture_context(
    manifest: Path, spec: dict[str, Any], repo: dict[str, Any]
) -> None:
    """Verify fixture provenance and config pins carried by a prepared plan.

    Parameters
    ----------
    manifest : pathlib.Path
        Prepared manifest being validated.
    spec : dict
        Parsed manifest contents.
    repo : dict
        Repository record with its fixture declarations and context.

    Returns
    -------
    None
        Invalid or stale fixture provenance raises a diagnostic exception.
    """
    entries = repo.get("expected_invalid_files", [])
    context = repo.get("expected_invalid_fixture_context")
    if not entries:
        return
    catalog_ref = spec.get("expected_invalid_fixture_catalog")
    if not isinstance(context, dict) or not isinstance(catalog_ref, dict):
        reject("expected-invalid fixtures require generated provenance context")
    catalog_path = Path(spec["codira_root"]) / catalog_ref["path"]
    if digest(catalog_path) != catalog_ref["sha256"]:
        reject("expected-invalid fixture catalog digest mismatch")
    if (
        context.get("schema_version") != catalog_ref["schema_version"]
        or context.get("catalog_sha256") != catalog_ref["sha256"]
        or context.get("corpus_revision") != repo["revision"]
        or context.get("plan_config_sha256")
        != {
            profile: digest(manifest.parent / relative)
            for profile, relative in repo["configs"].items()
        }
    ):
        reject(f"expected-invalid fixture context changed: {repo['label']}")
    catalog, _ = load_expected_invalid_fixture_catalog()
    canonical = [
        {
            key: fixture[key]
            for key in ("path", "sha256", "analyzer_name", "error_type", "diagnostic")
        }
        for fixture in catalog["fixtures"]
        if fixture["repository"] == repo["label"]
    ]
    if entries != canonical:
        reject(f"expected-invalid fixture declarations changed: {repo['label']}")


def normalized_fixture_diagnostic(reason: str, repository_root: Path) -> str:
    """Normalize an exact parser diagnostic without loosening its wording.

    Parameters
    ----------
    reason : str
        Diagnostic returned by the analyzer.
    repository_root : pathlib.Path
        Pinned source root whose absolute prefix may appear in the diagnostic.

    Returns
    -------
    str
        Diagnostic with only the absolute repository prefix replaced.
    """
    return reason.replace(str(repository_root.resolve()), "{repository}")


def logical_repository_path(raw_path: str, repository_root: Path) -> str | None:
    """Return a lexical in-root path while separately checking its resolved target.

    Parameters
    ----------
    raw_path : str
        Absolute or repository-relative diagnostic path.
    repository_root : pathlib.Path
        Source root associated with the index response.

    Returns
    -------
    str or None
        Repository-relative logical path, preserving symlink aliases, or None
        when the path escapes the repository.
    """
    root_lexical = Path(os.path.normpath(str(repository_root.absolute())))
    root_resolved = repository_root.resolve()
    candidate = Path(raw_path)
    if not candidate.is_absolute():
        candidate = root_lexical / candidate
    candidate_lexical = Path(os.path.normpath(str(candidate.absolute())))
    try:
        relative = candidate_lexical.relative_to(root_lexical)
    except ValueError:
        try:
            relative = candidate_lexical.relative_to(root_resolved)
        except ValueError:
            return None
    try:
        if not candidate_lexical.resolve(strict=False).is_relative_to(root_resolved):
            return None
    except OSError:
        return None
    return relative.as_posix()


def extensionless_source_may_be_supported(path: Path, analyzers: list[Any]) -> bool:
    """Fail closed for readable shebangs that may route to active analyzers.

    Parameters
    ----------
    path : pathlib.Path
        Logical source path reported by index coverage.
    analyzers : list
        Active analyzer inventory with names and discovery globs.

    Returns
    -------
    bool
        Whether the file has a recognized active-language shebang or cannot be
        classified safely. Extensionless files without a shebang are treated as
        demonstrably non-source for this routing check.
    """
    try:
        with path.open("rb") as source:
            first_line = source.readline(4096)
    except OSError:
        return True
    if not first_line.startswith(b"#!"):
        return False
    from codira.plugin_config import shebang_interpreter

    interpreter = shebang_interpreter(path)
    if interpreter is None:
        return True
    language = (
        "python"
        if interpreter.startswith(("python", "pypy"))
        else "bash"
        if interpreter in {"bash", "sh", "dash"}
        else "javascript"
        if interpreter in {"node", "nodejs", "bun"}
        else None
    )
    if language is None:
        return True
    return any(
        isinstance(analyzer, dict) and analyzer.get("name") == language
        for analyzer in analyzers
    )


def match_expected_coverage_diagnostics(
    issues: list[Any],
    analyzers: list[Any] | None,
    fixtures: dict[str, dict[str, str]],
    repository_root: Path,
    verified_failure_paths: set[str] | None = None,
) -> list[dict[str, str]] | None:
    """Match every analysis-relevant coverage issue against pinned fixtures.

    Parameters
    ----------
    issues : list
        Raw index coverage issue records.
    analyzers : list or None
        Authoritative analyzer discovery-glob declarations, when present.
    fixtures : dict[str, dict[str, str]]
        Source-verified expected-invalid declarations keyed by relative path.
    repository_root : pathlib.Path
        Root used to normalize paths and diagnostics.
    verified_failure_paths : set of str or None, optional
        Fixture paths whose analyzer and error type were verified in the index
        failure rows; only those rows may omit that metadata in coverage issues.

    Returns
    -------
    list of dict or None
        Exact fixture diagnostics, or ``None`` if any issue is unexpected.
    """
    discovery_globs = [
        glob
        for analyzer in (analyzers or [])
        if isinstance(analyzer, dict)
        for glob in analyzer.get("discovery_globs", [])
        if isinstance(glob, str)
    ]
    matched: list[dict[str, str]] = []
    for row in issues:
        if not isinstance(row, dict):
            return None
        reason = str(row.get("reason", ""))
        if not isinstance(row.get("path"), str):
            return None
        relative = logical_repository_path(row["path"], repository_root)
        if relative is None:
            return None
        if (
            reason
            == "no registered analyzer accepts this file type/content combination"
        ):
            if not discovery_globs:
                return None
            absolute_path = repository_root.resolve() / relative
            candidates = (
                absolute_path,
                Path(relative),
                Path(Path(relative).name),
            )
            try:
                matched_glob = any(
                    candidate.match(pattern)
                    for candidate in candidates
                    for pattern in discovery_globs
                )
            except (OSError, ValueError):
                return None
            if not matched_glob:
                if not Path(relative).suffix and extensionless_source_may_be_supported(
                    absolute_path, analyzers or []
                ):
                    return None
                continue
            return None
        fixture = fixtures.get(relative)
        # Coverage-only parser recovery rows must carry the same analyzer and
        # error type as the reviewed declaration. A path and message alone do
        # not establish which analyzer produced the diagnostic.
        if fixture is None:
            return None
        if relative not in (verified_failure_paths or set()) and (
            row.get("analyzer_name") != fixture["analyzer_name"]
            or row.get("error_type") != fixture["error_type"]
        ):
            return None
        diagnostic = (
            reason.removeprefix("analysis failed: ")
            if reason.startswith("analysis failed: ")
            else reason
        )
        if (
            fixture is None
            or normalized_fixture_diagnostic(diagnostic, repository_root)
            != fixture["diagnostic"]
        ):
            return None
        matched.append({**fixture, "reason": reason})
    return matched


def coverage_issue_digest(issues: list[Any], repository_root: Path) -> str | None:
    """Fingerprint the exact paths and reasons in a retained coverage audit.

    Parameters
    ----------
    issues : list
        Index or coverage-audit issue records.
    repository_root : pathlib.Path
        Pinned source root used to normalize paths.

    Returns
    -------
    str or None
        Stable digest including duplicates, or ``None`` for invalid records.
    """
    normalized = []
    for row in issues:
        if not isinstance(row, dict) or not isinstance(row.get("path"), str):
            return None
        relative = logical_repository_path(row["path"], repository_root)
        reason = row.get("reason")
        if relative is None or not isinstance(reason, str):
            return None
        normalized.append(
            (relative, normalized_fixture_diagnostic(reason, repository_root))
        )
    return hashlib.sha256(
        json.dumps(sorted(normalized), separators=(",", ":")).encode()
    ).hexdigest()


def expected_fixture_audit_digest(
    issues: list[Any], failures: list[dict[str, str]], repository_root: Path
) -> str | None:
    """Include exact failed-source rows that a later coverage audit reports.

    Parameters
    ----------
    issues : list
        Full-index coverage issues.
    failures : list of dict
        Exact source-verified expected failures, including their raw reasons.
    repository_root : pathlib.Path
        Pinned root for reconstructing audit paths.

    Returns
    -------
    str or None
        Digest of the expected complete audit, or ``None`` for invalid rows.
    """
    rows = list(issues)
    for failure in failures:
        path = str(repository_root.resolve() / failure["path"])
        reason = "analysis failed: " + failure["reason"]
        if not any(
            isinstance(row, dict)
            and row.get("path") == path
            and row.get("reason") == reason
            for row in rows
        ):
            rows.append({"path": path, "reason": reason})
    return coverage_issue_digest(rows, repository_root)


def collect_active_analyzer_inventory(
    repository_root: Path,
    config: Path,
    environment: dict[str, str],
    revision: str,
    profile: str,
) -> dict[str, Any]:
    """Read active analyzer globs under the exact generated config and env.

    Parameters
    ----------
    repository_root : pathlib.Path
        Pinned source checkout used by the index stage.
    config : pathlib.Path
        Generated profile config passed to workspace registration.
    environment : dict of str to str
        Isolated campaign environment for the matching profile.
    revision : str
        Pinned source revision.
    profile : str
        Generated profile identity.

    Returns
    -------
    dict
        Capability inventory bound to config, environment profile and source
        revision, or a fail-closed error receipt.
    """
    config_digest = digest(config)
    try:
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                ANALYZER_INVENTORY_PROBE,
                str(repository_root),
                str(config),
            ],
            capture_output=True,
            check=False,
            env=environment,
            text=True,
            timeout=30,
        )
        if result.returncode != 0:
            return {
                "status": "failed",
                "reason": "active analyzer inventory probe failed",
                "exit_code": result.returncode,
                "config_sha256": config_digest,
                "revision": revision,
                "profile": profile,
            }
        analyzers = json.loads(result.stdout)
        if not isinstance(analyzers, list) or not analyzers:
            return {
                "status": "failed",
                "reason": "active analyzer inventory probe returned no analyzers",
                "config_sha256": config_digest,
                "revision": revision,
                "profile": profile,
            }
        for analyzer in analyzers:
            if (
                not isinstance(analyzer, dict)
                or not isinstance(analyzer.get("name"), str)
                or not isinstance(analyzer.get("version"), str)
                or not isinstance(analyzer.get("discovery_globs"), list)
                or not analyzer["discovery_globs"]
                or not all(
                    isinstance(glob, str) for glob in analyzer["discovery_globs"]
                )
            ):
                return {
                    "status": "failed",
                    "reason": "active analyzer inventory probe returned an invalid row",
                    "config_sha256": config_digest,
                    "revision": revision,
                    "profile": profile,
                }
        payload = {
            "status": "passed",
            "revision": revision,
            "profile": profile,
            "config_sha256": config_digest,
            "analyzers": analyzers,
        }
        payload["sha256"] = hashlib.sha256(
            json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
    except (
        OSError,
        subprocess.TimeoutExpired,
        ValueError,
        json.JSONDecodeError,
    ) as exc:
        return {
            "status": "failed",
            "reason": f"active analyzer inventory unavailable: {type(exc).__name__}",
            "config_sha256": config_digest,
            "revision": revision,
            "profile": profile,
        }
    else:
        return payload


def analyzer_inventory_matches_manifest(
    inventory: dict[str, Any] | None, repo: dict[str, Any]
) -> bool:
    """Check inventory source/config identity against the prepared manifest.

    Parameters
    ----------
    inventory : dict or None
        Collected active analyzer capabilities.
    repo : dict
        Pinned repository manifest entry.

    Returns
    -------
    bool
        Whether this inventory belongs to the exact prepared revision and config.
    """
    if not isinstance(inventory, dict) or inventory.get("status") != "passed":
        return False
    context = repo.get("expected_invalid_fixture_context")
    config_digests = (
        context.get("plan_config_sha256") if isinstance(context, dict) else None
    )
    if not isinstance(config_digests, dict):
        config_digests = repo.get("repository_scope_config_sha256")
    profile = inventory.get("profile")
    return (
        inventory.get("revision") == repo.get("revision")
        and isinstance(config_digests, dict)
        and isinstance(profile, str)
        and inventory.get("config_sha256") == config_digests.get(profile)
    )


def accept_out_of_scope_index(
    sample: dict[str, Any],
    repo: dict[str, Any],
    repository_root: Path,
    analyzer_inventory: dict[str, Any] | None,
) -> None:
    """Recognize only verified unsupported files outside active analyzer scope.

    Parameters
    ----------
    sample : dict
        Index result with a retained raw response and partial coverage.
    repo : dict
        Prepared repository record with pinned revision and config digests.
    repository_root : pathlib.Path
        Corpus root used to validate each reported path.
    analyzer_inventory : dict or None
        Active analyzer capabilities collected under the prepared config.

    Returns
    -------
    None
        An eligible receipt is attached only when all incomplete coverage is
        explained by nonmatching unsupported paths and no source failed.
    """
    if sample.get("status") != "partial" or sample.get("analysis_failures"):
        return
    coverage = sample.get("index_coverage")
    if not isinstance(coverage, dict) or not analyzer_inventory_matches_manifest(
        analyzer_inventory, repo
    ):
        return
    if (
        coverage.get("usable") is not True
        or coverage.get("partial") is not False
        or coverage.get("failed_file_count") != 0
        or coverage.get("failed_paths") != []
        or not isinstance(coverage.get("attempted_file_count"), int)
        or coverage.get("attempted_file_count") != coverage.get("indexed_file_count")
    ):
        return
    stdout = sample.get("stdout")
    if not isinstance(stdout, str):
        return
    try:
        payload = json.loads(Path(stdout).read_text())
    except (OSError, ValueError):
        return
    issues = payload.get("coverage_issues") if isinstance(payload, dict) else None
    if (
        not isinstance(issues, list)
        or not issues
        or coverage.get("issue_count") != len(issues)
        or any(
            not isinstance(row, dict)
            or row.get("reason")
            != "no registered analyzer accepts this file type/content combination"
            for row in issues
        )
        or analyzer_inventory is None
        or not isinstance(analyzer_inventory.get("analyzers"), list)
        or match_expected_coverage_diagnostics(
            issues, analyzer_inventory["analyzers"], {}, repository_root
        )
        != []
    ):
        return
    sample["out_of_scope_coverage_status"] = {
        "classification": "out_of_scope_only",
        "eligibility": "eligible",
        "out_of_scope_issue_count": len(issues),
        "coverage_issue_sha256": coverage_issue_digest(issues, repository_root),
        "analyzer_inventory_sha256": analyzer_inventory.get("sha256"),
        "config_sha256": analyzer_inventory.get("config_sha256"),
        "matched_failures": [],
    }


def accept_expected_invalid_index(
    sample: dict[str, Any],
    repo: dict[str, Any],
    repository_root: Path,
    analyzer_inventory: dict[str, Any] | None = None,
) -> None:
    """Classify only exact pinned deliberate-invalid source failures as expected.

    Parameters
    ----------
    sample : dict
        Classified structural-index sample with retained raw diagnostics.
    repo : dict
        Pinned repository manifest entry.
    repository_root : pathlib.Path
        Source root associated with the sample's configured workspace.
    analyzer_inventory : dict or None, optional
        Active analyzer names and discovery globs collected under the exact
        generated profile config; required to classify unsupported path issues.

    Returns
    -------
    None
        Exact declared failures are recorded in separate eligibility metadata;
        raw status, diagnostics and coverage counts remain unchanged.
    """
    if sample.get("status") != "partial":
        return
    sample.pop("expected_invalid_fixture_status", None)
    failures = sample.get("analysis_failures", [])
    coverage = sample.get("index_coverage")
    if not isinstance(failures, list) or not isinstance(coverage, dict):
        return
    fixtures = expected_invalid_fixtures(repo)
    if not fixtures:
        return
    matched_failures: list[dict[str, str]] = []
    for failure in failures:
        if not isinstance(failure, dict) or not isinstance(failure.get("path"), str):
            return
        relative = logical_repository_path(failure["path"], repository_root)
        if relative is None:
            return
        fixture = fixtures.get(relative)
        if (
            fixture is None
            or failure.get("analyzer_name") != fixture["analyzer_name"]
            or failure.get("error_type") != fixture["error_type"]
            or normalized_fixture_diagnostic(
                str(failure.get("reason", "")), repository_root
            )
            != fixture["diagnostic"]
        ):
            return
        matched_failures.append({**fixture, "reason": str(failure.get("reason", ""))})
    payload: dict[str, Any] = {}
    stdout = sample.get("stdout")
    if isinstance(stdout, str):
        try:
            payload = json.loads(Path(stdout).read_text())
        except (OSError, ValueError):
            return
    issues = payload.get("coverage_issues", sample.get("coverage_issues", []))
    if not isinstance(issues, list):
        return
    inventory_is_valid = analyzer_inventory_matches_manifest(analyzer_inventory, repo)
    analyzers = (
        analyzer_inventory["analyzers"]
        if inventory_is_valid and analyzer_inventory is not None
        else None
    )
    matched_diagnostics = match_expected_coverage_diagnostics(
        issues,
        analyzers,
        fixtures,
        repository_root,
        {item["path"] for item in matched_failures},
    )
    observed_paths = set(coverage.get("failed_paths", []))
    matched_paths = {item["path"] for item in matched_failures}
    raw_failure_match = (
        len(matched_failures) != coverage.get("failed_file_count")
        or observed_paths != matched_paths
        or not matched_failures
        and not matched_diagnostics
    )
    if raw_failure_match:
        return
    sample["expected_invalid_fixture_status"] = {
        "matched_failures": matched_failures,
        "matched_diagnostics": matched_diagnostics,
        "coverage_issue_sha256": expected_fixture_audit_digest(
            issues, matched_failures, repository_root
        ),
        "eligibility": "eligible" if matched_diagnostics is not None else "ineligible",
        "ineligibility_reason": None
        if matched_diagnostics is not None
        else "unmatched coverage issue or missing analyzer capability inventory",
        "analyzer_inventory_sha256": analyzer_inventory.get("sha256")
        if inventory_is_valid and analyzer_inventory is not None
        else None,
        "config_sha256": analyzer_inventory.get("config_sha256")
        if inventory_is_valid and analyzer_inventory is not None
        else None,
    }


def annotate_expected_cov_diagnostics(
    sample: dict[str, Any], repo: dict[str, Any], repository_root: Path
) -> None:
    """Annotate exact expected-invalid rows from a retained ``cov`` response.

    Parameters
    ----------
    sample : dict
        Classified coverage-command sample retaining its stdout path.
    repo : dict
        Pinned repository manifest entry.
    repository_root : pathlib.Path
        Source root associated with the sample.

    Returns
    -------
    None
        Exact path and diagnostic matches are attached; other rows remain raw.
    """
    stdout = sample.get("stdout")
    if not isinstance(stdout, str):
        return
    try:
        payload = json.loads(Path(stdout).read_text())
    except (OSError, ValueError):
        return
    fixtures = expected_invalid_fixtures(repo)
    expected: list[dict[str, str]] = []
    for row in payload.get("results", []):
        if not isinstance(row, dict) or not isinstance(row.get("path"), str):
            continue
        relative = logical_repository_path(row["path"], repository_root)
        if relative is None:
            continue
        fixture = fixtures.get(relative)
        reason = str(row.get("reason", ""))
        diagnostic = (
            reason.removeprefix("analysis failed: ")
            if reason.startswith("analysis failed: ")
            else reason
        )
        if (
            fixture is not None
            and fixture["error_type"]
            and normalized_fixture_diagnostic(diagnostic, repository_root)
            == fixture["diagnostic"]
        ):
            expected.append(fixture)
    if expected:
        sample["expected_invalid_diagnostics"] = expected


def annotate_expected_fixture_sample(
    sample: dict[str, Any],
    spec: dict[str, Any],
    key: str,
    argv: list[str],
    analyzer_inventory: dict[str, Any] | None = None,
) -> None:
    """Apply the manifest's exact invalid-fixture policy to one sample.

    Parameters
    ----------
    sample : dict
        Classified command sample retaining raw output paths.
    spec : dict
        Pinned campaign manifest.
    key : str
        Stage identity, including profile and repository labels.
    argv : list[str]
        Command arguments used for this sample.
    analyzer_inventory : dict or None, optional
        Active analyzer capabilities collected under this member's generated
        config and campaign environment.

    Returns
    -------
    None
        Supported fixture evidence is annotated on the retained sample.
    """
    stage_parts = key.split("/", 2)
    if len(stage_parts) != 3 or not isinstance(spec.get("repositories"), list):
        return
    repo = next(
        (entry for entry in spec["repositories"] if entry["label"] == stage_parts[1]),
        None,
    )
    if repo is None:
        return
    repository_root = Path(repo["path"])
    if argv[1:2] == ["index"] and "--full" in argv:
        accept_expected_invalid_index(sample, repo, repository_root, analyzer_inventory)
        if supported_coverage_policy(sample) is None:
            accept_out_of_scope_index(sample, repo, repository_root, analyzer_inventory)
    elif argv[1:2] == ["index"] and "--embeddings-only" not in argv:
        accept_out_of_scope_index(sample, repo, repository_root, analyzer_inventory)
    elif argv[1:2] == ["cov"]:
        annotate_expected_cov_diagnostics(sample, repo, repository_root)


def qualify_coverage_command(
    sample: dict[str, Any],
    repo: dict[str, Any],
    repository_root: Path,
    analyzer_inventory: dict[str, Any] | None,
    prior_policy: dict[str, Any] | None,
) -> None:
    """Verify a coverage audit before inheriting a prior source-scope policy.

    Parameters
    ----------
    sample : dict
        Coverage command result with retained response.
    repo : dict
        Pinned repository and fixture declarations.
    repository_root : pathlib.Path
        Source root for path and diagnostic verification.
    analyzer_inventory : dict or None
        Active analyzer capabilities under the pinned configuration.
    prior_policy : dict or None
        Eligible full-index policy for this workspace.

    Returns
    -------
    None
        The prior policy is attached only if every audit issue is verified.
    """
    if (
        sample.get("status") not in PARTIAL_STATUSES
        or not isinstance(prior_policy, dict)
        or prior_policy.get("eligibility") != "eligible"
        or not analyzer_inventory_matches_manifest(analyzer_inventory, repo)
        or analyzer_inventory is None
        or not isinstance(analyzer_inventory.get("analyzers"), list)
    ):
        return
    stdout = sample.get("stdout")
    if not isinstance(stdout, str):
        return
    try:
        payload = json.loads(Path(stdout).read_text())
    except (OSError, ValueError):
        return
    issues = payload.get("results") if isinstance(payload, dict) else None
    coverage = sample.get("index_coverage")
    if (
        not isinstance(issues, list)
        or not issues
        or not isinstance(coverage, dict)
        or coverage.get("issue_count") != len(issues)
        or not isinstance(prior_policy.get("coverage_issue_sha256"), str)
        or coverage_issue_digest(issues, repository_root)
        != prior_policy["coverage_issue_sha256"]
    ):
        return
    fixtures = expected_invalid_fixtures(repo)
    failures = prior_policy.get("matched_failures", [])
    if not isinstance(failures, list) or not all(
        isinstance(item, dict) and isinstance(item.get("path"), str)
        for item in failures
    ):
        return
    matched = match_expected_coverage_diagnostics(
        issues,
        analyzer_inventory["analyzers"],
        fixtures,
        repository_root,
        {item["path"] for item in failures},
    )
    if matched is not None:
        sample[supported_coverage_policy_key(prior_policy)] = prior_policy


def memory_summary(results: list[dict[str, Any]]) -> dict[str, object]:
    """Expose unavailable RSS samples separately from command success.

    Parameters
    ----------
    results : list of dict
        Retained stage receipts, including partial and failed measurements.

    Returns
    -------
    dict of str to object
        Availability counts and reasons; missing RSS is never a zero value.
    """
    samples = [
        (result["key"], number, sample)
        for result in results
        for number, sample in enumerate(result.get("samples", []))
    ]
    unavailable = [
        {
            "key": key,
            "sample": number,
            "reason": sample.get("memory_measurement", {}).get("reason")
            or "resource metadata absent",
        }
        for key, number, sample in samples
        if sample.get("peak_rss_kib") is None
    ]
    return {
        "capabilities": measurement_capabilities(),
        "sample_count": len(samples),
        "available_sample_count": len(samples) - len(unavailable),
        "unavailable_samples": unavailable,
    }


def aggregate_status(samples: list[dict[str, Any]]) -> str:
    """Reduce sample outcomes while preserving partial and invalid measurements.

    Parameters
    ----------
    samples : list of dict
        Classified process measurements.

    Returns
    -------
    str
        Worst recorded outcome, or empty when every invocation has no matches.
    """
    for status in (
        "interrupted",
        "timeout",
        "failed",
        "unusable",
        "invalid_measurement",
        "partial",
        "partial_empty",
    ):
        if any(sample["status"] == status for sample in samples):
            return status
    return (
        "empty" if all(sample["status"] == "empty" for sample in samples) else "passed"
    )


def terminate_group(process: subprocess.Popen[str]) -> None:
    """Stop an owned subprocess group, including graph render descendants.

    Parameters
    ----------
    process : subprocess.Popen
        Child launched with its own session.

    Returns
    -------
    None
        Children receive termination and remaining group members are killed.
    """
    with contextlib.suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGTERM)
    with contextlib.suppress(subprocess.TimeoutExpired):
        process.wait(timeout=5)
    with contextlib.suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGKILL)
    process.wait()


def digest(path: Path) -> str:
    """Hash one immutable input.

    Parameters
    ----------
    path : pathlib.Path
        Input file.

    Returns
    -------
    str
        SHA-256 digest.
    """
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(path: Path, value: object) -> None:
    """Atomically retain a JSON record.

    Parameters
    ----------
    path : pathlib.Path
        Destination.
    value : object
        JSON-serializable record.

    Returns
    -------
    None
        The record is replaced atomically.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")
    temporary.replace(path)


def items(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Read result items from inspected CLI and MCP envelopes.

    Parameters
    ----------
    payload : dict
        Decoded result.

    Returns
    -------
    list of dict
        Complete returned items.
    """
    value = payload.get("result", payload)
    return list(value.get("items", value.get("symbols", value.get("results", []))))


def planned_stage_keys(spec: dict[str, Any]) -> set[str]:
    """Enumerate potential measurements without executing the local corpus.

    Parameters
    ----------
    spec : dict
        Parsed analyzer-style or stress manifest.

    Returns
    -------
    set of str
        Stage identities, including conditional tests pruned during execution.
        Repeated samples belong to one stage.
    """
    keys = {"capabilities", "plugins"}
    profiles = spec.get("profiles", [])
    for profile in profiles:
        for repo in spec.get("repositories", []):
            prefix = f"{profile['id']}/{repo['label']}"
            stages = {
                "workspace",
                "config",
                "index-full",
                "index-incremental",
                "symlist",
                "cov",
                "audit",
                "ctx",
                "ctx-prompt",
                "ctx-explain",
                "arch",
                "sym",
                "calls",
                "calls-tree",
                "refs",
                "refs-incoming",
            }
            if profile.get("embeddings"):
                stages.update(
                    {"index-embeddings", "emb", "docs", "emb-rebuild", "emb-purge"}
                )
            if spec.get("extended"):
                stages.update(
                    {
                        "config-dump",
                        "config-explain",
                        "workspace-show",
                        "workspace-validate",
                        "mcp",
                        "mcp/cli-evidence",
                    }
                )
                if profile["id"] == profiles[0]["id"]:
                    stages.update({"index-process", "index-thread"})
            keys.update(f"{prefix}/{stage}" for stage in stages)
    if spec.get("extended"):
        keys.update(
            f"family/{stage}"
            for stage in (
                "index",
                "status",
                "validate",
                "ctx",
                "sym",
                "refs",
                "mcp",
                "mcp/cli-evidence",
            )
        )
        daemon_repository = spec.get("daemon_repository")
        if daemon_repository is not None:
            keys.update(
                f"daemons/{daemon_repository}/{stage}"
                for stage in (
                    "workspace",
                    "index",
                    "warm-query",
                    "foreground",
                    "restore-index",
                    "purge-owned-vectors",
                    "reset-owned-semantic-state",
                )
            )
        keys.update({"calibration", "installer"})
    return keys


def retains_checkpoint(status: str, retry_failed: bool) -> bool:
    """Decide whether an existing stage needs another attempt.

    Parameters
    ----------
    status : str
        Retained outcome.
    retry_failed : bool
        Explicit operator request to retry failed stages.

    Returns
    -------
    bool
        Whether execution reuses the checkpoint, including usable partial results.
    """
    return status in QUERYABLE_STATUSES or (
        not retry_failed and status != "interrupted"
    )


def equivalent_index_coverage(
    reference: Mapping[str, Any], candidate: Mapping[str, Any]
) -> bool:
    """Require scheduler runs to index the same selected files and failures.

    Parameters
    ----------
    reference, candidate : Mapping
        Baseline and scheduler results containing index coverage.

    Returns
    -------
    bool
        Whether required coverage counts and failed paths match.
    """
    left = reference.get("index_coverage")
    right = candidate.get("index_coverage")
    if not isinstance(left, dict) or not isinstance(right, dict):
        return False
    dimensions = (
        "attempted_file_count",
        "indexed_file_count",
        "failed_file_count",
        "complete",
        "usable",
    )
    if any(field not in left or field not in right for field in dimensions):
        return False
    if any(left[field] != right[field] for field in dimensions):
        return False
    if left.get("failed_file_count", 0) and (
        "failed_paths" not in left or "failed_paths" not in right
    ):
        return False
    return set(left.get("failed_paths", [])) == set(right.get("failed_paths", []))


def outcome_description(status: str, result: Mapping[str, object] | None = None) -> str:
    """Explain terminal outcomes without changing stored machine statuses.

    Parameters
    ----------
    status : str
        Operational classification or explicit exclusion text.
    result : collections.abc.Mapping[str, object] | None, optional
        Retained coverage, failure and optional-artifact evidence.

    Returns
    -------
    str
        Compact description distinguishing coverage gaps, empty data and errors.
    """
    if result is None:
        return status
    details: list[str] = []
    coverage = result.get("index_coverage")
    if not isinstance(coverage, dict):
        coverage = {}
    if status in PARTIAL_STATUSES:
        if status == "partial_empty":
            details.append("no matches")
        failed = coverage.get("failed_file_count", result.get("failed_files"))
        if failed is not None:
            details.append(f"failed files={failed}")
        gaps = result.get("coverage_issue_count", coverage.get("issue_count"))
        if gaps is not None:
            details.append(f"coverage issues={gaps}")
        if coverage.get("complete") is False:
            details.append("coverage incomplete")
        elif not coverage.get("partial"):
            details.append("analysis limited")
    elif status == "empty":
        details.append("no matches")
    elif status == "unusable":
        details.append("index unavailable for dependent queries")
    elif status in {"failed", "timeout", "invalid_measurement", "excluded"}:
        reason = (
            result.get("stderr_diagnostic")
            or result.get("reason")
            or result.get("error")
        )
        if reason:
            details.append(" ".join(str(reason).split())[:160])
    optional = result.get("optional_artifacts")
    if isinstance(optional, dict):
        svg = optional.get("svg")
        if isinstance(svg, dict) and svg.get("available") is False:
            details.append(str(svg.get("warning", "optional SVG unavailable")))
    return status + (" (" + "; ".join(details) + ")" if details else "")


class StageProgress:
    """Track measurements pending in this invocation, excluding checkpoints.

    Parameters
    ----------
    keys : set of str
        Potential stage identities selected by the manifest.
    root : pathlib.Path
        Durable campaign root containing any resume checkpoints.
    retry_failed : bool
        Whether failed stages are eligible for another attempt.

    Returns
    -------
    None
        Counters are terminal-only and do not modify measurement receipts.
    """

    def __init__(self, keys: set[str], root: Path, retry_failed: bool) -> None:
        """Remove retained checkpoints from the initial pending inventory.

        Parameters
        ----------
        keys : set of str
            Potential measurement identities.
        root : pathlib.Path
            Campaign evidence root.
        retry_failed : bool
            Explicit retry control.

        Returns
        -------
        None
            Numbering starts at one for newly measured stages on every launch.
        """
        self.pending = keys.copy()
        self.completed = 0
        for key in keys:
            record = root / "stages" / key / "result.json"
            if record.exists() and retains_checkpoint(
                json.loads(record.read_text())["status"], retry_failed
            ):
                self.omit(key, retained=True)

    def omit(
        self,
        prefix: str,
        reason: str = "conditional prerequisite unavailable",
        *,
        retained: bool = False,
    ) -> None:
        """Explain newly omitted tests or silently prune retained checkpoints.

        Parameters
        ----------
        prefix : str
            Exact stage or slash-delimited group identity.
        reason : str, optional
            Prerequisite preventing these conditional measurements.
        retained : bool, optional
            Existing checkpoint reuse, which produces no new skip outcome.

        Returns
        -------
        None
            Each newly omitted test decrements pending once without an ordinal.
        """
        keys = sorted(
            key for key in self.pending if key == prefix or key.startswith(prefix + "/")
        )
        if retained:
            self.pending.difference_update(keys)
        else:
            for key in keys:
                self.report(key, "excluded: " + reason, measured=False)

    def report(
        self,
        key: str,
        status: str,
        *,
        measured: bool = True,
        result: Mapping[str, object] | None = None,
    ) -> None:
        """Prefix an outcome with its ordinal, pending count and local timestamp.

        Parameters
        ----------
        key : str
            Test name printed after the progress prefix.
        status : str
            Existing outcome text or exclusion reason.
        measured : bool, optional
            Whether a test was attempted rather than excluded.
        result : collections.abc.Mapping[str, object] | None, optional
            Retained evidence used to explain coverage and operational outcomes.

        Returns
        -------
        None
            Remaining tests exclude this outcome and retained checkpoints.
            The timestamp records this outcome in local time with its UTC offset.
        """
        if not measured and key not in self.pending:
            return
        self.pending.discard(key)
        if measured:
            self.completed += 1
        ordinal = str(self.completed) if measured else "skip"
        timestamp = (
            datetime.now(UTC).astimezone().isoformat(sep=" ", timespec="seconds")
        )
        print(
            f"[{ordinal}; {len(self.pending)}; {timestamp}]",
            key,
            outcome_description(status, result),
            flush=True,
        )

    def omit_unavailable(
        self, prefix: str, stages: tuple[str, ...], *, available: bool
    ) -> None:
        """Drop conditional tests whose discovery prerequisite is unavailable.

        Parameters
        ----------
        prefix : str
            Repository/profile identity.
        stages : tuple of str
            Stage suffixes sharing the prerequisite.
        available : bool
            Whether the prerequisite permits these measurements.

        Returns
        -------
        None
            Only unavailable tests are removed from the pending inventory.
        """
        if not available:
            for stage in stages:
                self.omit(prefix + "/" + stage, "no symbol identity discovered")


class Campaign:
    """Own one immutable run and its isolated state.

    Parameters
    ----------
    manifest : pathlib.Path
        Local suite definition.
    root : pathlib.Path
        Durable run directory.
    retry_failed : bool
        Whether failed stages may be attempted again.
    architecture_timeout_seconds : float, optional
        Outer architecture-command deadline, or zero for no outer limit.
    svg_timeout_seconds : float, optional
        Graphviz layout deadline passed explicitly to Codira; zero is unbounded.

    Returns
    -------
    None
        Owns stage checkpoints, isolated execution and terminal progress.
    """

    def __init__(
        self,
        manifest: Path,
        root: Path,
        retry_failed: bool,
        architecture_timeout_seconds: float = 600,
        svg_timeout_seconds: float = 180,
    ) -> None:
        """Configure isolated state and per-render limits for one local run.

        Parameters
        ----------
        manifest : pathlib.Path
            Operator-selected JSON suite.
        root : pathlib.Path
            Durable run directory.
        retry_failed : bool
            Whether unsuccessful completed stages may be retried.
        architecture_timeout_seconds : float, optional
            Outer architecture-command deadline, or zero to disable it.
        svg_timeout_seconds : float, optional
            Graphviz layout deadline; zero disables only the inner limit.

        Returns
        -------
        None
            The campaign is initialized without launching a workload.
        """
        self.manifest = manifest.resolve()
        self.spec = json.loads(manifest.read_text())
        self.root = root.resolve()
        self.retry_failed = retry_failed
        self.progress = StageProgress(
            planned_stage_keys(self.spec), self.root, retry_failed
        )
        validate_timeout(architecture_timeout_seconds)
        validate_timeout(svg_timeout_seconds, name="SVG timeout")
        self.architecture_timeout_seconds = architecture_timeout_seconds
        self.svg_timeout_seconds = svg_timeout_seconds
        self.runtime_controls = controlled_runtime_environment(os.environ)
        self.env = dict(os.environ)
        for name in tuple(self.env):
            if not name.startswith("CODIRA_"):
                continue
            self.env.pop(name, None)
        self.env.update(
            XDG_CONFIG_HOME=str(self.root / "registry"),
            TMPDIR=self.spec["temporary_root"],
            HF_HUB_OFFLINE="1",
            TRANSFORMERS_OFFLINE="1",
            CODIRA_DISABLE_THIRD_PARTY_PLUGINS="1",
            UV_OFFLINE="1",
            PIP_NO_INDEX="1",
            LC_ALL="C",
        )
        if "CODIRA_MODEL_ROOT" in self.runtime_controls:
            self.env["CODIRA_MODEL_ROOT"] = self.runtime_controls["CODIRA_MODEL_ROOT"]
        self.codira = str(Path(sys.executable).with_name("codira"))
        self.results: list[dict[str, Any]] = []
        self.member_coverage: dict[str, dict[str, Any]] = {}
        self.member_expected_invalid_fixture_status: dict[str, dict[str, Any]] = {}
        self.member_analyzer_inventory: dict[str, dict[str, Any]] = {}
        self.member_repositories: dict[str, dict[str, Any]] = {}
        self.member_states: dict[str, Path] = {}
        self.expected_runtime: dict[str, object] | None = None
        self.embedding_ready: dict[str, bool] = {}
        self.requires_embeddings: dict[str, bool] = {}

    def environment_for_stage(
        self, key: str, *, attempt: str = "session", sample: int | None = None
    ) -> dict[str, str]:
        """Select the profile registry used by a CLI, MCP or daemon stage.

        Parameters
        ----------
        key : str
            Stage identity whose first component may name a configured profile.
        attempt : str, optional
            Owned attempt name; session is used for long-lived child services.
        sample : int | None, optional
            Repeated command sample owning its individual journals.

        Returns
        -------
        dict of str to str
            Independent environment with a profile-specific registry. Shared
            family and daemon stages use the primary profile's registry.
        """
        environment = self.env.copy()
        profiles = self.spec.get("profiles", [])
        if profiles:
            profile_ids = {profile["id"] for profile in profiles}
            candidate = key.split("/", 1)[0]
            profile_id = candidate if candidate in profile_ids else profiles[0]["id"]
            environment["XDG_CONFIG_HOME"] = str(self.root / "registry" / profile_id)
        directory = self.profile_directory(key, attempt=attempt, sample=sample)
        if directory is not None:
            environment["CODIRA_EMBEDDING_PROFILE_DIR"] = str(directory)
        return environment

    def profile_directory(
        self, key: str, *, attempt: str, sample: int | None = None
    ) -> Path | None:
        """Assign stage/attempt/sample journal ownership under the explicit root.

        Parameters
        ----------
        key : str
            Exact stage identity.
        attempt : str
            Attempt or session directory name.
        sample : int | None, optional
            Repeated measurement sample number.

        Returns
        -------
        pathlib.Path | None
            Isolated journal directory, or disabled profiling.

        Raises
        ------
        ValueError
            A stage or attempt would escape its profiling root.
        """
        base = self.runtime_controls.get("CODIRA_EMBEDDING_PROFILE_DIR")
        if base is None:
            return None
        if (
            Path(key).is_absolute()
            or ".." in Path(key).parts
            or Path(attempt).name != attempt
        ):
            reject("profiling stage and attempt must remain under the selected root")
        campaign_id = hashlib.sha256(str(self.root).encode()).hexdigest()[:16]
        directory = Path(base) / "campaigns" / campaign_id / "stages" / key / attempt
        return directory if sample is None else directory / f"sample-{sample}"

    def profile_journals(self, directory: Path | None) -> list[dict[str, str]]:
        """Link raw journals, including interrupted output, without grading them.

        Parameters
        ----------
        directory : pathlib.Path | None
            Owned journal directory or disabled profiling.

        Returns
        -------
        list of dict
            Existing journal paths and digests; unavailable journals are not zero.
        """
        if directory is None:
            return []
        return [
            {"path": str(path), "sha256": digest(path)}
            for path in sorted(directory.glob("*.jsonl"))
        ]

    def inherit_expected_fixture_status(
        self, sample: dict[str, Any], argv: list[str]
    ) -> None:
        """Carry validated fixture eligibility to an unchanged incremental read.

        Parameters
        ----------
        sample : dict
            Classified incremental index response.
        argv : list[str]
            Exact command arguments including the isolated workspace name.

        Returns
        -------
        None
            Eligibility is inherited only for the already-pinned failure paths.
        """
        if argv[1:2] != ["index"] or "--full" in argv or "--workspace" not in argv:
            return
        workspace = argv[argv.index("--workspace") + 1]
        prior = self.member_expected_invalid_fixture_status.get(workspace)
        if not isinstance(prior, dict) or prior.get("eligibility") != "eligible":
            return
        if sample.get("status") not in PARTIAL_STATUSES or sample.get(
            "analysis_failures"
        ):
            return
        coverage = sample.get("index_coverage", {})
        if "--embeddings-only" in argv:
            previous = self.member_coverage.get(workspace, {})
            keys = (
                "usable",
                "partial",
                "complete",
                "failed_file_count",
                "failed_paths",
                "indexed_file_count",
                "attempted_file_count",
            )
            if (
                isinstance(coverage, dict)
                and all(key in coverage and key in previous for key in keys)
                and all(coverage[key] == previous[key] for key in keys)
                and (
                    "issue_count" not in coverage
                    or coverage["issue_count"] == previous.get("issue_count")
                )
                and self.probe_member_coverage_policy(workspace, sample, prior)
            ):
                sample[supported_coverage_policy_key(prior)] = prior
            return
        if prior.get("classification") == "out_of_scope_only":
            return
        if not isinstance(coverage, dict) or coverage.get("issue_count") != 0:
            return
        expected_paths = {item["path"] for item in prior.get("matched_failures", [])}
        observed_paths = set(coverage.get("failed_paths", []))
        if observed_paths <= expected_paths and coverage.get(
            "failed_file_count", 0
        ) in {0, len(expected_paths)}:
            sample[supported_coverage_policy_key(prior)] = prior

    def analyzer_inventory_for_command(self, argv: list[str]) -> dict[str, Any] | None:
        """Select member analyzer evidence for its full-index command.

        Parameters
        ----------
        argv : list of str
            Exact command arguments.

        Returns
        -------
        dict or None
            The active inventory for that workspace, if this is its full index.
        """
        if "--workspace" not in argv:
            return None
        workspace = argv[argv.index("--workspace") + 1]
        return self.member_analyzer_inventory.get(workspace)

    def probe_member_coverage_policy(
        self, workspace: str, sample: dict[str, Any], policy: dict[str, Any]
    ) -> bool:
        """Retain a fresh scope audit before inheriting a coverage policy.

        Parameters
        ----------
        workspace : str
            Registered workspace to audit.
        sample : dict
            Stage sample carrying the owned stdout path.
        policy : dict
            Original qualified coverage policy.

        Returns
        -------
        bool
            Whether the fresh audit has the exact previously verified issues.
        """
        repo = self.member_repositories.get(workspace)
        inventory = self.member_analyzer_inventory.get(workspace)
        stdout_path = sample.get("stdout")
        if (
            repo is None
            or inventory is None
            or not isinstance(inventory.get("profile"), str)
            or not isinstance(stdout_path, str)
        ):
            return False
        generation_before = self.member_generation(workspace)
        if (
            generation_before is None
            or sample.get("coverage_policy_generation_before", generation_before)
            != generation_before
        ):
            return False
        directory = Path(stdout_path).parent
        prefix = Path(stdout_path).stem + ".coverage-policy-audit"
        stdout = directory / (prefix + ".stdout")
        stderr = directory / (prefix + ".stderr")
        argv = [self.codira, "cov", "--workspace", workspace, "--json"]
        environment = self.environment_for_stage(
            inventory["profile"] + "/coverage-policy-audit"
        )
        environment.pop("CODIRA_EMBEDDING_PROFILE_DIR", None)
        try:
            with stdout.open("w") as out, stderr.open("w") as err:
                process = subprocess.run(
                    argv,
                    env=environment,
                    stdout=out,
                    stderr=err,
                    text=True,
                    timeout=300,
                    check=False,
                )
            output = stdout.read_text()
            audit = classify_sample(
                argv, output, stderr.read_text(), process.returncode
            )
        except (OSError, subprocess.TimeoutExpired, ValueError):
            return False
        audit["stdout"] = str(stdout)
        qualify_coverage_command(audit, repo, Path(repo["path"]), inventory, policy)
        generation_after = self.member_generation(workspace)
        verified = (
            generation_before == generation_after
            and supported_coverage_policy(audit) is not None
        )
        sample["coverage_policy_audit"] = {
            "stdout": str(stdout),
            "stderr": str(stderr),
            "exit_code": process.returncode,
            "verified": verified,
            "generation": generation_after,
        }
        return verified

    def member_generation(self, workspace: str) -> int | None:
        """Read the current ready structural generation for one workspace.

        Parameters
        ----------
        workspace : str
            Registered workspace with an isolated state directory.

        Returns
        -------
        int or None
            Ready generation number, or ``None`` if it cannot be verified.
        """
        state = self.member_states.get(workspace)
        if state is None:
            return None
        try:
            payload = json.loads(
                (state / ".codira" / "index-generation.json").read_text()
            )
        except (OSError, ValueError):
            return None
        if (
            not isinstance(payload, dict)
            or payload.get("state") != "ready"
            or not isinstance(payload.get("generation"), int)
        ):
            return None
        return int(payload["generation"])

    def remember_expected_fixture_status(
        self, argv: list[str], result: dict[str, Any]
    ) -> None:
        """Restore eligible fixture evidence for the command's workspace.

        Parameters
        ----------
        argv : list of str
            Command arguments identifying the workspace.
        result : dict
            Persisted or newly measured stage result.

        Returns
        -------
        None
            Only explicitly eligible evidence is retained.
        """
        if "--workspace" not in argv:
            return
        position = argv.index("--workspace") + 1
        fixture_status = supported_coverage_policy(result)
        if (
            position < len(argv)
            and isinstance(fixture_status, dict)
            and fixture_status.get("eligibility") == "eligible"
        ):
            self.member_expected_invalid_fixture_status[argv[position]] = fixture_status

    def require_runtime_integrity(self, boundary: str) -> None:
        """Stop the campaign if its installed runtime has changed.

        Parameters
        ----------
        boundary : str
            Stage boundary named in the resulting diagnostic.

        Returns
        -------
        None
            Execution continues only when the runtime identity is unchanged.

        Raises
        ------
        RuntimeDriftError
            If the fresh runtime snapshot differs or is unavailable.
        """
        if self.expected_runtime is not None and stop_on_runtime_drift(
            self, self.root, self.expected_runtime
        ):
            raise RuntimeDriftError(boundary)

    def annotate_command_sample(
        self,
        sample: dict[str, Any],
        key: str,
        argv: list[str],
        generation_before: int | None,
    ) -> None:
        """Apply independently verified source policy to one command sample.

        Parameters
        ----------
        sample : dict
            Classified stage result and retained output path.
        key : str
            Profile, repository and stage identity.
        argv : list of str
            Exact command arguments.
        generation_before : int or None
            Structural generation captured before an embedding or coverage command.

        Returns
        -------
        None
            Eligibility annotations are attached only with matching evidence.
        """
        if "--embeddings-only" in argv:
            sample["coverage_policy_generation_before"] = generation_before
        inventory = self.analyzer_inventory_for_command(argv)
        annotate_expected_fixture_sample(sample, self.spec, key, argv, inventory)
        parts = key.split("/", 2)
        if argv[1:2] != ["cov"] or len(parts) != 3 or "--workspace" not in argv:
            return
        position = argv.index("--workspace") + 1
        repo = next(
            (
                entry
                for entry in self.spec["repositories"]
                if entry["label"] == parts[1]
            ),
            None,
        )
        if (
            repo is not None
            and position < len(argv)
            and generation_before is not None
            and self.member_generation(argv[position]) == generation_before
        ):
            qualify_coverage_command(
                sample,
                repo,
                Path(repo["path"]),
                inventory,
                self.member_expected_invalid_fixture_status.get(argv[position]),
            )

    def policy_generation_before_command(self, argv: list[str]) -> int | None:
        """Capture the generation before an embedding or coverage command.

        Parameters
        ----------
        argv : list of str
            Exact command arguments.

        Returns
        -------
        int or None
            Ready workspace generation, when applicable and available.
        """
        if (
            "--embeddings-only" not in argv and argv[1:2] != ["cov"]
        ) or "--workspace" not in argv:
            return None
        position = argv.index("--workspace") + 1
        return self.member_generation(argv[position]) if position < len(argv) else None

    def command(self, key: str, argv: list[str], *, repeats: int = 1) -> dict[str, Any]:
        """Run a stage, preserving failures, timings and output per attempt.

        Parameters
        ----------
        key : str
            Unique stage key.
        argv : list of str
            Exact argument vector, without shell interpretation.
        repeats : int, optional
            Number of measured invocations.

        Returns
        -------
        dict
            Stage result, including every process exit status.

        Raises
        ------
        KeyboardInterrupt
            If interrupted, after the attempt evidence has been retained.
        OSError
            If the process cannot be started or its evidence cannot be written.
        """
        self.require_runtime_integrity("before")
        destination = self.root / "stages" / key
        record = destination / "result.json"
        if record.exists():
            old: dict[str, Any] = json.loads(record.read_text())
            if retains_checkpoint(old["status"], self.retry_failed):
                if argv[1:2] == ["index"] and "--full" in argv:
                    self.remember_expected_fixture_status(argv, old)
                self.results.append(old)
                return old
        attempts = (
            destination / f"attempt-{len(list(destination.glob('attempt-*'))) + 1}"
        )
        attempts.mkdir(parents=True)
        samples = []
        interrupted = False
        for number in range(repeats):
            start = time.perf_counter()
            oom_before = cgroup_oom_kills()
            generation_before = self.policy_generation_before_command(argv)
            with (
                (attempts / f"{number}.stdout").open("w") as out,
                (attempts / f"{number}.stderr").open("w") as err,
            ):
                measured = (
                    ["/usr/bin/time", "-v", *argv]
                    if measurement_capabilities()["collector"] == "gnu-time"
                    else argv
                )
                process = subprocess.Popen(
                    measured,
                    env=self.environment_for_stage(
                        key, attempt=attempts.name, sample=number
                    ),
                    stdout=out,
                    stderr=err,
                    text=True,
                    start_new_session=True,
                )
                timed_out = False
                limit = (
                    self.architecture_timeout_seconds
                    if len(argv) > 1 and argv[1] == "arch"
                    else 0
                )
                peak_rss = None
                try:
                    peak_rss = wait_for_resources(process, limit)
                except subprocess.TimeoutExpired:
                    timed_out = True
                    terminate_group(process)
                except KeyboardInterrupt:
                    interrupted = True
                    terminate_group(process)
            memory = (
                re.search(
                    r"Maximum resident set size \(kbytes\):\s*(\d+)",
                    (attempts / f"{number}.stderr").read_text(),
                )
                if measurement_capabilities()["collector"] == "gnu-time"
                else None
            )
            samples.append(
                {
                    "seconds": time.perf_counter() - start,
                    "exit_code": process.returncode,
                    "peak_rss_kib": peak_rss
                    if peak_rss is not None
                    else int(memory.group(1))
                    if memory
                    else None,
                    "memory_measurement": {
                        **measurement_capabilities(),
                        "available": peak_rss is not None or memory is not None,
                        "reason": None
                        if peak_rss is not None or memory is not None
                        else "resource usage unavailable after interruption"
                        if timed_out or interrupted
                        else "resource collector unavailable for child",
                    },
                    "stdout": str(attempts / f"{number}.stdout"),
                    "stderr": str(attempts / f"{number}.stderr"),
                    **classify_sample(
                        argv,
                        (attempts / f"{number}.stdout").read_text(),
                        (attempts / f"{number}.stderr").read_text(),
                        process.returncode,
                    ),
                }
            )
            self.annotate_command_sample(samples[-1], key, argv, generation_before)
            self.inherit_expected_fixture_status(samples[-1], argv)
            record_cgroup_oom_evidence(
                samples[-1], oom_before, cgroup_oom_kills(), process.returncode
            )
            samples[-1]["embedding_profile_journals"] = self.profile_journals(
                self.profile_directory(key, attempt=attempts.name, sample=number)
            )
            if not timed_out and not interrupted and process.returncode == 0:
                artifacts = architecture_artifacts(argv)
                if artifacts:
                    write(attempts / f"{number}.architecture-manifest.json", artifacts)
                    samples[-1].update(
                        optional_artifacts={"svg": artifacts.get("svg", {})},
                        architecture_artifacts=artifacts,
                    )
            if timed_out or interrupted:
                samples[-1].update(
                    status="interrupted" if interrupted else "timeout",
                    reason="operator interrupted stage"
                    if interrupted
                    else "architecture command exceeded limit",
                    timing_valid=False,
                    timeout_seconds=limit,
                )
            if samples[-1]["status"] not in QUERYABLE_STATUSES:
                break
        result: dict[str, Any] = {
            "key": key,
            "argv": argv,
            "samples": samples,
            "status": aggregate_status(samples),
            "stdout": str(attempts / "0.stdout"),
            "stderr": str(attempts / "0.stderr"),
        }
        result["attempt_history"] = (
            [
                str(path / "result.json")
                for path in sorted(destination.glob("attempt-*"))
            ]
            if "samples" in result
            else result.get("attempt_history", [])
        )
        if "samples" in result:
            result.update(
                {
                    key: samples[-1][key]
                    for key in (
                        "usable",
                        "index_coverage",
                        "embedding_complete",
                        "comparison_group",
                        "optional_artifacts",
                        "architecture_artifacts",
                        "embedding_profile_journals",
                        "expected_invalid_failures",
                        "expected_invalid_diagnostics",
                        "expected_invalid_fixture_status",
                        "out_of_scope_coverage_status",
                    )
                    if key in samples[-1]
                }
            )
            write(attempts / "result.json", result)
        write(record, result)
        self.remember_expected_fixture_status(argv, result)
        if len(argv) > 1 and argv[1] != "index" and "--workspace" in argv:
            position = argv.index("--workspace") + 1
            if position < len(argv):
                self.apply_coverage(
                    result,
                    self.member_coverage.get(argv[position], {}),
                    self.member_expected_invalid_fixture_status.get(argv[position]),
                )
        self.results.append(result)
        self.progress.report(key, result["status"], result=result)
        self.require_runtime_integrity("during")
        if interrupted:
            raise KeyboardInterrupt
        return result

    def exclude_queries(self, prefix: str, reason: str) -> None:
        """Record withheld query measurements without changing corpus or state.

        Parameters
        ----------
        prefix : str
            Repository/profile stage prefix.
        reason : str
            Prerequisite that did not pass.

        Returns
        -------
        None
            The durable exclusion remains visible in the summary.
        """
        self.progress.omit(prefix, reason)
        self.exclude_stage(prefix + "/queries", reason)

    def exclude_stage(self, key: str, reason: str) -> None:
        """Record a withheld stage without labelling it as a query group.

        Parameters
        ----------
        key : str
            Exact stage identifier.
        reason : str
            Prerequisite preventing execution.

        Returns
        -------
        None
            The summary and terminal output identify the withheld stage.
        """
        result = {"key": key, "status": "excluded", "reason": reason}
        write(self.root / "stages" / key / "result.json", result)
        self.results.append(result)
        self.progress.omit(key, reason)

    def cli(
        self, key: str, workspace: str, argv: list[str], *, repeats: int = 1
    ) -> dict[str, Any]:
        """Invoke the real CLI against a registered isolated workspace.

        Parameters
        ----------
        key : str
            Stage key.
        workspace : str
            Registered member.
        argv : list of str
            CLI arguments.
        repeats : int, optional
            Measured invocation count.

        Returns
        -------
        dict
            Persisted process result.
        """
        if argv[0] == "arch" and "--svg-timeout-seconds" not in argv:
            argv = [*argv, "--svg-timeout-seconds", str(self.svg_timeout_seconds)]
        result = self.command(
            key,
            [self.codira, argv[0], "--workspace", workspace, *argv[1:]],
            repeats=repeats,
        )
        return (
            result
            if argv[0] == "index"
            else self.apply_coverage(
                result,
                self.member_coverage.get(workspace, {}),
                self.member_expected_invalid_fixture_status.get(workspace),
            )
        )

    def apply_coverage(
        self,
        result: dict[str, Any],
        coverage: dict[str, Any],
        expected_invalid_status: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Annotate structural and warm measurements with their actual coverage.

        Parameters
        ----------
        result : dict
            Persisted measured stage.
        coverage : dict
            Structural generation metadata.
        expected_invalid_status : dict or None, optional
            Fully matched expected-invalid fixture evidence for this member.

        Returns
        -------
        dict
            Same operational outcome with explicit measurement cohort.
        """
        expected_invalid_eligible = (
            isinstance(expected_invalid_status, dict)
            and expected_invalid_status.get("eligibility") == "eligible"
        )
        if (
            result.get("argv", [None, None])[1:2] == ["cov"]
            and result.get("status") in PARTIAL_STATUSES
            and (
                not result.get("samples")
                or any(
                    supported_coverage_policy(sample) is None
                    for sample in result.get("samples", [])
                )
            )
        ):
            expected_invalid_eligible = False
        partial = coverage_is_partial(coverage) and not expected_invalid_eligible
        unusable = coverage.get("usable") is False or result.get("usable") is False
        if (
            expected_invalid_eligible
            and expected_invalid_status is not None
            and not unusable
        ):
            policy_key = supported_coverage_policy_key(expected_invalid_status)
            comparison_group = (
                "out_of_scope_policy"
                if policy_key == "out_of_scope_coverage_status"
                else "expected_invalid_fixture_policy"
            )
            result["index_coverage"] = coverage
            result[policy_key] = expected_invalid_status
            result["comparison_group"] = comparison_group
            result["timing_valid"] = result["status"] in QUERYABLE_STATUSES
            result["partial_timing_valid"] = False
            if result["status"] in PARTIAL_STATUSES:
                result["status"] = (
                    "empty" if result["status"] == "partial_empty" else "passed"
                )
            for sample in result.get("samples", []):
                sample["index_coverage"] = coverage
                sample[policy_key] = expected_invalid_status
                sample["comparison_group"] = comparison_group
                sample["partial_timing_valid"] = False
                if sample["status"] in PARTIAL_STATUSES:
                    sample["status"] = (
                        "empty" if sample["status"] == "partial_empty" else "passed"
                    )
                sample["timing_valid"] = sample["status"] in QUERYABLE_STATUSES
            write(self.root / "stages" / result["key"] / "result.json", result)
            history = result.get("attempt_history", [])
            if history:
                write(Path(history[-1]), result)
            return result
        if partial or unusable:
            group = "unusable_index" if unusable else "partial_coverage"
            result["index_coverage"] = coverage
            result["comparison_group"] = group
            result["usable"] = not unusable
            if result["status"] in QUERYABLE_STATUSES:
                result["status"] = (
                    "unusable"
                    if unusable
                    else "partial_empty"
                    if result["status"] in {"empty", "partial_empty"}
                    else "partial"
                )
            result["timing_valid"] = False
            result["partial_timing_valid"] = result["status"] in PARTIAL_STATUSES
            for sample in result.get("samples", []):
                if sample["status"] in QUERYABLE_STATUSES:
                    sample["status"] = (
                        "unusable"
                        if unusable
                        else "partial_empty"
                        if sample["status"] in {"empty", "partial_empty"}
                        else "partial"
                    )
                sample.update(
                    index_coverage=coverage,
                    usable=not unusable,
                    timing_valid=False,
                    partial_timing_valid=sample["status"] in PARTIAL_STATUSES,
                    comparison_group=group,
                )
            write(self.root / "stages" / result["key"] / "result.json", result)
            history = result.get("attempt_history", [])
            if history:
                write(Path(history[-1]), result)
        return result

    def prepare_workspace(
        self, prefix: str, name: str, repository: str, state: Path, config: Path
    ) -> bool:
        """Register a workspace before validating its dependent configuration.

        Parameters
        ----------
        prefix, name : str
            Stage prefix and profile-specific workspace name.
        repository : str
            Canonical corpus root.
        state, config : pathlib.Path
            Isolated index state and explicit configuration file.

        Returns
        -------
        bool
            Whether both prerequisites passed; failure evidence is retained.
        """
        registered = self.command(
            prefix + "/workspace",
            [
                self.codira,
                "workspace",
                "add",
                name,
                "--path",
                repository,
                "--state-root",
                str(state),
                "--config-file",
                str(config),
            ],
        )
        if registered["status"] != "passed":
            self.exclude_stage(prefix + "/config", "workspace registration failed")
            self.exclude_queries(prefix, "workspace registration failed")
            return False
        configured = self.cli(
            prefix + "/config", name, ["config", "validate", "--json"]
        )
        if configured["status"] != "passed":
            self.exclude_queries(prefix, "configuration failed")
            return False
        return True

    def collect_member_analyzer_inventory(
        self,
        name: str,
        prefix: str,
        repo: dict[str, Any],
        config: Path,
    ) -> None:
        """Retain capabilities used to classify this member's index issues.

        Parameters
        ----------
        name, prefix : str
            Workspace and profile stage identities.
        repo : dict
            Pinned corpus member declaration.
        config : pathlib.Path
            Generated config passed to the workspace.

        Returns
        -------
        None
            The receipt is written under the run root and available to indexing.
        """
        inventory = collect_active_analyzer_inventory(
            Path(repo["path"]),
            config,
            self.environment_for_stage(prefix),
            repo["revision"],
            prefix.split("/", 1)[0],
        )
        inventory_path = self.root / "analyzer-inventory" / f"{name}.json"
        write(inventory_path, inventory)
        self.member_analyzer_inventory[name] = inventory

    def prepare_repository_index_context(
        self,
        name: str,
        prefix: str,
        repo: dict[str, Any],
        state: Path,
        config: Path,
    ) -> bool:
        """Prepare the workspace and its fixture-classification evidence.

        Parameters
        ----------
        name, prefix : str
            Workspace and profile stage identities.
        repo : dict
            Pinned corpus member declaration.
        state, config : pathlib.Path
            Isolated index state and generated config.

        Returns
        -------
        bool
            Whether workspace setup passed.
        """
        if not self.prepare_workspace(prefix, name, repo["path"], state, config):
            return False
        self.member_repositories[name] = repo
        self.member_states[name] = state
        if repo.get("expected_invalid_files") or repo.get(
            "repository_scope_config_sha256"
        ):
            self.collect_member_analyzer_inventory(name, prefix, repo, config)
        return True

    def repository(
        self, repo: dict[str, Any], profile: dict[str, Any]
    ) -> dict[str, Any] | None:
        """Measure indexing and applicable CLI reads for one member/profile.

        Parameters
        ----------
        repo : dict
            Pinned repository and documentation witnesses.
        profile : dict
            Explicit local backend/embedding configuration.

        Returns
        -------
        dict or None
            Member selection for later MCP/family probes, or unavailable state.
        """
        name = f"{profile['id']}-{repo['label']}".lower()
        prefix = f"{profile['id']}/{repo['label']}"
        config = self.manifest.parent / repo["configs"][profile["id"]]
        state = self.root / "indexes" / name
        if not self.prepare_repository_index_context(name, prefix, repo, state, config):
            return None
        if self.spec["extended"]:
            self.cli(prefix + "/config-dump", name, ["config", "dump", "--json"])
            self.cli(
                prefix + "/config-explain",
                name,
                ["config", "explain", "embeddings.engine", "--json"],
            )
            self.command(
                prefix + "/workspace-show",
                [self.codira, "workspace", "show", name, "--json"],
            )
            self.command(
                prefix + "/workspace-validate",
                [self.codira, "workspace", "validate", name, "--json"],
            )
        args = ["index", "--full", "--json"]
        if profile["embeddings"]:
            args.append("--defer-embeddings")
        indexed = self.cli(prefix + "/index-full", name, args)
        clang_gate_passed = self.gate_clang_frontend_status(
            indexed, repo, profile, state, prefix
        )
        if (
            not clang_gate_passed
            or indexed["status"] not in QUERYABLE_STATUSES
            or not indexed.get("usable", indexed["status"] in SUCCESS_STATUSES)
        ):
            reason = (
                "Clang frontend status gate failed"
                if not clang_gate_passed
                else "full index is " + indexed["status"]
            )
            self.exclude_queries(prefix, reason)
            return None
        self.member_coverage[name] = indexed.get(
            "index_coverage", {"partial": indexed["status"] in PARTIAL_STATUSES}
        )
        self.requires_embeddings[name] = bool(profile["embeddings"])
        embeddings = None
        if profile["embeddings"]:
            embeddings = self.cli(
                prefix + "/index-embeddings",
                name,
                ["index", "--embeddings-only", "--json"],
            )
        indexed = self.measure_concurrency(prefix, name, profile, indexed)
        if indexed["status"] not in QUERYABLE_STATUSES or not indexed.get(
            "usable", indexed["status"] in SUCCESS_STATUSES
        ):
            self.exclude_queries(prefix, "latest structural index is unusable")
            return None
        self.member_coverage[name] = indexed.get(
            "index_coverage", self.member_coverage[name]
        )
        repetitions = repo["repetitions"]
        if has_analysis_failures(indexed):
            self.exclude_stage(
                prefix + "/index-incremental",
                "unchanged deterministic failures are not automatically retried",
            )
        else:
            incremental = self.cli(
                prefix + "/index-incremental",
                name,
                ["index", "--json"],
                repeats=repetitions,
            )
            if incremental["status"] not in QUERYABLE_STATUSES or not incremental.get(
                "usable", incremental["status"] in SUCCESS_STATUSES
            ):
                self.exclude_queries(prefix, "incremental index is unusable")
                return None
            self.member_coverage[name] = incremental.get(
                "index_coverage", self.member_coverage[name]
            )
        self.embedding_ready[name] = bool(
            embeddings
            and embeddings["status"] in QUERYABLE_STATUSES
            and embeddings.get("embedding_complete")
            and (
                not indexed["key"].endswith(("/index-process", "/index-thread"))
                or indexed.get("embedding_complete") is True
            )
        )
        inventory = self.cli(
            prefix + "/symlist",
            name,
            ["symlist", "--json", "--include-tests", "--limit", "100"],
        )
        data = (
            json.loads(Path(inventory["stdout"]).read_text())
            if inventory["status"] in QUERYABLE_STATUSES
            else {}
        )
        symbols = items(data)
        symbol = next(
            (s for s in symbols if s.get("type") in ("function", "method")),
            symbols[0] if symbols else None,
        )
        self.progress.omit_unavailable(
            prefix,
            ("sym", "calls", "calls-tree", "refs", "refs-incoming"),
            available=symbol is not None,
        )
        query = symbol["name"].replace("_", " ") if symbol else repo["query"]
        for operation in (
            ["cov", "--json"],
            ["audit", "--json"],
            ["ctx", query, "--json"],
            ["ctx", query, "--prompt"],
            ["ctx", query, "--explain"],
            ["arch", "--output", str(self.root / "architecture" / name)],
        ):
            mode = operation[0] + (
                "-prompt"
                if "--prompt" in operation
                else "-explain"
                if "--explain" in operation
                else ""
            )
            if (
                operation[0] == "ctx"
                and profile["embeddings"]
                and not self.embedding_ready[name]
            ):
                self.exclude_queries(
                    prefix + "/" + mode, "embedding population did not complete"
                )
                continue
            self.cli(prefix + "/" + mode, name, operation, repeats=repetitions)
        if symbol:
            for operation in (
                ["sym", symbol["name"], "--json"],
                ["calls", symbol["name"], "--json"],
                ["calls", symbol["name"], "--tree", "--dot"],
                ["refs", symbol["name"], "--json"],
                ["refs", symbol["name"], "--incoming", "--tree", "--dot"],
            ):
                key = operation[0] + (
                    "-incoming"
                    if "--incoming" in operation
                    else "-tree"
                    if "--tree" in operation
                    else ""
                )
                self.cli(prefix + "/" + key, name, operation, repeats=repetitions)
        if profile["embeddings"] and self.embedding_ready[name]:
            for operation in (
                ["emb", query, "--json", "--limit", "10"],
                ["docs", repo["query"], "--json"],
                ["emb", "rebuild", "--json"],
                ["emb", "purge", "--stale", "--dry-run", "--json"],
            ):
                self.cli(
                    prefix
                    + "/"
                    + (
                        "emb-" + operation[1]
                        if operation[0] == "emb"
                        and operation[1] in ("rebuild", "purge")
                        else operation[0]
                    ),
                    name,
                    operation,
                    repeats=repetitions,
                )
        self.record_embedding_exclusion(prefix, name)
        return {
            "workspace": name,
            "repo": repo,
            "profile": profile,
            "symbol": symbol,
            "query": query,
            "index_coverage": self.member_coverage[name],
            "embedding_ready": self.embedding_ready[name],
        }

    def gate_clang_frontend_status(
        self,
        indexed: dict[str, Any],
        repo: dict[str, Any],
        profile: dict[str, Any],
        state: Path,
        prefix: str,
    ) -> bool:
        """Require actual persisted Clang status before measuring a strict profile.

        Parameters
        ----------
        indexed : dict[str, Any]
            Completed index-stage result.
        repo : dict[str, Any]
            Frozen corpus member.
        profile : dict[str, Any]
            Backend profile used for the workspace.
        state : pathlib.Path
            Isolated workspace state root.
        prefix : str
            Repository/profile stage prefix.

        Returns
        -------
        bool
            Whether the database proves complete Clang analysis for every
            selected C/C++ source and header file.
        """
        if self.spec.get("require_clang_frontend_status") is not True:
            return True
        source_hashes, held_directories, held_symlink_files, inventory_failures = (
            _clang_source_hash_inventory(
                Path(repo["path"]), repo.get("analyzer_loc", {})
            )
        )
        selected_profiles = self.spec.get("clang_context_profiles", {}).get(
            repo["label"], {}
        )
        validated_profile_ids: dict[Path, str] = {}
        if isinstance(selected_profiles, dict):
            for profile_rows in selected_profiles.values():
                if not isinstance(profile_rows, list):
                    continue
                for profile_row in profile_rows:
                    if not isinstance(profile_row, dict):
                        continue
                    path_value = profile_row.get("path")
                    identity = profile_row.get("profile_identity")
                    if isinstance(path_value, str) and isinstance(identity, str):
                        source = Path(path_value).resolve()
                        prior = validated_profile_ids.get(source)
                        if prior is None or prior == identity:
                            validated_profile_ids[source] = identity
                        else:
                            validated_profile_ids.pop(source, None)
        database_name = "index.db" if profile["backend"] == "sqlite" else "index.duckdb"
        audit = audit_clang_frontend_database(
            state / ".codira" / database_name,
            profile["backend"],
            Path(repo["path"]),
            source_hashes,
            validated_profile_ids,
        )
        audit["inventory_failures"] = inventory_failures
        audit["held_directories"] = held_directories
        symlink_holds = [
            {
                "path": str(row["path"]),
                "reason": (
                    "source symlink target is outside pinned repository"
                    if row["outside_repository"]
                    else "source symlink is excluded from inventory"
                ),
            }
            for row in held_symlink_files
        ]
        audit["held_symlink_files"] = held_symlink_files
        audit["held_sources"] = [*audit.get("held_sources", []), *symlink_holds]
        audit["held_source_count"] = len(audit["held_sources"])
        if symlink_holds:
            audit["coverage_complete"] = False
        if not source_hashes:
            audit["held_scope_reasons"] = [
                "no regular C/C++ source paths were available for this analyzer"
            ]
        audit["passed"] = bool(audit.get("passed")) and not inventory_failures
        indexed["clang_frontend_gate"] = audit
        if audit["passed"]:
            if not audit.get("coverage_complete") or (
                audit.get("held_source_count", 0)
                or held_directories
                or held_symlink_files
                or not source_hashes
            ):
                indexed.update(
                    status="partial",
                    comparison_group="partial_coverage",
                    partial_timing_valid=True,
                    clang_held_source_count=audit["held_source_count"],
                    clang_held_sources=audit["held_sources"],
                    clang_held_directories=held_directories,
                    clang_held_symlink_files=held_symlink_files,
                    clang_held_scope_reasons=audit.get("held_scope_reasons", []),
                )
            return True
        indexed.update(
            status="unusable",
            usable=False,
            reason="persisted database did not prove complete Clang analysis",
            comparison_group="unusable_index",
        )
        write(
            self.root / "stages" / (prefix + "/index-full") / "result.json",
            indexed,
        )
        history = indexed.get("attempt_history", [])
        if history:
            write(Path(history[-1]), indexed)
        self.exclude_queries(prefix, "Clang frontend status gate failed")
        return False

    def record_embedding_exclusion(self, prefix: str, name: str) -> None:
        """Expose missing population prerequisites without blocking structural reads.

        Parameters
        ----------
        prefix : str
            Stage prefix.
        name : str
            Workspace name.

        Returns
        -------
        None
            Required but unready embedding stages are visibly excluded.
        """
        if self.requires_embeddings[name] and not self.embedding_ready[name]:
            for stage in ("emb", "docs", "emb-rebuild", "emb-purge"):
                self.progress.omit(
                    prefix + "/" + stage, "embedding population did not complete"
                )
            self.exclude_queries(
                prefix + "/semantic", "embedding population did not complete"
            )

    def measure_concurrency(
        self, prefix: str, name: str, profile: dict[str, Any], indexed: dict[str, Any]
    ) -> dict[str, Any]:
        """Measure schedulers on usable indexes with equivalent file coverage.

        Parameters
        ----------
        prefix : str
            Stage prefix.
        name : str
            Workspace name.
        profile : dict
            Backend profile.
        indexed : dict
            Structural outcome.

        Returns
        -------
        dict
            Latest structural outcome; mismatched scheduler coverage is invalid.
        """
        if (
            indexed["status"] in QUERYABLE_STATUSES
            and indexed.get("usable", True)
            and self.spec["extended"]
            and profile["id"] == self.spec["profiles"][0]["id"]
        ):
            baseline = indexed
            for strategy in ("process", "thread"):
                result = self.cli(
                    prefix + "/index-" + strategy,
                    name,
                    [
                        "index",
                        "--full",
                        "--concurrency",
                        strategy,
                        "--jobs",
                        "2",
                        "--json",
                    ],
                )
                indexed = result
                if result["status"] in QUERYABLE_STATUSES and result.get(
                    "usable", True
                ):
                    equivalent = equivalent_index_coverage(baseline, result)
                    result["concurrency_coverage_equivalent"] = equivalent
                    if not equivalent:
                        result.update(
                            status="invalid_measurement",
                            reason="concurrency index coverage differs from index-full",
                            timing_valid=False,
                            partial_timing_valid=False,
                        )
                    record = self.root / "stages" / result["key"] / "result.json"
                    write(record, result)
                    history = result.get("attempt_history", [])
                    if history:
                        write(Path(history[-1]), result)
                if result["status"] not in QUERYABLE_STATUSES or not result.get(
                    "usable", True
                ):
                    if strategy == "process":
                        self.progress.omit(
                            prefix + "/index-thread",
                            "preceding concurrency index was unusable or had different coverage",
                        )
                    return result
        else:
            self.progress.omit(
                prefix + "/index-process",
                "concurrency indexing prerequisites unavailable",
            )
            self.progress.omit(
                prefix + "/index-thread",
                "concurrency indexing prerequisites unavailable",
            )

        return indexed

    def annotate_mcp_scope(
        self,
        result: dict[str, Any],
        workspace: str | None,
        generation: int | None,
        attempts: Path,
    ) -> None:
        """Qualify an MCP result using a fresh generation-bound coverage audit.

        Parameters
        ----------
        result : dict
            Classified MCP stage containing its tool responses.
        workspace : str or None
            Member workspace, or ``None`` for a family operation.
        generation : int or None
            Structural generation recorded before the MCP operation.
        attempts : pathlib.Path
            Stage-owned attempt directory for audit receipts.

        Returns
        -------
        None
            Verified source-scope evidence is attached when available.
        """
        audit_sample: dict[str, Any] = {
            "stdout": str(attempts / "mcp.stdout"),
            "coverage_policy_generation_before": generation,
        }
        policy = self.member_expected_invalid_fixture_status.get(workspace or "")
        verified = bool(
            workspace
            and policy
            and self.probe_member_coverage_policy(workspace, audit_sample, policy)
        )
        if "coverage_policy_audit" in audit_sample:
            result["coverage_policy_audit"] = audit_sample["coverage_policy_audit"]
        inherit_mcp_coverage_policy(
            result,
            result["responses"],
            self.member_coverage.get(workspace or "", {}),
            policy,
            generation if verified else None,
        )

    async def mcp(self, key: str, args: list[str], query: str) -> dict[str, Any]:
        """Exercise advertised tools through an actual stdio MCP client.

        Parameters
        ----------
        key : str
            Durable probe key.
        args : list of str
            Fixed server startup selection.
        query : str
            Context and semantic query.

        Returns
        -------
        dict
            Tool responses and explicit unsupported-data exclusions.
        """
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        record = self.root / "stages" / key / "result.json"
        if record.exists():
            previous: dict[str, Any] = json.loads(record.read_text())
            if retains_checkpoint(previous["status"], self.retry_failed):
                self.progress.omit(key + "/cli-evidence", retained=True)
                self.results.append(previous)
                return previous
        destination = record.parent
        attempts = (
            destination / f"attempt-{len(list(destination.glob('attempt-*'))) + 1}"
        )
        attempts.mkdir(parents=True)
        server = StdioServerParameters(
            command=str(Path(sys.executable).with_name("codira-mcp")),
            args=args,
            env=self.environment_for_stage(key, attempt=attempts.name),
        )
        responses: list[dict[str, Any]] = []
        result: dict[str, Any]
        active_tool: str | None = None
        symbol = None
        workspace = args[1] if "--workspace" in args else None
        generation_before = self.member_generation(workspace) if workspace else None
        coverage = self.member_coverage.get(workspace or "", {})
        semantic_ready = self.embedding_ready.get(workspace or "", False)
        start = time.perf_counter()
        try:
            with (attempts / "mcp.stderr").open("w") as errlog:
                async with (
                    stdio_client(server, errlog=errlog) as (read, output),
                    ClientSession(
                        read, output, read_timeout_seconds=timedelta(seconds=3600)
                    ) as session,
                ):
                    await session.initialize()
                    available = {
                        tool.name for tool in (await session.list_tools()).tools
                    }
                    names = [
                        "capabilities",
                        "index_status",
                        "symbols",
                        "context_for_task",
                        "symbol",
                        "symbol_evidence",
                        "references",
                        "callers",
                        "callees",
                        "impact_analysis",
                        "repository_map",
                        "arch",
                        "emb",
                        "docs",
                    ]
                    for tool in names:
                        if tool not in available:
                            continue
                        if (
                            tool in {"emb", "docs"}
                            or tool == "context_for_task"
                            and self.requires_embeddings.get(workspace or "", False)
                        ) and not semantic_ready:
                            responses.append(
                                {
                                    "tool": tool,
                                    "excluded": "embedding prerequisites unavailable",
                                }
                            )
                            continue
                        arguments = tool_arguments(tool, query, symbol)
                        if (
                            arguments is not None
                            and "--family" in args
                            and tool in {"context_for_task", "symbol", "references"}
                        ):
                            arguments["allow_partial"] = True
                        if arguments is None:
                            responses.append(
                                {
                                    "tool": tool,
                                    "excluded": "no discovered symbol identity",
                                }
                            )
                            continue
                        active_tool = tool
                        tool_result = await session.call_tool(tool, arguments)
                        payload = tool_result.structuredContent
                        if payload is None:
                            payload = json.loads(
                                next(
                                    block.text
                                    for block in tool_result.content
                                    if block.type == "text"
                                )
                            )
                        coverage = payload.get("provenance", {}).get(
                            "index_coverage", coverage
                        )
                        responses.append(
                            {
                                "tool": tool,
                                "arguments": arguments,
                                "is_error": tool_result.isError,
                                "response": payload,
                            }
                        )
                        if tool in ("symbols", "context_for_task") and symbol is None:
                            symbol = next(
                                (x for x in items(payload) if x.get("identity")), None
                            )
                        cursor = payload.get("page", {}).get("next_cursor")
                        if cursor and tool in ("symbols", "context_for_task"):
                            active_tool = tool + "/continuation"
                            next_page = await session.call_tool(
                                tool, {**arguments, "cursor": cursor}
                            )
                            responses.append(
                                {
                                    "tool": tool + "/continuation",
                                    "is_error": next_page.isError,
                                    "response": next_page.structuredContent,
                                }
                            )
                    if "--family" in args and symbol:
                        active_tool = "references/explicit-links"
                        linked = await session.call_tool(
                            "references",
                            {
                                "name": symbol["name"],
                                "direction": "outgoing",
                                "limit": 10,
                                "allow_partial": True,
                            },
                        )
                        responses.append(
                            {
                                "tool": "references/explicit-links",
                                "is_error": linked.isError,
                                "response": linked.structuredContent,
                            }
                        )
            result = {
                "key": key,
                **classify_mcp_outcome(responses, coverage),
                "seconds": time.perf_counter() - start,
                "transport": "real_stdio",
                "responses": responses,
            }
            self.annotate_mcp_scope(result, workspace, generation_before, attempts)
            if symbol and "identity" in symbol:
                if "--family" in args:
                    self.command(
                        key + "/cli-evidence",
                        [
                            self.codira,
                            "family",
                            "evidence",
                            args[1],
                            symbol["identity"],
                            "--json",
                        ],
                    )
                else:
                    self.cli(
                        key + "/cli-evidence", args[1], ["evidence", symbol["identity"]]
                    )
        except Exception as error:
            LOGGER.exception("Benchmark stage failed; retaining checkpoint")
            exception_path = attempts / "mcp.exception.txt"
            exception_path.write_text("".join(traceback.format_exception(error)))
            result = {
                "key": key,
                "status": "failed",
                "error": str(error),
                "exception_type": type(error).__name__,
                "exception": str(exception_path),
                "failed_tool": active_tool,
                "seconds": time.perf_counter() - start,
                "responses": responses,
            }
        result["embedding_profile_journals"] = self.profile_journals(
            self.profile_directory(key, attempt=attempts.name)
        )
        result["stderr"] = str(attempts / "mcp.stderr")
        result.update(mcp_error_details(responses))
        result["attempt_history"] = [
            str(path / "result.json") for path in sorted(destination.glob("attempt-*"))
        ]
        write(attempts / "result.json", result)
        write(record, result)
        self.results.append(result)
        self.progress.omit(
            key + "/cli-evidence",
            "MCP probe failed before CLI evidence could run"
            if result["status"] == "failed"
            else "no MCP symbol identity discovered",
        )
        self.progress.report(key, result["status"], result=result)
        return result

    def daemons(self, member: dict[str, Any]) -> None:
        """Measure real warm reads and a foreground source-change reconciliation.

        Parameters
        ----------
        member : dict
            Selected indexed repository/profile.

        Returns
        -------
        None
            Clone, timings and restoration evidence remain in this run only.
        """
        repo, profile = member["repo"], member["profile"]
        key = "daemons/" + repo["label"]
        clone = self.root / "daemon-clone" / repo["label"]
        if not clone.exists():
            self.command(
                key + "/clone", ["git", "clone", "--shared", repo["path"], str(clone)]
            )
        config = self.manifest.parent / repo["configs"][profile["id"]]
        name = "daemon-" + repo["label"]
        self.command(
            key + "/workspace",
            [
                self.codira,
                "workspace",
                "add",
                name,
                "--path",
                str(clone),
                "--state-root",
                str(clone),
                "--config-file",
                str(config),
            ],
        )
        self.cli(key + "/index", name, ["index", "--full", "--json"])
        saved_env = self.env.copy()
        self.env["CODIRA_CONFIG_FILE"] = str(config)
        warm = self.command(
            key + "/warm-query",
            [
                sys.executable,
                str(
                    Path(self.spec["codira_root"]) / "scripts/benchmark_query_daemon.py"
                ),
                "--root",
                str(clone),
                "--request-timeout-seconds",
                str(self.spec.get("daemon_query_timeout_seconds", 300)),
                "--runs",
                str(repo["repetitions"]),
                "--query",
                member["query"],
                "--output",
                str(self.root / "daemon-warm.json"),
            ],
        )
        self.apply_coverage(warm, member.get("index_coverage", {}))
        self.env = saved_env
        result_path = self.root / "stages" / key / "foreground" / "result.json"
        if result_path.exists():
            previous = json.loads(result_path.read_text())
            if retains_checkpoint(previous["status"], self.retry_failed):
                self.results.append(previous)
                if previous["status"] in QUERYABLE_STATUSES:
                    self.finish_daemon(key, name)
                return
        # Only this disposable clone is changed. Restore even on errors/signals.
        source = clone / repo["daemon_witness"]
        original = source.read_bytes()
        generation_path = clone / ".codira/index-generation.json"
        start = time.perf_counter()
        result = {"key": key + "/foreground", "status": "failed"}
        initial = json.loads(generation_path.read_text())["generation"]
        with (self.root / "daemon-foreground.log").open("w") as log:
            process = subprocess.Popen(
                [self.codira, "daemon", "--workspace", name, "run"],
                env=self.environment_for_stage(key),
                stdout=log,
                stderr=log,
            )
            try:
                deadline = (
                    time.monotonic()
                    + self.spec["daemon_reconciliation_timeout_seconds"]
                )
                while time.monotonic() < deadline and process.poll() is None:
                    state = json.loads(generation_path.read_text())
                    status_path = clone / ".codira/daemon-status.json"
                    reconciled = (
                        json.loads(status_path.read_text())
                        if status_path.exists()
                        else {}
                    )
                    if (
                        state["generation"] >= initial
                        and state["state"] == "ready"
                        and reconciled.get("last_success_at")
                    ):
                        break
                    time.sleep(1)
                else:
                    reject("foreground daemon did not finish initial reconciliation")
                before = json.loads(generation_path.read_text())["generation"]
                source.write_bytes(original + b"\n")
                deadline = (
                    time.monotonic()
                    + self.spec["daemon_reconciliation_timeout_seconds"]
                )
                while time.monotonic() < deadline and process.poll() is None:
                    state = json.loads(generation_path.read_text())
                    if state["generation"] > before and state["state"] == "ready":
                        result.update(
                            status="partial"
                            if coverage_is_partial(state)
                            else "passed",
                            comparison_group="partial_coverage"
                            if coverage_is_partial(state)
                            else "complete_index",
                            index_coverage={
                                "usable": True,
                                "partial": state.get("partial", False),
                                "complete": state.get("coverage_complete", True),
                                "failed_file_count": state.get("failed_file_count", 0),
                                "attempted_file_count": state.get(
                                    "attempted_file_count"
                                ),
                                "indexed_file_count": state.get("indexed_file_count"),
                            },
                            timing_valid=not coverage_is_partial(state),
                            partial_timing_valid=coverage_is_partial(state),
                            before=before,
                            after=state["generation"],
                            seconds=time.perf_counter() - start,
                        )
                        break
                    time.sleep(1)
                else:
                    result.update(
                        error="source-change reconciliation did not publish a newer ready generation",
                        reason="process exited"
                        if process.poll() is not None
                        else "reconciliation timeout",
                        before=before,
                        observed_generation=state.get("generation"),
                        observed_state=state.get("state"),
                        process_exit_code=process.poll(),
                        seconds=time.perf_counter() - start,
                    )
            except Exception as error:
                LOGGER.exception("Benchmark stage failed; retaining checkpoint")
                result["error"] = str(error)
            finally:
                process.send_signal(signal.SIGINT)
                try:
                    process.wait(timeout=30)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                source.write_bytes(original)
        write(result_path, result)
        self.results.append(result)
        self.progress.report(result["key"], result["status"], result=result)
        self.finish_daemon(key, name)

    def finish_daemon(self, key: str, name: str) -> None:
        """Restore the clone index and exercise owned semantic cleanup.

        Parameters
        ----------
        key : str
            Durable stage prefix.
        name : str
            Clone workspace.

        Returns
        -------
        None
            All command results are retained or resumed.
        """
        self.cli(key + "/restore-index", name, ["index", "--json"])
        self.cli(
            key + "/purge-owned-vectors",
            name,
            ["emb", "purge", "--all", "--yes", "--json"],
        )
        self.cli(
            key + "/reset-owned-semantic-state",
            name,
            ["emb", "reset", "--yes", "--json"],
        )

    def family(self, members: list[dict[str, Any]]) -> None:
        """Run federation against explicitly linked, independently indexed members.

        Parameters
        ----------
        members : list of dict
            Successfully indexed members in the primary profile.

        Returns
        -------
        None
            Family CLI and MCP evidence is retained.
        """
        usable = [m for m in members if m["symbol"]]
        if len(usable) < 2:
            self.results.append(
                {
                    "key": "family",
                    "status": "failed",
                    "error": "two members with symbols required",
                }
            )
            return
        path = self.root / "family.toml"
        lines = ["schema_version = 1", 'name = "stress-family"']
        for m in members:
            lines += [
                "[[members]]",
                "workspace = " + json.dumps(m["workspace"]),
                'role = "benchmark-member"',
            ]
        lines += ["[[links]]"]
        for side, member in zip(("source", "target"), usable[:2], strict=True):
            symbol = member["symbol"]
            file = Path(symbol["file"])
            if file.is_absolute():
                file = file.relative_to(member["repo"]["path"])
            lines += [
                f"[links.{side}]",
                "workspace = " + json.dumps(member["workspace"]),
                "name = " + json.dumps(symbol["name"]),
                "file = " + json.dumps(file.as_posix()),
                "lineno = " + str(symbol.get("line", symbol.get("lineno"))),
            ]
        path.write_text("\n".join(lines) + "\n")
        for operation in ("index", "status", "validate"):
            if operation in {"index", "validate"} and any(
                m.get("index_coverage", {}).get("partial") for m in members
            ):
                self.exclude_queries(
                    "family/" + operation,
                    "partial members retained; no automatic retry or strict validation",
                )
                continue
            self.command(
                "family/" + operation,
                [self.codira, "family", operation, str(path), "--json"],
            )
        for operation, query in (
            ("ctx", usable[0]["query"]),
            ("sym", usable[0]["symbol"]["name"]),
            ("refs", usable[0]["symbol"]["name"]),
        ):
            self.command(
                "family/" + operation,
                [
                    self.codira,
                    "family",
                    operation,
                    str(path),
                    query,
                    "--json",
                    "--allow-partial",
                ],
            )
        asyncio.run(self.mcp("family/mcp", ["--family", str(path)], usable[0]["query"]))


def reject(message: str) -> NoReturn:
    """Reject an invalid plan or unavailable prerequisite.

    Parameters
    ----------
    message : str
        Diagnostic to retain.

    Returns
    -------
    None
        The function always raises.

    Raises
    ------
    ValueError
        Always, with the supplied diagnostic.
    """
    raise ValueError(message)


class MissingDaemonPrerequisite(ValueError):
    """Identify a missing prerequisite for a required daemon measurement.

    Parameters
    ----------
    None

    Returns
    -------
    None
        Exception instances carry the actionable upstream index diagnostic.
    """


def log_stage_failure(error: Exception) -> None:
    """Log expected prerequisites concisely and retain unexpected tracebacks.

    Parameters
    ----------
    error : Exception
        Stage failure being reported.

    Returns
    -------
    None
        The diagnostic is written to the benchmark logger.
    """
    if isinstance(error, MissingDaemonPrerequisite):
        LOGGER.error("%s; retaining checkpoint", error)
    else:
        LOGGER.exception("Benchmark stage failed; retaining checkpoint", exc_info=error)


def record_extension_failure(
    campaign: Campaign, root: Path, key: str, error: Exception
) -> dict[str, Any]:
    """Log and persist a failed extension stage without losing its checkpoint.

    Parameters
    ----------
    campaign : Campaign
        Active campaign whose result summary is being accumulated.
    root : pathlib.Path
        Durable run directory.
    key : str
        Extension stage identity.
    error : Exception
        Failure to retain as a terminal stage result.

    Returns
    -------
    dict[str, Any]
        Failed result written to the stage checkpoint and campaign results.
    """
    log_stage_failure(error)
    result = {"key": key + "/exception", "status": "failed", "error": str(error)}
    campaign.results.append(result)
    write(root / "stages" / result["key"] / "result.json", result)
    return result


def missing_daemon_prerequisite(spec: dict[str, Any], root: Path) -> NoReturn:
    """Raise an actionable error linked to the retained upstream index record.

    Parameters
    ----------
    spec : dict[str, Any]
        Validated benchmark specification.
    root : pathlib.Path
        Run directory holding durable stage records.

    Returns
    -------
    NoReturn
        Always raises with the daemon repository and its index evidence path.

    Raises
    ------
    MissingDaemonPrerequisite
        The required daemon repository did not produce a usable index member.
    """
    repository = spec["daemon_repository"]
    profile = spec["profiles"][0]["id"]
    evidence = root / "stages" / profile / repository / "index-full" / "result.json"
    status = "missing"
    if evidence.is_file():
        try:
            payload = json.loads(evidence.read_text())
            status = (
                payload.get("status", "unknown")
                if isinstance(payload, dict)
                else "unreadable"
            )
        except (OSError, json.JSONDecodeError):
            status = "unreadable"
    message = (
        f"daemon stage requires repository {repository!r}; upstream index status "
        f"is {status}; evidence: {evidence}"
    )
    raise MissingDaemonPrerequisite(message)  # noqa: TRY003


def tool_arguments(
    tool: str, query: str, symbol: dict[str, Any] | None
) -> dict[str, Any] | None:
    """Select bounded arguments for a discovered MCP tool.

    Parameters
    ----------
    tool : str
        Advertised tool name.
    query : str
        Workload query.
    symbol : dict or None
        Discovered symbol identity.

    Returns
    -------
    dict or None
        Arguments, or an explicit unsupported-data exclusion.
    """
    if tool in ("context_for_task", "emb", "docs"):
        return {"query": query, "limit": 10}
    if tool == "symbols":
        return {"limit": 10}
    if tool in ("symbol", "references", "callers", "callees", "impact_analysis"):
        return {"name": symbol["name"], "limit": 10} if symbol else None
    if tool == "symbol_evidence":
        return (
            {"identity": symbol["identity"], "limit": 10}
            if symbol and "identity" in symbol
            else None
        )
    return {}


def validate_plan(manifest: Path, spec: dict[str, Any]) -> None:
    """Validate input paths and syntax without executing the workload.

    Parameters
    ----------
    manifest : pathlib.Path
        Suite definition.
    spec : dict
        Parsed suite.

    Returns
    -------
    None
        Input problems raise a diagnostic exception.
    """
    if spec["schema_version"] != 1:
        reject("unsupported local suite schema")
    validate_tracked_source_scope(manifest, spec)
    for repo in spec["repositories"]:
        if not Path(repo["path"]).is_dir():
            reject("missing repository: " + repo["path"])
        expected_invalid_fixtures(repo)
        validate_expected_invalid_fixture_context(manifest, spec, repo)
        for config in repo["configs"].values():
            tomllib.loads((manifest.parent / config).read_text())


def verify_revisions(spec: dict[str, Any]) -> None:
    """Reject corpus drift before running any index.

    Parameters
    ----------
    spec : dict
        Pinned suite definition.

    Returns
    -------
    None
        Mismatched or dirty repositories raise a diagnostic exception.
    """
    # Check revisions, tracked modifications and untracked files before indexing.
    for repo in spec["repositories"]:
        head = subprocess.check_output(
            [
                shutil.which("git") or "/usr/bin/git",
                "-C",
                repo["path"],
                "rev-parse",
                "HEAD",
            ],
            text=True,
        ).strip()
        if head != repo["revision"]:
            reject("revision drift: " + repo["label"])
        status = subprocess.check_output(
            [
                shutil.which("git") or "/usr/bin/git",
                "-C",
                repo["path"],
                "status",
                "--porcelain=v1",
                "--untracked-files=all",
            ],
            text=True,
        )
        if status:
            reject("dirty or untracked corpus files: " + repo["label"])


def post_run_integrity_result(spec: dict[str, Any]) -> dict[str, Any] | None:
    """Return a failed stage if source or compiler evidence drifted mid-run.

    Parameters
    ----------
    spec : dict[str, Any]
        Frozen benchmark manifest.

    Returns
    -------
    dict[str, Any] or None
        Durable failure result when an integrity check changed after execution.
    """
    failures = []
    checks = (
        ("post-run corpus revision and cleanliness", lambda: verify_revisions(spec)),
        ("post-run Clang external inputs", lambda: verify_clang_external_inputs(spec)),
    )
    for label, check in checks:
        try:
            check()
        except (OSError, ValueError, subprocess.CalledProcessError) as error:
            failures.append(f"{label}: {error}")
    if not failures:
        return None
    return {
        "key": "corpus-integrity/post-run",
        "status": "failed",
        "reason": "; ".join(failures),
    }


def runtime_integrity_result(expected: dict[str, object]) -> dict[str, Any] | None:
    """Detect retained runtime changes using an uncached installed snapshot.

    Parameters
    ----------
    expected : dict[str, object]
        Runtime identity recorded before the campaign began.

    Returns
    -------
    dict or None
        Failed integrity result on drift or if the snapshot cannot be read.
    """
    try:
        current = runtime_identity_snapshot()
    except (OSError, RuntimeError, ValueError) as error:
        reason = f"runtime identity unavailable: {type(error).__name__}: {error}"
    else:
        if current == expected:
            return None
        changed = sorted(
            key
            for key in set(expected) | set(current)
            if expected.get(key) != current.get(key)
        )
        reason = "runtime identity changed: " + ", ".join(changed)
    return {"key": "runtime-integrity/check", "status": "failed", "reason": reason}


def stop_on_runtime_drift(
    campaign: Campaign, root: Path, expected: dict[str, object]
) -> bool:
    """Retain a failed checkpoint and stop further work on runtime drift.

    Parameters
    ----------
    campaign : Campaign
        Active campaign with retained stage results.
    root : pathlib.Path
        Durable campaign root.
    expected : dict[str, object]
        Original runtime identity.

    Returns
    -------
    bool
        Whether integrity failed and the caller must stop the campaign.
    """
    result = runtime_integrity_result(expected)
    if result is None:
        return False
    campaign.results.append(result)
    write(root / "stages" / result["key"] / "result.json", result)
    write(root / "summary.json", {"results": campaign.results, "complete": False})
    return True


def execute_extension(operation: Callable[[], object]) -> None:
    """Invoke one selected extension after validating that it is callable.

    Parameters
    ----------
    operation : collections.abc.Callable
        Bound benchmark extension.

    Returns
    -------
    None
        The extension retains its own outcomes.
    """
    operation()


def architecture_artifacts(argv: list[str]) -> dict[str, Any]:
    """Read the renderer's reported outcome rather than infer SVG success.

    Parameters
    ----------
    argv : list of str
        Completed architecture invocation with an explicit output directory.

    Returns
    -------
    dict
        Mandatory-artifact and optional-SVG manifest, or no evidence when absent.
    """
    if len(argv) < 2 or argv[1] != "arch" or "--output" not in argv:
        return {}
    position = argv.index("--output") + 1
    if position >= len(argv):
        return {}
    manifest = Path(argv[position]) / "manifest.json"
    if not manifest.exists():
        return {}
    payload = json.loads(manifest.read_text())
    if not isinstance(payload, dict):
        reject("architecture manifest must be an object")
    return payload


def validate_timeout(value: float, *, name: str = "architecture timeout") -> None:
    """Reject invalid architecture rendering limits.

    Parameters
    ----------
    value : float
        Seconds per invocation, or zero for an unbounded limit.
    name : str, optional
        Diagnostic label distinguishing inner rendering and outer command limits.

    Returns
    -------
    None
        Invalid limits raise a diagnostic exception.
    """
    if value < 0 or not value < float("inf"):
        reject(f"{name} must be finite and nonnegative")


def snapshot_failure_evidence(
    original_run: Path, destination: Path
) -> list[dict[str, Any]]:
    """Copy failure receipts and raw output without mutating the source run.

    Parameters
    ----------
    original_run : pathlib.Path
        Retained benchmark identity.
    destination : pathlib.Path
        New recovery directory.

    Returns
    -------
    list[dict[str, Any]]
        Digest-linked evidence copies.
    """
    evidence_rows: list[dict[str, Any]] = []
    for number, stage in enumerate(
        sorted((original_run / "stages").rglob("result.json"))
    ):
        result = json.loads(stage.read_text())
        if result.get("status") in SUCCESS_STATUSES:
            continue
        retained = destination / "source-evidence" / str(number)
        write(retained / "result.json", result)
        evidence: dict[str, Any] = {
            "original": str(stage),
            "sha256": digest(stage),
            "snapshot": str(retained / "result.json"),
            "outputs": [],
        }
        for sample_number, sample in enumerate(result.get("samples", [])):
            for channel in ("stdout", "stderr"):
                source = Path(sample[channel])
                if source.is_file():
                    target = retained / f"{sample_number}.{channel}"
                    shutil.copyfile(source, target)
                    evidence["outputs"].append(
                        {
                            "original": str(source),
                            "sha256": digest(source),
                            "snapshot": str(target),
                        }
                    )
        evidence_rows.append(evidence)
    return evidence_rows


def select_preparation_profiles(
    spec: dict[str, Any], selected_profiles: list[str]
) -> None:
    """Restrict a fresh preparation to declared profiles and configurations.

    Parameters
    ----------
    spec : dict
        Mutable copy of the source manifest.
    selected_profiles : list[str]
        Unique profile identifiers to retain.

    Returns
    -------
    None
        The copied manifest is filtered in place.

    Raises
    ------
    ValueError
        If a selected profile is repeated, unknown or lacks a configuration.
    """
    available = [profile["id"] for profile in spec["profiles"]]
    if len(set(selected_profiles)) != len(selected_profiles) or not set(
        selected_profiles
    ).issubset(available):
        reject("selected profiles must be unique identifiers in the manifest")
    spec["profiles"] = [
        profile for profile in spec["profiles"] if profile["id"] in selected_profiles
    ]
    for repo in spec["repositories"]:
        if not set(selected_profiles).issubset(repo["configs"]):
            reject("selected profile missing configuration for " + repo["label"])
        repo["configs"] = {
            name: path
            for name, path in repo["configs"].items()
            if name in selected_profiles
        }


def update_prepared_limitations(spec: dict[str, Any]) -> None:
    """Correct the superseded JSON limitation in a newly prepared plan.

    Parameters
    ----------
    spec : dict
        Fresh manifest copy; source plans and prior runs remain unchanged.

    Returns
    -------
    None
        Only the exact obsolete limitation is replaced.
    """
    limitations = spec.get("limitations")
    if not isinstance(limitations, list):
        return
    obsolete = (
        "CLDR generic JSON is a large negative corpus: the JSON analyzer "
        "only claims schema/package/release families."
    )
    spec["limitations"] = [
        "CLDR generic JSON is a large corpus; coverage follows the active "
        "JSON analyzer and configured scope."
        if item == obsolete
        else item
        for item in limitations
    ]


def prepare_recovery(
    manifest: Path,
    original_run: Path | None,
    destination: Path,
    exclusions: list[str],
    selected_profiles: list[str] | None = None,
) -> Path:
    """Freeze a new operator-selected plan while preserving original evidence.

    Parameters
    ----------
    manifest : pathlib.Path
        Original immutable suite input.
    original_run : pathlib.Path | None
        Existing identity and stage evidence, or no prior run for a baseline.
    destination : pathlib.Path
        New durable directory; must not already exist.
    exclusions : list[str]
        Explicit repository:analyzer:relative-path exclusions.
    selected_profiles : list[str] or None, optional
        Profile identifiers to retain for a fresh controlled comparison.

    Returns
    -------
    pathlib.Path
        Prepared manifest; no workload is launched.

    Raises
    ------
    ValueError
        If inputs, selections, source digests or the destination are invalid.
    OSError
        If the source or destination cannot be read or written.
    """
    if original_run is None and exclusions:
        reject("exclusions require an original run for evidence-linked recovery")
    original_spec = json.loads(manifest.read_text())
    identity_path = None if original_run is None else original_run / "identity.json"
    identity: dict[str, Any] = (
        json.loads(identity_path.read_text())
        if identity_path is not None
        else {
            "manifest_sha256": digest(manifest),
            "configs": {
                relative: digest(manifest.parent / relative)
                for repo in original_spec["repositories"]
                for relative in repo["configs"].values()
            },
        }
    )
    if identity["manifest_sha256"] != digest(manifest):
        reject("original manifest differs from retained run identity")
    if destination.exists():
        reject("recovery directory exists; choose a fresh identity")
    spec = json.loads(manifest.read_text())
    update_prepared_limitations(spec)
    if selected_profiles:
        if original_run is not None:
            reject("profile selection requires a fresh plan, not a recovery")
        select_preparation_profiles(spec, selected_profiles)
        spec.setdefault("limitations", []).append(
            "Capability descriptions originate in the full source suite; "
            "only the selected profiles are executed."
        )
    selected: dict[str, dict[str, list[str]]] = {}
    labels = {repo["label"] for repo in spec["repositories"]}
    for exclusion in exclusions:
        parts = exclusion.split(":", 2)
        if len(parts) != 3:
            reject("exclusions must be repository:analyzer:relative-path")
        label, analyzer, relative = parts
        if (
            label not in labels
            or not analyzer
            or not relative
            or Path(relative).is_absolute()
            or ".." in Path(relative).parts
        ):
            reject(
                "exclusion must identify a declared repository and a safe relative path"
            )
        selected.setdefault(label, {}).setdefault(analyzer, []).append(relative)
    configs: dict[str, str] = {}
    documents: dict[str, str] = {}
    for repo in spec["repositories"]:
        for profile, relative in repo["configs"].items():
            source = (manifest.parent / relative).resolve()
            if identity.get("configs", {}).get(relative) != digest(source):
                reject(
                    "original configuration differs from retained identity: " + relative
                )
            document = tomlkit.parse(source.read_text())
            for analyzer, paths in selected.get(repo["label"], {}).items():
                plugins = document.setdefault("plugins", tomlkit.table())
                table = plugins.setdefault("analyzer-" + analyzer, tomlkit.table())
                existing = list(table.get("exclude_paths", []))
                table["exclude_paths"] = sorted(set(existing + paths))
            target = f"configs/{profile}-{repo['label']}.toml"
            documents[target] = tomlkit.dumps(document)
            configs[str(source)] = digest(source)
            repo["configs"][profile] = target
    provenance: dict[str, Any] = {
        "original_run": None if original_run is None else str(original_run.resolve()),
        "original_identity": identity,
        "original_identity_sha256": None
        if identity_path is None
        else digest(identity_path),
        "original_manifest_sha256": digest(manifest),
        "original_config_digests": configs,
        "operator_exclusions": selected,
        "selected_profiles": selected_profiles,
        "failure_evidence": [],
    }
    destination.mkdir(parents=True)
    prepare_tracked_source_scope(spec, destination, documents)
    for relative, content in documents.items():
        path = destination / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
    if all(
        isinstance(repo.get("path"), str) and isinstance(repo.get("revision"), str)
        for repo in spec["repositories"]
    ):
        prepare_expected_invalid_fixture_declarations(spec, destination)
    provenance["failure_evidence"] = (
        []
        if original_run is None
        else snapshot_failure_evidence(original_run, destination)
    )
    spec["codira_root"] = str(Path(__file__).resolve().parents[1])
    spec["artifact_root"] = str(destination.resolve() / "runs")
    spec["recovery"] = provenance
    prepared = destination / "manifest.json"
    write(prepared, spec)
    write(destination / "recovery-provenance.json", provenance)
    return prepared


def prepare_operator_recovery(args: argparse.Namespace) -> Path | None:
    """Validate recovery options and prepare the operator's immutable plan.

    Parameters
    ----------
    args : argparse.Namespace
        Parsed launcher options.

    Returns
    -------
    pathlib.Path | None
        Prepared manifest or no recovery request.
    """
    if args.prepare_recovery or args.prepare_plan:
        if (
            args.run
            or not args.recovery_dir
            or (args.prepare_plan and args.prepare_recovery)
        ):
            reject("recovery preparation requires --recovery-dir and cannot use --run")
        return prepare_recovery(
            args.manifest.resolve(),
            None if args.prepare_recovery is None else args.prepare_recovery.resolve(),
            args.recovery_dir.resolve(),
            args.exclude_file,
            args.select_profile,
        )
    if args.exclude_file or args.recovery_dir or args.select_profile:
        reject("preparation options require --prepare-plan or --prepare-recovery")
    return None


def campaign_exit_status(results: list[dict[str, Any]]) -> int:
    """Keep partial coverage distinct from complete execution and failure.

    Parameters
    ----------
    results : list[dict[str, Any]]
        Retained stage outcomes, including resumed checkpoints.

    Returns
    -------
    int
        One for command failures, two for partial coverage, otherwise zero.
    """
    if any(
        r["status"] not in QUERYABLE_STATUSES and r["status"] != "excluded"
        for r in results
    ):
        return 1
    return (
        2
        if any(
            r["status"] in PARTIAL_STATUSES and supported_coverage_policy(r) is None
            for r in results
        )
        else 0
    )


def resolve_run_root(spec: dict[str, Any], run_id: str | None, resume: bool) -> Path:
    """Require a fresh durable identity or explicit unchanged resume.

    Parameters
    ----------
    spec : dict
        Suite artifact routing.
    run_id : str | None
        Operator-selected safe identifier.
    resume : bool
        Permit an existing identity.

    Returns
    -------
    pathlib.Path
        Validated durable run location.
    """
    if not run_id:
        reject("--run-id is required for immutable artifact identity")
    if Path(run_id).name != run_id or run_id in (".", ".."):
        reject("run-id must be one safe path component")
    root = (Path(spec["artifact_root"]) / run_id).resolve()
    if root.exists() and not resume:
        reject("run exists; choose a fresh identity or explicitly --resume")
    return root


def valid_model_readiness(result: object, settings: dict[str, Any]) -> bool:
    """Require actual asset provenance and matching engine/model dimensions.

    Parameters
    ----------
    result : object
        Untrusted child JSON receipt.
    settings : dict
        Selected embedding settings grouped for this probe.

    Returns
    -------
    bool
        Ready output satisfies the admission contract rather than only an enum.
    """
    if not isinstance(result, dict) or result.get("status") != "ready":
        return False
    expected = settings["embeddings"]
    assets = result.get("assets")
    dimension = result.get("dimension")
    return (
        result.get("engine") == expected.get("engine", "sentence-transformers")
        and isinstance(dimension, int)
        and not isinstance(dimension, bool)
        and dimension > 0
        and ("dimension" not in expected or dimension == expected["dimension"])
        and isinstance(result.get("logical_model"), str)
        and ("model" not in expected or result["logical_model"] == expected["model"])
        and isinstance(assets, list)
        and bool(assets)
        and all(
            isinstance(asset, dict)
            and isinstance(asset.get("path"), str)
            and Path(asset["path"]).is_absolute()
            and isinstance(asset.get("sha256"), str)
            and re.fullmatch(r"[a-f0-9]{64}", asset["sha256"]) is not None
            for asset in assets
        )
    )


def embedding_admission(
    campaign: Campaign, timeout_seconds: float
) -> list[dict[str, Any]]:
    """Verify distinct model configurations before any repository stage starts.

    Parameters
    ----------
    campaign : Campaign
        Owns child environment and durable admission attempt evidence.
    timeout_seconds : float
        Per-probe safety budget; zero disables the limit.

    Returns
    -------
    list of dict
        Stable actual model provenance for immutable identity and resume checks.

    Raises
    ------
    ValueError
        A required engine is unavailable or its probe fails its output contract.
    """
    checks: dict[str, tuple[Path, Path]] = {}
    for profile in campaign.spec["profiles"]:
        if not profile.get("embeddings"):
            continue
        for repo in campaign.spec["repositories"]:
            config_path = campaign.manifest.parent / repo["configs"][profile["id"]]
            config = tomllib.loads(config_path.read_text())
            embeddings = config.get("embeddings", {}).copy()
            for name in ("vector_store", "similarity_index", "indexing"):
                embeddings.pop(name, None)
            engine = embeddings.get("engine", "sentence-transformers")
            key = json.dumps(
                {
                    "embeddings": embeddings,
                    "plugin": config.get("plugins", {}).get("embedding-" + engine, {}),
                },
                sort_keys=True,
            )
            checks.setdefault(key, (config_path, Path(repo["path"])))
    results = []
    helper = Path(__file__).with_name("benchmark_embedding_readiness.py")
    for key, (config_path, root) in checks.items():
        destination = (
            campaign.root / "admission" / hashlib.sha256(key.encode()).hexdigest()
        )
        attempt = (
            destination / f"attempt-{len(list(destination.glob('attempt-*'))) + 1}"
        )
        attempt.mkdir(parents=True)
        argv = [sys.executable, str(helper), str(config_path), "--root", str(root)]
        with (
            (attempt / "stdout").open("w") as output,
            (attempt / "stderr").open("w") as errors,
        ):
            process = subprocess.Popen(
                argv,
                env=campaign.environment_for_stage("admission"),
                text=True,
                stdout=output,
                stderr=errors,
                start_new_session=True,
            )
            try:
                exit_code = process.wait(timeout=timeout_seconds or None)
            except BaseException:
                terminate_group(process)
                write(
                    attempt / "result.json",
                    {
                        "status": "unavailable",
                        "reason": "readiness probe interrupted or timed out",
                    },
                )
                raise
        try:
            result = json.loads((attempt / "stdout").read_text())
        except (ValueError, OSError) as error:
            result = {"status": "unavailable", "reason": str(error)}
        valid = exit_code == 0 and valid_model_readiness(result, json.loads(key))
        write(
            attempt / "result.json",
            {
                "status": "ready" if valid else "unavailable",
                "exit_code": exit_code,
                "response": result,
                "config": str(config_path),
            },
        )
        if not valid:
            reject(
                f"Embedding prerequisites unavailable; inspect {attempt}. No repository measurements started."
            )
        results.append({"settings": json.loads(key), "readiness": result})
    return results


def guard_resume_identity(
    receipt: Path, identity: dict[str, Any], *, before_admission: bool = False
) -> None:
    """Reject changed controls before probing or measuring an existing campaign.

    Parameters
    ----------
    receipt : pathlib.Path
        Original immutable identity receipt.
    identity : dict
        Current selected controls and, after admission, actual model assets.
    before_admission : bool, optional
        Compare static controls before any readiness child can start.

    Returns
    -------
    None
        Compatible identity is retained without rewriting failure evidence.

    Raises
    ------
    ValueError
        Changed runtime, controls or model contents require a new run identity.
    """
    if receipt.exists():
        old = json.loads(receipt.read_text())
        if before_admission:
            old.pop("model_assets", None)
        if old != identity:
            reject("resume identity differs; retain this run and choose a new run-id")


def main() -> int:
    """Validate a plan or execute it only with explicit --run.

    Parameters
    ----------
    None

    Returns
    -------
    int
        Nonzero for invalid inputs, failed stages or incomplete required coverage.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--run", action="store_true")
    parser.add_argument("--run-id")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--retry-failed", action="store_true")
    parser.add_argument(
        "--memory-limit-mib", type=int, help="Required cgroup RAM ceiling in MiB"
    )
    parser.add_argument(
        "--swap-limit-mib", type=int, help="Required cgroup swap ceiling in MiB"
    )
    parser.add_argument("--prepare-recovery", type=Path, metavar="ORIGINAL_RUN")
    parser.add_argument("--prepare-plan", action="store_true")
    parser.add_argument("--recovery-dir", type=Path)
    parser.add_argument(
        "--select-profile",
        action="append",
        default=[],
        metavar="PROFILE",
        help="Retain a profile in a fresh prepared plan; repeat for paired runs",
    )
    parser.add_argument(
        "--exclude-file", action="append", default=[], metavar="REPO:ANALYZER:PATH"
    )
    parser.add_argument(
        "--architecture-timeout-seconds",
        type=float,
        default=600,
        help="Outer architecture-command deadline; default 600 seconds, 0 disables",
    )
    parser.add_argument(
        "--svg-timeout-seconds",
        type=float,
        default=180,
        help="Inner Graphviz layout deadline; default 180 seconds, 0 disables",
    )
    parser.add_argument(
        "--model-readiness-timeout-seconds",
        type=float,
        default=300,
        help="Per-model offline admission budget; 0 disables",
    )
    args = parser.parse_args()
    prepared = prepare_operator_recovery(args)
    if prepared is not None:
        print(
            json.dumps(
                {
                    "prepared_manifest": str(prepared),
                    "run_command": [
                        sys.executable,
                        str(Path(__file__).resolve()),
                        str(prepared),
                        "--run",
                        "--run-id",
                        "recovery-r1",
                    ],
                },
                indent=2,
            )
        )
        return 0
    validate_timeout(
        args.model_readiness_timeout_seconds, name="model readiness timeout"
    )
    validate_timeout(args.architecture_timeout_seconds)
    validate_timeout(args.svg_timeout_seconds, name="SVG timeout")
    spec = json.loads(args.manifest.read_text())
    validate_plan(args.manifest, spec)
    clang_toolchain_identity = verify_clang_external_inputs(spec)
    plan = {
        "suite": spec["name"],
        "repositories": len(spec["repositories"]),
        "profiles": spec["profiles"],
        "scope": spec["capabilities"],
        "size_gaps": spec["coverage_gaps"],
        "limitations": spec.get("limitations", []),
        "execute": args.run,
        "model_readiness_timeout_seconds": args.model_readiness_timeout_seconds,
        "architecture_timeout_seconds": args.architecture_timeout_seconds,
        "svg_timeout_seconds": args.svg_timeout_seconds,
        "memory_guard_mib": {
            "memory": args.memory_limit_mib,
            "swap": args.swap_limit_mib,
        },
    }
    print(json.dumps(plan, indent=2), flush=True)
    if not args.run:
        return 0
    effective_memory_limits = cgroup_memory_limits()
    require_cgroup_memory_limits(
        effective_memory_limits, args.memory_limit_mib, args.swap_limit_mib
    )
    root = resolve_run_root(spec, args.run_id, args.resume)
    expected_runtime = runtime_identity_snapshot()
    identity = {
        "manifest_sha256": digest(args.manifest),
        "launcher_sha256": digest(Path(__file__)),
        "runtime": expected_runtime,
        "version_provenance": version_provenance(),
        "measurement_capabilities": measurement_capabilities(),
        "memory_guard_mib": {
            "memory": args.memory_limit_mib,
            "swap": args.swap_limit_mib,
        },
        "cgroup_memory_limits_bytes": effective_memory_limits,
        "native_acceleration": native_acceleration_identity(),
        "runtime_controls": controlled_runtime_environment(os.environ),
        "model_readiness_timeout_seconds": args.model_readiness_timeout_seconds,
        "readiness_helper_sha256": digest(
            Path(__file__).with_name("benchmark_embedding_readiness.py")
        ),
        "architecture_timeout_seconds": args.architecture_timeout_seconds,
        "svg_timeout_seconds": args.svg_timeout_seconds,
        "configs": {
            p: digest(args.manifest.parent / p)
            for r in spec["repositories"]
            for p in r["configs"].values()
        },
        "clang_external_inputs": spec.get("clang_external_inputs", {}),
        "clang_toolchain": clang_toolchain_identity,
        "codira_commit": subprocess.check_output(
            [
                shutil.which("git") or "/usr/bin/git",
                "-C",
                spec["codira_root"],
                "rev-parse",
                "HEAD",
            ],
            text=True,
        ).strip(),
        "python": sys.version,
        "host": platform.platform(),
        "cpu_count": os.cpu_count(),
        "packages": {
            d.metadata["Name"]: d.version
            for d in importlib.metadata.distributions()
            if (d.metadata["Name"] or "").startswith("codira")
        },
    }
    receipt = root / "identity.json"
    guard_resume_identity(receipt, identity, before_admission=True)
    admission_identity = root / "admission-identity.json"
    if admission_identity.exists() and not receipt.exists():
        reject(
            "previous admission did not complete; retain its evidence and choose a new run-id"
        )
    guard_resume_identity(admission_identity, identity)
    write(admission_identity, identity)
    campaign = Campaign(
        args.manifest,
        root,
        args.retry_failed,
        args.architecture_timeout_seconds,
        args.svg_timeout_seconds,
    )
    campaign.expected_runtime = expected_runtime
    verify_revisions(spec)
    identity["model_assets"] = embedding_admission(
        campaign, args.model_readiness_timeout_seconds
    )
    guard_resume_identity(receipt, identity)
    write(receipt, identity)
    write(root / "manifest.json", spec)
    campaign.require_runtime_integrity("between")
    campaign.command("capabilities", [campaign.codira, "caps", "--json"])
    campaign.command("plugins", [campaign.codira, "plugins", "--json"])
    all_members = []
    for profile in spec["profiles"]:
        for repo in spec["repositories"]:
            campaign.require_runtime_integrity("between")
            try:
                member = campaign.repository(repo, profile)
                if member:
                    all_members.append(member)
                    if spec["extended"]:
                        asyncio.run(
                            campaign.mcp(
                                profile["id"] + "/" + repo["label"] + "/mcp",
                                ["--workspace", member["workspace"]],
                                member["query"],
                            )
                        )
            except Exception as error:
                LOGGER.exception("Benchmark stage failed; retaining checkpoint")
                result = {
                    "key": profile["id"] + "/" + repo["label"] + "/exception",
                    "status": "failed",
                    "error": str(error),
                }
                campaign.results.append(result)
                write(root / "stages" / result["key"] / "result.json", result)
            finally:
                campaign.progress.omit(
                    profile["id"] + "/" + repo["label"],
                    "repository orchestration ended before this conditional stage",
                )
            write(
                root / "summary.json", {"results": campaign.results, "complete": False}
            )
            campaign.require_runtime_integrity("between")
    if spec["extended"]:
        primary = [
            m for m in all_members if m["profile"]["id"] == spec["profiles"][0]["id"]
        ]
        daemon = next(
            (m for m in primary if m["repo"]["label"] == spec["daemon_repository"]),
            None,
        )
        for key, operation in [
            ("family", lambda: campaign.family(primary)),
            ("daemons", lambda: campaign.daemons(daemon) if daemon else None),
        ]:
            campaign.require_runtime_integrity("between")
            try:
                if key == "daemons" and daemon is None:
                    missing_daemon_prerequisite(spec, root)
                execute_extension(operation)
            except Exception as error:  # noqa: BLE001
                record_extension_failure(campaign, root, key, error)
            finally:
                campaign.progress.omit(
                    key, "extension prerequisites unavailable or orchestration failed"
                )
            write(
                root / "summary.json", {"results": campaign.results, "complete": False}
            )
            campaign.require_runtime_integrity("between")
        campaign.command(
            "calibration",
            [
                campaign.codira,
                "calibrate",
                "embeddings",
                "--output",
                str(root / "calibrated.toml"),
            ],
        )
        campaign.command(
            "installer",
            [
                sys.executable,
                str(
                    Path(spec["codira_root"]) / "scripts/rehearse_installer_installs.py"
                ),
                "--wheel-dir",
                str(root / "installer-wheels"),
                "--venv-dir",
                str(root / "installer-venv"),
                "--plan-dir",
                str(root / "installer-plans"),
            ],
        )
    campaign.require_runtime_integrity("between")
    integrity_result = post_run_integrity_result(spec)
    if integrity_result is not None:
        campaign.results.append(integrity_result)
        write(
            root / "stages" / "corpus-integrity/post-run" / "result.json",
            integrity_result,
        )
    failures = [
        r["key"]
        for r in campaign.results
        if r["status"] not in QUERYABLE_STATUSES and r["status"] != "excluded"
    ]
    write(
        root / "summary.json",
        {
            "results": campaign.results,
            "complete": campaign_exit_status(campaign.results) == 0
            and not any(r["status"] == "excluded" for r in campaign.results),
            "execution_complete": True,
            "partial_stages": [
                r["key"] for r in campaign.results if r["status"] in PARTIAL_STATUSES
            ],
            "expected_invalid_fixture_stages": [
                r["key"]
                for r in campaign.results
                if isinstance(r.get("expected_invalid_fixture_status"), dict)
                and r["expected_invalid_fixture_status"].get("eligibility")
                == "eligible"
            ],
            "comparison_groups": {
                group: [
                    r["key"]
                    for r in campaign.results
                    if r.get("comparison_group") == group
                ]
                for group in (
                    "complete_index",
                    "partial_coverage",
                    "expected_invalid_fixture_policy",
                    "out_of_scope_policy",
                )
            },
            "failed_stages": failures,
            "empty_stages": [
                r["key"] for r in campaign.results if r["status"] == "empty"
            ],
            "excluded_stages": [
                r for r in campaign.results if r["status"] == "excluded"
            ],
            "coverage_complete": not failures
            and not any(
                r["status"] in PARTIAL_STATUSES or r["status"] == "excluded"
                for r in campaign.results
            ),
            "valid_supported_source_coverage_complete": not failures
            and not any(
                r["status"] == "excluded"
                or r["status"] in PARTIAL_STATUSES
                and supported_coverage_policy(r) is None
                for r in campaign.results
            ),
            "memory_measurement": memory_summary(campaign.results),
            "limitations": spec["limitations"],
        },
    )
    return campaign_exit_status(campaign.results)


if __name__ == "__main__":
    raise SystemExit(main())
