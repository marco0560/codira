"""Identify the installed serving product without disclosing host paths.

Parameters
----------
None

Returns
-------
None
    Safe runtime receipts for discovery and offline image admission.
"""

from __future__ import annotations

import hashlib
from functools import lru_cache
from importlib import metadata
from importlib.util import find_spec
from pathlib import Path
from typing import Protocol

from codira.registry import (
    ANALYZER_ENTRY_POINT_GROUP,
    BACKEND_ENTRY_POINT_GROUP,
    DOCUMENTATION_AUDIT_ENTRY_POINT_GROUP,
    EMBEDDING_ENGINE_ENTRY_POINT_GROUP,
    SIMILARITY_INDEX_ENTRY_POINT_GROUP,
    VECTOR_STORE_ENTRY_POINT_GROUP,
)
from codira.version import package_version

_PLUGIN_ENTRY_POINT_GROUPS = (
    ANALYZER_ENTRY_POINT_GROUP,
    BACKEND_ENTRY_POINT_GROUP,
    EMBEDDING_ENGINE_ENTRY_POINT_GROUP,
    VECTOR_STORE_ENTRY_POINT_GROUP,
    SIMILARITY_INDEX_ENTRY_POINT_GROUP,
    DOCUMENTATION_AUDIT_ENTRY_POINT_GROUP,
)
_EXCLUDED_DIRECTORY_NAMES = {"__pycache__"}
_EXCLUDED_SUFFIXES = {".pyc", ".pyo"}


class _Digest(Protocol):
    """Minimal update interface shared by hashlib digest implementations.

    Parameters
    ----------
    None

    Returns
    -------
    None
        Defines the digest update protocol.
    """

    def update(self, data: bytes, /) -> None:
        """Add bytes to the digest.

        Parameters
        ----------
        data : bytes
            Next byte sequence to hash.

        Returns
        -------
        None
            The digest is updated in place.
        """


def _update_tree_digest(digest: _Digest, root: Path) -> None:
    """Add stable package-relative file names and bytes to a digest.

    Parameters
    ----------
    digest : hashlib._Hash
        Digest updated in deterministic path order.
    root : pathlib.Path
        One installed import root; only this package tree or module is included.

    Returns
    -------
    None
        Executable modules, native components and package resources are added.
    """
    if root.is_file():
        if root.suffix in _EXCLUDED_SUFFIXES:
            return
        digest.update(root.name.encode())
        digest.update(b"\0")
        digest.update(root.read_bytes())
        digest.update(b"\0")
        return
    for path in sorted(root.rglob("*")):
        if (
            not path.is_file()
            or any(
                part in _EXCLUDED_DIRECTORY_NAMES
                for part in path.relative_to(root).parts
            )
            or path.suffix in _EXCLUDED_SUFFIXES
        ):
            continue
        digest.update(path.relative_to(root).as_posix().encode())
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")


def _plugin_package_roots() -> dict[str, set[Path]]:
    """Resolve import roots for installed first-party plugin entry points.

    Parameters
    ----------
    None

    Returns
    -------
    dict[str, set[pathlib.Path]]
        Entry-point package roots grouped by installed distribution name.

    Raises
    ------
    RuntimeError
        A first-party plugin entry point cannot be resolved to installed source.
    """
    roots: dict[str, set[Path]] = {}
    for group in _PLUGIN_ENTRY_POINT_GROUPS:
        for entry_point in metadata.entry_points(group=group):
            distribution = entry_point.dist
            if distribution is None:
                continue
            name = str(distribution.metadata.get("Name", ""))
            if not name.lower().startswith("codira-"):
                continue
            module_name = entry_point.module.split(".", maxsplit=1)[0]
            spec = find_spec(module_name)
            if spec is None:
                raise RuntimeError from ModuleNotFoundError(module_name)
            locations = spec.submodule_search_locations
            module_roots = (
                {Path(location) for location in locations}
                if locations is not None
                else {Path(spec.origin)}
                if spec.origin is not None and Path(spec.origin).is_file()
                else set()
            )
            if not module_roots:
                raise RuntimeError from ModuleNotFoundError(module_name)
            roots.setdefault(name, set()).update(module_roots)
    return roots


def _installed_package_roots() -> dict[str, set[Path]]:
    """Find import roots for all installed first-party Codira distributions.

    Parameters
    ----------
    None

    Returns
    -------
    dict[str, set[pathlib.Path]]
        Importable package directories and single-module files, grouped by
        distribution name. Distributions without import metadata are retained
        through their version receipt but have no source fingerprint.
    """
    roots = _plugin_package_roots()
    for distribution in metadata.distributions():
        name = str(distribution.metadata.get("Name", ""))
        if not name.lower().startswith("codira-"):
            continue
        read_text = getattr(distribution, "read_text", None)
        if not callable(read_text):
            continue
        try:
            top_level = read_text("top_level.txt")
        except (OSError, UnicodeError):
            continue
        if not isinstance(top_level, str):
            continue
        for module_name in top_level.splitlines():
            module_name = module_name.strip()
            if not module_name.isidentifier():
                continue
            spec = find_spec(module_name)
            if spec is None:
                continue
            locations = spec.submodule_search_locations
            module_roots = (
                {Path(location) for location in locations if Path(location).is_dir()}
                if locations is not None
                else {Path(spec.origin)}
                if spec.origin is not None and Path(spec.origin).is_file()
                else set()
            )
            roots.setdefault(name, set()).update(module_roots)
    return roots


def _package_source_fingerprints() -> dict[str, str]:
    """Fingerprint code and resources in installed first-party Codira packages.

    Parameters
    ----------
    None

    Returns
    -------
    dict[str, str]
        Distribution names mapped to package-tree SHA-256 digests.

    Notes
    -----
    The boundary is each import root named by a registered plugin entry point.
    The digest covers all files beneath that package root except Python bytecode
    caches, so backends and package-local runtime resources participate too.
    """
    fingerprints: dict[str, str] = {}
    for name, roots in sorted(_installed_package_roots().items()):
        root_digests: list[bytes] = []
        for root in roots:
            root_digest = hashlib.sha256()
            _update_tree_digest(root_digest, root)
            root_digests.append(root_digest.digest())
        digest = hashlib.sha256()
        for root_digest_bytes in sorted(root_digests):
            digest.update(root_digest_bytes)
        fingerprints[name] = digest.hexdigest()
    return fingerprints


def _analyzer_source_fingerprints() -> dict[str, str]:
    """Retain the original analyzer-only source fingerprint contract.

    Parameters
    ----------
    None

    Returns
    -------
    dict[str, str]
        Installed first-party analyzer names mapped to Python source digests.
    """
    analyzer_sources: dict[str, str] = {}
    for distribution in metadata.distributions():
        name = str(distribution.metadata.get("Name", ""))
        if not name.startswith("codira-analyzer-"):
            continue
        spec = find_spec(name.replace("-", "_"))
        if spec is None or spec.origin is None:
            continue
        package_root = Path(spec.origin).parent
        source = hashlib.sha256()
        for path in sorted(package_root.rglob("*.py")):
            source.update(path.relative_to(package_root).as_posix().encode())
            source.update(path.read_bytes())
        analyzer_sources[name] = source.hexdigest()
    return dict(sorted(analyzer_sources.items()))


def runtime_identity_snapshot() -> dict[str, object]:
    """Compute a fresh fingerprint of installed core and first-party plugins.

    Parameters
    ----------
    None

    Returns
    -------
    dict[str, object]
        Package version, source digest and installed first-party plugin versions
        and source fingerprints. The result is not cached.
    """
    root = Path(__file__).parent
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*.py")):
        digest.update(path.relative_to(root).as_posix().encode())
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    packages = {
        str(dist.metadata["Name"]): dist.version
        for dist in metadata.distributions()
        if str(dist.metadata.get("Name", "")).lower().startswith("codira-")
    }
    plugin_sources = _package_source_fingerprints()
    return {
        "version": package_version(),
        "source_sha256": digest.hexdigest(),
        "packages": dict(sorted(packages.items())),
        "analyzer_sources": _analyzer_source_fingerprints(),
        "plugin_sources": plugin_sources,
    }


@lru_cache(maxsize=1)
def runtime_identity() -> dict[str, object]:
    """Return the cached installed runtime identity for regular API calls.

    Parameters
    ----------
    None

    Returns
    -------
    dict[str, object]
        Cached package versions and source fingerprints. Benchmark code that
        must detect changes during a process should use
        :func:`runtime_identity_snapshot` instead.
    """
    return runtime_identity_snapshot()
