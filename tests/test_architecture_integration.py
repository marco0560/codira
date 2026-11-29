"""Integration characterization for persisted architecture-report inputs."""

from __future__ import annotations

import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from codira.architecture import build_architecture_model_from_index
from codira.indexer import index_repo


def test_architecture_index_fixture_retains_supported_json_documents(
    tmp_path: Path,
) -> None:
    """Characterize report inventory for all supported JSON families.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary repository root containing JSON-family fixtures.

    Returns
    -------
    None
        The test asserts persisted facts survive into architecture inventory.
    """
    schema = tmp_path / "schema"
    schema.mkdir()
    (schema / "item.schema.json").write_text(
        '{"$schema":"https://json-schema.org/draft/2020-12/schema","properties":{"name":{"type":"string"}}}',
        encoding="utf-8",
    )
    (tmp_path / "package.json").write_text(
        '{"name":"fixture","version":"1.0.0","scripts":{"test":"pytest"}}',
        encoding="utf-8",
    )
    (tmp_path / ".releaserc.json").write_text(
        '{"branches":["main"],"plugins":["@semantic-release/commit-analyzer"]}',
        encoding="utf-8",
    )
    config = tmp_path / "config"
    config.mkdir()
    (config / "project-manifest.json").write_text(
        '{"services":{"web":{"path":"src/web"}},"deployments":[],"homepage":"https://example.invalid"}',
        encoding="utf-8",
    )
    (tmp_path / "manifest.json").write_text('{"task":"build"}', encoding="utf-8")

    index_repo(tmp_path)
    model = build_architecture_model_from_index(tmp_path)
    facts_by_module = {
        module.name: {fact.kind for fact in module.facts} for module in model.modules
    }

    assert "json_schema_property" in facts_by_module["schema.item_schema"]
    assert "json_manifest_ecosystem" in facts_by_module["package"]
    assert "json_release_plugin" in facts_by_module["releaserc"]
    assert "json_manifest_top_level_key" in facts_by_module["config.project_manifest"]
    assert "manifest" in facts_by_module


def test_architecture_model_from_index_supports_duckdb(tmp_path: Path) -> None:
    """Exercise architecture extraction through the DuckDB backend contract.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary DuckDB-configured repository root.

    Returns
    -------
    None
        The test asserts persisted imports survive backend-neutral extraction.
    """
    pytest.importorskip("duckdb")
    config = tmp_path / ".codira"
    config.mkdir()
    (config / "config.toml").write_text(
        '[backend]\nname = "duckdb"\n\n[embeddings]\nenabled = false\n',
        encoding="utf-8",
    )
    source = tmp_path / "src"
    source.mkdir()
    (source / "target.py").write_text(
        'def value() -> int:\n    """Return a fixed value."""\n    return 1\n',
        encoding="utf-8",
    )
    (source / "caller.py").write_text(
        'from target import value\n\ndef run() -> int:\n    """Call the target."""\n    return value()\n',
        encoding="utf-8",
    )

    index_repo(tmp_path)
    model = build_architecture_model_from_index(tmp_path)

    assert ("caller", "target", "import") in {
        (edge.source, edge.destination, edge.kind) for edge in model.dependencies
    }


@pytest.mark.parametrize("backend", ["sqlite", "duckdb"])
def test_index_preserves_tracked_file_alias_identity(
    tmp_path: Path,
    backend: str,
) -> None:
    """Persist symlink aliases and targets as distinct files and symbols.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary Git repository containing Python and C++ sources.
    backend : str
        Structural backend used for persistence.

    Returns
    -------
    None
        The assertions verify alias paths and their symbol identities persist.
    """
    if backend == "duckdb":
        pytest.importorskip("duckdb")
    config = tmp_path / ".codira"
    config.mkdir()
    (config / "config.toml").write_text(
        f'[backend]\nname = "{backend}"\n\n'
        "[embeddings]\nenabled = false\n\n"
        "[repository_scope]\ninclude_tracked_file_symlinks = true\n"
        "include_all_tracked_analyzer_paths = true\n",
        encoding="utf-8",
    )
    source = tmp_path / "src"
    source.mkdir()
    (source / "python_target.py").write_text(
        'def python_target():\n    """Return a Python value."""\n    return 1\n',
        encoding="utf-8",
    )
    (source / "cpp_target.cpp").write_text(
        "int cpp_target() { return 1; }\n",
        encoding="utf-8",
    )
    (source / "python_entry").write_text(
        "#!/usr/bin/env python3\ndef python_entry():\n    return 1\n",
        encoding="utf-8",
    )
    (source / "shell_entry").write_text(
        "#!/usr/bin/env bash\nshell_entry() { echo ok; }\n",
        encoding="utf-8",
    )
    (source / "node_entry").write_text(
        "#!/usr/bin/env node\nfunction node_entry() { return 1; }\n",
        encoding="utf-8",
    )
    (source / "malformed_entry").write_text(
        '#!/usr/bin/env -S "python3\nprint(1)\n',
        encoding="utf-8",
    )
    (source / "python_alias.py").symlink_to("python_target.py")
    (source / "python_chain.py").symlink_to("python_alias.py")
    (source / "cpp_alias.cpp").symlink_to("cpp_target.cpp")
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "add", "-f", "."], cwd=tmp_path, check=True)

    subprocess.run(
        [
            sys.executable,
            "-c",
            "from pathlib import Path; import sys; from codira.indexer import "
            "index_repo; report = index_repo(Path(sys.argv[1]), full=True); "
            "assert (report.indexed, report.failed) == (8, 0)",
            str(tmp_path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    db_path = config / ("index.db" if backend == "sqlite" else "index.duckdb")
    query = (
        "SELECT files.path, functions.name, functions.id, functions.module_id "
        "FROM files JOIN modules ON modules.file_id = files.id "
        "JOIN functions ON functions.module_id = modules.id ORDER BY files.path"
    )
    if backend == "sqlite":
        connection = sqlite3.connect(db_path)
        try:
            rows = connection.execute(query).fetchall()
        finally:
            connection.close()
    else:
        import duckdb

        duckdb_connection = duckdb.connect(str(db_path), read_only=True)
        try:
            rows = duckdb_connection.execute(query).fetchall()
        finally:
            duckdb_connection.close()
    path_names = {Path(row[0]).name: row[1:] for row in rows}
    assert set(path_names) == {
        "python_target.py",
        "python_alias.py",
        "python_chain.py",
        "cpp_target.cpp",
        "cpp_alias.cpp",
        "python_entry",
        "shell_entry",
        "node_entry",
    }
    assert {path_names[name][0] for name in path_names} == {
        "python_target",
        "cpp_target",
        "python_entry",
        "shell_entry",
        "node_entry",
    }
    assert len({path_names[name][1] for name in path_names}) == 8
    assert len({path_names[name][2] for name in path_names}) == 8
