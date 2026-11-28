"""First-party SQLite backend plugin package for codira.

Responsibilities
----------------
- Publish the canonical SQLite backend through the `codira.backends` entry-point group.
- Own the concrete SQLite backend implementation at the package boundary.
- Keep the package-facing backend factory explicit and deterministic.

Design principles
-----------------
The package owns the runtime backend implementation while reusing stable
storage and indexing helpers from core during the Phase 2 migration.

Architectural role
------------------
This module belongs to the **first-party backend plugin layer** introduced by
ADR-012.

Parameters
----------
None

Returns
-------
None
    Defines the runtime interfaces described above.
"""

from __future__ import annotations

import json
import sqlite3
from typing import TYPE_CHECKING, cast

from codira.contracts_architecture import BackendArchitectureSnapshot
from codira.contracts import (
    BackendDocumentationCandidatesRequest,
    BackendEmbeddingCandidatesRequest,
    BackendError,
    BackendGraphMetric,
    BackendPersistAnalysisRequest,
    BackendRelationQueryRequest,
    BackendResolveDocumentationScoresRequest,
    BackendResolveEmbeddingScoresRequest,
    BackendRuntimeInventoryRequest,
    BackendSymbolInventoryItem,
    SimilarityResolvedCandidate,
    StoredEmbeddingRow,
)
from codira.prefix import normalize_prefix, prefix_clause
from codira.plugin_config import analyzer_inventory_discovery_json, plugin_json_schema
from codira.semantic.pending_profile import PendingEmbeddingProfile
from codira.semantic.embeddings import (
    embedding_work_batch_size,
    EmbeddingBackendSpec,
    get_embedding_backend,
)
from codira_backend_sqlite.schema import SCHEMA_VERSION
from codira_backend_sqlite.sqlite_support import (
    _clear_index_tables,
    _count_indexed_files,
    _count_reused_embeddings,
    _current_embedding_state_matches,
    _delete_indexed_file_data,
    _load_existing_file_analysis_inputs,
    _load_existing_file_hashes,
    _load_existing_file_ownership,
    _load_previous_embeddings_by_path,
    _process_pending_embedding_rows,
    _prune_orphaned_embeddings,
    _purge_skipped_docstring_issues,
    _rebuild_graph_indexes,
    _store_analysis,
)
from codira_backend_sqlite.sqlite_storage import get_db_path, init_db
from .sqlite_write_session import _SQLiteIndexWriteSession

_SQLITE_QUERY_PARAMETER_CHUNK_SIZE = 900


def _chunks(items: Sequence[str], size: int) -> tuple[tuple[str, ...], ...]:
    """
    Split values into bounded SQLite parameter batches.

    Parameters
    ----------
    items : collections.abc.Sequence[str]
        Ordered values to split.
    size : int
        Maximum number of values per batch.

    Returns
    -------
    tuple[tuple[str, ...], ...]
        Non-empty chunks preserving input order.
    """

    return tuple(
        tuple(items[index : index + size]) for index in range(0, len(items), size)
    )


if TYPE_CHECKING:
    from codira.contracts import BackendQueryConnection
    from collections.abc import Mapping
    from collections.abc import Sequence
    from pathlib import Path

    from codira.contracts import (
        IndexBackend,
        IndexWriteSession,
        VectorSetIdentity,
        VectorStore,
    )
    from codira.types import (
        ChannelResults,
        DocumentationChannelResults,
        DocumentationRow,
        DocstringIssueRow,
        EnumMemberRow,
        IncludeEdgeRow,
        OverloadRow,
        ReferenceSearchRow,
        SymbolRow,
    )

CallEdgeRow = tuple[
    str,
    str,
    str | None,
    str | None,
    str | None,
    str | None,
    str | None,
    str | None,
    int,
]
CallableRefRow = tuple[str, str, str | None, str | None, str | None, str | None, int]
EmbeddingInventoryRow = tuple[str, str, int, int]

__all__ = ["SQLiteIndexBackend", "build_backend"]


class SQLiteIndexBackend:
    """
    Concrete SQLite backend exposed from the package boundary.

    This backend keeps the existing SQLite schema and query semantics stable
    while concentrating indexing-side persistence behind the package-owned
    implementation.
    Parameters
    ----------
    None

    Returns
    -------
    None
        Instances provide package-owned persistence and query operations.
    """

    name = "sqlite"
    version = SCHEMA_VERSION

    def configuration_json_schema(self) -> Mapping[str, object]:
        """
        Return the SQLite backend configuration schema.

        Parameters
        ----------
        None

        Returns
        -------
        collections.abc.Mapping[str, object]
            Strict JSON Schema for SQLite backend options.
        """

        return plugin_json_schema({})

    def configure(self, config: Mapping[str, object]) -> None:
        """
        Apply SQLite backend configuration.

        Parameters
        ----------
        config : collections.abc.Mapping[str, object]
            Namespaced backend configuration table.

        Returns
        -------
        None
            SQLite currently has no backend-specific settings.
        """

        del config

    def begin_index_session(self, root: Path) -> IndexWriteSession:
        """
        Open the explicit write-side lifecycle for one indexing run.

        Parameters
        ----------
        root : pathlib.Path
            Repository root whose backend state will be mutated.

        Returns
        -------
        codira.contracts.IndexWriteSession
            Mutable session object used only by indexing flows.
        """
        return _SQLiteIndexWriteSession(self, root)

    def load_runtime_inventory(
        self,
        root: Path,
        *,
        conn: sqlite3.Connection | None = None,
    ) -> tuple[str, str, int] | None:
        """
        Return persisted backend and coverage metadata for the last index run.

        Parameters
        ----------
        root : pathlib.Path
            Repository root whose index should be queried.
        conn : sqlite3.Connection | None, optional
            Existing SQLite connection to reuse.

        Returns
        -------
        tuple[str, str, int] | None
            Stored ``(backend_name, backend_version, coverage_complete)``
            tuple, or ``None`` when no runtime inventory has been recorded.
        """
        owns_connection = conn is None
        if conn is None:
            conn = self.open_connection(root)
        try:
            row = conn.execute("""
                SELECT backend_name, backend_version, coverage_complete
                FROM index_runtime
                WHERE singleton = 1
                """).fetchone()
            if row is None:
                return None
            return (str(row[0]), str(row[1]), int(row[2]))
        finally:
            if owns_connection:
                conn.close()

    def load_analyzer_inventory(
        self,
        root: Path,
        *,
        conn: sqlite3.Connection | None = None,
    ) -> list[tuple[str, str, str]]:
        """
        Return persisted analyzer inventory for the last index run.

        Parameters
        ----------
        root : pathlib.Path
            Repository root whose index should be queried.
        conn : sqlite3.Connection | None, optional
            Existing SQLite connection to reuse.

        Returns
        -------
        list[tuple[str, str, str]]
            Stored analyzer rows as ``(name, version, discovery_globs_json)``
            ordered by analyzer name.
        """
        owns_connection = conn is None
        if conn is None:
            conn = self.open_connection(root)
        try:
            rows = conn.execute("""
                SELECT name, version, discovery_globs
                FROM index_analyzers
                ORDER BY name
                """).fetchall()
            return [
                (str(name), str(version), str(globs)) for name, version, globs in rows
            ]
        finally:
            if owns_connection:
                conn.close()

    def needs_maintenance(
        self,
        root: Path,
        *,
        conn: sqlite3.Connection | None = None,
    ) -> bool:
        """
        Report whether warm-index maintenance still needs one write session.

        Parameters
        ----------
        root : pathlib.Path
            Repository root whose index should be checked.
        conn : sqlite3.Connection | None, optional
            Existing SQLite connection to reuse.

        Returns
        -------
        bool
            ``True`` when stale shell docstring issues or orphaned embeddings
            still require mutation work.
        """
        owns_connection = conn is None
        if conn is None:
            conn = self.open_connection(root)
        try:
            row = conn.execute(
                """
                SELECT
                    EXISTS(
                        SELECT 1
                        FROM docstring_issues di
                        JOIN files f ON f.id = di.file_id
                        WHERE f.analyzer_name = 'bash'
                           OR f.path LIKE '%.sh'
                           OR f.path LIKE '%.bash'
                    ),
                    EXISTS(
                        SELECT 1
                        FROM embeddings e
                        WHERE e.object_type = 'symbol'
                          AND NOT EXISTS (
                              SELECT 1
                              FROM symbol_index s
                              WHERE s.id = e.object_id
                          )
                    )
                """
            ).fetchone()
            assert row is not None
            return bool(int(row[0])) or bool(int(row[1]))
        finally:
            if owns_connection:
                conn.close()

    def initialize(self, root: Path) -> None:
        """
        Prepare the repository-local SQLite database.

        Parameters
        ----------
        root : pathlib.Path
            Repository root whose backend state should exist.

        Returns
        -------
        None
            The SQLite schema is created or refreshed in place.

        Raises
        ------
        codira.contracts.BackendError
            If SQLite cannot create or refresh the schema.
        """
        try:
            init_db(root)
        except sqlite3.Error as exc:
            msg = str(exc)
            raise BackendError(msg) from exc

    def open_connection(self, root: Path) -> sqlite3.Connection:
        """
        Open a SQLite connection for one repository index.

        Parameters
        ----------
        root : pathlib.Path
            Repository root whose index database should be opened.

        Returns
        -------
        sqlite3.Connection
            Open SQLite connection.

        Raises
        ------
        codira.contracts.BackendError
            If SQLite cannot open or initialize the repository index.
        """
        if not get_db_path(root).exists():
            self.initialize(root)
        try:
            connection = sqlite3.connect(get_db_path(root))
            connection.execute("PRAGMA foreign_keys = ON")
            return connection
        except sqlite3.Error as exc:
            msg = str(exc)
            raise BackendError(msg) from exc

    def list_symbols_in_module(
        self,
        root: Path,
        module: str,
        *,
        prefix: str | None = None,
        limit: int = 20,
        conn: sqlite3.Connection | None = None,
    ) -> list[SymbolRow]:
        """
        Return indexed symbols belonging to one module.

        Parameters
        ----------
        root : pathlib.Path
            Repository root whose index should be queried.
        module : str
            Dotted module name to expand.
        prefix : str | None, optional
            Repo-root-relative path prefix used to restrict symbol files.
        limit : int, optional
            Maximum number of symbol rows to return.
        conn : sqlite3.Connection | None, optional
            Existing SQLite connection to reuse.

        Returns
        -------
        list[codira.types.SymbolRow]
            Indexed symbols belonging to the requested module.
        """
        owns_connection = conn is None
        if conn is None:
            conn = self.open_connection(root)
        try:
            normalized_prefix = normalize_prefix(root, prefix)
            prefix_sql, prefix_params = prefix_clause(normalized_prefix, "f.path")
            # nosemgrep: python.sqlalchemy.security.sqlalchemy-execute-raw-query.sqlalchemy-execute-raw-query
            rows = conn.execute(
                f"""
                SELECT s.type, s.module_name, s.name, f.path, s.lineno
                FROM symbol_index s
                JOIN files f
                  ON s.file_id = f.id
                WHERE s.module_name = ?
                {prefix_sql}
                ORDER BY s.module_name, s.name, s.type, f.path, s.lineno
                LIMIT ?
                """,
                (module, *prefix_params, limit),
            ).fetchall()
            return [
                (str(t), str(m), str(n), str(f), int(lineno))
                for t, m, n, f, lineno in rows
            ]
        finally:
            if owns_connection:
                conn.close()

    def find_symbol(
        self,
        root: Path,
        name: str,
        *,
        prefix: str | None = None,
        conn: sqlite3.Connection | None = None,
    ) -> list[SymbolRow]:
        """
        Find exact symbol-name matches in the index.

        Parameters
        ----------
        root : pathlib.Path
            Repository root whose index should be queried.
        name : str
            Exact symbol name to search for.
        prefix : str | None, optional
            Repo-root-relative path prefix used to restrict symbol files.
        conn : sqlite3.Connection | None, optional
            Existing SQLite connection to reuse.

        Returns
        -------
        list[codira.types.SymbolRow]
            Matching symbol rows ordered deterministically.
        """
        owns_connection = conn is None
        normalized_prefix = normalize_prefix(root, prefix)
        if conn is None:
            conn = self.open_connection(root)
        try:
            prefix_sql, prefix_params = prefix_clause(normalized_prefix, "f.path")
            # nosemgrep: python.sqlalchemy.security.sqlalchemy-execute-raw-query.sqlalchemy-execute-raw-query
            rows = conn.execute(
                f"""
                SELECT s.type, s.module_name, s.name, f.path, s.lineno
                FROM symbol_index s
                JOIN files f
                  ON s.file_id = f.id
                WHERE s.name = ?
                {prefix_sql}
                ORDER BY s.type, s.module_name, f.path, s.lineno
                """,
                (name, *prefix_params),
            ).fetchall()
            return [
                (str(t), str(m), str(n), str(f), int(lineno))
                for t, m, n, f, lineno in rows
            ]
        finally:
            if owns_connection:
                conn.close()

    def architecture_snapshot(
        self, root: Path, *, conn: BackendQueryConnection
    ) -> BackendArchitectureSnapshot:
        """Read architecture inventory and relations in four bulk queries.

        Parameters
        ----------
        root : pathlib.Path
            Indexed repository root.
        conn : BackendQueryConnection
            Caller-owned connection shared by every read.

        Returns
        -------
        BackendArchitectureSnapshot
            Ordered inventory and resolved relations without unused metrics.
        """
        symbols = conn.execute(
            """WITH ranked AS (
                SELECT s.type, s.module_name, s.name, f.path, s.lineno,
                    ROW_NUMBER() OVER (
                        PARTITION BY s.module_name, s.name
                        ORDER BY s.type, f.path, s.lineno
                    ) AS ordinal
                FROM symbol_index s JOIN files f ON f.id = s.file_id
            ) SELECT type, module_name, name, path, lineno FROM ranked
              WHERE ordinal = 1
              ORDER BY module_name, name, type, path, lineno LIMIT 1000000"""
        ).fetchall()
        imports = conn.execute(
            """SELECT m.name, i.name, i.kind, i.lineno
            FROM imports i JOIN modules m ON m.id = i.module_id
            ORDER BY m.name, i.name, i.kind, i.lineno"""
        ).fetchall()
        calls = conn.execute(
            """SELECT ce.caller_module, ce.caller_name, ce.caller_stable_id,
                ce.callee_module, ce.callee_name, ce.callee_stable_id,
                ce.external_target_kind,
                ce.external_target_name, ce.resolved
            FROM call_edges ce JOIN files f ON f.id = ce.caller_file_id
            WHERE ce.callee_module IS NOT NULL
            ORDER BY ce.caller_module, ce.caller_name,
                COALESCE(ce.callee_module, ''), COALESCE(ce.callee_name, ''),
                COALESCE(ce.external_target_kind, ''),
                COALESCE(ce.external_target_name, ''), ce.resolved"""
        ).fetchall()
        references = conn.execute(
            """SELECT cr.owner_module, cr.owner_name, cr.target_module,
                cr.target_name, cr.external_target_kind,
                cr.external_target_name, cr.resolved
            FROM callable_refs cr JOIN files f ON f.id = cr.owner_file_id
            WHERE cr.target_module IS NOT NULL
            ORDER BY cr.owner_module, cr.owner_name,
                COALESCE(cr.target_module, ''), COALESCE(cr.target_name, ''),
                COALESCE(cr.external_target_kind, ''),
                COALESCE(cr.external_target_name, ''), cr.resolved"""
        ).fetchall()
        return BackendArchitectureSnapshot(
            symbols=tuple(
                (str(kind), str(module), str(name), str(path), int(str(line)))
                for kind, module, name, path, line in symbols
            ),
            imports=tuple(
                (str(module), str(name), str(kind), int(str(line)))
                for module, name, kind, line in imports
            ),
            calls=tuple(
                (
                    str(module),
                    str(name),
                    None if caller_stable_id is None else str(caller_stable_id),
                    None if target_module is None else str(target_module),
                    None if target_name is None else str(target_name),
                    None if target_stable_id is None else str(target_stable_id),
                    None if target_kind is None else str(target_kind),
                    None if external is None else str(external),
                    int(str(resolved)),
                )
                for module, name, caller_stable_id, target_module, target_name, target_stable_id, target_kind, external, resolved in calls
            ),
            references=tuple(
                (
                    str(module),
                    str(name),
                    None,
                    None if target_module is None else str(target_module),
                    None if target_name is None else str(target_name),
                    None,
                    None if target_kind is None else str(target_kind),
                    None if external is None else str(external),
                    int(str(resolved)),
                )
                for module, name, target_module, target_name, target_kind, external, resolved in references
            ),
        )

    def symbol_inventory(
        self,
        root: Path,
        *,
        prefix: str | None = None,
        include_tests: bool = False,
        limit: int = 1000,
        conn: sqlite3.Connection | None = None,
    ) -> list[BackendSymbolInventoryItem]:
        """
        Return indexed symbols with graph connectivity metrics.

        Parameters
        ----------
        root : pathlib.Path
            Repository root whose index should be queried.
        prefix : str | None, optional
            Repo-root-relative path prefix used to restrict symbol files.
        include_tests : bool, optional
            Whether symbols from ``tests`` modules are included.
        limit : int, optional
            Maximum number of rows to return after deterministic sorting.
        conn : sqlite3.Connection | None, optional
            Existing SQLite connection to reuse.

        Returns
        -------
        list[codira.contracts.BackendSymbolInventoryItem]
            Symbol inventory rows ordered deterministically.

        Raises
        ------
        ValueError
            If ``limit`` is negative.
        """
        if limit < 0:
            msg = "Limit must be non-negative."
            raise ValueError(msg)

        owns_connection = conn is None
        normalized_prefix = normalize_prefix(root, prefix)
        if conn is None:
            conn = self.open_connection(root)
        try:
            prefix_sql, prefix_params = prefix_clause(normalized_prefix, "f.path")
            test_sql = (
                ""
                if include_tests
                else "AND s.module_name != 'tests' AND s.module_name NOT LIKE 'tests.%'"
            )
            # nosemgrep: python.sqlalchemy.security.sqlalchemy-execute-raw-query.sqlalchemy-execute-raw-query
            rows = conn.execute(
                f"""
                SELECT s.type, s.module_name,
                       CASE WHEN COALESCE(fn.owner_name, c.name) IS NOT NULL
                            THEN COALESCE(fn.owner_name, c.name) || '.' || s.name
                            ELSE s.name END AS logical_name,
                       f.path, s.lineno
                FROM symbol_index s
                JOIN files f ON s.file_id = f.id
                LEFT JOIN modules owner ON owner.file_id = s.file_id
                LEFT JOIN functions fn
                  ON s.type = 'method' AND fn.module_id = owner.id
                 AND fn.name = s.name AND fn.lineno = s.lineno
                LEFT JOIN classes c ON c.id = fn.class_id
                WHERE 1 = 1
                {prefix_sql}
                {test_sql}
                ORDER BY s.module_name, logical_name, s.type, f.path, s.lineno
                """,
                tuple(prefix_params),
            ).fetchall()
            symbols: list[tuple[str, str, str, str, int]] = []
            seen_identities: set[tuple[str, str]] = set()
            for symbol_type, module_name, symbol_name, file_path, lineno in rows:
                identity = (str(module_name), str(symbol_name))
                if identity in seen_identities:
                    continue
                seen_identities.add(identity)
                symbols.append(
                    (
                        str(symbol_type),
                        identity[0],
                        identity[1],
                        str(file_path),
                        int(lineno),
                    )
                )

            limited_symbols = symbols[:limit]
            return [
                BackendSymbolInventoryItem(
                    symbol_type=symbol_type,
                    module=module_name,
                    name=symbol_name,
                    file=file_path,
                    lineno=lineno,
                    calls_out=self._symbol_metric(
                        conn,
                        "call_edges",
                        "caller_module",
                        "caller_name",
                        (module_name, symbol_name),
                    ),
                    calls_in=self._symbol_metric(
                        conn,
                        "call_edges",
                        "callee_module",
                        "callee_name",
                        (module_name, symbol_name),
                    ),
                    refs_out=self._symbol_metric(
                        conn,
                        "callable_refs",
                        "owner_module",
                        "owner_name",
                        (module_name, symbol_name),
                    ),
                    refs_in=self._symbol_metric(
                        conn,
                        "callable_refs",
                        "target_module",
                        "target_name",
                        (module_name, symbol_name),
                    ),
                )
                for symbol_type, module_name, symbol_name, file_path, lineno in limited_symbols
            ]
        finally:
            if owns_connection:
                conn.close()

    def module_imports(
        self,
        root: Path,
        module: str,
        *,
        conn: sqlite3.Connection | None = None,
    ) -> list[tuple[str, str, int]]:
        """Return normalized imports owned by one indexed module.

        Parameters
        ----------
        root : pathlib.Path
            Repository root whose index should be queried.
        module : str
            Indexed module name that owns the imports.
        conn : sqlite3.Connection | None, optional
            Existing SQLite connection to reuse.

        Returns
        -------
        list[tuple[str, str, int]]
            Ordered ``(name, kind, lineno)`` import rows.
        """
        owns_connection = conn is None
        if conn is None:
            conn = self.open_connection(root)
        try:
            rows = conn.execute(
                """
                SELECT i.name, i.kind, i.lineno
                FROM imports i
                JOIN modules m ON i.module_id = m.id
                WHERE m.name = ?
                ORDER BY i.name, i.kind, i.lineno
                """,
                (module,),
            ).fetchall()
            return [(str(name), str(kind), int(lineno)) for name, kind, lineno in rows]
        finally:
            if owns_connection:
                conn.close()

    def _symbol_metric(
        self,
        conn: sqlite3.Connection,
        table: str,
        module_column: str,
        name_column: str,
        symbol_identity: tuple[str, str],
    ) -> BackendGraphMetric:
        """
        Count graph edges for one symbol identity.

        Parameters
        ----------
        conn : sqlite3.Connection
            Open backend connection.
        table : {"call_edges", "callable_refs"}
            Graph table to aggregate.
        module_column : str
            Column storing the selected relation endpoint module.
        name_column : str
            Column storing the selected relation endpoint name.
        symbol_identity : tuple[str, str]
            Module and name components of the symbol identity.

        Returns
        -------
        codira.contracts.BackendGraphMetric
            Total and unresolved counts for the selected relation direction.
        """
        module_name, symbol_name = symbol_identity
        # nosemgrep: python.sqlalchemy.security.sqlalchemy-execute-raw-query.sqlalchemy-execute-raw-query
        row = conn.execute(
            f"""
            SELECT COUNT(*), COALESCE(SUM(CASE WHEN resolved = 0 THEN 1 ELSE 0 END), 0)
            FROM {table}
            WHERE {module_column} = ?
              AND {name_column} = ?
            """,
            (module_name, symbol_name),
        ).fetchone()
        if row is None:
            return BackendGraphMetric(total=0, unresolved=0)
        return BackendGraphMetric(total=int(row[0]), unresolved=int(row[1]))

    def find_symbol_overloads(
        self,
        root: Path,
        symbol: SymbolRow,
        *,
        conn: sqlite3.Connection | None = None,
    ) -> list[OverloadRow]:
        """
        Return overload metadata attached to one canonical callable symbol.

        Parameters
        ----------
        root : pathlib.Path
            Repository root whose index should be queried.
        symbol : codira.types.SymbolRow
            Canonical function or method symbol row.
        conn : sqlite3.Connection | None, optional
            Existing SQLite connection to reuse.

        Returns
        -------
        list[codira.types.OverloadRow]
            Ordered overload metadata rows for the symbol.
        """
        symbol_type, module_name, symbol_name, file_path, lineno = symbol
        if symbol_type not in {"function", "method"}:
            return []

        owns_connection = conn is None
        if conn is None:
            conn = self.open_connection(root)
        try:
            rows = conn.execute(
                """
                SELECT
                    o.stable_id,
                    o.parent_stable_id,
                    o.ordinal,
                    o.signature,
                    o.lineno,
                    o.end_lineno,
                    o.docstring
                FROM overloads o
                JOIN functions fn
                  ON o.function_id = fn.id
                JOIN modules m
                  ON fn.module_id = m.id
                JOIN files f
                  ON m.file_id = f.id
                WHERE f.path = ?
                  AND m.name = ?
                  AND fn.name = ?
                  AND fn.lineno = ?
                  AND fn.is_method = ?
                ORDER BY o.lineno, o.ordinal
                """,
                (
                    file_path,
                    module_name,
                    symbol_name,
                    lineno,
                    1 if symbol_type == "method" else 0,
                ),
            ).fetchall()
            return [
                (
                    str(stable_id),
                    str(parent_stable_id),
                    int(ordinal),
                    str(signature),
                    int(overload_lineno),
                    None if end_lineno is None else int(end_lineno),
                    None if docstring is None else str(docstring),
                )
                for (
                    stable_id,
                    parent_stable_id,
                    ordinal,
                    signature,
                    overload_lineno,
                    end_lineno,
                    docstring,
                ) in rows
            ]
        finally:
            if owns_connection:
                conn.close()

    def find_symbol_enum_members(
        self,
        root: Path,
        symbol: SymbolRow,
        *,
        conn: sqlite3.Connection | None = None,
    ) -> list[EnumMemberRow]:
        """
        Return enum-member metadata attached to one canonical enum symbol.

        Parameters
        ----------
        root : pathlib.Path
            Repository root whose index should be queried.
        symbol : codira.types.SymbolRow
            Canonical enum symbol row.
        conn : sqlite3.Connection | None, optional
            Existing SQLite connection to reuse.

        Returns
        -------
        list[codira.types.EnumMemberRow]
            Ordered enum-member metadata rows for the symbol.
        """
        symbol_type, module_name, symbol_name, file_path, lineno = symbol
        if symbol_type != "enum":
            return []

        owns_connection = conn is None
        if conn is None:
            conn = self.open_connection(root)
        try:
            rows = conn.execute(
                """
                SELECT
                    stable_id,
                    parent_stable_id,
                    ordinal,
                    name,
                    signature,
                    lineno
                FROM enum_members
                WHERE file_id = (
                    SELECT id
                    FROM files
                    WHERE path = ?
                )
                  AND module_name = ?
                  AND symbol_name = ?
                  AND symbol_lineno = ?
                ORDER BY ordinal, lineno, name
                """,
                (
                    file_path,
                    module_name,
                    symbol_name,
                    lineno,
                ),
            ).fetchall()
            return [
                (
                    str(stable_id),
                    str(parent_stable_id),
                    int(ordinal),
                    str(member_name),
                    str(signature),
                    int(member_lineno),
                )
                for (
                    stable_id,
                    parent_stable_id,
                    ordinal,
                    member_name,
                    signature,
                    member_lineno,
                ) in rows
            ]
        finally:
            if owns_connection:
                conn.close()

    def docstring_issues(
        self,
        root: Path,
        *,
        prefix: str | None = None,
        symbol_names: Sequence[str] | None = None,
        conn: sqlite3.Connection | None = None,
    ) -> list[DocstringIssueRow]:
        """
        Return indexed docstring validation issues.

        Parameters
        ----------
        root : pathlib.Path
            Repository root whose index should be queried.
        prefix : str | None, optional
            Repo-root-relative path prefix used to restrict issue ownership.
        symbol_names : collections.abc.Sequence[str] | None, optional
            Symbol names used to restrict issue ownership before backend row
            expansion.
        conn : sqlite3.Connection | None, optional
            Existing SQLite connection to reuse.

        Returns
        -------
        list[codira.types.DocstringIssueRow]
            Issue rows with issue text, stable identity, and defining
            location metadata.
        """
        owns_connection = conn is None
        normalized_prefix = normalize_prefix(root, prefix)
        normalized_symbol_names = tuple(dict.fromkeys(symbol_names or ()))
        if symbol_names is not None and not normalized_symbol_names:
            return []
        if conn is None:
            conn = self.open_connection(root)
        try:
            prefix_sql, prefix_params = prefix_clause(normalized_prefix, "f.path")
            symbol_filter_sql = ""
            symbol_filter_params: tuple[str, ...] = ()
            if normalized_symbol_names:
                placeholders = ", ".join("?" for _ in normalized_symbol_names)
                symbol_filter_sql = f"""
                AND (
                    fn.name IN ({placeholders})
                    OR (cls.name || '.' || fn.name) IN ({placeholders})
                    OR cls.name IN ({placeholders})
                    OR mod.name IN ({placeholders})
                )
                """
                symbol_filter_params = normalized_symbol_names * 4
            # nosemgrep: python.sqlalchemy.security.sqlalchemy-execute-raw-query.sqlalchemy-execute-raw-query
            rows = conn.execute(
                f"""
                SELECT
                    di.issue_type,
                    di.message,
                    di.audit_language,
                    di.audit_plugin_name,
                    di.audit_plugin_version,
                    di.convention_name,
                    di.convention_version,
                    di.rule_id,
                    di.severity,
                    COALESCE(si_fn.stable_id, si_cls.stable_id, si_mod.stable_id, '') AS stable_id,
                    CASE
                        WHEN di.function_id IS NOT NULL AND fn.is_method = 1 THEN 'method'
                        WHEN di.function_id IS NOT NULL THEN 'function'
                        WHEN di.class_id IS NOT NULL THEN 'class'
                        ELSE 'module'
                    END AS symbol_type,
                    COALESCE(fn_mod.name, cls_mod.name, mod.name, '') AS module_name,
                    CASE
                        WHEN di.function_id IS NOT NULL AND fn.is_method = 1
                            THEN COALESCE(fn.owner_name, cls.name) || '.' || fn.name
                        WHEN di.function_id IS NOT NULL THEN fn.name
                        WHEN di.class_id IS NOT NULL THEN cls.name
                        ELSE COALESCE(mod.name, '')
                    END AS symbol_name,
                    f.path,
                    CASE
                        WHEN di.function_id IS NOT NULL THEN fn.lineno
                        WHEN di.class_id IS NOT NULL THEN cls.lineno
                        ELSE 1
                    END AS lineno,
                    CASE
                        WHEN di.function_id IS NOT NULL THEN fn.end_lineno
                        WHEN di.class_id IS NOT NULL THEN cls.end_lineno
                        ELSE NULL
                    END AS end_lineno
                FROM docstring_issues di
                JOIN files f
                  ON di.file_id = f.id
                LEFT JOIN functions fn
                  ON di.function_id = fn.id
                LEFT JOIN classes cls
                  ON cls.id = COALESCE(di.class_id, fn.class_id)
                LEFT JOIN modules fn_mod
                  ON fn.module_id = fn_mod.id
                LEFT JOIN modules cls_mod
                  ON cls.module_id = cls_mod.id
                LEFT JOIN modules mod
                  ON di.module_id = mod.id
                LEFT JOIN symbol_index si_fn
                  ON di.function_id IS NOT NULL
                 AND si_fn.file_id = di.file_id
                 AND si_fn.type = CASE
                     WHEN fn.is_method = 1 THEN 'method'
                     ELSE 'function'
                 END
                 AND si_fn.module_name = fn_mod.name
                 AND si_fn.name = fn.name
                 AND si_fn.lineno = fn.lineno
                LEFT JOIN symbol_index si_cls
                  ON di.class_id IS NOT NULL
                 AND si_cls.file_id = di.file_id
                 AND si_cls.type = 'class'
                 AND si_cls.module_name = cls_mod.name
                 AND si_cls.name = cls.name
                 AND si_cls.lineno = cls.lineno
                LEFT JOIN symbol_index si_mod
                  ON di.module_id IS NOT NULL
                 AND si_mod.file_id = di.file_id
                 AND si_mod.type = 'module'
                 AND si_mod.module_name = mod.name
                 AND si_mod.name = mod.name
                 AND si_mod.lineno = 1
                WHERE 1 = 1
                {prefix_sql}
                {symbol_filter_sql}
                ORDER BY di.issue_type, f.path, lineno, di.message
                """,
                (*prefix_params, *symbol_filter_params),
            ).fetchall()
            return [
                (
                    str(issue_type),
                    str(message),
                    str(audit_language),
                    str(audit_plugin_name),
                    str(audit_plugin_version),
                    str(convention_name),
                    str(convention_version),
                    str(rule_id),
                    str(severity),
                    str(stable_id),
                    str(symbol_type),
                    str(module_name),
                    str(symbol_name),
                    str(file_path),
                    int(lineno),
                    None if end_lineno is None else int(end_lineno),
                )
                for (
                    issue_type,
                    message,
                    audit_language,
                    audit_plugin_name,
                    audit_plugin_version,
                    convention_name,
                    convention_version,
                    rule_id,
                    severity,
                    stable_id,
                    symbol_type,
                    module_name,
                    symbol_name,
                    file_path,
                    lineno,
                    end_lineno,
                ) in rows
            ]
        finally:
            if owns_connection:
                conn.close()

    def find_call_edges(
        self,
        request: BackendRelationQueryRequest,
    ) -> list[CallEdgeRow]:
        """
        Find exact call edges for a caller or callee logical name.

        Parameters
        ----------
        request : BackendRelationQueryRequest
            Exact relation lookup request.

        Returns
        -------
        list[tuple[str, str, str | None, str | None, str | None, str | None, int]]
            Matching call-edge rows ordered deterministically.
        """
        root = request.root
        name = request.name
        module = request.module
        incoming = request.incoming
        prefix = request.prefix
        conn = cast("sqlite3.Connection | None", request.conn)
        owns_connection = conn is None
        normalized_prefix = normalize_prefix(root, prefix)
        if conn is None:
            conn = self.open_connection(root)

        direction_column = "callee_name" if incoming else "caller_name"
        module_column = "callee_module" if incoming else "caller_module"
        stable_id_column = "callee_stable_id" if incoming else "caller_stable_id"
        prefix_sql, prefix_params = prefix_clause(normalized_prefix, "f.path")

        # nosemgrep: python.django.security.injection.tainted-sql-string.tainted-sql-string
        # nosemgrep: python.sqlalchemy.security.sqlalchemy-execute-raw-query.sqlalchemy-execute-raw-query
        query = f"""
            SELECT
                ce.caller_module,
                ce.caller_name,
                ce.caller_stable_id,
                ce.callee_module,
                ce.callee_name,
                ce.callee_stable_id,
                ce.external_target_kind,
                ce.external_target_name,
                ce.resolved
            FROM call_edges ce
            JOIN files f
              ON ce.caller_file_id = f.id
            WHERE {direction_column} = ?
            {prefix_sql}
        """
        params: list[str] = [name, *prefix_params]

        if module is not None:
            query += f" AND {module_column} = ?"
            params.append(module)
        if request.stable_id is not None:
            query += f" AND {stable_id_column} = ?"
            params.append(request.stable_id)

        query += """
            ORDER BY
                caller_module,
                caller_name,
                COALESCE(caller_stable_id, ''),
                COALESCE(callee_module, ''),
                COALESCE(callee_name, ''),
                COALESCE(callee_stable_id, ''),
                COALESCE(external_target_kind, ''),
                COALESCE(external_target_name, ''),
                resolved
        """

        try:
            rows = conn.execute(query, tuple(params)).fetchall()
            return [
                (
                    str(caller_module),
                    str(caller_name),
                    None if caller_stable_id is None else str(caller_stable_id),
                    None if callee_module is None else str(callee_module),
                    None if callee_name is None else str(callee_name),
                    None if callee_stable_id is None else str(callee_stable_id),
                    None if external_target_kind is None else str(external_target_kind),
                    None if external_target_name is None else str(external_target_name),
                    int(resolved),
                )
                for (
                    caller_module,
                    caller_name,
                    caller_stable_id,
                    callee_module,
                    callee_name,
                    callee_stable_id,
                    external_target_kind,
                    external_target_name,
                    resolved,
                ) in rows
            ]
        finally:
            if owns_connection:
                conn.close()

    def find_callable_refs(
        self,
        request: BackendRelationQueryRequest,
    ) -> list[CallableRefRow]:
        """
        Find exact callable-object references for an owner or target.

        Parameters
        ----------
        request : BackendRelationQueryRequest
            Exact relation lookup request.

        Returns
        -------
        list[tuple[str, str, str | None, str | None, str | None, str | None, int]]
            Matching callable-reference rows ordered deterministically.
        """
        root = request.root
        name = request.name
        module = request.module
        incoming = request.incoming
        prefix = request.prefix
        conn = cast("sqlite3.Connection | None", request.conn)
        owns_connection = conn is None
        normalized_prefix = normalize_prefix(root, prefix)
        if conn is None:
            conn = self.open_connection(root)

        direction_column = "target_name" if incoming else "owner_name"
        module_column = "target_module" if incoming else "owner_module"
        prefix_sql, prefix_params = prefix_clause(normalized_prefix, "f.path")

        # nosemgrep: python.django.security.injection.tainted-sql-string.tainted-sql-string
        # nosemgrep: python.sqlalchemy.security.sqlalchemy-execute-raw-query.sqlalchemy-execute-raw-query
        query = f"""
            SELECT
                cr.owner_module,
                cr.owner_name,
                cr.target_module,
                cr.target_name,
                cr.external_target_kind,
                cr.external_target_name,
                cr.resolved
            FROM callable_refs cr
            JOIN files f
              ON cr.owner_file_id = f.id
            WHERE {direction_column} = ?
            {prefix_sql}
        """
        params: list[str] = [name, *prefix_params]

        if module is not None:
            query += f" AND {module_column} = ?"
            params.append(module)

        query += """
            ORDER BY
                owner_module,
                owner_name,
                COALESCE(target_module, ''),
                COALESCE(target_name, ''),
                COALESCE(external_target_kind, ''),
                COALESCE(external_target_name, ''),
                resolved
        """

        try:
            rows = conn.execute(query, tuple(params)).fetchall()
            return [
                (
                    str(owner_module),
                    str(owner_name),
                    None if target_module is None else str(target_module),
                    None if target_name is None else str(target_name),
                    None if external_target_kind is None else str(external_target_kind),
                    None if external_target_name is None else str(external_target_name),
                    int(resolved),
                )
                for (
                    owner_module,
                    owner_name,
                    target_module,
                    target_name,
                    external_target_kind,
                    external_target_name,
                    resolved,
                ) in rows
            ]
        finally:
            if owns_connection:
                conn.close()

    def find_include_edges(
        self,
        request: BackendRelationQueryRequest,
    ) -> list[IncludeEdgeRow]:
        """
        Find exact include-like edges for an owner module or included target.

        Parameters
        ----------
        request : BackendRelationQueryRequest
            Exact relation lookup request.

        Returns
        -------
        list[codira.types.IncludeEdgeRow]
            Matching include-edge rows ordered deterministically as
            ``(owner_module, target_name, kind, lineno)`` tuples.
        """
        root = request.root
        name = request.name
        module = request.module
        incoming = request.incoming
        prefix = request.prefix
        conn = cast("sqlite3.Connection | None", request.conn)
        owns_connection = conn is None
        normalized_prefix = normalize_prefix(root, prefix)
        if conn is None:
            conn = self.open_connection(root)

        prefix_sql, prefix_params = prefix_clause(normalized_prefix, "f.path")
        # nosemgrep: python.django.security.injection.tainted-sql-string.tainted-sql-string
        # nosemgrep: python.sqlalchemy.security.sqlalchemy-execute-raw-query.sqlalchemy-execute-raw-query
        query = f"""
            SELECT
                m.name,
                i.name,
                i.kind,
                i.lineno
            FROM imports i
            JOIN modules m
              ON i.module_id = m.id
            JOIN files f
              ON m.file_id = f.id
            WHERE i.kind IN ('include_local', 'include_system')
            {prefix_sql}
        """
        params: list[str] = [*prefix_params]

        if incoming:
            query += " AND i.name = ?"
            params.append(name)
            if module is not None:
                query += " AND m.name = ?"
                params.append(module)
        else:
            query += " AND m.name = ?"
            params.append(name)

        query += """
            ORDER BY
                m.name,
                i.lineno,
                i.name,
                i.kind
        """

        try:
            rows = conn.execute(query, tuple(params)).fetchall()
            return [
                (str(owner_module), str(target_name), str(kind), int(lineno))
                for owner_module, target_name, kind, lineno in rows
            ]
        finally:
            if owns_connection:
                conn.close()

    def find_logical_symbols(
        self,
        root: Path,
        module_name: str,
        logical_name: str,
        *,
        prefix: str | None = None,
        stable_id: str | None = None,
        conn: sqlite3.Connection | None = None,
    ) -> list[SymbolRow]:
        """
        Resolve a logical callable name back to indexed symbol rows.

        Parameters
        ----------
        root : pathlib.Path
            Repository root whose index should be queried.
        module_name : str
            Dotted module that owns the logical symbol.
        logical_name : str
            Logical symbol identity such as ``helper`` or ``Class.method``.
        prefix : str | None, optional
            Repo-root-relative path prefix used to restrict symbol files.
        stable_id : str | None, optional
            Optional exact analyzer-owned identity used to select one symbol.
        conn : sqlite3.Connection | None, optional
            Existing SQLite connection to reuse.

        Returns
        -------
        list[codira.types.SymbolRow]
            Matching indexed symbol rows ordered deterministically.
        """
        owns_connection = conn is None
        normalized_prefix = normalize_prefix(root, prefix)
        if conn is None:
            conn = self.open_connection(root)

        try:
            if "." in logical_name:
                class_name, method_name = logical_name.rsplit(".", 1)
                prefix_sql, prefix_params = prefix_clause(normalized_prefix, "fp.path")
                stable_sql = " AND s.stable_id = ?" if stable_id is not None else ""
                # nosemgrep: python.sqlalchemy.security.sqlalchemy-execute-raw-query.sqlalchemy-execute-raw-query
                rows = conn.execute(
                    f"""
                    SELECT
                        s.type,
                        s.module_name,
                        s.name,
                        fp.path,
                        s.lineno
                    FROM functions fn
                    LEFT JOIN classes c
                      ON fn.class_id = c.id
                    JOIN modules m
                      ON fn.module_id = m.id
                    JOIN symbol_index s
                      ON s.type = 'method'
                     AND s.module_name = m.name
                     AND s.name = fn.name
                     AND s.lineno = fn.lineno
                    JOIN files fp
                      ON s.file_id = fp.id
                    WHERE m.name = ? AND COALESCE(fn.owner_name, c.name) = ? AND fn.name = ?
                    {stable_sql}
                    {prefix_sql}
                    ORDER BY fp.path, s.lineno, s.name
                    """,
                    (
                        module_name,
                        class_name,
                        method_name,
                        *([stable_id] if stable_id is not None else []),
                        *prefix_params,
                    ),
                ).fetchall()
            else:
                prefix_sql, prefix_params = prefix_clause(normalized_prefix, "f.path")
                stable_sql = " AND s.stable_id = ?" if stable_id is not None else ""
                # nosemgrep: python.sqlalchemy.security.sqlalchemy-execute-raw-query.sqlalchemy-execute-raw-query
                rows = conn.execute(
                    f"""
                    SELECT s.type, s.module_name, s.name, f.path, s.lineno
                    FROM symbol_index s
                    JOIN files f
                      ON s.file_id = f.id
                    WHERE s.module_name = ?
                      AND (s.name = ? OR (s.type = 'module' AND s.module_name = ?))
                      {stable_sql}
                    {prefix_sql}
                    ORDER BY s.type, s.module_name, f.path, s.lineno
                    """,
                    (
                        module_name,
                        logical_name,
                        logical_name,
                        *([stable_id] if stable_id is not None else []),
                        *prefix_params,
                    ),
                ).fetchall()

            return [
                (str(t), str(m), str(n), str(f), int(lineno))
                for t, m, n, f, lineno in rows
            ]
        finally:
            if owns_connection:
                conn.close()

    def logical_symbol_name(
        self,
        root: Path,
        symbol: SymbolRow,
        *,
        conn: sqlite3.Connection | None = None,
    ) -> str:
        """
        Return the logical graph identity for one indexed symbol row.

        Parameters
        ----------
        root : pathlib.Path
            Repository root whose index should be queried.
        symbol : codira.types.SymbolRow
            Indexed symbol row whose logical identity should be resolved.
        conn : sqlite3.Connection | None, optional
            Existing SQLite connection to reuse.

        Returns
        -------
        str
            Logical symbol identity used by call edges and callable references.
        """
        symbol_type, module_name, name, file_path, lineno = symbol
        if symbol_type != "method":
            return module_name if symbol_type == "module" else name

        owns_connection = conn is None
        if conn is None:
            conn = self.open_connection(root)

        try:
            row = conn.execute(
                """
                SELECT COALESCE(f.owner_name, c.name)
                FROM functions f
                LEFT JOIN classes c
                  ON f.class_id = c.id
                JOIN modules m
                  ON f.module_id = m.id
                JOIN files source ON source.id = m.file_id
                WHERE m.name = ? AND f.name = ? AND f.lineno = ?
                  AND source.path = ?
                ORDER BY c.name
                LIMIT 1
                """,
                (module_name, name, lineno, file_path),
            ).fetchone()
            if row is None or row[0] is None:
                return name
            return f"{str(row[0])}.{name}"
        finally:
            if owns_connection:
                conn.close()

    def embedding_inventory(
        self,
        root: Path,
        *,
        conn: sqlite3.Connection | None = None,
    ) -> list[EmbeddingInventoryRow]:
        """
        Return stored embedding inventory grouped by backend metadata.

        Parameters
        ----------
        root : pathlib.Path
            Repository root whose index should be queried.
        conn : sqlite3.Connection | None, optional
            Existing SQLite connection to reuse.

        Returns
        -------
        list[tuple[str, str, int, int]]
            Rows as ``(backend, version, dim, count)`` ordered deterministically.
        """
        owns_connection = conn is None
        if conn is None:
            conn = self.open_connection(root)
        try:
            rows = conn.execute("""
                SELECT backend, version, dim, COUNT(*)
                FROM embeddings
                GROUP BY backend, version, dim
                ORDER BY backend, version, dim
                """).fetchall()
            return [
                (str(backend), str(version), int(dim), int(count))
                for backend, version, dim, count in rows
            ]
        finally:
            if owns_connection:
                conn.close()

    def find_reference_rows(
        self,
        root: Path,
        name: str,
        *,
        prefix: str | None = None,
        conn: sqlite3.Connection | None = None,
    ) -> list[ReferenceSearchRow]:
        """
        Return stored non-import lines containing one symbol name.

        Parameters
        ----------
        root : pathlib.Path
            Repository root whose index should be queried.
        name : str
            Symbol name to search as a simple substring.
        prefix : str | None, optional
            Repo-root-relative path prefix used to restrict candidate files.
        conn : sqlite3.Connection | None, optional
            Existing SQLite connection to reuse.

        Returns
        -------
        list[codira.types.ReferenceSearchRow]
            Matching stored rows ordered by file path and line number.
        """
        owns_connection = conn is None
        normalized_prefix = normalize_prefix(root, prefix)
        if conn is None:
            conn = self.open_connection(root)

        try:
            prefix_sql, prefix_params = prefix_clause(normalized_prefix, "f.path")
            # nosemgrep: python.sqlalchemy.security.sqlalchemy-execute-raw-query.sqlalchemy-execute-raw-query
            rows = conn.execute(
                f"""
                SELECT f.path, rsl.lineno, rsl.line_text
                FROM reference_scan_lines rsl
                JOIN files f
                  ON rsl.file_id = f.id
                WHERE instr(rsl.line_text, ?) > 0
                {prefix_sql}
                ORDER BY f.path, rsl.lineno
                LIMIT 50
                """,
                (name, *prefix_params),
            ).fetchall()
            return [
                (str(file_path), int(lineno), str(line_text))
                for file_path, lineno, line_text in rows
            ]
        finally:
            if owns_connection:
                conn.close()

    def find_reference_rows_for_names(
        self,
        root: Path,
        names: Sequence[str],
        *,
        prefix: str | None = None,
        conn: sqlite3.Connection | None = None,
    ) -> list[ReferenceSearchRow]:
        """Return rows containing any requested symbol name in one table scan.

        Parameters
        ----------
        root : pathlib.Path
            Repository root whose index should be queried.
        names : collections.abc.Sequence[str]
            Symbol names matched with simple substring semantics.
        prefix : str | None, optional
            Repo-root-relative path prefix used to restrict candidate files.
        conn : sqlite3.Connection | None, optional
            Existing SQLite connection to reuse.

        Returns
        -------
        list[codira.types.ReferenceSearchRow]
            Matching rows ordered by file path and line number.
        """
        search_names = tuple(sorted(set(names)))
        if not search_names:
            return []
        owns_connection = conn is None
        normalized_prefix = normalize_prefix(root, prefix)
        if conn is None:
            conn = self.open_connection(root)
        try:
            prefix_sql, prefix_params = prefix_clause(normalized_prefix, "f.path")
            predicates = " OR ".join(
                "instr(rsl.line_text, ?) > 0" for _ in search_names
            )
            rows = conn.execute(
                f"""
                SELECT f.path, rsl.lineno, rsl.line_text
                FROM reference_scan_lines rsl
                JOIN files f ON rsl.file_id = f.id
                WHERE ({predicates})
                {prefix_sql}
                ORDER BY f.path, rsl.lineno
                """,
                (*search_names, *prefix_params),
            ).fetchall()
            return [(str(path), int(line), str(text)) for path, line, text in rows]
        finally:
            if owns_connection:
                conn.close()

    def embedding_candidates(
        self,
        request: BackendEmbeddingCandidatesRequest,
    ) -> ChannelResults:
        """
        Return ranked symbol candidates using stored embedding similarity.

        Parameters
        ----------
        request : BackendEmbeddingCandidatesRequest
            Embedding candidate lookup request.

        Returns
        -------
        codira.types.ChannelResults
            Ranked symbol candidates ordered by descending similarity and stable
            symbol identity.
        """
        from codira.semantic.search import embedding_candidates

        return embedding_candidates(request)

    def documentation_candidates(
        self,
        request: BackendDocumentationCandidatesRequest,
    ) -> DocumentationChannelResults:
        """
        Return ranked documentation candidates using stored embedding similarity.

        Parameters
        ----------
        request : BackendDocumentationCandidatesRequest
            Documentation candidate lookup request.

        Returns
        -------
        codira.types.DocumentationChannelResults
            Ranked documentation candidates ordered deterministically.
        """
        from codira.semantic.search import documentation_candidates

        return documentation_candidates(request)

    def resolve_embedding_scores(
        self,
        request: BackendResolveEmbeddingScoresRequest,
    ) -> list[SimilarityResolvedCandidate]:
        """
        Resolve vector-store symbol scores to structural rows.

        Parameters
        ----------
        request : codira.contracts.BackendResolveEmbeddingScoresRequest
            Resolution request carrying vector-store scores.

        Returns
        -------
        codira.types.ChannelResults
            Ranked symbol candidates ordered deterministically.
        """
        if not request.candidates:
            return []
        conn = cast("sqlite3.Connection | None", request.conn)
        owns_connection = conn is None
        normalized_prefix = normalize_prefix(request.root, request.prefix)
        if conn is None:
            conn = self.open_connection(request.root)
        try:
            stable_ids = list(
                dict.fromkeys(candidate.stable_id for candidate in request.candidates)
            )
            prefix_sql, prefix_params = prefix_clause(normalized_prefix, "f.path")
            rows: list[sqlite3.Row | tuple[object, ...]] = []
            for stable_id_chunk in _chunks(
                stable_ids,
                _SQLITE_QUERY_PARAMETER_CHUNK_SIZE,
            ):
                placeholders = ",".join("?" for _item in stable_id_chunk)
                rows.extend(
                    conn.execute(
                        f"""
                        SELECT s.stable_id, s.type, s.module_name, s.name, f.path, s.lineno
                        FROM symbol_index s
                        JOIN files f ON s.file_id = f.id
                        WHERE s.stable_id IN ({placeholders})
                        {prefix_sql}
                        ORDER BY s.stable_id
                        """,
                        (*stable_id_chunk, *prefix_params),
                    ).fetchall()
                )
            rows_by_stable_id: dict[str, SymbolRow] = {
                str(stable_id): (
                    str(symbol_type),
                    str(module_name),
                    str(symbol_name),
                    str(file_path),
                    int(str(lineno)),
                )
                for stable_id, symbol_type, module_name, symbol_name, file_path, lineno in rows
            }
            resolved = [
                SimilarityResolvedCandidate(
                    candidate,
                    rows_by_stable_id[candidate.stable_id],
                )
                for candidate in request.candidates
                if candidate.stable_id in rows_by_stable_id
            ]
            resolved.sort(
                key=lambda item: (
                    -item.candidate.score,
                    cast("SymbolRow", item.record)[1],
                    cast("SymbolRow", item.record)[2],
                    cast("SymbolRow", item.record)[3],
                    cast("SymbolRow", item.record)[4],
                    cast("SymbolRow", item.record)[0],
                )
            )
            return resolved[: request.limit]
        finally:
            if owns_connection:
                conn.close()

    def resolve_documentation_scores(
        self,
        request: BackendResolveDocumentationScoresRequest,
    ) -> list[SimilarityResolvedCandidate]:
        """
        Resolve vector-store documentation scores to structural rows.

        Parameters
        ----------
        request : codira.contracts.BackendResolveDocumentationScoresRequest
            Resolution request carrying vector-store scores.

        Returns
        -------
        codira.types.DocumentationChannelResults
            Ranked documentation candidates ordered deterministically.
        """
        if not request.candidates:
            return []
        conn = cast("sqlite3.Connection | None", request.conn)
        owns_connection = conn is None
        normalized_prefix = normalize_prefix(request.root, request.prefix)
        if conn is None:
            conn = self.open_connection(request.root)
        try:
            stable_ids = list(
                dict.fromkeys(candidate.stable_id for candidate in request.candidates)
            )
            prefix_sql, prefix_params = prefix_clause(normalized_prefix, "f.path")
            rows: list[sqlite3.Row | tuple[object, ...]] = []
            for stable_id_chunk in _chunks(
                stable_ids,
                _SQLITE_QUERY_PARAMETER_CHUNK_SIZE,
            ):
                placeholders = ",".join("?" for _item in stable_id_chunk)
                rows.extend(
                    conn.execute(
                        f"""
                        SELECT
                            d.stable_id,
                            d.kind,
                            d.source_format,
                            f.path,
                            d.lineno,
                            d.end_lineno,
                            d.title,
                            d.heading_path,
                            d.text
                        FROM documentation_artifacts d
                        JOIN files f ON d.file_id = f.id
                        WHERE d.stable_id IN ({placeholders})
                        {prefix_sql}
                        ORDER BY d.stable_id
                        """,
                        (*stable_id_chunk, *prefix_params),
                    ).fetchall()
                )
            rows_by_stable_id: dict[str, DocumentationRow] = {
                str(stable_id): (
                    str(stable_id),
                    str(kind),
                    str(source_format),
                    str(file_path),
                    int(str(lineno)),
                    None if end_lineno is None else int(str(end_lineno)),
                    str(title),
                    tuple(str(part) for part in json.loads(str(heading_path))),
                    str(text),
                )
                for (
                    stable_id,
                    kind,
                    source_format,
                    file_path,
                    lineno,
                    end_lineno,
                    title,
                    heading_path,
                    text,
                ) in rows
            }
            resolved = [
                SimilarityResolvedCandidate(
                    candidate,
                    rows_by_stable_id[candidate.stable_id],
                )
                for candidate in request.candidates
                if candidate.stable_id in rows_by_stable_id
            ]
            resolved.sort(
                key=lambda item: (
                    -item.candidate.score,
                    cast("DocumentationRow", item.record)[3],
                    cast("DocumentationRow", item.record)[4],
                    cast("DocumentationRow", item.record)[0],
                )
            )
            return resolved[: request.limit]
        finally:
            if owns_connection:
                conn.close()

    def prune_orphaned_embeddings(
        self,
        root: Path,
        *,
        conn: sqlite3.Connection | None = None,
    ) -> None:
        """
        Remove embedding rows whose owning symbol no longer exists.

        Parameters
        ----------
        root : pathlib.Path
            Repository root whose index should be cleaned.
        conn : sqlite3.Connection | None, optional
            Existing SQLite connection to reuse.

        Returns
        -------
        None
            Orphaned embedding rows are removed in place.
        """
        owns_connection = conn is None
        if conn is None:
            conn = self.open_connection(root)
        try:
            _prune_orphaned_embeddings(conn)
            if owns_connection:
                conn.commit()
        finally:
            if owns_connection:
                conn.close()

    def load_existing_file_hashes(
        self,
        root: Path,
        *,
        conn: sqlite3.Connection | None = None,
    ) -> dict[str, str]:
        """
        Load indexed file hashes used for incremental reuse decisions.

        Parameters
        ----------
        root : pathlib.Path
            Repository root whose index should be queried.
        conn : sqlite3.Connection | None, optional
            Existing SQLite connection to reuse.

        Returns
        -------
        dict[str, str]
            Indexed file hashes keyed by absolute file path.
        """
        owns_connection = conn is None
        if conn is None:
            conn = self.open_connection(root)
        try:
            return _load_existing_file_hashes(conn)
        finally:
            if owns_connection:
                conn.close()

    def load_existing_file_analysis_inputs(
        self,
        root: Path,
        *,
        conn: sqlite3.Connection | None = None,
    ) -> dict[str, str]:
        """Read persisted external analysis identities independently of hashes.

        Parameters
        ----------
        root : pathlib.Path
            Repository whose file rows are queried.
        conn : sqlite3.Connection | None, optional
            Existing backend connection to reuse without closing it.

        Returns
        -------
        dict[str, str]
            Input identity keyed by absolute source path.
        """
        owns_connection = conn is None
        if conn is None:
            conn = self.open_connection(root)
        try:
            return _load_existing_file_analysis_inputs(conn)
        finally:
            if owns_connection:
                conn.close()

    def count_indexed_files(
        self,
        root: Path,
        *,
        conn: sqlite3.Connection | None = None,
    ) -> int:
        """
        Count files currently recorded in the index.

        Parameters
        ----------
        root : pathlib.Path
            Repository root whose index should be queried.
        conn : sqlite3.Connection | None, optional
            Existing SQLite connection to reuse.

        Returns
        -------
        int
            Number of indexed file rows.
        """
        owns_connection = conn is None
        if conn is None:
            conn = self.open_connection(root)
        try:
            return _count_indexed_files(conn)
        finally:
            if owns_connection:
                conn.close()

    def load_existing_file_ownership(
        self,
        root: Path,
        *,
        conn: sqlite3.Connection | None = None,
    ) -> dict[str, tuple[str, str]]:
        """
        Load analyzer ownership for indexed files.

        Parameters
        ----------
        root : pathlib.Path
            Repository root whose index should be queried.
        conn : sqlite3.Connection | None, optional
            Existing SQLite connection to reuse.

        Returns
        -------
        dict[str, tuple[str, str]]
            Persisted analyzer ownership keyed by absolute file path.
        """
        owns_connection = conn is None
        if conn is None:
            conn = self.open_connection(root)
        try:
            return _load_existing_file_ownership(conn)
        finally:
            if owns_connection:
                conn.close()

    def current_embedding_state_matches(
        self,
        root: Path,
        *,
        embedding_backend: EmbeddingBackendSpec,
        conn: sqlite3.Connection | None = None,
    ) -> bool:
        """
        Check whether persisted embeddings match the active embedding backend.

        Parameters
        ----------
        root : pathlib.Path
            Repository root whose index should be queried.
        embedding_backend : EmbeddingBackendSpec
            Active embedding backend metadata.
        vector_store : codira.contracts.VectorStore | None, optional
            Active separated vector-store plugin used for materialized vectors.
        vector_set_identity : codira.contracts.VectorSetIdentity | None, optional
            Active vector-set identity for separated vector-store writes.
        vector_store_config : collections.abc.Mapping[str, object] | None, optional
            Vector-store-specific configuration table.
        conn : sqlite3.Connection | None, optional
            Existing SQLite connection to reuse.

        Returns
        -------
        bool
            ``True`` when the persisted embedding metadata matches.
        """
        owns_connection = conn is None
        if conn is None:
            conn = self.open_connection(root)
        try:
            return _current_embedding_state_matches(conn, embedding_backend)
        finally:
            if owns_connection:
                conn.close()

    def delete_paths(
        self,
        root: Path,
        *,
        paths: list[str],
        conn: sqlite3.Connection | None = None,
    ) -> None:
        """
        Remove persisted rows owned by the supplied file paths.

        Parameters
        ----------
        root : pathlib.Path
            Repository root whose index should be updated.
        paths : list[str]
            Absolute file paths to remove.
        conn : sqlite3.Connection | None, optional
            Existing SQLite connection to reuse.

        Returns
        -------
        None
            Matching persisted rows are removed in place.
        """
        owns_connection = conn is None
        if conn is None:
            conn = self.open_connection(root)
        try:
            for path in sorted(paths):
                _delete_indexed_file_data(conn, path)
            if owns_connection:
                conn.commit()
        finally:
            if owns_connection:
                conn.close()

    def clear_index(
        self,
        root: Path,
        *,
        conn: sqlite3.Connection | None = None,
    ) -> None:
        """
        Remove all indexed artifacts from SQLite storage.

        Parameters
        ----------
        root : pathlib.Path
            Repository root whose index should be cleared.
        conn : sqlite3.Connection | None, optional
            Existing SQLite connection to reuse.

        Returns
        -------
        None
            Indexed rows are deleted in place.
        """
        owns_connection = conn is None
        if conn is None:
            conn = self.open_connection(root)
        try:
            _clear_index_tables(conn)
            if owns_connection:
                conn.commit()
        finally:
            if owns_connection:
                conn.close()

    def purge_skipped_docstring_issues(
        self,
        root: Path,
        *,
        conn: sqlite3.Connection | None = None,
    ) -> None:
        """
        Remove legacy docstring issues for files excluded from audit policy.

        Parameters
        ----------
        root : pathlib.Path
            Repository root whose index should be cleaned.
        conn : sqlite3.Connection | None, optional
            Existing SQLite connection to reuse.

        Returns
        -------
        None
            Matching issue rows are deleted in place.
        """
        owns_connection = conn is None
        if conn is None:
            conn = self.open_connection(root)
        try:
            _purge_skipped_docstring_issues(conn)
            if owns_connection:
                conn.commit()
        finally:
            if owns_connection:
                conn.close()

    def load_previous_embeddings_by_path(
        self,
        root: Path,
        *,
        paths: list[str],
        embedding_backend: EmbeddingBackendSpec,
        conn: sqlite3.Connection | None = None,
    ) -> dict[str, dict[str, StoredEmbeddingRow]]:
        """
        Load reusable stored symbol embeddings for paths being replaced.

        Parameters
        ----------
        root : pathlib.Path
            Repository root whose index should be queried.
        paths : list[str]
            Absolute file paths selected for replacement.
        embedding_backend : EmbeddingBackendSpec
            Active embedding backend metadata.
        vector_store : codira.contracts.VectorStore | None, optional
            Active separated vector-store plugin used for materialized vectors.
        vector_set_identity : codira.contracts.VectorSetIdentity | None, optional
            Active vector-set identity for separated vector-store writes.
        vector_store_config : collections.abc.Mapping[str, object] | None, optional
            Vector-store-specific configuration table.
        conn : sqlite3.Connection | None, optional
            Existing SQLite connection to reuse.

        Returns
        -------
        dict[str, dict[str, codira.contracts.StoredEmbeddingRow]]
            Stored embeddings grouped by absolute file path.
        """
        owns_connection = conn is None
        if conn is None:
            conn = self.open_connection(root)
        try:
            return _load_previous_embeddings_by_path(
                conn,
                list(paths),
                backend=embedding_backend,
            )
        finally:
            if owns_connection:
                conn.close()

    def count_reusable_embeddings(
        self,
        root: Path,
        *,
        paths: list[str],
        conn: sqlite3.Connection | None = None,
    ) -> int:
        """
        Count semantic artifacts reused for unchanged paths.

        Parameters
        ----------
        root : pathlib.Path
            Repository root whose index should be queried.
        paths : list[str]
            Absolute file paths considered reusable.
        conn : sqlite3.Connection | None, optional
            Existing SQLite connection to reuse.

        Returns
        -------
        int
            Number of reusable embedding rows.
        """
        owns_connection = conn is None
        if conn is None:
            conn = self.open_connection(root)
        try:
            return _count_reused_embeddings(conn, paths)
        finally:
            if owns_connection:
                conn.close()

    def process_pending_embeddings(
        self,
        root: Path,
        *,
        embedding_backend: EmbeddingBackendSpec,
        vector_store: VectorStore | None = None,
        vector_set_identity: VectorSetIdentity | None = None,
        vector_store_config: Mapping[str, object] | None = None,
        conn: sqlite3.Connection | None = None,
    ) -> tuple[int, int]:
        """
        Compute pending embeddings with bounded, resumable owned transactions.

        Parameters
        ----------
        root : pathlib.Path
            Repository root whose pending embedding rows should be processed.
        embedding_backend : EmbeddingBackendSpec
            Active embedding backend metadata.
        vector_store : codira.contracts.VectorStore | None, optional
            Active separated vector-store plugin used for materialized vectors.
        vector_set_identity : codira.contracts.VectorSetIdentity | None, optional
            Active vector-set identity for separated vector-store writes.
        vector_store_config : collections.abc.Mapping[str, object] | None, optional
            Vector-store-specific configuration table.
        conn : sqlite3.Connection | None, optional
            Existing SQLite connection to reuse without committing it.

        Returns
        -------
        tuple[int, int]
            ``(recomputed, reused)`` counts for processed pending rows.

        Raises
        ------
        BaseException
            Processing or checkpointing fails, including operator interruption.
            The active owned batch is rolled back; borrowed transactions remain
            under caller control and completed owned batches remain durable.
        """
        owns_connection = conn is None
        if conn is None:
            conn = self.open_connection(root)
        recomputed = reused = 0
        try:
            batch_size = embedding_work_batch_size(root=root)
            profile = PendingEmbeddingProfile("sqlite")
            with profile.span("population.total"):
                while True:
                    try:
                        result = _process_pending_embedding_rows(
                            conn,
                            root,
                            backend=embedding_backend,
                            batch_size=batch_size,
                            pending_profile=profile,
                            vector_store=vector_store,
                            vector_set_identity=vector_set_identity,
                            vector_store_config={}
                            if vector_store_config is None
                            else vector_store_config,
                        )
                        if owns_connection:
                            with profile.span("checkpoint.commit", rows=sum(result)):
                                conn.commit()
                    except BaseException:
                        if owns_connection:
                            conn.rollback()
                        raise
                    recomputed += result[0]
                    reused += result[1]
                    if result == (0, 0):
                        return recomputed, reused
        finally:
            if owns_connection:
                conn.close()

    def persist_analysis(
        self,
        request: BackendPersistAnalysisRequest,
    ) -> tuple[int, int]:
        """
        Persist normalized artifacts for one analyzed file.

        Parameters
        ----------
        request : BackendPersistAnalysisRequest
            Persistence request carrying file metadata, normalized analysis,
            embedding backend metadata, reusable embeddings, and optional
            connection reuse.

        Returns
        -------
        tuple[int, int]
            ``(recomputed, reused)`` embedding counts for the file.

        Raises
        ------
        OSError
            If file-backed persistence fails while storing analyzed artifacts.
        codira.contracts.BackendError
            If SQLite rejects the persistence operation or transaction
            boundaries.
        RuntimeError
            If embedding persistence cannot complete for the analyzed file.
        ValueError
            If validated persistence inputs are semantically inconsistent.
        """
        root = request.root
        conn = cast("sqlite3.Connection | None", request.conn)
        owns_connection = conn is None
        if conn is None:
            conn = self.open_connection(root)
        active_backend = (
            get_embedding_backend(root=root)
            if request.embedding_backend is None
            else request.embedding_backend
        )
        try:
            if owns_connection:
                written = _store_analysis(
                    conn,
                    root,
                    request.file_metadata,
                    request.analysis,
                    backend=active_backend,
                    embedding_indexing=request.embedding_indexing,
                    embedding_metrics=request.embedding_metrics,
                    defer_embeddings=request.defer_embeddings,
                    previous_embeddings=cast(
                        "dict[str, StoredEmbeddingRow] | None",
                        request.previous_embeddings,
                    ),
                    vector_store=request.vector_store,
                    vector_set_identity=request.vector_set_identity,
                    vector_store_config=request.vector_store_config,
                )
            else:
                conn.execute("SAVEPOINT persist_analysis")
                try:
                    written = _store_analysis(
                        conn,
                        root,
                        request.file_metadata,
                        request.analysis,
                        backend=active_backend,
                        embedding_indexing=request.embedding_indexing,
                        embedding_metrics=request.embedding_metrics,
                        defer_embeddings=request.defer_embeddings,
                        previous_embeddings=cast(
                            "dict[str, StoredEmbeddingRow] | None",
                            request.previous_embeddings,
                        ),
                        vector_store=request.vector_store,
                        vector_set_identity=request.vector_set_identity,
                        vector_store_config=request.vector_store_config,
                    )
                except (OSError, sqlite3.Error, RuntimeError, ValueError):
                    conn.execute("ROLLBACK TO SAVEPOINT persist_analysis")
                    conn.execute("RELEASE SAVEPOINT persist_analysis")
                    raise
                else:
                    conn.execute("RELEASE SAVEPOINT persist_analysis")
        except sqlite3.Error as exc:
            msg = str(exc)
            raise BackendError(msg) from exc
        else:
            if owns_connection:
                conn.commit()
            return written
        finally:
            if owns_connection:
                conn.close()

    def rebuild_derived_indexes(
        self,
        root: Path,
        *,
        conn: sqlite3.Connection | None = None,
    ) -> None:
        """
        Rebuild derived graph tables after raw persistence.

        Parameters
        ----------
        root : pathlib.Path
            Repository root whose index should be finalized.
        conn : sqlite3.Connection | None, optional
            Existing SQLite connection to reuse.

        Returns
        -------
        None
            Derived SQLite tables are refreshed in place.
        """
        owns_connection = conn is None
        if conn is None:
            conn = self.open_connection(root)
        try:
            _rebuild_graph_indexes(conn)
            if owns_connection:
                conn.commit()
        finally:
            if owns_connection:
                conn.close()

    def persist_runtime_inventory(
        self,
        request: BackendRuntimeInventoryRequest,
    ) -> None:
        """
        Persist backend and analyzer inventory for one successful index run.

        Parameters
        ----------
        request : BackendRuntimeInventoryRequest
            Runtime inventory persistence request.

        Returns
        -------
        None
            Runtime inventory rows are replaced in place.

        Raises
        ------
        BackendError
            If SQLite rejects the inventory update.
        """
        root = request.root
        backend_name = request.backend_name
        backend_version = request.backend_version
        coverage_complete = request.coverage_complete
        analyzers = request.analyzers
        conn = cast("sqlite3.Connection | None", request.conn)
        owns_connection = conn is None
        if conn is None:
            conn = self.open_connection(root)
        try:
            conn.execute("DELETE FROM index_runtime")
            conn.execute("DELETE FROM index_analyzers")
            conn.execute(
                """
                INSERT INTO index_runtime(
                    singleton,
                    backend_name,
                    backend_version,
                    coverage_complete
                ) VALUES (?, ?, ?, ?)
                """,
                (1, backend_name, backend_version, int(coverage_complete)),
            )

            for analyzer in sorted(analyzers, key=lambda item: str(item.name)):
                conn.execute(
                    """
                    INSERT INTO index_analyzers(name, version, discovery_globs)
                    VALUES (?, ?, ?)
                    """,
                    (
                        str(analyzer.name),
                        str(analyzer.version),
                        analyzer_inventory_discovery_json(analyzer),
                    ),
                )
            if owns_connection:
                conn.commit()
        except sqlite3.Error as exc:
            msg = str(exc)
            raise BackendError(msg) from exc
        finally:
            if owns_connection:
                conn.close()

    def commit(self, root: Path, *, conn: sqlite3.Connection) -> None:
        """
        Commit pending writes on an open SQLite connection.

        Parameters
        ----------
        root : pathlib.Path
            Repository root associated with the connection.
        conn : sqlite3.Connection
            Open SQLite connection.

        Returns
        -------
        None
            Pending writes are committed.

        Raises
        ------
        codira.contracts.BackendError
            If SQLite rejects the pending transaction.
        """
        del root
        try:
            conn.commit()
        except sqlite3.Error as exc:
            msg = str(exc)
            raise BackendError(msg) from exc

    def close_connection(self, conn: sqlite3.Connection) -> None:
        """
        Close an open SQLite connection.

        Parameters
        ----------
        conn : sqlite3.Connection
            Open SQLite connection.

        Returns
        -------
        None
            The connection is closed.

        Raises
        ------
        codira.contracts.BackendError
            If SQLite rejects the close operation.
        """
        try:
            conn.close()
        except sqlite3.Error as exc:
            msg = str(exc)
            raise BackendError(msg) from exc


def build_backend() -> IndexBackend:
    """
    Build the first-party SQLite backend plugin instance.

    Parameters
    ----------
    None

    Returns
    -------
    codira.contracts.IndexBackend
        Active SQLite backend instance.
    """
    return cast("IndexBackend", SQLiteIndexBackend())
