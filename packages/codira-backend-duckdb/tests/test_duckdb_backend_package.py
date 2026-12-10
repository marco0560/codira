"""Package-local tests for the first-party DuckDB backend distribution."""

from __future__ import annotations

import json
import hashlib
import sys
import tomllib
from pathlib import Path
from typing import TYPE_CHECKING, cast

from test_duckdb_backend_helpers import (
    _DuckDBDriverError,
    _FakeAnalyzer,
    _FakeDuckDBConnection,
    _FakeDuckDBModule,
    _InventoryConnection,
    _RejectingExecutemanyDuckDBConnection,
)

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from codira.contracts import (
    BackendRelationQueryRequest,
    BackendError,
    BackendPersistAnalysisRequest,
    BackendResolveDocumentationScoresRequest,
    BackendResolveEmbeddingScoresRequest,
    BackendRuntimeInventoryRequest,
    PendingEmbeddingRow,
    EmbeddingEngineSpec,
    PreparedVectorRow,
    VectorSetIdentity,
    VectorSnapshotRequest,
    SimilarityCandidate,
)
from codira.models import (
    AnalysisResult,
    CallSite,
    DocumentationArtifact,
    FileMetadataSnapshot,
    FunctionArtifact,
    ModuleArtifact,
)
from codira_backend_duckdb.schema import DDL, SCHEMA_VERSION
from codira.semantic.embeddings import EmbeddingBackendSpec
from codira.semantic.embeddings import serialize_vector
from codira_vector_store_sqlite import SQLiteVectorStore
from codira_backend_duckdb import (
    DuckDBConnection,
    DuckDBIndexBackend,
    _duckdb_db_path,
    _duckdb_schema_ddl,
    build_backend,
)
from codira_backend_duckdb import duckdb_graph_rebuild as duckdb_graph_rebuild_module
from codira_backend_duckdb.duckdb_support import DocumentationArtifactRow
from codira_backend_duckdb.duckdb_artifact_persistence import (
    DuckDBStructuralRowBuffers,
)
from codira_backend_duckdb.duckdb_support import _delete_pending_embedding_rows
from codira_backend_duckdb.duckdb_support import _flush_pending_embedding_rows
from codira_backend_duckdb.duckdb_support import _flush_structural_documentation_rows
from codira_backend_duckdb.duckdb_support import _store_pending_embedding_rows
from codira_backend_duckdb.duckdb_support import _flush_pending_relationship_rows
from codira_backend_duckdb.duckdb_reference_scan import (
    _flush_pending_reference_scan_rows,
)
from codira_backend_duckdb.profiling import (
    DuckDBProfileRecorder,
    classify_sql_statement,
    duckdb_profile_path,
)
from codira_backend_duckdb import duckdb_support as duckdb_support_module
from codira_backend_duckdb.duckdb_artifact_persistence import (
    CallRow,
    RefRow,
    _flush_call_record_rows,
    _flush_persisted_relationship_rows,
)

if TYPE_CHECKING:
    from codira_backend_duckdb.duckdb_support import _DuckDBPersistenceConnection
    from codira_backend_duckdb import _DuckDBRawConnection


_UNRESOLVED_CALL_RECORDS = (
    ("name", "", "PyLong_FromLong", 1, 4),
    ("name", "", "PyUnicode_AsUTF8AndSize", 2, 4),
    ("name", "", "system", 3, 4),
)


def test_duckdb_backend_package_declares_expected_entry_point() -> None:
    """
    Keep package metadata aligned to the backend entry-point contract.

    Parameters
    ----------
    None

    Returns
    -------
    None
        The test asserts the package advertises the expected backend factory.
    """
    pyproject_path = Path(__file__).resolve().parents[1] / "pyproject.toml"
    project = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))

    assert project["project"]["version"] == "2.0.14"
    assert project["project"]["dependencies"] == [
        "codira>=2.0.0,<3.0.0",
        "duckdb>=1.4,<2.0",
        "pyarrow>=18.0.0",
    ]
    assert project["project"]["entry-points"]["codira.backends"] == {
        "duckdb": "codira_backend_duckdb:build_backend"
    }


def test_duckdb_persists_written_source_for_symbol_suppressed_analysis(
    tmp_path: Path,
) -> None:
    """Persist exact source lines and neutral identifier lookup rows.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary repository root.

    Returns
    -------
    None
        Source evidence remains queryable and is removed with its file.
    """
    source = b"#if FLAG\n// cafe\xc3\xa9\nint value = call(value);\n#endif\n"
    path = tmp_path / "src" / "partial.c"
    backend = DuckDBIndexBackend()
    backend.initialize(tmp_path)
    backend.persist_analysis(
        BackendPersistAnalysisRequest(
            root=tmp_path,
            file_metadata=FileMetadataSnapshot(
                path=path,
                sha256=hashlib.sha256(source).hexdigest(),
                mtime=1.0,
                size=len(source),
                analyzer_name="c",
                analyzer_version="test",
            ),
            analysis=AnalysisResult(
                source_path=path,
                module=ModuleArtifact(
                    name="partial",
                    stable_id="c:module:partial",
                    docstring=None,
                    has_docstring=0,
                ),
                classes=(),
                functions=(),
                declarations=(),
                imports=(),
                index_symbols=False,
                written_source=source,
            ),
            embedding_backend=EmbeddingBackendSpec(name="test", version="1", dim=2),
        )
    )
    connection = backend.open_connection(tmp_path)
    try:
        assert connection.execute(
            "SELECT lineno, line_text FROM written_source_lines ORDER BY lineno"
        ).fetchall() == [
            (1, "#if FLAG"),
            (2, "// cafeé"),
            (3, "int value = call(value);"),
            (4, "#endif"),
        ]
        assert connection.execute(
            "SELECT l.lineno, l.line_text FROM written_source_tokens t "
            "JOIN written_source_lines l USING(file_id, lineno) "
            "WHERE t.identifier = 'value' ORDER BY l.lineno"
        ).fetchall() == [(3, "int value = call(value);")]
        assert connection.execute(
            "SELECT lineno FROM written_source_tokens WHERE identifier = 'cafeé'"
        ).fetchall() == [(2,)]
    finally:
        connection.close()
    backend.delete_paths(tmp_path, paths=[str(path)])
    connection = backend.open_connection(tmp_path)
    try:
        assert connection.execute(
            "SELECT COUNT(*) FROM written_source_lines"
        ).fetchone() == (0,)
        assert connection.execute(
            "SELECT COUNT(*) FROM written_source_tokens"
        ).fetchone() == (0,)
    finally:
        connection.close()


def test_duckdb_backend_package_builds_expected_backend() -> None:
    """
    Keep the package-local factory aligned to the published backend name.

    Parameters
    ----------
    None

    Returns
    -------
    None
        The test asserts the factory returns the expected backend type and name.
    """
    backend = build_backend()

    assert backend.__class__.__name__ == "DuckDBIndexBackend"
    assert backend.__class__.__module__ == "codira_backend_duckdb"
    assert backend.name == "duckdb"


def test_duckdb_structural_buffer_counts_written_source_rows() -> None:
    """Include source evidence in structural flush threshold accounting.

    Parameters
    ----------
    None

    Returns
    -------
    None
        Source lines and token rows contribute to the buffered row count.
    """
    buffers = DuckDBStructuralRowBuffers(
        written_source_lines=[(1, 1, "int value;"), (1, 2, "value = 1;")],
        written_source_tokens=[("int", 1, 1), ("value", 1, 1), ("value", 1, 2)],
    )

    assert buffers.row_count == 5


def test_duckdb_backend_exposes_configuration_schema() -> None:
    """
    Expose a strict first-party backend configuration schema.

    Parameters
    ----------
    None

    Returns
    -------
    None
        The test asserts DuckDB exposes its opt-in profiling switch.
    """

    schema = DuckDBIndexBackend().configuration_json_schema()
    properties = schema["properties"]
    assert isinstance(properties, dict)

    assert schema["additionalProperties"] is False
    assert sorted(properties) == [
        "enabled",
        "memory_limit",
        "profiling_enabled",
        "threads",
    ]
    assert properties["profiling_enabled"] == {
        "type": "boolean",
        "default": False,
        "description": (
            "Emit `.codira/duckdb-profile.json` with aggregate DuckDB "
            "write-path timings during index runs."
        ),
    }


def test_duckdb_backend_configures_profiling_flag() -> None:
    """
    Apply the opt-in DuckDB profiling plugin configuration.

    Parameters
    ----------
    None

    Returns
    -------
    None
        The test asserts profiling is disabled by default and enabled only by
        explicit plugin configuration.
    """
    backend = DuckDBIndexBackend()

    assert backend.profiling_enabled is False

    backend.configure({"profiling_enabled": True})

    assert backend.profiling_enabled is True


def test_duckdb_write_session_emits_profile_only_when_enabled(tmp_path: Path) -> None:
    """
    Emit DuckDB write-session profiling only when explicitly configured.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary repository root.

    Returns
    -------
    None
        The test asserts default DuckDB sessions stay silent and enabled
        sessions write a profile with expected lifecycle spans.
    """
    pytest.importorskip("duckdb")

    disabled_root = tmp_path / "disabled"
    disabled_backend = DuckDBIndexBackend()
    disabled_session = disabled_backend.begin_index_session(disabled_root)
    try:
        disabled_session.prepare(full=True, indexed_paths=(), deleted_paths=())
        disabled_session.commit()
    finally:
        disabled_session.close()

    assert not (disabled_root / ".codira" / "duckdb-profile.json").exists()

    enabled_root = tmp_path / "enabled"
    enabled_backend = DuckDBIndexBackend()
    enabled_backend.configure({"profiling_enabled": True})
    enabled_session = enabled_backend.begin_index_session(enabled_root)
    try:
        enabled_session.prepare(full=True, indexed_paths=(), deleted_paths=())
        enabled_session.commit()
    finally:
        enabled_session.close()

    profile_path = enabled_root / ".codira" / "duckdb-profile.json"
    payload = json.loads(profile_path.read_text(encoding="utf-8"))
    span_names = {str(span["name"]) for span in payload["spans"]}

    assert payload["schema_version"] == "1"
    assert payload["backend"] == {
        "name": "duckdb",
        "version": str(SCHEMA_VERSION),
    }
    assert {
        "prepare.drop_schema_indexes",
        "prepare.recreate_index_tables",
        "session.commit_transaction",
    } <= span_names


def test_duckdb_profile_recorder_writes_stable_json(tmp_path: Path) -> None:
    """
    Write the opt-in DuckDB profile JSON payload.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary repository state directory.

    Returns
    -------
    None
        The test asserts disabled recorders are silent and enabled recorders
        emit the stable aggregate schema.
    """
    disabled = DuckDBProfileRecorder(enabled=False)
    disabled.record("ignored", seconds=1.0, rows=1)
    disabled.write(
        duckdb_profile_path(tmp_path),
        backend_name="duckdb",
        backend_version="1",
    )

    assert not duckdb_profile_path(tmp_path).exists()

    enabled = DuckDBProfileRecorder(enabled=True)
    enabled.record("sql.select", seconds=0.25, rows=2)
    enabled.record("sql.select", seconds=0.75, rows=3)
    enabled.write(
        duckdb_profile_path(tmp_path),
        backend_name="duckdb",
        backend_version="1",
    )

    payload = json.loads(duckdb_profile_path(tmp_path).read_text(encoding="utf-8"))
    assert payload == {
        "backend": {"name": "duckdb", "version": "1"},
        "schema_version": "1",
        "spans": [
            {
                "calls": 2,
                "name": "sql.select",
                "payload_bytes_total": 0,
                "rows_total": 5,
                "seconds_avg": 0.5,
                "seconds_max": 0.75,
                "seconds_total": 1.0,
            }
        ],
    }


def test_duckdb_connection_records_profiled_sql() -> None:
    """
    Profile SQL execution through the DuckDB connection wrapper.

    Parameters
    ----------
    None

    Returns
    -------
    None
        The test asserts the wrapper records aggregate SQL labels without
        changing cursor behavior.
    """
    raw = _FakeDuckDBConnection()
    conn = DuckDBConnection(cast("_DuckDBRawConnection", raw))
    profiler = DuckDBProfileRecorder(enabled=True)
    conn.set_profile_recorder(profiler)

    cursor = conn.execute("SELECT 1")
    conn.executemany("INSERT INTO files VALUES (?)", [(1,), (2,)])

    assert cursor.fetchall() == []
    assert raw.executed[0][0] == "SELECT 1"
    assert profiler.spans["sql.select"].calls == 1
    assert profiler.spans["sql.executemany"].rows_total == 2


def test_duckdb_sql_classifier_names_hotspot_tables() -> None:
    """
    Keep DuckDB SQL profile labels compact and stable.

    Parameters
    ----------
    None

    Returns
    -------
    None
        The test asserts representative write-path SQL maps to useful labels.
    """
    assert classify_sql_statement("SELECT * FROM files") == "sql.select"
    assert (
        classify_sql_statement("INSERT INTO call_records(file_id) SELECT 1")
        == "sql.insert.call_records"
    )
    assert classify_sql_statement("SELECT * FROM read_csv(?)") == "sql.read_csv"


def test_duckdb_backend_disables_python_replacements(tmp_path: Path) -> None:
    """
    Disable DuckDB Python replacement scans on backend-owned connections.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary repository root.

    Returns
    -------
    None
        The test asserts bootstrap and normal backend connections avoid Python
        frame scans for replacement values.
    """
    backend = DuckDBIndexBackend()
    backend.initialize(tmp_path)
    conn = backend.open_connection(tmp_path)
    try:
        row = conn.execute(
            """
            SELECT value
            FROM duckdb_settings()
            WHERE name = 'python_enable_replacements'
            """
        ).fetchone()
    finally:
        backend.close_connection(conn)

    assert row == ("false",)


def test_duckdb_schema_ddl_declares_sequences_and_defaults() -> None:
    """
    Keep the DuckDB schema bootstrap aligned to sequence-backed identifiers.

    Parameters
    ----------
    None

    Returns
    -------
    None
        The test asserts rewritten DDL creates sequences and uses `nextval`.
    """
    statements = _duckdb_schema_ddl()

    assert any(
        "CREATE SEQUENCE IF NOT EXISTS files_id_seq" in stmt for stmt in statements
    )
    assert any("DEFAULT nextval('files_id_seq')" in stmt for stmt in statements)
    assert any("DEFAULT nextval('symbol_index_id_seq')" in stmt for stmt in statements)


def test_duckdb_schema_ddl_declares_symbol_detail_indexes() -> None:
    """
    Keep DuckDB exact-symbol enrichment lookups backed by supporting indexes.

    Parameters
    ----------
    None

    Returns
    -------
    None
        The test asserts DuckDB schema DDL includes indexes for module and
        function lookups used while rendering ``sym --json`` details.
    """
    statements = _duckdb_schema_ddl()

    assert any(
        "CREATE INDEX IF NOT EXISTS idx_duckdb_modules_file_name" in stmt
        and "ON modules(file_id, name)" in stmt
        for stmt in statements
    )
    assert any(
        "CREATE INDEX IF NOT EXISTS idx_duckdb_functions_symbol_detail" in stmt
        and "ON functions(name, lineno, is_method, module_id)" in stmt
        for stmt in statements
    )


def test_duckdb_schema_ddl_keeps_unresolved_edge_targets_nullable() -> None:
    """
    Keep unresolved graph edge targets nullable in DuckDB schema rewrites.

    Parameters
    ----------
    None

    Returns
    -------
    None
        The test asserts DuckDB-specific edge tables avoid composite primary
        keys that would force nullable target columns to become ``NOT NULL``.
    """
    statements = _duckdb_schema_ddl()
    call_edges_statement = next(
        stmt for stmt in statements if "CREATE TABLE IF NOT EXISTS call_edges" in stmt
    )
    callable_refs_statement = next(
        stmt
        for stmt in statements
        if "CREATE TABLE IF NOT EXISTS callable_refs" in stmt
    )

    assert "PRIMARY KEY" not in call_edges_statement
    assert "callee_module TEXT" in call_edges_statement
    assert "callee_name TEXT" in call_edges_statement
    assert "unresolved_identity TEXT NOT NULL DEFAULT ''" in call_edges_statement
    assert "PRIMARY KEY" not in callable_refs_statement
    assert "target_module TEXT" in callable_refs_statement
    assert "target_name TEXT" in callable_refs_statement
    assert "unresolved_identity TEXT NOT NULL DEFAULT ''" in callable_refs_statement


def test_duckdb_backend_initialize_bootstraps_schema_and_metadata(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """
    Keep DuckDB initialization local to the package without requiring DuckDB.

    Parameters
    ----------
    monkeypatch : pytest.MonkeyPatch
        Fixture used to replace the optional DuckDB import with a fake module.
    tmp_path : pathlib.Path
        Temporary repository root.

    Returns
    -------
    None
        The test asserts initialization opens the DuckDB path, executes schema
        DDL, commits, closes, and writes metadata.
    """
    fake_module = _FakeDuckDBModule()
    monkeypatch.setattr("codira_backend_duckdb._duckdb_module", lambda: fake_module)

    backend = DuckDBIndexBackend()
    backend.initialize(tmp_path)

    assert fake_module.paths == [str(_duckdb_db_path(tmp_path))]
    assert fake_module.connections[0].committed is True
    assert fake_module.connections[0].closed is True
    assert any(
        "CREATE SEQUENCE IF NOT EXISTS files_id_seq" in query
        for query, _parameters in fake_module.connections[0].executed
    )
    metadata = (tmp_path / ".codira" / "metadata.json").read_text(encoding="utf-8")
    assert f'"schema_version": "{SCHEMA_VERSION}"' in metadata


def test_duckdb_backend_open_connection_initializes_missing_database(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """
    Keep `open_connection()` responsible for initializing a missing database.

    Parameters
    ----------
    monkeypatch : pytest.MonkeyPatch
        Fixture used to replace the initializer and optional dependency import.
    tmp_path : pathlib.Path
        Temporary repository root.

    Returns
    -------
    None
        The test asserts missing storage triggers initialization before the
        connection wrapper is returned.
    """
    fake_module = _FakeDuckDBModule()
    calls: list[Path] = []

    def fake_initialize(self: DuckDBIndexBackend, root: Path) -> None:
        del self
        calls.append(root)

    monkeypatch.setattr("codira_backend_duckdb._duckdb_module", lambda: fake_module)
    monkeypatch.setattr(DuckDBIndexBackend, "initialize", fake_initialize)

    backend = DuckDBIndexBackend()
    connection = backend.open_connection(tmp_path)

    assert calls == [tmp_path]
    assert fake_module.paths == [str(_duckdb_db_path(tmp_path))]
    assert connection is not None


def test_duckdb_backend_reuses_native_connection_until_cleanup(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """
    Keep full-index DuckDB runs from paying native close/reopen churn.

    Parameters
    ----------
    monkeypatch : pytest.MonkeyPatch
        Fixture used to replace the initializer and optional DuckDB import.
    tmp_path : pathlib.Path
        Temporary repository root.

    Returns
    -------
    None
        The test asserts logical close calls keep the cached native connection
        available until explicit backend cleanup.
    """
    fake_module = _FakeDuckDBModule()

    def fake_initialize(self: DuckDBIndexBackend, root: Path) -> None:
        del self
        _duckdb_db_path(root).parent.mkdir(parents=True, exist_ok=True)
        _duckdb_db_path(root).touch()

    monkeypatch.setattr("codira_backend_duckdb._duckdb_module", lambda: fake_module)
    monkeypatch.setattr(DuckDBIndexBackend, "initialize", fake_initialize)

    backend = DuckDBIndexBackend()
    first = backend.open_connection(tmp_path)
    backend.close_connection(first)
    second = backend.open_connection(tmp_path)

    assert first is second
    assert len(fake_module.connections) == 1
    assert not bool(fake_module.connections[0].closed)

    backend.close()
    backend.close()

    assert bool(fake_module.connections[0].closed)
    assert not bool(backend._atexit_registered)
    reopened = backend.open_connection(tmp_path)
    assert reopened is not first
    assert len(fake_module.connections) == 2
    assert bool(backend._atexit_registered)
    backend.close()
    assert fake_module.connections[1].closed is True


def test_duckdb_backend_persist_runtime_inventory_round_trips_inventory(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """
    Persist backend and analyzer inventory through the DuckDB backend surface.

    Parameters
    ----------
    monkeypatch : pytest.MonkeyPatch
        Fixture used to replace backend connection creation.
    tmp_path : pathlib.Path
        Temporary repository root.

    Returns
    -------
    None
        The test asserts runtime inventory persists and reloads
        deterministically.
    """
    connection = _InventoryConnection()
    backend = DuckDBIndexBackend()

    monkeypatch.setattr(
        "codira_backend_duckdb._duckdb_module",
        lambda: type("DuckDBModuleStub", (), {"Error": _DuckDBDriverError})(),
    )
    monkeypatch.setattr(
        DuckDBIndexBackend,
        "open_connection",
        lambda self, root: connection,
    )

    backend.persist_runtime_inventory(
        BackendRuntimeInventoryRequest(
            root=tmp_path,
            backend_name="duckdb",
            backend_version="1.5.3",
            coverage_complete=True,
            analyzers=(
                _FakeAnalyzer("python", "1", ("*.py",)),
                _FakeAnalyzer("bash", "2", ("*.sh",)),
            ),
        )
    )

    assert backend.load_runtime_inventory(tmp_path) == ("duckdb", "1.5.3", 1)
    assert backend.load_analyzer_inventory(tmp_path) == [
        ("bash", "2", json.dumps({"discovery_globs": ("*.sh",)})),
        ("python", "1", json.dumps({"discovery_globs": ("*.py",)})),
    ]
    assert connection.committed is True


def test_duckdb_backend_persist_analysis_translates_driver_errors(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """
    Translate driver failures into backend-neutral errors during persistence.

    Parameters
    ----------
    monkeypatch : pytest.MonkeyPatch
        Fixture used to replace the optional driver and storage helper.
    tmp_path : pathlib.Path
        Temporary repository root.

    Returns
    -------
    None
        The test asserts driver failures surface as ``BackendError``.
    """
    connection = _InventoryConnection()
    backend = DuckDBIndexBackend()

    monkeypatch.setattr(
        "codira_backend_duckdb._duckdb_module",
        lambda: type("DuckDBModuleStub", (), {"Error": _DuckDBDriverError})(),
    )
    monkeypatch.setattr(
        DuckDBIndexBackend,
        "open_connection",
        lambda self, root: connection,
    )
    monkeypatch.setattr(
        "codira_backend_duckdb.get_embedding_backend",
        lambda root=None: object(),
    )

    def _raise_driver_error(*args: object, **kwargs: object) -> tuple[int, int]:
        del args, kwargs
        msg = "duckdb write failed"
        raise _DuckDBDriverError(msg)

    monkeypatch.setattr("codira_backend_duckdb._store_analysis", _raise_driver_error)

    with pytest.raises(BackendError, match="duckdb write failed"):
        backend.persist_analysis(
            BackendPersistAnalysisRequest(
                root=tmp_path,
                file_metadata=FileMetadataSnapshot(
                    path=tmp_path / "pkg" / "sample.py",
                    sha256="duckdb-analysis",
                    mtime=1.0,
                    size=1,
                ),
                analysis=AnalysisResult(
                    source_path=tmp_path / "pkg" / "sample.py",
                    module=ModuleArtifact(
                        name="pkg.sample",
                        stable_id="python:module:pkg.sample",
                        docstring=None,
                        has_docstring=0,
                    ),
                    classes=(),
                    functions=(),
                    declarations=(),
                    imports=(),
                ),
                embedding_backend=None,
            )
        )

    assert connection.closed is True


def test_duckdb_backend_index_session_repairs_legacy_nullable_edge_schema(
    tmp_path: Path,
) -> None:
    """
    Repair legacy DuckDB edge tables created with composite primary keys.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary repository root.

    Returns
    -------
    None
        The test asserts starting an index session restores nullable unresolved
        edge target columns while keeping normal read-only opens cheap.
    """
    duckdb = pytest.importorskip("duckdb")
    db_path = _duckdb_db_path(tmp_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    raw = duckdb.connect(str(db_path))
    try:
        for statement in _duckdb_schema_ddl():
            raw.execute(statement)
        for index_name in (
            "idx_call_edges_identity",
            "idx_call_edges_caller",
            "idx_call_edges_caller_lookup",
            "idx_call_edges_callee",
            "idx_call_edges_callee_lookup",
            "idx_call_edges_resolved",
            "idx_callable_refs_identity",
            "idx_callable_refs_owner",
            "idx_callable_refs_owner_lookup",
            "idx_callable_refs_target",
            "idx_callable_refs_target_lookup",
            "idx_callable_refs_resolved",
        ):
            raw.execute(f"DROP INDEX IF EXISTS {index_name}")
        raw.execute("DROP TABLE call_edges")
        raw.execute("DROP TABLE callable_refs")
        for statement in DDL:
            if (
                "CREATE TABLE IF NOT EXISTS call_edges" in statement
                or "CREATE UNIQUE INDEX IF NOT EXISTS idx_call_edges_identity"
                in statement
                or "CREATE INDEX IF NOT EXISTS idx_call_edges_caller" in statement
                or "CREATE INDEX IF NOT EXISTS idx_call_edges_caller_lookup"
                in statement
                or "CREATE INDEX IF NOT EXISTS idx_call_edges_callee" in statement
                or "CREATE INDEX IF NOT EXISTS idx_call_edges_callee_lookup"
                in statement
                or "CREATE INDEX IF NOT EXISTS idx_call_edges_resolved" in statement
                or "CREATE TABLE IF NOT EXISTS callable_refs" in statement
                or "CREATE UNIQUE INDEX IF NOT EXISTS idx_callable_refs_identity"
                in statement
                or "CREATE INDEX IF NOT EXISTS idx_callable_refs_owner" in statement
                or "CREATE INDEX IF NOT EXISTS idx_callable_refs_owner_lookup"
                in statement
                or "CREATE INDEX IF NOT EXISTS idx_callable_refs_target" in statement
                or "CREATE INDEX IF NOT EXISTS idx_callable_refs_target_lookup"
                in statement
                or "CREATE INDEX IF NOT EXISTS idx_callable_refs_resolved" in statement
            ):
                raw.execute(statement)
        raw.commit()
    finally:
        raw.close()

    backend = DuckDBIndexBackend()

    connection = backend.open_connection(tmp_path)
    connection.close()

    unrepaired = duckdb.connect(str(db_path))
    try:
        unrepaired.execute("PRAGMA table_info('call_edges')")
        unrepaired_call_edges_info = {
            str(row[1]): bool(int(row[3])) for row in unrepaired.fetchall()
        }
        unrepaired.execute("PRAGMA table_info('callable_refs')")
        unrepaired_callable_refs_info = {
            str(row[1]): bool(int(row[3])) for row in unrepaired.fetchall()
        }
    finally:
        unrepaired.close()

    assert unrepaired_call_edges_info["callee_module"] is False
    assert unrepaired_call_edges_info["callee_name"] is False
    assert unrepaired_callable_refs_info["target_module"] is False
    assert unrepaired_callable_refs_info["target_name"] is False

    session = backend.begin_index_session(tmp_path)
    session.close()

    repaired = duckdb.connect(str(db_path))
    try:
        repaired.execute("PRAGMA table_info('call_edges')")
        call_edges_info = {
            str(row[1]): bool(int(row[3])) for row in repaired.fetchall()
        }
        repaired.execute("PRAGMA table_info('callable_refs')")
        callable_refs_info = {
            str(row[1]): bool(int(row[3])) for row in repaired.fetchall()
        }
    finally:
        repaired.close()

    assert call_edges_info["callee_module"] is False
    assert call_edges_info["callee_name"] is False
    assert callable_refs_info["target_module"] is False
    assert callable_refs_info["target_name"] is False


def test_duckdb_backend_bulk_reference_rows_preserve_empty_lines(
    tmp_path: Path,
) -> None:
    """
    Preserve empty reference-scan lines during DuckDB bulk import.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary repository root.

    Returns
    -------
    None
        The test asserts the CSV bulk path stores empty strings instead of
        importing them as NULL values.
    """
    duckdb = pytest.importorskip("duckdb")
    db_path = _duckdb_db_path(tmp_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    raw = duckdb.connect(str(db_path))
    try:
        for statement in _duckdb_schema_ddl():
            raw.execute(statement)
        raw.execute(
            "INSERT INTO files"
            "(id, path, hash, mtime, size, analyzer_name, analyzer_version) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (1, str(tmp_path / "sample.py"), "hash", 1.0, 1, "python", "1"),
        )
        rows = [
            (1, lineno, "" if lineno == 50 else f"line {lineno}")
            for lineno in range(120)
        ]

        _flush_pending_reference_scan_rows(raw, rows)

        stored = raw.execute(
            "SELECT line_text FROM reference_scan_lines WHERE lineno = 50"
        ).fetchone()
        total = raw.execute("SELECT COUNT(*) FROM reference_scan_lines").fetchone()
    finally:
        raw.close()

    assert stored == ("",)
    assert total == (120,)


def test_duckdb_write_session_flushes_relationship_rows_before_rebuild(
    tmp_path: Path,
) -> None:
    """
    Flush session-level relationship rows before derived graph rebuild.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary repository root.

    Returns
    -------
    None
        The test asserts write-session batching still persists call records
        before derived call edges are rebuilt.
    """
    pytest.importorskip("duckdb")
    backend = DuckDBIndexBackend()
    session = backend.begin_index_session(tmp_path)
    source = tmp_path / "pkg" / "sample.py"
    source.parent.mkdir()
    source.write_text("def demo():\n    helper()\n", encoding="utf-8")

    try:
        session.persist_analysis(
            BackendPersistAnalysisRequest(
                root=tmp_path,
                file_metadata=FileMetadataSnapshot(
                    path=source,
                    sha256="duckdb-relationship-batch",
                    mtime=1.0,
                    size=source.stat().st_size,
                ),
                analysis=AnalysisResult(
                    source_path=source,
                    module=ModuleArtifact(
                        name="pkg.sample",
                        stable_id="python:module:pkg.sample",
                        docstring=None,
                        has_docstring=0,
                    ),
                    classes=(),
                    functions=(
                        FunctionArtifact(
                            name="demo",
                            stable_id="python:function:pkg.sample:demo",
                            lineno=1,
                            end_lineno=2,
                            signature="def demo()",
                            docstring=None,
                            has_docstring=0,
                            is_method=0,
                            is_public=1,
                            parameters=(),
                            returns_value=0,
                            yields_value=0,
                            raises=0,
                            has_asserts=0,
                            decorators=(),
                            calls=(
                                CallSite(
                                    kind="name",
                                    target="helper",
                                    lineno=2,
                                    col_offset=4,
                                ),
                            ),
                            callable_refs=(),
                        ),
                    ),
                    declarations=(),
                    imports=(),
                ),
            )
        )
        session.rebuild_derived_indexes()
        session.commit()
    finally:
        session.close()

    connection = backend.open_connection(tmp_path)
    try:
        assert connection.execute("SELECT COUNT(*) FROM call_records").fetchone() == (
            1,
        )
        assert connection.execute(
            "SELECT caller_module, caller_name, unresolved_identity FROM call_edges"
        ).fetchone() == ("pkg.sample", "demo", '["name","","helper"]')
    finally:
        connection.close()


def test_duckdb_backend_initialize_rebuilds_legacy_edge_identity_schema(
    tmp_path: Path,
) -> None:
    """
    Rebuild legacy DuckDB edge tables that predate current schema metadata.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary repository root.

    Returns
    -------
    None
        The test asserts backend initialization discards a stale physical
        schema and creates current columns.
    """
    duckdb = pytest.importorskip("duckdb")
    db_path = _duckdb_db_path(tmp_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    raw = duckdb.connect(str(db_path))
    try:
        for statement in _duckdb_schema_ddl():
            raw.execute(statement)
        for index_name in (
            "idx_call_edges_identity",
            "idx_call_edges_caller",
            "idx_call_edges_caller_lookup",
            "idx_call_edges_callee",
            "idx_call_edges_callee_lookup",
            "idx_call_edges_resolved",
            "idx_callable_refs_identity",
            "idx_callable_refs_owner",
            "idx_callable_refs_owner_lookup",
            "idx_callable_refs_target",
            "idx_callable_refs_target_lookup",
            "idx_callable_refs_resolved",
        ):
            raw.execute(f"DROP INDEX IF EXISTS {index_name}")
        raw.execute("DROP TABLE call_edges")
        raw.execute("DROP TABLE callable_refs")
        raw.execute("""
            CREATE TABLE call_edges (
                caller_file_id INTEGER NOT NULL,
                caller_module TEXT NOT NULL,
                caller_name TEXT NOT NULL,
                callee_module TEXT,
                callee_name TEXT,
                resolved INTEGER NOT NULL
            )
            """)
        raw.execute("""
            CREATE TABLE callable_refs (
                owner_file_id INTEGER NOT NULL,
                owner_module TEXT NOT NULL,
                owner_name TEXT NOT NULL,
                target_module TEXT,
                target_name TEXT,
                resolved INTEGER NOT NULL
            )
            """)
        raw.execute(
            """
            INSERT INTO files(
                id,
                path,
                hash,
                mtime,
                size,
                analyzer_name,
                analyzer_version
            ) VALUES (1, ?, 'seed-hash', 1.0, 1, 'python', '1.0')
            """,
            (str(tmp_path / "pkg" / "sample.py"),),
        )
        raw.execute(
            """
            INSERT INTO call_edges(
                caller_file_id,
                caller_module,
                caller_name,
                callee_module,
                callee_name,
                resolved
            ) VALUES (1, 'pkg.sample', 'caller', NULL, NULL, 0)
            """
        )
        raw.execute(
            """
            INSERT INTO callable_refs(
                owner_file_id,
                owner_module,
                owner_name,
                target_module,
                target_name,
                resolved
            ) VALUES (1, 'pkg.sample', 'caller', NULL, NULL, 0)
            """
        )
        raw.commit()
    finally:
        raw.close()

    backend = DuckDBIndexBackend()
    backend.initialize(tmp_path)

    repaired = duckdb.connect(str(db_path))
    try:
        repaired.execute("PRAGMA table_info('call_edges')")
        call_edges_columns = {str(row[1]) for row in repaired.fetchall()}
        callable_refs_columns = {
            str(row[1])
            for row in repaired.execute("PRAGMA table_info('callable_refs')").fetchall()
        }
        call_edge_row = repaired.execute(
            "SELECT unresolved_identity FROM call_edges"
        ).fetchone()
        callable_ref_row = repaired.execute(
            "SELECT unresolved_identity FROM callable_refs"
        ).fetchone()
    finally:
        repaired.close()

    assert "unresolved_identity" in call_edges_columns
    assert "unresolved_identity" in callable_refs_columns
    assert call_edge_row is None
    assert callable_ref_row is None


def test_duckdb_backend_rebuild_keeps_distinct_unresolved_call_edges(
    tmp_path: Path,
) -> None:
    """
    Preserve distinct unresolved call targets owned by one DuckDB caller.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary repository root.

    Returns
    -------
    None
        The test asserts graph rebuilds keep unresolved raw target identity in
        the derived edge tables.
    """
    duckdb = pytest.importorskip("duckdb")
    db_path = _duckdb_db_path(tmp_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    module_path = tmp_path / "pkg" / "sample.py"
    raw = duckdb.connect(str(db_path))
    try:
        for statement in _duckdb_schema_ddl():
            raw.execute(statement)
        raw.execute(
            """
            INSERT INTO files(
                id,
                path,
                hash,
                mtime,
                size,
                analyzer_name,
                analyzer_version
            ) VALUES (1, ?, 'seed-hash', 1.0, 1, 'python', '1.0')
            """,
            (str(module_path),),
        )
        for kind, base, target, lineno, col_offset in _UNRESOLVED_CALL_RECORDS:
            raw.execute(
                """
                INSERT INTO call_records(
                    file_id,
                    owner_module,
                    owner_name,
                    kind,
                    base,
                    target,
                    lineno,
                    col_offset
                ) VALUES (1, 'pkg.sample', 'caller', ?, ?, ?, ?, ?)
                """,
                (kind, base, target, lineno, col_offset),
            )
        raw.commit()
    finally:
        raw.close()

    backend = DuckDBIndexBackend()
    backend.rebuild_derived_indexes(tmp_path)

    reopened = duckdb.connect(str(db_path))
    try:
        rows = reopened.execute("""
            SELECT callee_module, callee_name, unresolved_identity, resolved
            FROM call_edges
            ORDER BY unresolved_identity
            """).fetchall()
    finally:
        reopened.close()

    assert rows == [
        (
            None,
            None,
            json.dumps((kind, base, target), separators=(",", ":")),
            0,
        )
        for kind, base, target, _lineno, _col_offset in _UNRESOLVED_CALL_RECORDS
    ]


def test_duckdb_call_edge_query_preserves_absent_optional_targets(
    tmp_path: Path,
) -> None:
    """Return absent call target metadata as ``None`` through the public query.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary repository root.

    Returns
    -------
    None
        The test asserts DuckDB round-trips nullable call metadata through
        persistence, graph rebuild, and ``find_call_edges``.
    """
    duckdb = pytest.importorskip("duckdb")
    db_path = _duckdb_db_path(tmp_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    raw = duckdb.connect(str(db_path))
    try:
        for statement in _duckdb_schema_ddl():
            raw.execute(statement)
        raw.execute(
            """
            INSERT INTO files(
                id,
                path,
                hash,
                mtime,
                size,
                analyzer_name,
                analyzer_version
            ) VALUES (1, ?, 'seed-hash', 1.0, 1, 'c', '21')
            """,
            (str(tmp_path / "sample.c"),),
        )
        _flush_call_record_rows(
            cast("_DuckDBPersistenceConnection", raw),
            [
                (
                    1,
                    "pkg.sample",
                    "caller",
                    None,
                    "name",
                    "",
                    "missing_a",
                    None,
                    None,
                    None,
                    None,
                    None,
                    None,
                    1,
                    0,
                ),
                (
                    1,
                    "pkg.sample",
                    "caller",
                    None,
                    "name",
                    "",
                    "missing_b",
                    None,
                    None,
                    None,
                    None,
                    "",
                    "",
                    2,
                    0,
                ),
            ],
        )
        raw.commit()
    finally:
        raw.close()

    backend = DuckDBIndexBackend()
    backend.rebuild_derived_indexes(tmp_path)
    rows = backend.find_call_edges(
        BackendRelationQueryRequest(
            root=tmp_path,
            name="caller",
            module="pkg.sample",
        )
    )

    assert len(rows) == 2
    assert {row[6:8] for row in rows} == {(None, None), ("", "")}


def test_duckdb_backend_rebuild_replaces_existing_resolved_edges(
    tmp_path: Path,
) -> None:
    """
    Replace existing resolved DuckDB edges without unique-index collisions.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary repository root.

    Returns
    -------
    None
        The test asserts graph rebuilds can replace an existing derived edge
        with the same identity produced from raw call records.
    """
    duckdb = pytest.importorskip("duckdb")
    db_path = _duckdb_db_path(tmp_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    module_path = tmp_path / "pkg" / "sample.py"
    raw = duckdb.connect(str(db_path))
    try:
        for statement in _duckdb_schema_ddl():
            raw.execute(statement)
        raw.execute(
            """
            INSERT INTO files(
                id,
                path,
                hash,
                mtime,
                size,
                analyzer_name,
                analyzer_version
            ) VALUES (1, ?, 'seed-hash', 1.0, 1, 'python', '1.0')
            """,
            (str(module_path),),
        )
        raw.execute(
            """
            INSERT INTO modules(id, file_id, name, docstring, has_docstring)
            VALUES (1, 1, 'pkg.sample', NULL, 0)
            """
        )
        raw.execute(
            """
            INSERT INTO functions(
                id,
                module_id,
                class_id,
                name,
                lineno,
                end_lineno,
                signature,
                docstring,
                has_docstring,
                is_method,
                is_public
            ) VALUES (1, 1, NULL, 'target', 1, 1, NULL, NULL, 0, 0, 1)
            """
        )
        raw.execute(
            """
            INSERT INTO call_records(
                file_id,
                owner_module,
                owner_name,
                kind,
                base,
                target,
                lineno,
                col_offset
            ) VALUES (1, 'pkg.sample', 'caller', 'name', '', 'target', 2, 4)
            """
        )
        raw.execute(
            """
            INSERT INTO call_edges(
                caller_file_id,
                caller_module,
                caller_name,
                callee_module,
                callee_name,
                unresolved_identity,
                resolved
            ) VALUES (1, 'pkg.sample', 'caller', 'pkg.sample', 'target', '', 1)
            """
        )
        raw.commit()
    finally:
        raw.close()

    backend = DuckDBIndexBackend()
    backend.rebuild_derived_indexes(tmp_path)

    reopened = duckdb.connect(str(db_path))
    try:
        rows = reopened.execute("""
            SELECT caller_module, caller_name, callee_module, callee_name, resolved
            FROM call_edges
            """).fetchall()
        index_names = {
            str(row[0])
            for row in reopened.execute("""
                SELECT index_name
                FROM duckdb_indexes()
                WHERE table_name IN ('call_edges', 'callable_refs')
                """).fetchall()
        }
    finally:
        reopened.close()

    assert rows == [("pkg.sample", "caller", "pkg.sample", "target", 1)]
    assert {
        "idx_call_edges_identity",
        "idx_call_edges_caller",
        "idx_call_edges_caller_lookup",
        "idx_call_edges_callee",
        "idx_call_edges_callee_lookup",
        "idx_call_edges_resolved",
        "idx_callable_refs_identity",
        "idx_callable_refs_owner",
        "idx_callable_refs_owner_lookup",
        "idx_callable_refs_target",
        "idx_callable_refs_target_lookup",
        "idx_callable_refs_resolved",
    } <= index_names


def test_duckdb_backend_delete_paths_removes_file_owned_edge_rows(
    tmp_path: Path,
) -> None:
    """
    Remove file-owned edge rows before deleting one DuckDB file record.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary repository root.

    Returns
    -------
    None
        The test asserts deleting one indexed file also removes file-owned
        edge rows that reference the file primary key.
    """
    duckdb = pytest.importorskip("duckdb")
    db_path = _duckdb_db_path(tmp_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    module_path = tmp_path / "pkg" / "sample.py"
    raw = duckdb.connect(str(db_path))
    try:
        for statement in _duckdb_schema_ddl():
            raw.execute(statement)
        raw.execute(
            """
            INSERT INTO files(
                id,
                path,
                hash,
                mtime,
                size,
                analyzer_name,
                analyzer_version
            ) VALUES (1, ?, 'seed-hash', 1.0, 1, 'python', '1.0')
            """,
            (str(module_path),),
        )
        raw.execute(
            """
            INSERT INTO call_edges(
                caller_file_id,
                caller_module,
                caller_name,
                callee_module,
                callee_name,
                resolved
            ) VALUES (1, 'pkg.sample', 'method', NULL, NULL, 0)
            """
        )
        raw.execute(
            """
            INSERT INTO callable_refs(
                owner_file_id,
                owner_module,
                owner_name,
                target_module,
                target_name,
                resolved
            ) VALUES (1, 'pkg.sample', 'method', NULL, NULL, 0)
            """
        )
        raw.commit()
    finally:
        raw.close()

    backend = DuckDBIndexBackend()
    backend.delete_paths(tmp_path, paths=[str(module_path)])

    reopened = duckdb.connect(str(db_path))
    try:
        assert reopened.execute("SELECT COUNT(*) FROM files").fetchone() == (0,)
        assert reopened.execute("SELECT COUNT(*) FROM call_edges").fetchone() == (0,)
        assert reopened.execute("SELECT COUNT(*) FROM callable_refs").fetchone() == (0,)
    finally:
        reopened.close()


def test_duckdb_backend_persist_analysis_with_shared_connection_uses_real_driver(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """
    Persist one file through a shared DuckDB connection without savepoints.

    Parameters
    ----------
    monkeypatch : pytest.MonkeyPatch
        Fixture used to replace embedding generation with deterministic test
        doubles.
    tmp_path : pathlib.Path
        Temporary repository root.

    Returns
    -------
    None
        The test asserts shared-connection persistence succeeds against the
        real DuckDB driver and stores the indexed file row.
    """
    pytest.importorskip("duckdb")
    backend = DuckDBIndexBackend()
    connection = backend.open_connection(tmp_path)
    monkeypatch.setattr(
        "codira_backend_duckdb.duckdb_support.embed_texts",
        lambda texts, root=None: [[0.0] * 384 for _text in texts],
    )

    recomputed, reused = backend.persist_analysis(
        BackendPersistAnalysisRequest(
            root=tmp_path,
            file_metadata=FileMetadataSnapshot(
                path=tmp_path / "pkg" / "sample.py",
                sha256="duckdb-shared-connection",
                mtime=1.0,
                size=1,
            ),
            analysis=AnalysisResult(
                source_path=tmp_path / "pkg" / "sample.py",
                module=ModuleArtifact(
                    name="pkg.sample",
                    stable_id="python:module:pkg.sample",
                    docstring=None,
                    has_docstring=0,
                ),
                classes=(),
                functions=(),
                declarations=(),
                imports=(),
            ),
            embedding_backend=None,
            conn=connection,
        )
    )

    stored_row = connection.execute(
        "SELECT path FROM files WHERE path = ?",
        (str(tmp_path / "pkg" / "sample.py"),),
    ).fetchone()
    stored_embedding = connection.execute(
        "SELECT vector_values FROM embeddings"
    ).fetchone()

    assert (recomputed, reused) == (1, 0)
    assert stored_row == (str(tmp_path / "pkg" / "sample.py"),)
    assert stored_embedding is not None
    stored_vector_values = cast("object", stored_embedding[0])
    assert stored_vector_values is None
    connection.close()


def test_duckdb_session_batches_embedding_generation_across_files(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """
    Batch DuckDB session embedding generation across persisted files.

    Parameters
    ----------
    monkeypatch : pytest.MonkeyPatch
        Fixture used to replace embedding generation with a deterministic test
        double.
    tmp_path : pathlib.Path
        Temporary repository root.

    Returns
    -------
    None
        The test asserts session persistence makes one embedding backend call
        for two file snapshots.
    """
    pytest.importorskip("duckdb")
    calls: list[list[str]] = []

    def fake_embed_texts(
        texts: list[str], *, root: Path | None = None
    ) -> list[list[float]]:
        """
        Record one embedding batch.

        Parameters
        ----------
        texts : list[str]
            Text payloads requested from the embedding backend.
        root : pathlib.Path | None, optional
            Repository root passed by backend persistence.

        Returns
        -------
        list[list[float]]
            Deterministic embedding vectors matching the requested payloads.
        """
        assert root == tmp_path
        calls.append(list(texts))
        return [[0.0] * 384 for _text in texts]

    monkeypatch.setattr(
        "codira_backend_duckdb.duckdb_support.embed_texts",
        fake_embed_texts,
    )

    backend = DuckDBIndexBackend()
    session = backend.begin_index_session(tmp_path)
    try:
        for name in ("alpha", "beta"):
            module_path = tmp_path / "pkg" / f"{name}.py"
            module_path.parent.mkdir(parents=True, exist_ok=True)
            module_path.write_text("", encoding="utf-8")
            session.persist_analysis(
                BackendPersistAnalysisRequest(
                    root=tmp_path,
                    file_metadata=FileMetadataSnapshot(
                        path=module_path,
                        sha256=f"duckdb-session-{name}",
                        mtime=1.0,
                        size=0,
                    ),
                    analysis=AnalysisResult(
                        source_path=module_path,
                        module=ModuleArtifact(
                            name=f"pkg.{name}",
                            stable_id=f"python:module:pkg.{name}",
                            docstring=None,
                            has_docstring=0,
                        ),
                        classes=(),
                        functions=(),
                        declarations=(),
                        imports=(),
                    ),
                )
            )
        session.rebuild_derived_indexes()
        session.commit()
    finally:
        session.close()

    assert len(calls) == 1
    assert len(calls[0]) == 2


def test_duckdb_pending_embeddings_replace_duplicate_documentation_keys(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """
    Replace duplicate pending documentation embeddings by storage key.

    Parameters
    ----------
    monkeypatch : pytest.MonkeyPatch
        Fixture used to replace embedding generation with a deterministic test
        double.
    tmp_path : pathlib.Path
        Temporary repository root.

    Returns
    -------
    None
        The test asserts duplicate pending documentation embedding rows are
        collapsed and persisted with the latest payload.
    """
    pytest.importorskip("duckdb")
    calls: list[list[str]] = []

    def fake_embed_texts(
        texts: list[str], *, root: Path | None = None
    ) -> list[list[float]]:
        """
        Record one embedding batch.

        Parameters
        ----------
        texts : list[str]
            Text payloads requested from the embedding backend.
        root : pathlib.Path | None, optional
            Repository root passed by backend persistence.

        Returns
        -------
        list[list[float]]
            Deterministic embedding vectors matching the requested payloads.
        """
        assert root == tmp_path
        calls.append(list(texts))
        return [[float(index + 1)] + [0.0] * 383 for index, _text in enumerate(texts)]

    monkeypatch.setattr(
        "codira_backend_duckdb.duckdb_support.embed_texts",
        fake_embed_texts,
    )

    backend = DuckDBIndexBackend()
    connection = backend.open_connection(tmp_path)
    try:
        _flush_pending_embedding_rows(
            cast("_DuckDBPersistenceConnection", connection),
            tmp_path,
            pending_embedding_rows=[
                (
                    PendingEmbeddingRow(
                        object_type="documentation",
                        object_id=1,
                        stable_id="doc:existing",
                        text="existing",
                    ),
                    "existing-hash",
                    None,
                ),
            ],
            backend=EmbeddingBackendSpec(
                name="test-backend",
                version="1",
                dim=384,
            ),
        )
        _flush_pending_embedding_rows(
            cast("_DuckDBPersistenceConnection", connection),
            tmp_path,
            pending_embedding_rows=[
                (
                    PendingEmbeddingRow(
                        object_type="documentation",
                        object_id=1,
                        stable_id="doc:first",
                        text="first",
                    ),
                    "first-hash",
                    None,
                ),
                (
                    PendingEmbeddingRow(
                        object_type="documentation",
                        object_id=1,
                        stable_id="doc:latest",
                        text="latest",
                    ),
                    "latest-hash",
                    None,
                ),
            ],
            backend=EmbeddingBackendSpec(
                name="test-backend",
                version="1",
                dim=384,
            ),
        )
        stored_rows = connection.execute(
            """
            SELECT object_type, object_id, backend, version, content_hash, vector_values
            FROM embeddings
            """
        ).fetchall()
    finally:
        connection.close()

    assert calls == [["existing"], ["latest"]]
    assert len(stored_rows) == 1
    assert stored_rows[0][:5] == (
        "documentation",
        1,
        "test-backend",
        "1",
        "latest-hash",
    )
    assert cast("object", stored_rows[0][5]) is None


def test_duckdb_relationship_persistence_sorts_nullable_values_and_deduplicates(
    tmp_path: Path,
) -> None:
    """Persist distinct nullable and empty relationship fields in DuckDB.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary directory provided by pytest.

    Returns
    -------
    None
        The test asserts artifact collection and session flushing preserve
        nullable values and deduplicate both relationship types.
    """
    duckdb = pytest.importorskip("duckdb")
    db_path = _duckdb_db_path(tmp_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    connection = duckdb.connect(str(db_path))
    try:
        for statement in _duckdb_schema_ddl():
            connection.execute(statement)
        connection.execute(
            """INSERT INTO files(
                id, path, hash, mtime, size, analyzer_name, analyzer_version
            ) VALUES (1, 'sample.py', 'hash', 1.0, 1, 'python', '1')"""
        )
        call_rows = [
            (
                1,
                "pkg",
                "caller",
                None,
                "name",
                "",
                "target",
                None,
                None,
                None,
                None,
                None,
                None,
                1,
                0,
            ),
            (
                1,
                "pkg",
                "caller",
                "",
                "name",
                "",
                "target",
                None,
                None,
                None,
                None,
                None,
                None,
                1,
                0,
            ),
        ]
        ref_rows = [
            (1, "pkg", "caller", "name", "attribute", "", "target", None, None, 2, 0),
            (1, "pkg", "caller", "name", "attribute", "", "target", "", None, 2, 0),
        ]
        pending_calls: list[CallRow] = []
        pending_refs: list[RefRow] = []
        _flush_persisted_relationship_rows(
            cast("_DuckDBPersistenceConnection", connection),
            call_rows=[*call_rows, call_rows[0]],
            ref_rows=[*ref_rows, ref_rows[0]],
            pending_call_rows=pending_calls,
            pending_ref_rows=pending_refs,
        )
        _flush_pending_relationship_rows(
            cast("_DuckDBPersistenceConnection", connection),
            pending_call_rows=[*pending_calls, pending_calls[0]],
            pending_ref_rows=[*pending_refs, pending_refs[0]],
        )

        assert connection.execute(
            "SELECT owner_stable_id FROM call_records ORDER BY owner_stable_id IS NOT NULL"
        ).fetchall() == [(None,), ("",)]
        assert connection.execute(
            "SELECT external_target_kind FROM callable_ref_records "
            "ORDER BY external_target_kind IS NOT NULL"
        ).fetchall() == [(None,), ("",)]
    finally:
        connection.close()


def test_duckdb_graph_rebuild_batches_preserve_duplicate_semantics(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Keep call and callable-reference deduplication across batch pages.

    Parameters
    ----------
    monkeypatch : pytest.MonkeyPatch
        Fixture used to force small graph-record pages.
    tmp_path : pathlib.Path
        Temporary repository root used for the DuckDB database.

    Returns
    -------
    None
        Small and large pages produce identical distinct rows, and a late
        rebuild error leaves the previously committed graph tables intact.
    """
    duckdb = pytest.importorskip("duckdb")
    db_path = _duckdb_db_path(tmp_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    connection = duckdb.connect(str(db_path))
    try:
        for statement in _duckdb_schema_ddl():
            connection.execute(statement)
        connection.execute(
            """INSERT INTO files(
                id, path, hash, mtime, size, analyzer_name, analyzer_version
            ) VALUES (1, 'sample.py', 'hash', 1.0, 1, 'python', '1')"""
        )
        connection.executemany(
            """INSERT INTO call_records(
                file_id, owner_module, owner_name, owner_stable_id, kind, base,
                target, target_identity_namespace, target_identity_value,
                resolution_mode, origin, external_target_kind,
                external_target_name, lineno, col_offset
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            [
                (
                    1,
                    "pkg",
                    "caller",
                    None,
                    "name",
                    "",
                    "first",
                    None,
                    None,
                    None,
                    None,
                    None,
                    None,
                    1,
                    0,
                ),
                (
                    1,
                    "pkg",
                    "caller",
                    None,
                    "name",
                    "",
                    "second",
                    None,
                    None,
                    None,
                    None,
                    None,
                    None,
                    2,
                    0,
                ),
                (
                    1,
                    "pkg",
                    "caller",
                    None,
                    "name",
                    "",
                    "first",
                    None,
                    None,
                    None,
                    None,
                    None,
                    None,
                    3,
                    0,
                ),
                (
                    1,
                    "pkg",
                    "caller",
                    None,
                    "name",
                    "",
                    "first",
                    None,
                    None,
                    None,
                    None,
                    None,
                    None,
                    4,
                    0,
                ),
                (
                    1,
                    "pkg",
                    "caller",
                    None,
                    "name",
                    "",
                    "second",
                    None,
                    None,
                    None,
                    None,
                    None,
                    None,
                    5,
                    0,
                ),
            ],
        )
        connection.executemany(
            """INSERT INTO callable_ref_records(
                file_id, owner_module, owner_name, kind, ref_kind, base, target,
                external_target_kind, external_target_name, lineno, col_offset
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            [
                (
                    1,
                    "pkg",
                    "caller",
                    "name",
                    "attribute",
                    "",
                    "first_ref",
                    None,
                    None,
                    1,
                    0,
                ),
                (
                    1,
                    "pkg",
                    "caller",
                    "name",
                    "attribute",
                    "",
                    "second_ref",
                    None,
                    None,
                    2,
                    0,
                ),
                (
                    1,
                    "pkg",
                    "caller",
                    "name",
                    "attribute",
                    "",
                    "first_ref",
                    None,
                    None,
                    3,
                    0,
                ),
                (
                    1,
                    "pkg",
                    "caller",
                    "name",
                    "attribute",
                    "",
                    "first_ref",
                    None,
                    None,
                    4,
                    0,
                ),
                (
                    1,
                    "pkg",
                    "caller",
                    "name",
                    "attribute",
                    "",
                    "second_ref",
                    None,
                    None,
                    5,
                    0,
                ),
            ],
        )

        def graph_snapshot() -> tuple[
            list[tuple[object, ...]], list[tuple[object, ...]]
        ]:
            """Return both derived graph tables in deterministic order."""
            call_edges = connection.execute(
                "SELECT * FROM call_edges ORDER BY caller_name, unresolved_identity"
            ).fetchall()
            callable_refs = connection.execute(
                "SELECT * FROM callable_refs ORDER BY owner_name, unresolved_identity"
            ).fetchall()
            return call_edges, callable_refs

        monkeypatch.setattr(
            duckdb_graph_rebuild_module,
            "_GRAPH_RECORD_BATCH_SIZE",
            2,
        )
        duckdb_graph_rebuild_module._rebuild_graph_indexes(
            cast("_DuckDBPersistenceConnection", connection)
        )
        small_page_snapshot = graph_snapshot()

        assert len(small_page_snapshot[0]) == 2
        assert len(small_page_snapshot[1]) == 2
        assert {str(row[7]) for row in small_page_snapshot[0]} == {
            '["name","","first"]',
            '["name","","second"]',
        }
        assert {str(row[5]) for row in small_page_snapshot[1]} == {
            '["name","","first_ref"]',
            '["name","","second_ref"]',
        }

        monkeypatch.setattr(
            duckdb_graph_rebuild_module,
            "_GRAPH_RECORD_BATCH_SIZE",
            10,
        )
        duckdb_graph_rebuild_module._rebuild_graph_indexes(
            cast("_DuckDBPersistenceConnection", connection)
        )
        assert graph_snapshot() == small_page_snapshot

        connection.execute("BEGIN TRANSACTION")
        monkeypatch.setattr(
            duckdb_graph_rebuild_module,
            "_DERIVED_GRAPH_INDEX_DDL",
            (*duckdb_support_module._DERIVED_GRAPH_INDEX_DDL, "INVALID SQL"),
        )
        with pytest.raises(duckdb.Error):
            duckdb_graph_rebuild_module._rebuild_graph_indexes(
                cast("_DuckDBPersistenceConnection", connection)
            )
        connection.execute("ROLLBACK")
        assert graph_snapshot() == small_page_snapshot
    finally:
        connection.close()


def test_duckdb_pending_embedding_flush_respects_work_batch_size(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """
    Segment DuckDB embedding work before calling the embedding engine.

    Parameters
    ----------
    monkeypatch : pytest.MonkeyPatch
        Fixture used to replace embedding generation and work sizing.
    tmp_path : pathlib.Path
        Temporary repository root.

    Returns
    -------
    None
        The test asserts large pending payloads are split into bounded work
        segments.
    """
    pytest.importorskip("duckdb")
    calls: list[list[str]] = []

    def fake_embed_texts(
        texts: list[str], *, root: Path | None = None
    ) -> list[list[float]]:
        """
        Record one embedding batch.

        Parameters
        ----------
        texts : list[str]
            Text payloads requested from the embedding backend.
        root : pathlib.Path | None, optional
            Repository root passed by backend persistence.

        Returns
        -------
        list[list[float]]
            Deterministic embedding vectors matching the requested payloads.
        """
        assert root == tmp_path
        calls.append(list(texts))
        return [[float(index + 1)] + [0.0] * 383 for index, _text in enumerate(texts)]

    monkeypatch.setattr(
        "codira_backend_duckdb.duckdb_support.embed_texts",
        fake_embed_texts,
    )
    monkeypatch.setattr(
        "codira_backend_duckdb.duckdb_support.embedding_work_batch_size",
        lambda *, root=None: 2,
    )

    backend = DuckDBIndexBackend()
    connection = backend.open_connection(tmp_path)
    try:
        object_ids = [0, 1, 2, 1, 4]
        pending_rows: list[tuple[PendingEmbeddingRow, str, bytes | None]] = [
            (
                PendingEmbeddingRow(
                    object_type="documentation",
                    object_id=object_id,
                    stable_id=f"doc:{object_id}",
                    text=f"text {row_index}",
                ),
                f"hash-{row_index}",
                None,
            )
            for row_index, object_id in enumerate(object_ids)
        ]
        _flush_pending_embedding_rows(
            cast("_DuckDBPersistenceConnection", connection),
            tmp_path,
            pending_embedding_rows=pending_rows,
            backend=EmbeddingBackendSpec(
                name="test-backend",
                version="1",
                dim=384,
            ),
            fresh_full_index=True,
        )
        stored_rows = connection.execute(
            """
            SELECT object_id, content_hash
            FROM embeddings
            ORDER BY object_id
            """
        ).fetchall()
    finally:
        connection.close()

    assert calls == [["text 0", "text 1"], ["text 2", "text 3"], ["text 4"]]
    assert pending_rows == []
    assert stored_rows == [(0, "hash-0"), (1, "hash-1"), (2, "hash-2"), (4, "hash-4")]


def test_duckdb_partial_vector_batches_preserve_previous_bindings(
    tmp_path: Path,
) -> None:
    """Keep earlier searchable rows when persisting a later work segment.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Isolated real SQLite vector-store state.

    Returns
    -------
    None
        Synthetic vectors exercise the DuckDB persistence boundary.
    """
    from codira_backend_duckdb.duckdb_embedding_persistence import (
        _store_vector_store_materialized_rows,
    )

    store = SQLiteVectorStore()
    store.initialize(tmp_path, {})
    identity = VectorSetIdentity(
        engine=EmbeddingEngineSpec(
            engine="fixture",
            engine_version="1",
            model="fixture",
            model_version="1",
            dimension=3,
        ),
        vector_store=store.spec({}),
    )
    for number, vector in enumerate(([1.0, 0.0, 0.0], [0.0, 1.0, 0.0]), 1):
        row = PreparedVectorRow(
            row=PendingEmbeddingRow(
                object_type="symbol",
                object_id=number,
                stable_id=f"symbol:{number}",
                text=f"fixture {number}",
            ),
            content_hash=f"hash-{number}",
            vector=serialize_vector(vector),
        )
        _store_vector_store_materialized_rows(
            vector_store=store,
            vector_set_identity=identity,
            vector_store_config={},
            root=tmp_path,
            prepared_rows=[row],
            encoded_vectors={},
        )
    snapshot = store.vector_snapshot(
        VectorSnapshotRequest(tmp_path, identity, "symbol", {})
    )
    assert {row.stable_id for row in snapshot.rows} == {"symbol:1", "symbol:2"}


def test_duckdb_embedding_queue_helpers_use_registered_batches(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Persist DuckDB embedding queue rows through registered batch tables.

    Parameters
    ----------
    monkeypatch : pytest.MonkeyPatch
        Fixture used to force small batch chunks.

    Returns
    -------
    None
        The test asserts pending queue insert, vector-cache insert, and pending
        queue delete helpers avoid row-wise execution.
    """
    monkeypatch.setattr(
        duckdb_support_module,
        "_DUCKDB_EMBEDDING_BATCH_ROWS",
        2,
    )
    conn = _RejectingExecutemanyDuckDBConnection()
    backend = EmbeddingBackendSpec(name="test-backend", version="1", dim=2)
    prepared_rows: list[tuple[PendingEmbeddingRow, str, bytes | None]] = [
        (
            PendingEmbeddingRow(
                object_type="symbol",
                object_id=index,
                stable_id=f"symbol:{index}",
                text=f"text {index}",
            ),
            f"hash-{index}",
            None,
        )
        for index in range(5)
    ]

    _store_pending_embedding_rows(
        cast("_DuckDBPersistenceConnection", conn),
        prepared_rows=prepared_rows,
        backend=backend,
    )
    _delete_pending_embedding_rows(
        cast("_DuckDBPersistenceConnection", conn),
        prepared_rows=prepared_rows,
        backend=backend,
    )

    register_calls = [
        query for query, _parameters in conn.executed if query.startswith("REGISTER ")
    ]
    assert register_calls == [
        "REGISTER __codira_pending_embedding_queue_rows",
        "REGISTER __codira_pending_embedding_queue_rows",
        "REGISTER __codira_pending_embedding_queue_rows",
        "REGISTER __codira_pending_embedding_delete_rows",
        "REGISTER __codira_pending_embedding_delete_rows",
        "REGISTER __codira_pending_embedding_delete_rows",
    ]


def test_duckdb_resolve_embedding_scores_uses_vector_store_scores(
    tmp_path: Path,
) -> None:
    """
    Resolve DuckDB embedding candidates from vector-store scores.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary repository root.

    Returns
    -------
    None
        The test asserts DuckDB maps vector-store stable IDs to structural
        symbol rows without requiring structural vector blobs.
    """
    pytest.importorskip("duckdb")
    backend = DuckDBIndexBackend()

    backend.persist_analysis(
        BackendPersistAnalysisRequest(
            root=tmp_path,
            file_metadata=FileMetadataSnapshot(
                path=tmp_path / "pkg" / "sample.py",
                sha256="duckdb-vector-values",
                mtime=1.0,
                size=1,
            ),
            analysis=AnalysisResult(
                source_path=tmp_path / "pkg" / "sample.py",
                module=ModuleArtifact(
                    name="pkg.sample",
                    stable_id="python:module:pkg.sample",
                    docstring=None,
                    has_docstring=0,
                ),
                classes=(),
                functions=(),
                declarations=(),
                imports=(),
            ),
        )
    )

    results = backend.resolve_embedding_scores(
        BackendResolveEmbeddingScoresRequest(
            root=tmp_path,
            candidates=[
                SimilarityCandidate(
                    stable_id="python:module:pkg.sample",
                    score=1.0,
                )
            ],
            limit=5,
        )
    )

    assert [(item.candidate.score, item.record) for item in results] == [
        (
            1.0,
            (
                "module",
                "pkg.sample",
                "pkg.sample",
                str(tmp_path / "pkg" / "sample.py"),
                1,
            ),
        )
    ]


def test_duckdb_resolve_documentation_scores_uses_vector_store_scores(
    tmp_path: Path,
) -> None:
    """
    Resolve DuckDB documentation candidates from vector-store scores.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary repository root.

    Returns
    -------
    None
        The test asserts DuckDB maps documentation stable IDs to structural
        rows without mixing them into the symbol channel.
    """
    pytest.importorskip("duckdb")
    backend = DuckDBIndexBackend()
    document = tmp_path / "docs" / "architecture.md"
    artifact = DocumentationArtifact(
        stable_id="doc:section:docs/architecture.md:plugin-loading:1",
        kind="section",
        source_format="markdown_section",
        source_path=document,
        lineno=1,
        end_lineno=3,
        title="Plugin Loading",
        heading_path=("Plugin Loading",),
        text="Plugin Loading\nPlugins are discovered through entry points.",
        owner_stable_id="doc-owner:docs.architecture",
        owner_kind="section",
        attachment_confidence="explicit",
    )

    backend.persist_analysis(
        BackendPersistAnalysisRequest(
            root=tmp_path,
            file_metadata=FileMetadataSnapshot(
                path=document,
                sha256="duckdb-docs",
                mtime=1.0,
                size=1,
                analyzer_name="markdown",
                analyzer_version="1",
            ),
            analysis=AnalysisResult(
                source_path=document,
                module=ModuleArtifact(
                    name="docs.architecture",
                    stable_id="module:docs.architecture",
                    docstring=None,
                    has_docstring=0,
                ),
                classes=(),
                functions=(),
                declarations=(),
                imports=(),
                documentation=(artifact,),
                index_symbols=False,
            ),
        )
    )

    conn = backend.open_connection(tmp_path)
    try:
        stored_owner = conn.execute(
            """
            SELECT owner_stable_id, owner_kind, attachment_confidence
            FROM documentation_artifacts
            """
        ).fetchone()
    finally:
        conn.close()

    assert stored_owner == (
        "doc-owner:docs.architecture",
        "section",
        "explicit",
    )

    assert (
        backend.resolve_embedding_scores(
            BackendResolveEmbeddingScoresRequest(
                root=tmp_path,
                candidates=[
                    SimilarityCandidate(
                        stable_id=artifact.stable_id,
                        score=1.0,
                    )
                ],
                limit=5,
            )
        )
        == []
    )
    assert [
        (item.candidate.score, item.record)
        for item in backend.resolve_documentation_scores(
            BackendResolveDocumentationScoresRequest(
                root=tmp_path,
                candidates=[SimilarityCandidate(artifact.stable_id, 1.0)],
                limit=5,
            )
        )
    ] == [
        (
            1.0,
            (
                artifact.stable_id,
                "section",
                "markdown_section",
                str(document),
                1,
                3,
                "Plugin Loading",
                ("Plugin Loading",),
                artifact.text,
            ),
        )
    ]


def test_duckdb_documentation_bulk_flush_rejects_duplicate_stable_ids() -> None:
    """
    Reject duplicate buffered documentation stable IDs before DuckDB insertion.

    Parameters
    ----------
    None

    Returns
    -------
    None
        The test asserts the package emits a backend error instead of exposing
        a raw DuckDB constraint exception.
    """
    duplicate_id = "doc:section:docs/guide.md:section:1:line-1"
    rows: list[DocumentationArtifactRow] = [
        (
            1,
            1,
            duplicate_id,
            "section",
            "markdown_section",
            1,
            2,
            "One",
            '["One"]',
            "One",
            None,
            None,
            None,
        ),
        (
            2,
            1,
            duplicate_id,
            "section",
            "markdown_section",
            3,
            4,
            "Two",
            '["Two"]',
            "Two",
            None,
            None,
            None,
        ),
    ]

    with pytest.raises(BackendError, match="duplicate documentation stable_id"):
        _flush_structural_documentation_rows(
            cast("_DuckDBPersistenceConnection", _FakeDuckDBConnection()),
            rows,
        )
