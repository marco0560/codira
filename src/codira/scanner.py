"""Filesystem and Git-backed file discovery helpers for indexing.

Responsibilities
----------------
- Walk repository directories, apply gitignore patterns, and filter canonical source directories.
- Build cross-language discovery globs and evaluate analyzer predicates.
- Provide predicate helpers for ignore matching and coverage instrumentation.

Design principles
-----------------
Scanner logic relies solely on git and filesystem state to stay deterministic and consistent with cleanup rules.

Architectural role
------------------
This module belongs to the **scanner layer** that feeds eligible files into the indexer and analyzers.
"""

from __future__ import annotations

import fnmatch
import hashlib
import shutil
import subprocess
from typing import TYPE_CHECKING

from codira.config import load_effective_config
from codira.contracts import PathFilteredAnalyzer
from codira.repository_scope import (
    is_repository_scope_excluded,
    is_scoped_source_excluded,
)

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence
    from pathlib import Path

    from codira.contracts import LanguageAnalyzer


CANONICAL_SOURCE_DIRS: tuple[str, ...] = ("src", "tests", "scripts")
GIT_EXE = shutil.which("git") or "git"


def discovery_file_globs(analyzers: Sequence[LanguageAnalyzer]) -> tuple[str, ...]:
    """
    Return deterministic file-discovery globs for the active analyzers.

    Parameters
    ----------
    analyzers : collections.abc.Sequence[codira.contracts.LanguageAnalyzer]
        Analyzer instances participating in the current indexing or query
        operation.

    Returns
    -------
    tuple[str, ...]
        Deduplicated discovery globs in analyzer-registration order.

    Raises
    ------
    ValueError
        If no discovery globs are declared.
    """
    globs: list[str] = []
    seen: set[str] = set()

    for analyzer in analyzers:
        for pattern in analyzer.discovery_globs:
            normalized_pattern = str(pattern).strip()
            if not normalized_pattern or normalized_pattern in seen:
                continue
            seen.add(normalized_pattern)
            globs.append(normalized_pattern)

    if globs:
        return tuple(globs)

    msg = "No analyzer discovery globs are registered for codira"
    raise ValueError(msg)


def _load_gitignore(root: Path) -> list[str]:
    """
    Load raw ignore patterns from ``.gitignore``.

    Parameters
    ----------
    root : pathlib.Path
        Repository root.

    Returns
    -------
    list[str]
        Non-comment, non-empty ignore patterns.
    """
    gitignore = root / ".gitignore"
    if not gitignore.exists():
        return []

    patterns: list[str] = []
    for line in gitignore.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        patterns.append(line)
    return patterns


def _match_gitignore(path: Path, root: Path, patterns: list[str]) -> bool:
    """
    Check whether a path matches any loaded ignore patterns.

    Parameters
    ----------
    path : pathlib.Path
        Candidate path to evaluate.
    root : pathlib.Path
        Repository root used to compute relative paths.
    patterns : list[str]
        Ignore patterns loaded from ``.gitignore``.

    Returns
    -------
    bool
        ``True`` when the path matches at least one pattern.
    """
    rel = path.relative_to(root).as_posix()

    for pat in patterns:
        if pat.endswith("/"):
            if any(part == pat.rstrip("/") for part in path.parts):
                return True
        elif fnmatch.fnmatch(rel, pat):
            return True

    return False


def _is_excluded(path: Path, root: Path, patterns: list[str]) -> bool:
    """
    Decide whether a path should be excluded from scanning.

    Parameters
    ----------
    path : pathlib.Path
        Candidate path to evaluate.
    root : pathlib.Path
        Repository root used to compute relative paths.
    patterns : list[str]
        Ignore patterns loaded from ``.gitignore``.

    Returns
    -------
    bool
        ``True`` when the path belongs to an excluded directory or matches
        an ignore pattern.
    """
    if is_repository_scope_excluded(path, root):
        return True

    return bool(_match_gitignore(path, root, patterns))


def analyzer_accepts_path(analyzer: LanguageAnalyzer, path: Path, root: Path) -> bool:
    """
    Return whether an analyzer accepts one repository path.

    Parameters
    ----------
    analyzer : codira.contracts.LanguageAnalyzer
        Analyzer whose suffix and optional configured path filters are checked.
    path : pathlib.Path
        Candidate repository path.
    root : pathlib.Path
        Repository root used by optional repo-relative filters.

    Returns
    -------
    bool
        ``True`` when the analyzer supports and allows the path.
    """

    if not analyzer.supports_path(path):
        return False
    if isinstance(analyzer, PathFilteredAnalyzer):
        return analyzer.allows_path(path, root)
    return True


def _iter_source_files(
    root: Path,
    *,
    discovery_globs: Sequence[str],
    analyzers: Sequence[LanguageAnalyzer],
) -> Iterator[Path]:
    """
    Yield supported source files from a filesystem scan.

    Parameters
    ----------
    root : pathlib.Path
        Repository root to scan recursively.
    discovery_globs : collections.abc.Sequence[str]
        Filename patterns contributed by the active analyzers.
    analyzers : collections.abc.Sequence[codira.contracts.LanguageAnalyzer]
        Active analyzers used to confirm that a discovered path is actually
        claimed.

    Yields
    ------
    pathlib.Path
        Supported source files that survive exclusion filtering and are claimed
        by at least one active analyzer.
    """
    patterns = _load_gitignore(root)

    seen: set[Path] = set()
    for pattern in discovery_globs:
        for path in root.rglob(pattern):
            if path in seen:
                continue
            seen.add(path)
            if _is_excluded(path, root, patterns):
                continue
            if not any(
                analyzer_accepts_path(analyzer, path, root) for analyzer in analyzers
            ):
                continue
            yield path


def iter_project_files(
    root: Path,
    *,
    analyzers: Sequence[LanguageAnalyzer],
) -> Iterator[Path]:
    """
    Yield supported source files for indexing.

    Parameters
    ----------
    root : pathlib.Path
        Repository root to inspect.
    analyzers : collections.abc.Sequence[codira.contracts.LanguageAnalyzer]
        Active analyzers whose discovery globs define eligible source files.

    Returns
    -------
    collections.abc.Iterator[pathlib.Path]
        Supported source files selected for indexing.

    Raises
    ------
    subprocess.CalledProcessError
        If ``git ls-files`` fails for a reason other than "not a git
        repository".

    Notes
    -----
    If the root is inside a Git repository, only tracked supported source
    files are used so Git remains the source of truth. Outside Git
    repositories, the function falls back to a filesystem scan filtered by
    ``.gitignore`` rules.
    """
    source_scope = load_effective_config(root=root).repository_scope
    globs = discovery_file_globs(analyzers)
    try:
        result = subprocess.run(
            [GIT_EXE, "ls-files", "--cached", "-z", "--", *globs],
            cwd=root,
            capture_output=True,
            text=False,
            check=True,
        )
        tracked_paths = {
            item.decode("utf-8", errors="surrogateescape")
            for item in result.stdout.split(b"\0")
            if item
        }
        if source_scope.include_all_tracked_analyzer_paths:
            all_paths_result = subprocess.run(
                [GIT_EXE, "ls-files", "--cached", "-z"],
                cwd=root,
                capture_output=True,
                text=False,
                check=True,
            )
            tracked_paths.update(
                item.decode("utf-8", errors="surrogateescape")
                for item in all_paths_result.stdout.split(b"\0")
                if item
            )
        if source_scope.include_tracked_paths:
            included_result = subprocess.run(
                [
                    GIT_EXE,
                    "ls-files",
                    "--cached",
                    "-z",
                    "--",
                    *(
                        f":(literal){path}"
                        for path in source_scope.include_tracked_paths
                    ),
                ],
                cwd=root,
                capture_output=True,
                text=False,
                check=True,
            )
            tracked_paths.update(
                item.decode("utf-8", errors="surrogateescape")
                for item in included_result.stdout.split(b"\0")
                if item
            )
        selected_paths = set(tracked_paths)
        if source_scope.include_tracked_file_symlinks:
            aliases_result = subprocess.run(
                [GIT_EXE, "ls-files", "--cached", "-z"],
                cwd=root,
                capture_output=True,
                text=False,
                check=True,
            )
            alias_paths = {
                item.decode("utf-8", errors="surrogateescape")
                for item in aliases_result.stdout.split(b"\0")
                if item
            }
            alias_paths = {
                relative for relative in alias_paths if (root / relative).is_symlink()
            }
            selected_paths.update(alias_paths)
            tracked_paths.update(alias_paths)
            target_paths: set[str] = set()
            for relative in alias_paths:
                candidate = root / relative
                if not candidate.is_symlink():
                    continue
                try:
                    target = candidate.resolve(strict=True).relative_to(root.resolve())
                except (OSError, RuntimeError, ValueError):
                    continue
                target_paths.add(target.as_posix())
            if target_paths:
                targets_result = subprocess.run(
                    [
                        GIT_EXE,
                        "ls-files",
                        "--cached",
                        "-z",
                        "--",
                        *(f":(literal){path}" for path in sorted(target_paths)),
                    ],
                    cwd=root,
                    capture_output=True,
                    text=False,
                    check=True,
                )
                tracked_paths.update(
                    item.decode("utf-8", errors="surrogateescape")
                    for item in targets_result.stdout.split(b"\0")
                    if item
                )
        files = [root / relative for relative in selected_paths]
        supported_files = [
            path
            for path in sorted(files)
            if not is_scoped_source_excluded(
                path,
                root,
                include_tracked_paths=source_scope.include_tracked_paths,
                include_tracked_file_symlinks=(
                    source_scope.include_tracked_file_symlinks
                ),
                tracked_paths=tracked_paths,
            )
            and any(
                analyzer_accepts_path(analyzer, path, root) for analyzer in analyzers
            )
        ]
        return iter(supported_files)

    except (subprocess.CalledProcessError, FileNotFoundError) as exc:
        # fallback only if git is unavailable or not a repository
        if isinstance(exc, subprocess.CalledProcessError):
            stderr = (exc.stderr or b"").decode("utf-8", errors="replace").lower()
            if "not a git repository" not in stderr:
                raise
        if (
            source_scope.include_tracked_paths
            or source_scope.include_tracked_file_symlinks
            or source_scope.include_all_tracked_analyzer_paths
        ):
            message = (
                "Configured repository source scope requires Git tracked paths; "
                "filesystem fallback cannot safely apply it."
            )
            raise RuntimeError(message) from exc

        return iter(
            sorted(
                _iter_source_files(
                    root,
                    discovery_globs=globs,
                    analyzers=analyzers,
                )
            )
        )


def file_metadata(path: Path) -> dict[str, object]:
    """
    Collect stable metadata for a file.

    Parameters
    ----------
    path : pathlib.Path
        File whose metadata should be collected.

    Returns
    -------
    dict[str, object]
        File path, hash, modification time, and size.
    """
    data = path.read_bytes()
    return {
        "path": str(path),
        "hash": hashlib.sha256(data).hexdigest(),
        "mtime": path.stat().st_mtime,
        "size": path.stat().st_size,
    }


def _iter_canonical_files_from_filesystem(root: Path) -> Iterator[Path]:
    """
    Yield files under canonical source directories outside Git repositories.

    Parameters
    ----------
    root : pathlib.Path
        Repository root to inspect.

    Yields
    ------
    pathlib.Path
        Files under canonical directories that survive exclusion filtering.
    """
    patterns = _load_gitignore(root)
    seen: set[Path] = set()

    for dirname in CANONICAL_SOURCE_DIRS:
        base_dir = root / dirname
        if not base_dir.exists():
            continue
        for path in base_dir.rglob("*"):
            if path in seen or not path.is_file():
                continue
            seen.add(path)
            if _is_excluded(path, root, patterns):
                continue
            yield path


def iter_canonical_project_files(root: Path) -> Iterator[Path]:
    """
    Yield tracked files under canonical source directories.

    Parameters
    ----------
    root : pathlib.Path
        Repository root to inspect.

    Returns
    -------
    collections.abc.Iterator[pathlib.Path]
        Deterministically ordered files under ``src/``, ``tests/``, and
        ``scripts/``.

    Raises
    ------
    subprocess.CalledProcessError
        If ``git ls-files`` fails for a reason other than "not a git
        repository".
    """
    source_scope = load_effective_config(root=root).repository_scope
    try:
        result = subprocess.run(
            [GIT_EXE, "ls-files", "--cached", "-z"],
            cwd=root,
            capture_output=True,
            text=False,
            check=True,
        )
        tracked_paths = {
            item.decode("utf-8", errors="surrogateescape")
            for item in result.stdout.split(b"\0")
            if item
        }
        selected_paths = {
            relative
            for relative in tracked_paths
            if any(
                relative == dirname or relative.startswith(f"{dirname}/")
                for dirname in CANONICAL_SOURCE_DIRS
            )
            or source_scope.include_all_tracked_analyzer_paths
            or any(
                relative == prefix or relative.startswith(f"{prefix.rstrip('/')}/")
                for prefix in source_scope.include_tracked_paths
            )
        }
        if source_scope.include_tracked_file_symlinks:
            selected_paths.update(
                relative
                for relative in tracked_paths
                if (root / relative).is_symlink()
                and any(
                    relative == dirname or relative.startswith(f"{dirname}/")
                    for dirname in CANONICAL_SOURCE_DIRS
                )
            )
        files = [root / relative for relative in selected_paths]
        return iter(
            sorted(
                path
                for path in files
                if path.is_file()
                and not is_scoped_source_excluded(
                    path,
                    root,
                    include_tracked_paths=source_scope.include_tracked_paths,
                    include_tracked_file_symlinks=(
                        source_scope.include_tracked_file_symlinks
                    ),
                    tracked_paths=tracked_paths,
                )
            )
        )
    except (subprocess.CalledProcessError, FileNotFoundError) as exc:
        if isinstance(exc, subprocess.CalledProcessError):
            raw_stderr = exc.stderr or b""
            stderr = (
                raw_stderr.decode("utf-8", errors="replace")
                if isinstance(raw_stderr, bytes)
                else raw_stderr
            ).lower()
            if "not a git repository" not in stderr:
                raise
        if (
            source_scope.include_tracked_paths
            or source_scope.include_tracked_file_symlinks
            or source_scope.include_all_tracked_analyzer_paths
        ):
            message = (
                "Configured repository source scope requires Git tracked paths; "
                "canonical filesystem fallback cannot safely apply it."
            )
            raise RuntimeError(message) from exc

        return iter(sorted(_iter_canonical_files_from_filesystem(root)))


def iter_coverage_project_files(root: Path, patterns: Sequence[str]) -> Iterator[Path]:
    """Yield tracked files matching deterministic coverage-root patterns.

    Parameters
    ----------
    root : pathlib.Path
        Repository root to inspect.
    patterns : collections.abc.Sequence[str]
        Repository-relative root paths or glob patterns.

    Returns
    -------
    collections.abc.Iterator[pathlib.Path]
        Sorted matching tracked files, with filesystem fallback outside Git.

    Raises
    ------
    subprocess.CalledProcessError
        If Git fails for a reason other than the root not being a repository.
    RuntimeError
        If tracked-path scope opt-ins are configured but Git cannot provide
        the tracked-path inventory required to enforce them.
    """

    source_scope = load_effective_config(root=root).repository_scope
    try:
        result = subprocess.run(
            [GIT_EXE, "ls-files", "--cached", "-z"],
            cwd=root,
            capture_output=True,
            text=False,
            check=True,
        )
        tracked_paths = {
            item.decode("utf-8", errors="surrogateescape")
            for item in result.stdout.split(b"\0")
            if item
        }
        files: Iterator[Path] = iter(root / line for line in tracked_paths)
    except (subprocess.CalledProcessError, FileNotFoundError) as exc:
        if isinstance(exc, subprocess.CalledProcessError):
            raw_stderr = exc.stderr or b""
            stderr = (
                raw_stderr.decode("utf-8", errors="replace")
                if isinstance(raw_stderr, bytes)
                else raw_stderr
            ).lower()
            if "not a git repository" not in stderr:
                raise
        if (
            source_scope.include_tracked_paths
            or source_scope.include_tracked_file_symlinks
            or source_scope.include_all_tracked_analyzer_paths
        ):
            message = (
                "Configured repository source scope requires Git tracked paths; "
                "coverage filesystem fallback cannot safely apply it."
            )
            raise RuntimeError(message) from exc
        files = root.rglob("*")
        tracked_paths = set()
    matches: list[Path] = []
    for path in files:
        if not path.is_file() or is_scoped_source_excluded(
            path,
            root,
            include_tracked_paths=source_scope.include_tracked_paths,
            include_tracked_file_symlinks=(source_scope.include_tracked_file_symlinks),
            tracked_paths=tracked_paths,
        ):
            continue
        if not patterns:
            continue
        relative = path.relative_to(root).as_posix()
        if any(
            fnmatch.fnmatch(relative, pattern)
            or relative == pattern
            or relative.startswith(f"{pattern.rstrip('/')}/")
            for pattern in patterns
        ):
            matches.append(path)
    return iter(sorted(matches))
