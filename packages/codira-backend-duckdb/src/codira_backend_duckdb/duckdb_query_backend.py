"""DuckDB query and maintenance helpers for the production DuckDB backend.

Responsibilities
----------------
- Keep the production DuckDB backend self-contained at the package boundary.
- Provide the query, inventory, and maintenance surface used by the
  production backend implementation.
- Keep backend-local query logic out of codira-core.

Design principles
-----------------
The helper stays local to the DuckDB package so backend-specific query logic
remains package-owned and codira-core stays backend agnostic.

Architectural role
------------------
This module belongs to the **DuckDB backend plugin layer** and provides the
production query/maintenance helper surface used by the DuckDB backend.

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
from collections.abc import Sequence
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
from codira.plugin_config import analyzer_inventory_discovery_json
from codira.semantic.embeddings import EmbeddingBackendSpec, get_embedding_backend
from .schema import SCHEMA_VERSION
from .duckdb_query_graph import _validated_graph_identifier
from .duckdb_query_inventory import DuckDBQueryInventoryMixin
from . import duckdb_query_primitives as _query_primitives
from .duckdb_query_primitives import (
    _BackendCompatibleConnection,
    _backend_int,
    _duckdb_error_type,
)
from .duckdb_index_state import (
    _count_indexed_files,
    _current_embedding_state_matches,
    _load_existing_file_analysis_inputs,
    _load_existing_file_hashes,
    _load_existing_file_ownership,
)
from .duckdb_embedding_state import (
    _count_reused_embeddings,
    _load_previous_embeddings_by_path,
    _prune_orphaned_embeddings,
)
from .duckdb_maintenance import _clear_index_tables, _purge_skipped_docstring_issues
from .duckdb_support import (
    _DuckDBPersistenceConnection,
    _delete_indexed_file_data,
    _store_analysis,
)
from .duckdb_graph_rebuild import _rebuild_graph_indexes

if TYPE_CHECKING:
    from codira.contracts import BackendQueryConnection
    from pathlib import Path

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

__all__ = ["DuckDBQueryBackend"]

_BackendCompatibleConnectionAdapter = (
    _query_primitives._BackendCompatibleConnectionAdapter
)


class DuckDBQueryBackend(DuckDBQueryInventoryMixin):
    """
    DuckDB-local query and maintenance surface for the production backend.

    This helper keeps the query and maintenance semantics package-owned while
    the production DuckDB backend owns connection bootstrap and persistence
    behavior separately.
    Parameters
    ----------
    None

    Returns
    -------
    None
        Instances provide package-owned persistence and query operations.
    """

    name = "duckdb-query-backend"
    version = SCHEMA_VERSION

    def initialize(self, root: Path) -> None:
        """
        Prepare backend-owned persistent state for one repository root.

        Parameters
        ----------
        root : pathlib.Path
            Repository root whose backend state should exist.

        Returns
        -------
        None
            Concrete subclasses provide the storage bootstrap behavior.

        Raises
        ------
        NotImplementedError
            Raised when one concrete backend does not override the bootstrap
            hook.
        """
        del root
        msg = "DuckDBQueryBackend requires a concrete initialize override."
        raise NotImplementedError(msg)

    def open_connection(self, root: Path) -> _BackendCompatibleConnection:
        """
        Open a backend-compatible connection for one repository index.

        Parameters
        ----------
        root : pathlib.Path
            Repository root whose index database should be opened.

        Returns
        -------
        _BackendCompatibleConnection
            Concrete subclasses provide the backend-compatible connection.

        Raises
        ------
        NotImplementedError
            Raised when one concrete backend does not override the connection
            bootstrap hook.
        """
        del root
        msg = "DuckDBQueryBackend requires a concrete open_connection override."
        raise NotImplementedError(msg)

    def list_symbols_in_module(
        self,
        root: Path,
        module: str,
        *,
        prefix: str | None = None,
        limit: int = 20,
        conn: _BackendCompatibleConnection | None = None,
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
        conn : _BackendCompatibleConnection | None, optional
            Existing backend-compatible connection to reuse.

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
                (str(t), str(m), str(n), str(f), _backend_int(lineno))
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
        conn: _BackendCompatibleConnection | None = None,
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
        conn : _BackendCompatibleConnection | None, optional
            Existing backend-compatible connection to reuse.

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
            prefix_sql, prefix_params = prefix_clause(normalized_prefix, "s.path")
            # nosemgrep: python.sqlalchemy.security.sqlalchemy-execute-raw-query.sqlalchemy-execute-raw-query
            rows = conn.execute(
                f"""
                SELECT s.type, s.module_name, s.name, s.path, s.lineno
                FROM duckdb_symbol_lookup s
                WHERE s.name = ?
                {prefix_sql}
                ORDER BY s.type, s.module_name, s.path, s.lineno
                """,
                (name, *prefix_params),
            ).fetchall()
            return [
                (str(t), str(m), str(n), str(f), _backend_int(lineno))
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
        conn: _BackendCompatibleConnection | None = None,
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
        conn : _BackendCompatibleConnection | None, optional
            Existing backend-compatible connection to reuse.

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
                WITH eligible_symbols AS (
                    SELECT s.type, s.module_name, s.name, s.file_id, s.lineno, f.path
                    FROM symbol_index s
                    JOIN files f ON s.file_id = f.id
                    WHERE 1 = 1
                    {prefix_sql}
                    {test_sql}
                ),
                logical_symbols AS (
                    SELECT type, module_name, name, path, lineno
                    FROM eligible_symbols
                    WHERE type != 'method'
                    UNION ALL
                    SELECT s.type, s.module_name,
                           CASE WHEN COALESCE(fn.owner_name, c.name) IS NOT NULL
                            THEN COALESCE(fn.owner_name, c.name) || '.' || s.name
                                ELSE s.name END AS name,
                           s.path, s.lineno
                    FROM eligible_symbols s
                    LEFT JOIN modules owner ON owner.file_id = s.file_id
                    LEFT JOIN functions fn
                      ON fn.module_id = owner.id
                     AND fn.name = s.name AND fn.lineno = s.lineno
                    LEFT JOIN classes c ON c.id = fn.class_id
                    WHERE s.type = 'method'
                ),
                ranked_symbols AS (
                    SELECT type, module_name, name, path, lineno,
                           row_number() OVER (
                               PARTITION BY module_name, name
                               ORDER BY module_name, name, type, path, lineno
                           ) AS symbol_rank
                    FROM logical_symbols
                ),
                limited_symbols AS (
                    SELECT type, module_name, name, path, lineno
                    FROM ranked_symbols
                    WHERE symbol_rank = 1
                    ORDER BY module_name, name, type, path, lineno
                    LIMIT ?
                ),
                call_out AS (
                    SELECT
                        caller_module AS module_name,
                        caller_name AS name,
                        COUNT(*) AS total,
                        COALESCE(SUM(CASE WHEN resolved = 0 THEN 1 ELSE 0 END), 0)
                            AS unresolved
                    FROM call_edges
                    WHERE (caller_module, caller_name) IN (
                        SELECT module_name, name FROM limited_symbols
                    )
                    GROUP BY caller_module, caller_name
                ),
                call_in AS (
                    SELECT
                        callee_module AS module_name,
                        callee_name AS name,
                        COUNT(*) AS total,
                        COALESCE(SUM(CASE WHEN resolved = 0 THEN 1 ELSE 0 END), 0)
                            AS unresolved
                    FROM call_edges
                    WHERE (callee_module, callee_name) IN (
                        SELECT module_name, name FROM limited_symbols
                    )
                    GROUP BY callee_module, callee_name
                ),
                refs_out AS (
                    SELECT
                        owner_module AS module_name,
                        owner_name AS name,
                        COUNT(*) AS total,
                        COALESCE(SUM(CASE WHEN resolved = 0 THEN 1 ELSE 0 END), 0)
                            AS unresolved
                    FROM callable_refs
                    WHERE (owner_module, owner_name) IN (
                        SELECT module_name, name FROM limited_symbols
                    )
                    GROUP BY owner_module, owner_name
                ),
                refs_in AS (
                    SELECT
                        target_module AS module_name,
                        target_name AS name,
                        COUNT(*) AS total,
                        COALESCE(SUM(CASE WHEN resolved = 0 THEN 1 ELSE 0 END), 0)
                            AS unresolved
                    FROM callable_refs
                    WHERE (target_module, target_name) IN (
                        SELECT module_name, name FROM limited_symbols
                    )
                    GROUP BY target_module, target_name
                )
                SELECT
                    ls.type,
                    ls.module_name,
                    ls.name,
                    ls.path,
                    ls.lineno,
                    COALESCE(call_out.total, 0),
                    COALESCE(call_out.unresolved, 0),
                    COALESCE(call_in.total, 0),
                    COALESCE(call_in.unresolved, 0),
                    COALESCE(refs_out.total, 0),
                    COALESCE(refs_out.unresolved, 0),
                    COALESCE(refs_in.total, 0),
                    COALESCE(refs_in.unresolved, 0)
                FROM limited_symbols ls
                LEFT JOIN call_out
                  ON call_out.module_name = ls.module_name
                 AND call_out.name = ls.name
                LEFT JOIN call_in
                  ON call_in.module_name = ls.module_name
                 AND call_in.name = ls.name
                LEFT JOIN refs_out
                  ON refs_out.module_name = ls.module_name
                 AND refs_out.name = ls.name
                LEFT JOIN refs_in
                  ON refs_in.module_name = ls.module_name
                 AND refs_in.name = ls.name
                ORDER BY ls.module_name, ls.name, ls.type, ls.path, ls.lineno
                """,
                (*prefix_params, limit),
            ).fetchall()
            return [
                BackendSymbolInventoryItem(
                    symbol_type=str(symbol_type),
                    module=str(module_name),
                    name=str(symbol_name),
                    file=str(file_path),
                    lineno=_backend_int(lineno),
                    calls_out=BackendGraphMetric(
                        total=_backend_int(calls_out_total),
                        unresolved=_backend_int(calls_out_unresolved),
                    ),
                    calls_in=BackendGraphMetric(
                        total=_backend_int(calls_in_total),
                        unresolved=_backend_int(calls_in_unresolved),
                    ),
                    refs_out=BackendGraphMetric(
                        total=_backend_int(refs_out_total),
                        unresolved=_backend_int(refs_out_unresolved),
                    ),
                    refs_in=BackendGraphMetric(
                        total=_backend_int(refs_in_total),
                        unresolved=_backend_int(refs_in_unresolved),
                    ),
                )
                for (
                    symbol_type,
                    module_name,
                    symbol_name,
                    file_path,
                    lineno,
                    calls_out_total,
                    calls_out_unresolved,
                    calls_in_total,
                    calls_in_unresolved,
                    refs_out_total,
                    refs_out_unresolved,
                    refs_in_total,
                    refs_in_unresolved,
                ) in rows
            ]
        finally:
            if owns_connection:
                conn.close()

    def module_imports(
        self,
        root: Path,
        module: str,
        *,
        conn: object | None = None,
    ) -> list[tuple[str, str, int]]:
        """Return normalized imports owned by one indexed module.

        Parameters
        ----------
        root : pathlib.Path
            Repository root whose index should be queried.
        module : str
            Indexed module name that owns the imports.
        conn : object | None, optional
            Existing DuckDB connection to reuse.

        Returns
        -------
        list[tuple[str, str, int]]
            Ordered ``(name, kind, lineno)`` import rows.
        """
        owns_connection = conn is None
        connection = (
            self.open_connection(root)
            if conn is None
            else cast("_BackendCompatibleConnection", conn)
        )
        try:
            rows = connection.execute(
                """
                SELECT i.name, i.kind, i.lineno
                FROM imports i
                JOIN modules m ON i.module_id = m.id
                WHERE m.name = ?
                ORDER BY i.name, i.kind, i.lineno
                """,
                (module,),
            ).fetchall()
            return [
                (str(name), str(kind), _backend_int(lineno))
                for name, kind, lineno in rows
            ]
        finally:
            if owns_connection:
                connection.close()

    def _symbol_metric(
        self,
        conn: _BackendCompatibleConnection,
        table: str,
        module_column: str,
        name_column: str,
        symbol_identity: tuple[str, str],
    ) -> BackendGraphMetric:
        """
        Count graph edges for one symbol identity.

        Parameters
        ----------
        conn : _BackendCompatibleConnection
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
        safe_table = _validated_graph_identifier(table, kind="table")
        safe_module_column = _validated_graph_identifier(module_column, kind="column")
        safe_name_column = _validated_graph_identifier(name_column, kind="column")
        # nosemgrep: python.sqlalchemy.security.sqlalchemy-execute-raw-query.sqlalchemy-execute-raw-query
        row = conn.execute(
            f"""
            SELECT COUNT(*), COALESCE(SUM(CASE WHEN resolved = 0 THEN 1 ELSE 0 END), 0)
            FROM {safe_table}
            WHERE {safe_module_column} = ?
              AND {safe_name_column} = ?
            """,
            (module_name, symbol_name),
        ).fetchone()
        if row is None:
            return BackendGraphMetric(total=0, unresolved=0)
        return BackendGraphMetric(
            total=_backend_int(row[0]), unresolved=_backend_int(row[1])
        )

    def find_symbol_overloads(
        self,
        root: Path,
        symbol: SymbolRow,
        *,
        conn: _BackendCompatibleConnection | None = None,
    ) -> list[OverloadRow]:
        """
        Return overload metadata attached to one canonical callable symbol.

        Parameters
        ----------
        root : pathlib.Path
            Repository root whose index should be queried.
        symbol : codira.types.SymbolRow
            Canonical function or method symbol row.
        conn : _BackendCompatibleConnection | None, optional
            Existing backend-compatible connection to reuse.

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
                    _backend_int(ordinal),
                    str(signature),
                    _backend_int(overload_lineno),
                    None if end_lineno is None else _backend_int(end_lineno),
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
        conn: _BackendCompatibleConnection | None = None,
    ) -> list[EnumMemberRow]:
        """
        Return enum-member metadata attached to one canonical enum symbol.

        Parameters
        ----------
        root : pathlib.Path
            Repository root whose index should be queried.
        symbol : codira.types.SymbolRow
            Canonical enum symbol row.
        conn : _BackendCompatibleConnection | None, optional
            Existing backend-compatible connection to reuse.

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
                    _backend_int(ordinal),
                    str(member_name),
                    str(signature),
                    _backend_int(member_lineno),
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
        conn: _BackendCompatibleConnection | None = None,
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
        conn : _BackendCompatibleConnection | None, optional
            Existing backend-compatible connection to reuse.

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
                    _backend_int(lineno),
                    None if end_lineno is None else _backend_int(end_lineno),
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
        conn = cast("_BackendCompatibleConnection | None", request.conn)
        owns_connection = conn is None
        normalized_prefix = normalize_prefix(root, prefix)
        if conn is None:
            conn = self.open_connection(root)

        direction_column = "callee_name" if incoming else "caller_name"
        module_column = "callee_module" if incoming else "caller_module"
        stable_id_column = "callee_stable_id" if incoming else "caller_stable_id"
        safe_direction_column = _validated_graph_identifier(
            direction_column,
            kind="column",
        )
        safe_module_column = _validated_graph_identifier(module_column, kind="column")
        prefix_sql, prefix_params = prefix_clause(normalized_prefix, "f.path")

        # nosemgrep: python.django.security.injection.tainted-sql-string.tainted-sql-string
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
            WHERE {safe_direction_column} = ?
            {prefix_sql}
        """
        params: list[str] = [name, *prefix_params]

        if module is not None:
            query += f" AND {safe_module_column} = ?"
            params.append(module)
        if request.stable_id is not None:
            safe_stable_id_column = _validated_graph_identifier(
                stable_id_column,
                kind="column",
            )
            query += f" AND {safe_stable_id_column} = ?"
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
            rows = conn.execute(  # nosemgrep: python.sqlalchemy.security.sqlalchemy-execute-raw-query.sqlalchemy-execute-raw-query
                query,
                tuple(params),
            ).fetchall()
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
                    _backend_int(resolved),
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
        conn = cast("_BackendCompatibleConnection | None", request.conn)
        owns_connection = conn is None
        normalized_prefix = normalize_prefix(root, prefix)
        if conn is None:
            conn = self.open_connection(root)

        direction_column = "target_name" if incoming else "owner_name"
        module_column = "target_module" if incoming else "owner_module"
        safe_direction_column = _validated_graph_identifier(
            direction_column,
            kind="column",
        )
        safe_module_column = _validated_graph_identifier(module_column, kind="column")
        prefix_sql, prefix_params = prefix_clause(normalized_prefix, "f.path")

        # nosemgrep: python.django.security.injection.tainted-sql-string.tainted-sql-string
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
            WHERE {safe_direction_column} = ?
            {prefix_sql}
        """
        params: list[str] = [name, *prefix_params]

        if module is not None:
            query += f" AND {safe_module_column} = ?"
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
            rows = conn.execute(  # nosemgrep: python.sqlalchemy.security.sqlalchemy-execute-raw-query.sqlalchemy-execute-raw-query
                query,
                tuple(params),
            ).fetchall()
            return [
                (
                    str(owner_module),
                    str(owner_name),
                    None if target_module is None else str(target_module),
                    None if target_name is None else str(target_name),
                    None if external_target_kind is None else str(external_target_kind),
                    None if external_target_name is None else str(external_target_name),
                    _backend_int(resolved),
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
        conn = cast("_BackendCompatibleConnection | None", request.conn)
        owns_connection = conn is None
        normalized_prefix = normalize_prefix(root, prefix)
        if conn is None:
            conn = self.open_connection(root)

        prefix_sql, prefix_params = prefix_clause(normalized_prefix, "f.path")
        # nosemgrep: python.django.security.injection.tainted-sql-string.tainted-sql-string
        # nosemgrep: python.sqlalchemy.security.sqlalchemy-execute-raw-query.sqlalchemy-execute-raw-query
        # nosemgrep: python.lang.security.audit.formatted-sql-query.formatted-sql-query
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
            rows = conn.execute(  # nosemgrep: python.sqlalchemy.security.sqlalchemy-execute-raw-query.sqlalchemy-execute-raw-query
                query,
                tuple(params),
            ).fetchall()
            return [
                (str(owner_module), str(target_name), str(kind), _backend_int(lineno))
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
        conn: _BackendCompatibleConnection | None = None,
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
        conn : _BackendCompatibleConnection | None, optional
            Existing backend-compatible connection to reuse.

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
                (str(t), str(m), str(n), str(f), _backend_int(lineno))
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
        conn: _BackendCompatibleConnection | None = None,
    ) -> str:
        """
        Return the logical graph identity for one indexed symbol row.

        Parameters
        ----------
        root : pathlib.Path
            Repository root whose index should be queried.
        symbol : codira.types.SymbolRow
            Indexed symbol row whose logical identity should be resolved.
        conn : _BackendCompatibleConnection | None, optional
            Existing backend-compatible connection to reuse.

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
        conn: _BackendCompatibleConnection | None = None,
    ) -> list[EmbeddingInventoryRow]:
        """
        Return stored embedding inventory grouped by backend metadata.

        Parameters
        ----------
        root : pathlib.Path
            Repository root whose index should be queried.
        conn : _BackendCompatibleConnection | None, optional
            Existing backend-compatible connection to reuse.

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
                (str(backend), str(version), _backend_int(dim), _backend_int(count))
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
        conn: _BackendCompatibleConnection | None = None,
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
        conn : _BackendCompatibleConnection | None, optional
            Existing backend-compatible connection to reuse.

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
            # nosemgrep: python.django.security.injection.tainted-sql-string.tainted-sql-string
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
                (str(file_path), _backend_int(lineno), str(line_text))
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
        conn: _BackendCompatibleConnection | None = None,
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
        conn : _BackendCompatibleConnection | None, optional
            Existing DuckDB connection to reuse.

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
            return [
                (str(path), _backend_int(line), str(text)) for path, line, text in rows
            ]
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
        conn = cast("_BackendCompatibleConnection | None", request.conn)
        owns_connection = conn is None
        normalized_prefix = normalize_prefix(request.root, request.prefix)
        if conn is None:
            conn = self.open_connection(request.root)
        try:
            stable_ids = list(
                dict.fromkeys(candidate.stable_id for candidate in request.candidates)
            )
            placeholders = ",".join("?" for _item in stable_ids)
            prefix_sql, prefix_params = prefix_clause(normalized_prefix, "f.path")
            rows = conn.execute(
                f"""
                SELECT s.stable_id, s.type, s.module_name, s.name, f.path, s.lineno
                FROM symbol_index s
                JOIN files f ON s.file_id = f.id
                WHERE s.stable_id IN ({placeholders})
                {prefix_sql}
                ORDER BY s.stable_id
                """,
                (*stable_ids, *prefix_params),
            ).fetchall()
            rows_by_stable_id: dict[str, SymbolRow] = {
                str(stable_id): (
                    str(symbol_type),
                    str(module_name),
                    str(symbol_name),
                    str(file_path),
                    _backend_int(lineno),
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
        conn = cast("_BackendCompatibleConnection | None", request.conn)
        owns_connection = conn is None
        normalized_prefix = normalize_prefix(request.root, request.prefix)
        if conn is None:
            conn = self.open_connection(request.root)
        try:
            stable_ids = list(
                dict.fromkeys(candidate.stable_id for candidate in request.candidates)
            )
            placeholders = ",".join("?" for _item in stable_ids)
            prefix_sql, prefix_params = prefix_clause(normalized_prefix, "f.path")
            rows = conn.execute(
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
                (*stable_ids, *prefix_params),
            ).fetchall()
            rows_by_stable_id: dict[str, DocumentationRow] = {
                str(stable_id): (
                    str(stable_id),
                    str(kind),
                    str(source_format),
                    str(file_path),
                    _backend_int(lineno),
                    None if end_lineno is None else _backend_int(end_lineno),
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
        conn: _BackendCompatibleConnection | None = None,
    ) -> None:
        """
        Remove embedding rows whose owning symbol no longer exists.

        Parameters
        ----------
        root : pathlib.Path
            Repository root whose index should be cleaned.
        conn : _BackendCompatibleConnection | None, optional
            Existing backend-compatible connection to reuse.

        Returns
        -------
        None
            Orphaned embedding rows are removed in place.
        """
        owns_connection = conn is None
        if conn is None:
            conn = self.open_connection(root)
        try:
            _prune_orphaned_embeddings(cast("_DuckDBPersistenceConnection", conn))
            if owns_connection:
                conn.commit()
        finally:
            if owns_connection:
                conn.close()

    def load_existing_file_hashes(
        self,
        root: Path,
        *,
        conn: _BackendCompatibleConnection | None = None,
    ) -> dict[str, str]:
        """
        Load indexed file hashes used for incremental reuse decisions.

        Parameters
        ----------
        root : pathlib.Path
            Repository root whose index should be queried.
        conn : _BackendCompatibleConnection | None, optional
            Existing backend-compatible connection to reuse.

        Returns
        -------
        dict[str, str]
            Indexed file hashes keyed by absolute file path.
        """
        owns_connection = conn is None
        if conn is None:
            conn = self.open_connection(root)
        try:
            return _load_existing_file_hashes(
                cast("_DuckDBPersistenceConnection", conn)
            )
        finally:
            if owns_connection:
                conn.close()

    def count_indexed_files(
        self,
        root: Path,
        *,
        conn: _BackendCompatibleConnection | None = None,
    ) -> int:
        """
        Count files currently recorded in the index.

        Parameters
        ----------
        root : pathlib.Path
            Repository root whose index should be queried.
        conn : _BackendCompatibleConnection | None, optional
            Existing backend-compatible connection to reuse.

        Returns
        -------
        int
            Number of indexed file rows.
        """
        owns_connection = conn is None
        if conn is None:
            conn = self.open_connection(root)
        try:
            return _count_indexed_files(cast("_DuckDBPersistenceConnection", conn))
        finally:
            if owns_connection:
                conn.close()

    def load_existing_file_analysis_inputs(
        self,
        root: Path,
        *,
        conn: _BackendCompatibleConnection | None = None,
    ) -> dict[str, str]:
        """Read persisted external analysis identities independently of hashes.

        Parameters
        ----------
        root : pathlib.Path
            Repository whose file rows are queried.
        conn : _BackendCompatibleConnection | None, optional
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
            return _load_existing_file_analysis_inputs(
                cast("_DuckDBPersistenceConnection", conn)
            )
        finally:
            if owns_connection:
                conn.close()

    def load_existing_file_ownership(
        self,
        root: Path,
        *,
        conn: _BackendCompatibleConnection | None = None,
    ) -> dict[str, tuple[str, str]]:
        """
        Load analyzer ownership for indexed files.

        Parameters
        ----------
        root : pathlib.Path
            Repository root whose index should be queried.
        conn : _BackendCompatibleConnection | None, optional
            Existing backend-compatible connection to reuse.

        Returns
        -------
        dict[str, tuple[str, str]]
            Persisted analyzer ownership keyed by absolute file path.
        """
        owns_connection = conn is None
        if conn is None:
            conn = self.open_connection(root)
        try:
            return _load_existing_file_ownership(
                cast("_DuckDBPersistenceConnection", conn)
            )
        finally:
            if owns_connection:
                conn.close()

    def current_embedding_state_matches(
        self,
        root: Path,
        *,
        embedding_backend: EmbeddingBackendSpec,
        conn: _BackendCompatibleConnection | None = None,
    ) -> bool:
        """
        Check whether persisted embeddings match the active embedding backend.

        Parameters
        ----------
        root : pathlib.Path
            Repository root whose index should be queried.
        embedding_backend : EmbeddingBackendSpec
            Active embedding backend metadata.
        conn : _BackendCompatibleConnection | None, optional
            Existing backend-compatible connection to reuse.

        Returns
        -------
        bool
            ``True`` when the persisted embedding metadata matches.
        """
        owns_connection = conn is None
        if conn is None:
            conn = self.open_connection(root)
        try:
            return _current_embedding_state_matches(
                cast("_DuckDBPersistenceConnection", conn),
                embedding_backend,
            )
        finally:
            if owns_connection:
                conn.close()

    def delete_paths(
        self,
        root: Path,
        *,
        paths: list[str],
        conn: _BackendCompatibleConnection | None = None,
    ) -> None:
        """
        Remove persisted rows owned by the supplied file paths.

        Parameters
        ----------
        root : pathlib.Path
            Repository root whose index should be updated.
        paths : list[str]
            Absolute file paths to remove.
        conn : _BackendCompatibleConnection | None, optional
            Existing backend-compatible connection to reuse.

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
                _delete_indexed_file_data(
                    cast("_DuckDBPersistenceConnection", conn),
                    path,
                )
            if owns_connection:
                conn.commit()
        finally:
            if owns_connection:
                conn.close()

    def clear_index(
        self,
        root: Path,
        *,
        conn: _BackendCompatibleConnection | None = None,
    ) -> None:
        """
        Remove all indexed artifacts from DuckDB storage.

        Parameters
        ----------
        root : pathlib.Path
            Repository root whose index should be cleared.
        conn : _BackendCompatibleConnection | None, optional
            Existing backend-compatible connection to reuse.

        Returns
        -------
        None
            Indexed rows are deleted in place.
        """
        owns_connection = conn is None
        if conn is None:
            conn = self.open_connection(root)
        try:
            _clear_index_tables(cast("_DuckDBPersistenceConnection", conn))
            if owns_connection:
                conn.commit()
        finally:
            if owns_connection:
                conn.close()

    def purge_skipped_docstring_issues(
        self,
        root: Path,
        *,
        conn: _BackendCompatibleConnection | None = None,
    ) -> None:
        """
        Remove legacy docstring issues for files excluded from audit policy.

        Parameters
        ----------
        root : pathlib.Path
            Repository root whose index should be cleaned.
        conn : _BackendCompatibleConnection | None, optional
            Existing backend-compatible connection to reuse.

        Returns
        -------
        None
            Matching issue rows are deleted in place.
        """
        owns_connection = conn is None
        if conn is None:
            conn = self.open_connection(root)
        try:
            _purge_skipped_docstring_issues(cast("_DuckDBPersistenceConnection", conn))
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
        conn: _BackendCompatibleConnection | None = None,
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
        conn : _BackendCompatibleConnection | None, optional
            Existing backend-compatible connection to reuse.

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
                cast("_DuckDBPersistenceConnection", conn),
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
        conn: _BackendCompatibleConnection | None = None,
    ) -> int:
        """
        Count semantic artifacts reused for unchanged paths.

        Parameters
        ----------
        root : pathlib.Path
            Repository root whose index should be queried.
        paths : list[str]
            Absolute file paths considered reusable.
        conn : _BackendCompatibleConnection | None, optional
            Existing backend-compatible connection to reuse.

        Returns
        -------
        int
            Number of reusable embedding rows.
        """
        owns_connection = conn is None
        if conn is None:
            conn = self.open_connection(root)
        try:
            return _count_reused_embeddings(
                cast("_DuckDBPersistenceConnection", conn),
                paths,
            )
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
            If DuckDB rejects the persistence operation or transaction
            boundaries.
        RuntimeError
            If embedding persistence cannot complete for the analyzed file.
        ValueError
            If validated persistence inputs are semantically inconsistent.
        """
        root = request.root
        conn = cast("_BackendCompatibleConnection | None", request.conn)
        owns_connection = conn is None
        if conn is None:
            conn = self.open_connection(root)
        active_backend = (
            get_embedding_backend(root=root)
            if request.embedding_backend is None
            else request.embedding_backend
        )
        duckdb_error = _duckdb_error_type()
        try:
            if owns_connection:
                written = _store_analysis(
                    cast("_DuckDBPersistenceConnection", conn),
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
                )
            else:
                conn.execute("SAVEPOINT persist_analysis")
                try:
                    written = _store_analysis(
                        cast("_DuckDBPersistenceConnection", conn),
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
                    )
                except (OSError, duckdb_error, RuntimeError, ValueError):
                    conn.execute("ROLLBACK TO SAVEPOINT persist_analysis")
                    conn.execute("RELEASE SAVEPOINT persist_analysis")
                    raise
                else:
                    conn.execute("RELEASE SAVEPOINT persist_analysis")
        except duckdb_error as exc:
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
        conn: _BackendCompatibleConnection | None = None,
    ) -> None:
        """
        Rebuild derived graph tables after raw persistence.

        Parameters
        ----------
        root : pathlib.Path
            Repository root whose index should be finalized.
        conn : _BackendCompatibleConnection | None, optional
            Existing backend-compatible connection to reuse.

        Returns
        -------
        None
            Derived DuckDB tables are refreshed in place.
        """
        owns_connection = conn is None
        if conn is None:
            conn = self.open_connection(root)
        try:
            _rebuild_graph_indexes(cast("_DuckDBPersistenceConnection", conn))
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
            If DuckDB rejects the inventory update.
        """
        root = request.root
        backend_name = request.backend_name
        backend_version = request.backend_version
        coverage_complete = request.coverage_complete
        analyzers = request.analyzers
        conn = cast("_BackendCompatibleConnection | None", request.conn)
        owns_connection = conn is None
        if conn is None:
            conn = self.open_connection(root)
        duckdb_error = _duckdb_error_type()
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
        except duckdb_error as exc:
            msg = str(exc)
            raise BackendError(msg) from exc
        finally:
            if owns_connection:
                conn.close()

    def commit(self, root: Path, *, conn: _BackendCompatibleConnection) -> None:
        """
        Commit pending writes on an open backend connection.

        Parameters
        ----------
        root : pathlib.Path
            Repository root associated with the connection.
        conn : _BackendCompatibleConnection
            Open backend-compatible connection.

        Returns
        -------
        None
            Pending writes are committed.
        """
        del root
        conn.commit()

    def close_connection(self, conn: _BackendCompatibleConnection) -> None:
        """
        Close an open backend connection.

        Parameters
        ----------
        conn : _BackendCompatibleConnection
            Open backend-compatible connection.

        Returns
        -------
        None
            The connection is closed.
        """
        conn.close()
