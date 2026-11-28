"""Regressions for deterministic call and reference CSV bulk transport."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, cast

import duckdb
import pytest

import codira_backend_duckdb.duckdb_artifact_persistence as artifact_persistence
from codira_backend_duckdb.duckdb_artifact_persistence import (
    _flush_call_record_rows,
    _flush_callable_ref_record_rows,
)
from codira_backend_duckdb.duckdb_reference_scan import (
    _flush_pending_reference_scan_rows,
)
from codira_backend_duckdb.schema import DDL

if TYPE_CHECKING:
    from codira_backend_duckdb.duckdb_support import (
        CallRow,
        RefRow,
        _DuckDBPersistenceConnection,
    )


@pytest.mark.parametrize("reference", [False, True])
@pytest.mark.parametrize(
    "first_base", ["first\nsecond", "first\r\nsecond", "first\rcarriage-return"]
)
def test_bulk_csv_preserves_late_quoted_fields(
    reference: bool, first_base: str
) -> None:
    """Retain dialect-sensitive fields after a long plain-text prefix.

    Parameters
    ----------
    reference : bool
        Whether to exercise callable references instead of calls.
    first_base : str
        Line break placed in the first row before the long plain-text prefix.

    Returns
    -------
    None
        Real DuckDB inserts preserve commas, quotes, Unicode and newlines.
    """
    with duckdb.connect(":memory:") as raw:
        for statement in DDL:
            raw.execute(statement)
        conn = cast("_DuckDBPersistenceConnection", raw)
        plain: CallRow = (
            1,
            "module",
            "owner",
            None,
            "attribute",
            "plain",
            "map",
            None,
            None,
            None,
            None,
            "",
            "",
            23,
            17,
        )
        special: list[CallRow] = [
            (
                2,
                "module",
                "owner",
                None,
                "attribute",
                base,
                "map",
                None,
                None,
                None,
                None,
                "",
                "",
                408,
                27,
            )
            for base in (
                "opcodes.split(',')",
                'quoted "value", café',
                "",
                "first\nsecond",
                "first\r\nsecond",
                "first\rcarriage-return",
            )
        ]
        first = next(row for row in special if row[5] == first_base)
        calls = [first] + [plain] * 25_000 + [row for row in special if row != first]
        if reference:
            refs: list[RefRow] = [
                (
                    row[0],
                    row[1],
                    row[2],
                    row[4],
                    "callback",
                    row[5],
                    row[6],
                    row[11],
                    row[12],
                    row[13],
                    row[14],
                )
                for row in calls
            ]
            _flush_callable_ref_record_rows(conn, refs)
            actual = raw.execute(
                "SELECT * FROM callable_ref_records ORDER BY rowid"
            ).fetchall()
            assert actual == refs
        else:
            _flush_call_record_rows(conn, calls)
            actual = raw.execute("SELECT * FROM call_records ORDER BY rowid").fetchall()
            assert actual == calls


@pytest.mark.parametrize("reference", [False, True])
def test_bulk_csv_distinguishes_null_empty_and_literal_null_tokens(
    reference: bool,
) -> None:
    """Preserve NULL, empty text, and token-like strings through bulk CSV.

    Parameters
    ----------
    reference : bool
        Whether to exercise callable-reference rows instead of calls.

    Returns
    -------
    None
        The test asserts null encoding stays distinct from empty and literal
        values for both nullable record tables.
    """
    literal_tokens = (
        "__CODIRA_NULL_SENTINEL__",
        "__CODIRA_NULL_SENTINEL___",
        "__CODIRA_NULL_SENTINEL____",
    )
    with duckdb.connect(":memory:") as raw:
        for statement in DDL:
            raw.execute(statement)
        conn = cast("_DuckDBPersistenceConnection", raw)
        if reference:
            ref_rows: list[RefRow] = [
                (
                    1,
                    "module",
                    "owner",
                    "callable",
                    "callback",
                    "",
                    "target",
                    None,
                    None,
                    1,
                    0,
                ),
                (
                    1,
                    "module",
                    "owner",
                    "callable",
                    "callback",
                    "",
                    "target",
                    "",
                    "",
                    2,
                    0,
                ),
                (
                    1,
                    "module",
                    "owner",
                    "callable",
                    "callback",
                    "",
                    "target",
                    literal_tokens[0],
                    literal_tokens[1],
                    3,
                    0,
                ),
                (
                    1,
                    "module",
                    "owner",
                    "callable",
                    "callback",
                    "",
                    "target",
                    literal_tokens[2],
                    None,
                    4,
                    0,
                ),
            ]
            _flush_callable_ref_record_rows(conn, ref_rows)
            actual = raw.execute(
                "SELECT * FROM callable_ref_records ORDER BY lineno"
            ).fetchall()
            assert actual == ref_rows
        else:
            call_rows: list[CallRow] = [
                (
                    1,
                    "module",
                    "owner",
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
                    "module",
                    "owner",
                    None,
                    "name",
                    "",
                    "target",
                    None,
                    None,
                    None,
                    None,
                    "",
                    "",
                    2,
                    0,
                ),
                (
                    1,
                    "module",
                    "owner",
                    None,
                    "name",
                    "",
                    "target",
                    None,
                    None,
                    None,
                    None,
                    literal_tokens[0],
                    literal_tokens[1],
                    3,
                    0,
                ),
                (
                    1,
                    "module",
                    "owner",
                    None,
                    "name",
                    "",
                    "target",
                    None,
                    None,
                    None,
                    None,
                    literal_tokens[2],
                    None,
                    4,
                    0,
                ),
            ]
            _flush_call_record_rows(conn, call_rows)
            actual = raw.execute(
                "SELECT * FROM call_records ORDER BY lineno"
            ).fetchall()
            assert actual == call_rows


def test_reference_scan_csv_preserves_embedded_quotes_and_delimiters() -> None:
    """Preserve source lines that contain CSV dialect characters.

    Parameters
    ----------
    None

    Returns
    -------
    None
        The staged reference-scan reader retains quotes, commas, empty lines,
        and embedded newlines as source text.
    """
    prefix = "x,y " + "x" * 100
    rows = [(7, line_number, prefix) for line_number in range(1, 2500)]
    rows.extend(
        (
            (7, 2500, 'target("aarch64.svcount")'),
            (7, 2501, "CHECK: call void @f(i32 1, i32 2)"),
            (7, 2502, ""),
            (7, 2503, 'first line\nsecond line with "quotes"'),
            (7, 2504, "carriage\rreturn in source"),
        )
    )
    with duckdb.connect(":memory:") as raw:
        for statement in DDL:
            raw.execute(statement)
        conn = cast("_DuckDBPersistenceConnection", raw)

        _flush_pending_reference_scan_rows(conn, rows)

        actual = raw.execute(
            "SELECT file_id, lineno, line_text "
            "FROM reference_scan_lines ORDER BY lineno"
        ).fetchall()

    assert actual == rows


def test_bulk_csv_parse_failure_rolls_back_partial_insert(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Keep malformed CSV batches from publishing a valid prefix.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary directory for the malformed transport payload.
    monkeypatch : pytest.MonkeyPatch
        Replace CSV staging with a payload containing one valid and one
        malformed record.

    Returns
    -------
    None
        The failed insert leaves the destination table empty and removes its
        temporary transport file.
    """
    csv_path = tmp_path / "malformed.csv"
    csv_path.write_text(
        "1,module,owner,,attribute,valid,target,,,,,,,23,17\r\n"
        '2,module,owner,,attribute,"unterminated,target,,,,,,,24,17\r\n',
        encoding="utf-8",
    )

    def malformed_csv(rows: list[CallRow]) -> tuple[Path, str]:
        """Return the malformed payload for persistence testing.

        Parameters
        ----------
        rows : list of CallRow
            Rows the normal staging function would serialize.

        Returns
        -------
        tuple[pathlib.Path, str]
            Prepared malformed CSV path and null sentinel.
        """
        del rows
        return csv_path, "__unused_null_token__"

    monkeypatch.setattr(
        artifact_persistence,
        "_temporary_csv_path_for_rows",
        malformed_csv,
    )

    with duckdb.connect(":memory:") as raw:
        for statement in DDL:
            raw.execute(statement)
        conn = cast("_DuckDBPersistenceConnection", raw)

        with pytest.raises(duckdb.InvalidInputException):
            _flush_call_record_rows(
                conn,
                [
                    cast(
                        "CallRow",
                        (
                            1,
                            "module",
                            "owner",
                            None,
                            "attribute",
                            "valid",
                            "target",
                            None,
                            None,
                            None,
                            None,
                            None,
                            None,
                            23,
                            17,
                        ),
                    )
                ],
            )

        assert raw.execute("SELECT count(*) FROM call_records").fetchone() == (0,)

    assert not csv_path.exists()
