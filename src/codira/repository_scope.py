"""Repository-wide source scope policy helpers.

Responsibilities
----------------
- Define repository trees that should not participate in normal Codira
  source discovery, indexing, retrieval, or audit workflows.
- Provide small deterministic predicates shared by scanner and backend audit
  policy code.

Design principles
-----------------
Repository-scope exclusions are structural project policy, not user runtime
configuration. Future configuration work may extend this baseline, but the
default policy must remain centralized.

Architectural role
------------------
This module belongs to the repository traversal policy layer shared by
scanner, indexing, and audit components.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

from codira.config_models import RepositoryScopeConfig

GIT_EXE = shutil.which("git") or "git"

if TYPE_CHECKING:
    from collections.abc import Sequence, Set

DEFAULT_EXCLUDED_TREE_NAMES: frozenset[str] = frozenset(
    {
        ".codira",
        ".git",
        ".mypy_cache",
        ".pytest_cache",
        ".venv",
        "__pycache__",
        "build",
        "dist",
        "fixtures",
    }
)


def _relative_parts(path: Path, root: Path) -> tuple[str, ...]:
    """
    Return path parts relative to a repository root when possible.

    Parameters
    ----------
    path : pathlib.Path
        Candidate path.
    root : pathlib.Path
        Repository root.

    Returns
    -------
    tuple[str, ...]
        Relative path parts when ``path`` is below ``root``; otherwise the
        original path parts.
    """
    try:
        return path.resolve().relative_to(root.resolve()).parts
    except ValueError:
        return path.parts


def _resolves_within_root(path: Path, root: Path) -> bool:
    """
    Return whether a path resolves inside the repository root.

    Parameters
    ----------
    path : pathlib.Path
        Candidate path to resolve, which can be a not-yet-created watcher
        event path.
    root : pathlib.Path
        Repository root that bounds accepted source paths.

    Returns
    -------
    bool
        ``True`` when ``path`` resolves to a location inside ``root``.
    """
    try:
        path.resolve().relative_to(root.resolve())
    except (OSError, RuntimeError, ValueError):
        return False
    return True


def path_has_excluded_tree_name(path: Path) -> bool:
    """
    Return whether a path contains a default excluded tree name.

    Parameters
    ----------
    path : pathlib.Path
        Candidate path.

    Returns
    -------
    bool
        ``True`` when any path component is a repository-scope excluded tree.
    """
    return any(part in DEFAULT_EXCLUDED_TREE_NAMES for part in path.parts)


def _has_symlinked_component(path: Path, root: Path, *, include_leaf: bool) -> bool:
    """
    Check for symlinks between a logical repository path and its root.

    Parameters
    ----------
    path : pathlib.Path
        Logical candidate path below ``root``.
    root : pathlib.Path
        Repository root used to walk candidate path components.
    include_leaf : bool
        Whether to inspect the candidate path itself as well as its parents.

    Returns
    -------
    bool
        ``True`` when an inspected component is a symbolic link or ``path``
        is outside ``root``.
    """
    try:
        parts = path.relative_to(root).parts
    except ValueError:
        return True
    component_count = len(parts) if include_leaf else max(len(parts) - 1, 0)
    cursor = root
    for part in parts[:component_count]:
        cursor /= part
        if cursor.is_symlink():
            return True
    return False


def discover_tracked_source_scope(
    root: Path,
    *,
    include_tracked_file_symlinks: bool = True,
    include_all_tracked_analyzer_paths: bool = False,
) -> RepositoryScopeConfig:
    """Build a minimal opt-in for tracked paths under source-like excluded trees.

    Parameters
    ----------
    root : pathlib.Path
        Git repository whose tracked paths define the source-scope prefixes.
    include_tracked_file_symlinks : bool, optional
        Whether supported in-root tracked file aliases should be eligible.
    include_all_tracked_analyzer_paths : bool, optional
        Whether all tracked paths should reach analyzer path checks.

    Returns
    -------
    codira.config_models.RepositoryScopeConfig
        Minimal literal prefixes under ``fixtures``, ``build``, or ``dist``.

    Raises
    ------
    subprocess.CalledProcessError
        If Git cannot enumerate tracked paths for the repository.

    Notes
    -----
    The returned config still relies on active analyzers to accept each path.
    Hard-excluded components are never included in the returned prefixes.
    """
    result = subprocess.run(
        [GIT_EXE, "ls-files", "--cached", "-z"],
        cwd=root,
        capture_output=True,
        check=True,
    )
    soft_excluded = {"fixtures", "build", "dist"}
    hard_excluded = DEFAULT_EXCLUDED_TREE_NAMES - soft_excluded
    prefixes: set[str] = set()
    tracked_paths = (
        item.decode("utf-8", errors="surrogateescape")
        for item in result.stdout.split(b"\0")
        if item
    )
    for relative in tracked_paths:
        parts = Path(relative).parts
        if hard_excluded.intersection(parts):
            continue
        for index, part in enumerate(parts):
            if part not in soft_excluded:
                continue
            prefix = Path(*parts[: index + 1]).as_posix()
            if any(
                prefix == existing or prefix.startswith(f"{existing}/")
                for existing in prefixes
            ):
                continue
            prefixes = {
                existing
                for existing in prefixes
                if not existing.startswith(f"{prefix}/")
            }
            prefixes.add(prefix)
    return RepositoryScopeConfig(
        include_tracked_paths=tuple(sorted(prefixes)),
        include_tracked_file_symlinks=include_tracked_file_symlinks,
        include_all_tracked_analyzer_paths=include_all_tracked_analyzer_paths,
    )


def is_repository_scope_excluded(path: Path, root: Path) -> bool:
    """
    Return whether a path is excluded by repository-scope policy.

    Parameters
    ----------
    path : pathlib.Path
        Candidate path.
    root : pathlib.Path
        Repository root used to evaluate relative path components.

    Returns
    -------
    bool
        ``True`` when the path is a symlink, escapes the repository root, or
        is inside a default excluded repository tree.
    """
    if path.is_symlink() or not _resolves_within_root(path, root):
        return True
    return any(
        part in DEFAULT_EXCLUDED_TREE_NAMES for part in _relative_parts(path, root)
    )


def _is_soft_excluded_path_allowed(
    parts: tuple[str, ...], include_tracked_paths: Sequence[str]
) -> bool:
    """
    Check whether a soft-excluded path has a matching opt-in prefix.

    Parameters
    ----------
    parts : tuple[str, ...]
        Repository-relative path components.
    include_tracked_paths : collections.abc.Sequence[str]
        Literal repository-relative prefixes allowed by source-scope config.

    Returns
    -------
    bool
        ``True`` when the path is outside soft-excluded trees or is covered by
        one of the configured prefixes.
    """
    if not {"fixtures", "build", "dist"}.intersection(parts):
        return True
    relative = "/".join(parts)
    return any(
        relative == prefix or relative.startswith(f"{prefix.rstrip('/')}/")
        for prefix in include_tracked_paths
    )


def _tracked_file_symlink_target_parts(
    path: Path,
    root: Path,
    *,
    include_tracked_paths: Sequence[str],
    tracked_paths: Set[str] | None,
) -> tuple[str, ...] | None:
    """
    Return path parts for a safe tracked symlink target.

    Parameters
    ----------
    path : pathlib.Path
        Tracked alias path in the repository.
    root : pathlib.Path
        Repository root that bounds the alias and its target.
    include_tracked_paths : collections.abc.Sequence[str]
        Literal prefixes that may opt soft-excluded trees into source scope.
    tracked_paths : collections.abc.Set[str] or None
        Tracked repository-relative paths used to validate both alias and
        target.

    Returns
    -------
    tuple[str, ...] or None
        Target path components when the alias and target are safe and tracked;
        otherwise ``None``.
    """
    if tracked_paths is None:
        return None
    try:
        root_path = root.resolve()
        alias_parts = path.relative_to(root).parts
        alias_path = root_path.joinpath(*alias_parts)
        alias_relative = "/".join(alias_parts)
        if alias_relative not in tracked_paths:
            return None
        current_link = alias_path
        seen_links: set[Path] = set()
        while True:
            if current_link in seen_links:
                return None
            seen_links.add(current_link)
            link_target = current_link.readlink()
            candidate = (
                link_target
                if link_target.is_absolute()
                else current_link.parent / link_target
            )
            candidate = Path(os.path.normpath(str(candidate)))
            candidate_relative = candidate.relative_to(root_path)
            candidate_parts = candidate_relative.parts
            hard_excluded = DEFAULT_EXCLUDED_TREE_NAMES - {
                "fixtures",
                "build",
                "dist",
            }
            if (
                hard_excluded.intersection(candidate_parts)
                or not _is_soft_excluded_path_allowed(
                    candidate_parts, include_tracked_paths
                )
                or _has_symlinked_component(candidate, root_path, include_leaf=False)
            ):
                return None
            candidate_relative_text = candidate_relative.as_posix()
            if candidate_relative_text not in tracked_paths:
                return None
            if candidate.is_symlink():
                current_link = candidate
                continue
            target = candidate.resolve(strict=True)
            target_parts = target.relative_to(root_path).parts
            break
    except (OSError, RuntimeError, ValueError):
        return None
    if not target.is_file() or _has_symlinked_component(
        target, root_path, include_leaf=False
    ):
        return None
    try:
        target_relative = "/".join(target_parts)
        alias_parts = alias_path.relative_to(root_path).parts
    except ValueError:
        return None
    hard_excluded = DEFAULT_EXCLUDED_TREE_NAMES - {"fixtures", "build", "dist"}
    if (
        target_relative not in tracked_paths
        or hard_excluded.intersection(alias_parts)
        or hard_excluded.intersection(target_parts)
        or not _is_soft_excluded_path_allowed(alias_parts, include_tracked_paths)
        or not _is_soft_excluded_path_allowed(target_parts, include_tracked_paths)
    ):
        return None
    return target_parts


def is_scoped_source_excluded(
    path: Path,
    root: Path,
    *,
    include_tracked_paths: Sequence[str] = (),
    include_tracked_file_symlinks: bool = False,
    tracked_paths: Set[str] | None = None,
) -> bool:
    """Check normal exclusions with a narrow tracked-source opt-in.

    Parameters
    ----------
    path : pathlib.Path
        Tracked source candidate, kept as its logical repository path.
    root : pathlib.Path
        Repository root that bounds accepted paths.
    include_tracked_paths : collections.abc.Sequence[str], optional
        Literal repository-relative directory prefixes allowed to override the
        default ``fixtures``, ``build``, and ``dist`` exclusions.
    include_tracked_file_symlinks : bool, optional
        Whether an in-root tracked file symlink may be considered.
    tracked_paths : collections.abc.Set[str] | None, optional
        Tracked repository-relative paths, required when symlinks are allowed.

    Returns
    -------
    bool
        ``True`` when a hard exclusion, unsafe symlink, or unlisted excluded
        source path should be skipped.
    """
    try:
        logical_parts = path.relative_to(root).parts
    except ValueError:
        return True
    if not _resolves_within_root(path, root):
        return True
    if _has_symlinked_component(path, root, include_leaf=not path.is_symlink()):
        return True
    target_parts = logical_parts
    if path.is_symlink():
        if not include_tracked_file_symlinks:
            return True
        symlink_target_parts = _tracked_file_symlink_target_parts(
            path,
            root,
            include_tracked_paths=include_tracked_paths,
            tracked_paths=tracked_paths,
        )
        if symlink_target_parts is None:
            return True
        target_parts = symlink_target_parts

    hard_excluded = DEFAULT_EXCLUDED_TREE_NAMES - {"fixtures", "build", "dist"}
    if hard_excluded.intersection(logical_parts) or hard_excluded.intersection(
        target_parts
    ):
        return True
    return not _is_soft_excluded_path_allowed(
        logical_parts, include_tracked_paths
    ) or not _is_soft_excluded_path_allowed(target_parts, include_tracked_paths)
