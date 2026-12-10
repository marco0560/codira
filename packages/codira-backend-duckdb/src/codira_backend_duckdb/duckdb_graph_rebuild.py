"""DuckDB derived graph-table rebuild owned by the backend package."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Literal, cast

from .duckdb_bulk_io import _flush_registered_arrow_table
from .duckdb_call_resolution import _resolve_call_record, _unresolved_identity
from .duckdb_graph_lookup import (
    _caller_class_from_owner,
    _load_class_methods,
    _load_import_aliases,
    _load_module_functions,
)
from .duckdb_support import (
    CallResolutionRequest,
    CallRecord,
    _CALL_EDGES_REBUILD_TABLE_DDL,
    _CALLABLE_REFS_REBUILD_TABLE_DDL,
    _DERIVED_GRAPH_INDEX_DDL,
    _DERIVED_GRAPH_INDEX_DROP_DDL,
    _DuckDBPersistenceConnection,
    _duckdb_int,
)


_GRAPH_RECORD_BATCH_SIZE = 50_000


def _graph_record_batches(
    conn: _DuckDBPersistenceConnection,
    table: Literal["call_records", "callable_ref_records"],
) -> Iterator[list[tuple[object, ...]]]:
    """Yield raw graph records in bounded physical-row batches.

    Parameters
    ----------
    conn : _DuckDBPersistenceConnection
        Connection that owns the uncommitted index transaction.
    table : {"call_records", "callable_ref_records"}
        Raw graph table, which must not change during iteration.
    Yields
    ------
    list of tuple
        One page without the physical row identity.

    Notes
    -----
    Each query is fully consumed before yielding, so the caller may use the
    same transaction to write temporary results between pages.
    """
    query = {
        "call_records": """
            SELECT rowid, file_id, owner_module, owner_name, owner_stable_id,
                kind, base, target, target_identity_namespace,
                target_identity_value, resolution_mode, external_target_kind,
                external_target_name, lineno, col_offset
            FROM call_records WHERE rowid > ? ORDER BY rowid LIMIT ?
        """,
        "callable_ref_records": """
            SELECT rowid, file_id, owner_module, owner_name, kind, base, target,
                external_target_kind, external_target_name, lineno, col_offset
            FROM callable_ref_records WHERE rowid > ? ORDER BY rowid LIMIT ?
        """,
    }[table]
    last_rowid = -1
    while True:
        rows = conn.execute(query, [last_rowid, _GRAPH_RECORD_BATCH_SIZE]).fetchall()
        if not rows:
            return
        last_rowid = _duckdb_int(rows[-1][0])
        yield [row[1:] for row in rows]


def _rebuild_graph_indexes(conn: _DuckDBPersistenceConnection) -> None:
    """
    Rebuild derived call and callable-reference edges from stored raw records.

    Parameters
    ----------
    conn : _DuckDBPersistenceConnection
        Open database connection.

    Returns
    -------
    None
        The derived edge tables are replaced in place.
    """
    conn.execute("""
        UPDATE functions SET class_id = (
            SELECT c.id FROM classes c
            JOIN modules m ON m.id = c.module_id
            JOIN symbol_index s ON s.type = 'class' AND s.file_id = m.file_id
                AND s.name = c.name AND s.lineno = c.lineno
            WHERE s.stable_id = functions.owner_stable_id
            ORDER BY c.id LIMIT 1
        ) WHERE owner_stable_id IS NOT NULL
        """)
    module_functions = _load_module_functions(conn)
    class_methods = _load_class_methods(conn)
    import_aliases_by_module = _load_import_aliases(conn)
    semantic_identity_lookup: dict[tuple[str, str], set[tuple[str, str, str]]] = {}
    identity_rows = conn.execute(
        "SELECT semantic_identity_namespace, semantic_identity_value, "
        "module_name, name, stable_id FROM symbol_index "
        "WHERE type IN ('function', 'method') "
        "AND semantic_identity_namespace IS NOT NULL "
        "AND semantic_identity_value IS NOT NULL"
    ).fetchall()
    for (
        namespace,
        identity_value,
        module_name,
        callable_name,
        stable_id,
    ) in identity_rows:
        semantic_identity_lookup.setdefault(
            (str(namespace), str(identity_value)), set()
        ).add((str(module_name), str(callable_name), str(stable_id)))

    conn.execute("DROP TABLE IF EXISTS temp_call_edges_rebuild")
    conn.execute("DROP TABLE IF EXISTS temp_callable_refs_rebuild")
    conn.execute("""
        CREATE TEMP TABLE temp_call_edges_rebuild (
            caller_file_id INTEGER NOT NULL,
            caller_module TEXT NOT NULL,
            caller_name TEXT NOT NULL,
            caller_stable_id TEXT,
            callee_module TEXT,
            callee_name TEXT,
            callee_stable_id TEXT,
            unresolved_identity TEXT NOT NULL,
            external_target_kind TEXT,
            external_target_name TEXT,
            resolved INTEGER NOT NULL
        )
        """)
    conn.execute("""
        CREATE TEMP TABLE temp_callable_refs_rebuild (
            owner_file_id INTEGER NOT NULL,
            owner_module TEXT NOT NULL,
            owner_name TEXT NOT NULL,
            target_module TEXT,
            target_name TEXT,
            unresolved_identity TEXT NOT NULL,
            external_target_kind TEXT,
            external_target_name TEXT,
            resolved INTEGER NOT NULL
        )
        """)

    for call_rows in _graph_record_batches(conn, "call_records"):
        edges: set[
            tuple[
                int,
                str,
                str,
                str | None,
                str | None,
                str | None,
                str | None,
                str,
                str | None,
                str | None,
                int,
            ]
        ] = set()
        for (
            file_id,
            owner_module,
            owner_name,
            owner_stable_id,
            kind,
            base,
            target,
            target_identity_namespace,
            target_identity_value,
            resolution_mode,
            external_target_kind,
            external_target_name,
            _lineno,
            _col_offset,
        ) in call_rows:
            record = cast(
                "CallRecord",
                {
                    "kind": str(kind),
                    "base": str(base),
                    "target": str(target),
                    "target_identity_namespace": ""
                    if target_identity_namespace is None
                    else str(target_identity_namespace),
                    "target_identity_value": ""
                    if target_identity_value is None
                    else str(target_identity_value),
                    "resolution_mode": ""
                    if resolution_mode is None
                    else str(resolution_mode),
                },
            )
            caller_module = str(owner_module)
            caller_name = str(owner_name)
            caller_stable_id = (
                str(owner_stable_id) if owner_stable_id is not None else None
            )
            callee_module, callee_name, callee_stable_id, resolved = (
                _resolve_call_record(
                    CallResolutionRequest(
                        call=record,
                        caller_module=caller_module,
                        caller_class=_caller_class_from_owner(caller_name),
                        import_aliases=import_aliases_by_module.get(caller_module, {}),
                        module_functions=module_functions,
                        class_methods=class_methods,
                        semantic_identity_lookup=semantic_identity_lookup,
                    )
                )
            )
            edge_external_target_kind = (
                None
                if resolved or external_target_kind is None
                else str(external_target_kind)
            )
            edge_external_target_name = (
                None
                if resolved or external_target_name is None
                else str(external_target_name)
            )
            edges.add(
                (
                    _duckdb_int(file_id),
                    caller_module,
                    caller_name,
                    caller_stable_id,
                    callee_module,
                    callee_name,
                    callee_stable_id,
                    _unresolved_identity(record, resolved=resolved),
                    edge_external_target_kind,
                    edge_external_target_name,
                    resolved,
                )
            )

        sorted_edges = sorted(
            edges,
            key=lambda item: (
                item[0],
                item[1],
                item[2],
                item[3] or "",
                item[4] or "",
                item[5] or "",
                item[6] or "",
                item[7],
                item[8] or "",
                item[9] or "",
                item[10],
            ),
        )
        if sorted_edges:
            import pyarrow as pa

            table = pa.table(
                {
                    "caller_file_id": pa.array(
                        [row[0] for row in sorted_edges],
                        type=pa.int64(),
                    ),
                    "caller_module": pa.array(
                        [row[1] for row in sorted_edges],
                        type=pa.string(),
                    ),
                    "caller_name": pa.array(
                        [row[2] for row in sorted_edges],
                        type=pa.string(),
                    ),
                    "caller_stable_id": pa.array(
                        [row[3] for row in sorted_edges],
                        type=pa.string(),
                    ),
                    "callee_module": pa.array(
                        [row[4] for row in sorted_edges],
                        type=pa.string(),
                    ),
                    "callee_name": pa.array(
                        [row[5] for row in sorted_edges],
                        type=pa.string(),
                    ),
                    "callee_stable_id": pa.array(
                        [row[6] for row in sorted_edges],
                        type=pa.string(),
                    ),
                    "unresolved_identity": pa.array(
                        [row[7] for row in sorted_edges],
                        type=pa.string(),
                    ),
                    "external_target_kind": pa.array(
                        [row[8] for row in sorted_edges],
                        type=pa.string(),
                    ),
                    "external_target_name": pa.array(
                        [row[9] for row in sorted_edges],
                        type=pa.string(),
                    ),
                    "resolved": pa.array(
                        [row[10] for row in sorted_edges], type=pa.int64()
                    ),
                }
            )
            _flush_registered_arrow_table(
                conn,
                view_name="__codira_temp_call_edge_rows",
                table=table,
                insert_sql="""
                    INSERT INTO temp_call_edges_rebuild(
                        caller_file_id,
                        caller_module,
                        caller_name,
                        caller_stable_id,
                        callee_module,
                        callee_name,
                        callee_stable_id,
                        unresolved_identity,
                        external_target_kind,
                        external_target_name,
                        resolved
                    )
                    SELECT
                        caller_file_id,
                        caller_module,
                        caller_name,
                        caller_stable_id,
                        callee_module,
                        callee_name,
                        callee_stable_id,
                        unresolved_identity,
                        external_target_kind,
                        external_target_name,
                        resolved
                    FROM __codira_temp_call_edge_rows
                    """,
            )

    for ref_rows in _graph_record_batches(conn, "callable_ref_records"):
        refs: set[
            tuple[
                int,
                str,
                str,
                str | None,
                str | None,
                str,
                str | None,
                str | None,
                int,
            ]
        ] = set()

        for (
            file_id,
            owner_module,
            owner_name,
            kind,
            base,
            target,
            external_target_kind,
            external_target_name,
            _lineno,
            _col_offset,
        ) in ref_rows:
            record = cast(
                "CallRecord",
                {
                    "kind": str(kind),
                    "base": str(base),
                    "target": str(target),
                },
            )
            caller_module = str(owner_module)
            caller_name = str(owner_name)
            target_module, target_name, _target_stable_id, resolved = (
                _resolve_call_record(
                    CallResolutionRequest(
                        call=record,
                        caller_module=caller_module,
                        caller_class=_caller_class_from_owner(caller_name),
                        import_aliases=import_aliases_by_module.get(caller_module, {}),
                        module_functions=module_functions,
                        class_methods=class_methods,
                    )
                )
            )
            ref_external_target_kind = (
                None
                if resolved or external_target_kind is None
                else str(external_target_kind)
            )
            ref_external_target_name = (
                None
                if resolved or external_target_name is None
                else str(external_target_name)
            )
            refs.add(
                (
                    _duckdb_int(file_id),
                    caller_module,
                    caller_name,
                    target_module,
                    target_name,
                    _unresolved_identity(record, resolved=resolved),
                    ref_external_target_kind,
                    ref_external_target_name,
                    resolved,
                )
            )

        sorted_refs = sorted(
            refs,
            key=lambda item: (
                item[0],
                item[1],
                item[2],
                item[3] or "",
                item[4] or "",
                item[5],
                item[6] or "",
                item[7] or "",
                item[8],
            ),
        )
        if sorted_refs:
            import pyarrow as pa

            table = pa.table(
                {
                    "owner_file_id": pa.array(
                        [row[0] for row in sorted_refs],
                        type=pa.int64(),
                    ),
                    "owner_module": pa.array(
                        [row[1] for row in sorted_refs],
                        type=pa.string(),
                    ),
                    "owner_name": pa.array(
                        [row[2] for row in sorted_refs],
                        type=pa.string(),
                    ),
                    "target_module": pa.array(
                        [row[3] for row in sorted_refs],
                        type=pa.string(),
                    ),
                    "target_name": pa.array(
                        [row[4] for row in sorted_refs],
                        type=pa.string(),
                    ),
                    "unresolved_identity": pa.array(
                        [row[5] for row in sorted_refs],
                        type=pa.string(),
                    ),
                    "external_target_kind": pa.array(
                        [row[6] for row in sorted_refs],
                        type=pa.string(),
                    ),
                    "external_target_name": pa.array(
                        [row[7] for row in sorted_refs],
                        type=pa.string(),
                    ),
                    "resolved": pa.array(
                        [row[8] for row in sorted_refs], type=pa.int64()
                    ),
                }
            )
            _flush_registered_arrow_table(
                conn,
                view_name="__codira_temp_callable_ref_rows",
                table=table,
                insert_sql="""
                    INSERT INTO temp_callable_refs_rebuild(
                        owner_file_id,
                        owner_module,
                        owner_name,
                        target_module,
                        target_name,
                        unresolved_identity,
                        external_target_kind,
                        external_target_name,
                        resolved
                    )
                    SELECT
                        owner_file_id,
                        owner_module,
                        owner_name,
                        target_module,
                        target_name,
                        unresolved_identity,
                        external_target_kind,
                        external_target_name,
                        resolved
                    FROM __codira_temp_callable_ref_rows
                    """,
            )

    for statement in _DERIVED_GRAPH_INDEX_DROP_DDL:
        conn.execute(statement)
    conn.execute("DROP TABLE call_edges")
    conn.execute("DROP TABLE callable_refs")
    conn.execute(_CALL_EDGES_REBUILD_TABLE_DDL)
    conn.execute(_CALLABLE_REFS_REBUILD_TABLE_DDL)
    conn.execute("""
        INSERT INTO call_edges(
            caller_file_id,
            caller_module,
            caller_name,
            caller_stable_id,
            callee_module,
            callee_name,
            callee_stable_id,
            unresolved_identity,
            external_target_kind,
            external_target_name,
            resolved
        )
        SELECT
            caller_file_id,
            caller_module,
            caller_name,
            caller_stable_id,
            callee_module,
            callee_name,
            callee_stable_id,
            unresolved_identity,
            external_target_kind,
            external_target_name,
            resolved
        FROM (SELECT DISTINCT * FROM temp_call_edges_rebuild)
        ORDER BY caller_file_id, caller_module, caller_name,
            COALESCE(caller_stable_id, ''), COALESCE(callee_module, ''),
            COALESCE(callee_name, ''), COALESCE(callee_stable_id, ''),
            unresolved_identity, COALESCE(external_target_kind, ''),
            COALESCE(external_target_name, ''), resolved
        """)
    conn.execute("""
        INSERT INTO callable_refs(
            owner_file_id,
            owner_module,
            owner_name,
            target_module,
            target_name,
            unresolved_identity,
            external_target_kind,
            external_target_name,
            resolved
        )
        SELECT
            owner_file_id,
            owner_module,
            owner_name,
            target_module,
            target_name,
            unresolved_identity,
            external_target_kind,
            external_target_name,
            resolved
        FROM (SELECT DISTINCT * FROM temp_callable_refs_rebuild)
        ORDER BY owner_file_id, owner_module, owner_name,
            COALESCE(target_module, ''), COALESCE(target_name, ''),
            unresolved_identity, COALESCE(external_target_kind, ''),
            COALESCE(external_target_name, ''), resolved
        """)
    for statement in _DERIVED_GRAPH_INDEX_DDL:
        conn.execute(statement)
    conn.execute("DROP TABLE temp_call_edges_rebuild")
    conn.execute("DROP TABLE temp_callable_refs_rebuild")
    conn.execute("DELETE FROM duckdb_symbol_lookup")
    conn.execute(
        """
        INSERT INTO duckdb_symbol_lookup(
            name,
            stable_id,
            type,
            module_name,
            file_id,
            path,
            lineno
        )
        SELECT
            s.name,
            s.stable_id,
            s.type,
            s.module_name,
            s.file_id,
            f.path,
            s.lineno
        FROM symbol_index s
        JOIN files f ON f.id = s.file_id
        """
    )
    conn.execute("DELETE FROM duckdb_documentation_lookup")
    conn.execute(
        """
        INSERT INTO duckdb_documentation_lookup(
            stable_id,
            kind,
            source_format,
            file_id,
            path,
            lineno,
            end_lineno,
            title,
            heading_path,
            text,
            owner_stable_id,
            owner_kind,
            attachment_confidence
        )
        SELECT
            d.stable_id,
            d.kind,
            d.source_format,
            d.file_id,
            f.path,
            d.lineno,
            d.end_lineno,
            d.title,
            d.heading_path,
            d.text,
            d.owner_stable_id,
            d.owner_kind,
            d.attachment_confidence
        FROM documentation_artifacts d
        JOIN files f ON f.id = d.file_id
        """
    )
