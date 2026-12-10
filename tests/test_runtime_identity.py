"""Runtime source identity regressions for installed first-party plugins."""

from __future__ import annotations

from importlib import metadata as importlib_metadata
from types import SimpleNamespace
from typing import TYPE_CHECKING, cast

import codira.runtime_identity as runtime_identity_module
from codira.registry import BACKEND_ENTRY_POINT_GROUP

if TYPE_CHECKING:
    from pathlib import Path

    import pytest


def test_runtime_identity_refreshes_plugin_sources_and_resources(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Detect backend and resource changes without hashing interpreter caches.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Isolated import roots for two simulated installed plugin distributions.
    monkeypatch : pytest.MonkeyPatch
        Supplies deterministic installed distributions and entry points.

    Returns
    -------
    None
        Each snapshot reflects current plugin package contents.
    """
    analyzer_root = tmp_path / "analyzer"
    backend_root = tmp_path / "backend"
    helper_root = tmp_path / "helper"
    for root in (analyzer_root, backend_root, helper_root):
        root.mkdir()
        (root / "__init__.py").write_text("PLUGIN = 'initial'\n")
    resources = backend_root / "resources"
    resources.mkdir()
    resource = resources / "schema.json"
    resource.write_text('{"version": 1}\n')
    helper_resource = helper_root / "catalog.json"
    helper_resource.write_text('{"version": 1}\n')

    analyzer_dist = SimpleNamespace(
        metadata={"Name": "codira-analyzer-fixture"}, version="1.0"
    )
    backend_dist = SimpleNamespace(
        metadata={"Name": "codira-backend-fixture"}, version="1.0"
    )
    helper_dist = SimpleNamespace(
        metadata={"Name": "codira-helper-fixture"},
        version="1.0",
        read_text=lambda name: "fixture_helper\n" if name == "top_level.txt" else None,
    )
    metadata_only_dist = SimpleNamespace(
        metadata={"Name": "codira-metadata-only-fixture"},
        version="1.0",
        read_text=lambda _name: None,
    )
    entry_points = {
        "codira.analyzers": [
            SimpleNamespace(dist=analyzer_dist, module="fixture_analyzer")
        ],
        "codira.backends": [
            SimpleNamespace(dist=backend_dist, module="fixture_backend")
        ],
    }
    roots: dict[str, Path] = {
        "fixture_analyzer": analyzer_root,
        "codira_analyzer_fixture": analyzer_root,
        "fixture_backend": backend_root,
        "fixture_helper": helper_root,
    }
    monkeypatch.setattr(
        importlib_metadata,
        "entry_points",
        lambda *, group: entry_points.get(group, ()),
    )
    monkeypatch.setattr(
        importlib_metadata,
        "distributions",
        lambda: (analyzer_dist, backend_dist, helper_dist, metadata_only_dist),
    )
    monkeypatch.setattr(
        runtime_identity_module,
        "find_spec",
        lambda module: SimpleNamespace(
            submodule_search_locations=[str(roots[module])],
            origin=str(roots[module] / "__init__.py"),
        ),
    )
    monkeypatch.setattr(runtime_identity_module, "package_version", lambda: "1.0")

    original = runtime_identity_module.runtime_identity_snapshot()
    original_sources = cast("dict[str, str]", original["plugin_sources"])
    original_analyzers = cast("dict[str, str]", original["analyzer_sources"])
    assert set(original_sources) == {
        "codira-analyzer-fixture",
        "codira-backend-fixture",
        "codira-helper-fixture",
    }
    assert set(original_analyzers) == {"codira-analyzer-fixture"}
    assert (
        cast("dict[str, str]", original["packages"])["codira-metadata-only-fixture"]
        == "1.0"
    )

    (backend_root / "__init__.py").write_text("PLUGIN = 'changed'\n")
    changed_source = runtime_identity_module.runtime_identity_snapshot()
    changed_sources = cast("dict[str, str]", changed_source["plugin_sources"])
    assert (
        changed_sources["codira-backend-fixture"]
        != original_sources["codira-backend-fixture"]
    )
    assert (
        changed_sources["codira-analyzer-fixture"]
        == original_sources["codira-analyzer-fixture"]
    )
    assert (
        changed_sources["codira-helper-fixture"]
        == original_sources["codira-helper-fixture"]
    )
    assert changed_source["analyzer_sources"] == original_analyzers

    cache = backend_root / "__pycache__"
    cache.mkdir()
    (cache / "ignored.pyc").write_bytes(b"bytecode cache")
    unchanged_cache = runtime_identity_module.runtime_identity_snapshot()
    assert cast("dict[str, str]", unchanged_cache["plugin_sources"]) == changed_sources

    resource.write_text('{"version": 2}\n')
    changed_resource = runtime_identity_module.runtime_identity_snapshot()
    changed_resources = cast("dict[str, str]", changed_resource["plugin_sources"])
    assert (
        changed_resources["codira-backend-fixture"]
        != changed_sources["codira-backend-fixture"]
    )

    helper_resource.write_text('{"version": 2}\n')
    changed_helper_resource = runtime_identity_module.runtime_identity_snapshot()
    assert (
        cast("dict[str, str]", changed_helper_resource["plugin_sources"])[
            "codira-helper-fixture"
        ]
        != changed_sources["codira-helper-fixture"]
    )


def test_runtime_identity_keeps_cached_api_contract(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Keep normal API callers on the original cached identity interface.

    Parameters
    ----------
    monkeypatch : pytest.MonkeyPatch
        Supplies a counter for explicit runtime snapshot requests.

    Returns
    -------
    None
        The public identity function computes one snapshot per process cache.
    """
    calls = 0

    def snapshot() -> dict[str, object]:
        """Count uncached snapshots made through the compatibility API.

        Parameters
        ----------
        None

        Returns
        -------
        dict[str, object]
            Stable test receipt.
        """
        nonlocal calls
        calls += 1
        return {"sequence": calls}

    runtime_identity_module.runtime_identity.cache_clear()
    monkeypatch.setattr(runtime_identity_module, "runtime_identity_snapshot", snapshot)
    try:
        assert runtime_identity_module.runtime_identity() == {"sequence": 1}
        assert runtime_identity_module.runtime_identity() == {"sequence": 1}
        assert calls == 1
    finally:
        runtime_identity_module.runtime_identity.cache_clear()


def test_runtime_identity_hashes_single_module_without_site_packages(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Fingerprint a declared module without walking its containing directory.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Simulated site-packages directory with one module and an unrelated file.
    monkeypatch : pytest.MonkeyPatch
        Supplies one metadata-only entry-point distribution and import spec.

    Returns
    -------
    None
        Only the importable module contents affect its source fingerprint.
    """
    module = tmp_path / "codira_helper_fixture.py"
    module.write_text("VALUE = 'initial'\n")
    unrelated = tmp_path / "unrelated-package.py"
    unrelated.write_text("UNRELATED = True\n")
    distribution = SimpleNamespace(
        metadata={"Name": "codira-single-module-fixture"},
        version="1.0",
        read_text=lambda name: (
            "codira_helper_fixture\n" if name == "top_level.txt" else None
        ),
    )
    entry_point = SimpleNamespace(dist=distribution, module="codira_helper_fixture")
    monkeypatch.setattr(
        importlib_metadata,
        "entry_points",
        lambda *, group: (entry_point,) if group == BACKEND_ENTRY_POINT_GROUP else (),
    )
    monkeypatch.setattr(importlib_metadata, "distributions", lambda: (distribution,))
    monkeypatch.setattr(
        runtime_identity_module,
        "find_spec",
        lambda _name: SimpleNamespace(
            submodule_search_locations=None, origin=str(module)
        ),
    )
    monkeypatch.setattr(runtime_identity_module, "package_version", lambda: "1.0")

    original = runtime_identity_module.runtime_identity_snapshot()
    original_sources = cast("dict[str, str]", original["plugin_sources"])
    assert set(original_sources) == {"codira-single-module-fixture"}

    unrelated.write_text("UNRELATED = False\n")
    unchanged = runtime_identity_module.runtime_identity_snapshot()
    assert cast("dict[str, str]", unchanged["plugin_sources"]) == original_sources

    module.write_text("VALUE = 'changed'\n")
    changed = runtime_identity_module.runtime_identity_snapshot()
    assert (
        cast("dict[str, str]", changed["plugin_sources"])[
            "codira-single-module-fixture"
        ]
        != original_sources["codira-single-module-fixture"]
    )
