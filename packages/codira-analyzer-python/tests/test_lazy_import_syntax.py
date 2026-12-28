"""Regression tests for Python lazy import syntax support."""

from __future__ import annotations

from pathlib import Path

import pytest

from codira_analyzer_python import PythonAnalyzer
from codira_analyzer_python.syntax import parse_python_source
from codira.models import AnalysisCoverageState


@pytest.mark.parametrize(
    ("source", "expected_imports"),
    (
        (
            "lazy import package as pkg\n",
            (("package", "pkg", 1),),
        ),
        (
            "lazy from package import item as local_item\n",
            (("package.item", "local_item", 1),),
        ),
        (
            "lazy from package import (\n item as local_item,\n other,\n)\n",
            (("package.item", "local_item", 1), ("package.other", None, 1)),
        ),
    ),
)
def test_analyzer_extracts_top_level_lazy_imports(
    tmp_path: Path,
    source: str,
    expected_imports: tuple[tuple[str, str | None, int], ...],
) -> None:
    """Normalize lazy import statements like their eager counterparts.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary repository root.
    source : str
        One valid top-level lazy import statement.
    expected_imports : tuple[tuple[str, str | None, int], ...]
        Expected imported name, alias, and source line.

    Returns
    -------
    None
        The test asserts syntax remains parseable and imports are extracted.
    """
    path = tmp_path / "sample.py"
    path.write_text(source, encoding="utf-8")

    result = PythonAnalyzer().analyze_file(path, tmp_path)

    assert result.status is not None
    assert result.status.coverage_state is AnalysisCoverageState.COMPLETE
    assert result.status.diagnostics == ()
    assert tuple((item.name, item.alias, item.lineno) for item in result.imports) == (
        expected_imports
    )


def test_lazy_import_features_preserve_utf8_source_coordinates() -> None:
    """Locate lazy imports in original source after multibyte UTF-8 text.

    Parameters
    ----------
    None

    Returns
    -------
    None
        The test asserts feature coordinates refer to the unmodified source.
    """
    source = "label = 'café'\nlazy import package\nlazy from .module import name\n"

    tree = parse_python_source(source)

    assert tree.diagnostics == ()
    assert tuple(
        (feature.feature, feature.minimum_version, feature.line, feature.column)
        for feature in tree.target_features
    ) == (("lazy_import", "3.15", 2, 0), ("lazy_import", "3.15", 3, 0))


def test_analyzer_reports_lazy_import_for_older_target(
    tmp_path: Path,
) -> None:
    """Report lazy imports as incompatible with a Python 3.14 target.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary repository root.

    Returns
    -------
    None
        The test asserts target diagnostics preserve import artifacts.
    """
    path = tmp_path / "sample.py"
    path.write_text("lazy import package\n", encoding="utf-8")
    analyzer = PythonAnalyzer()
    analyzer.configure({"target_python": "==3.14.*"})

    result = analyzer.analyze_file(path, tmp_path)

    assert result.status is not None
    assert result.status.coverage_state is AnalysisCoverageState.PARTIAL
    assert tuple(
        (diagnostic.category, diagnostic.line, diagnostic.column)
        for diagnostic in result.status.diagnostics
    ) == (("target_version", 1, 0),)
    assert tuple(item.name for item in result.imports) == ("package",)


@pytest.mark.parametrize(
    "source",
    (
        "def load():\n    lazy import package\n",
        "try:\n    lazy import package\nexcept ImportError:\n    pass\n",
        "lazy from package import *\n",
        "lazy from __future__ import annotations\n",
    ),
)
def test_invalid_lazy_import_forms_remain_grammar_errors(source: str) -> None:
    """Reject lazy imports outside supported top-level explicit forms.

    Parameters
    ----------
    source : str
        Invalid lazy import source.

    Returns
    -------
    None
        The test asserts invalid forms are not repaired as ordinary imports.
    """
    tree = parse_python_source(source)

    assert tree.diagnostics
    assert not tree.target_features


def test_lazy_import_text_in_strings_and_comments_is_ordinary_text() -> None:
    """Ignore lazy import spellings outside executable import statements.

    Parameters
    ----------
    None

    Returns
    -------
    None
        The test asserts strings and comments create no feature diagnostics.
    """
    source = (
        'example = "lazy import package"\n'
        'documentation = """lazy from package import item"""\n'
        "# lazy import commented_package\n"
    )

    tree = parse_python_source(source)

    assert tree.diagnostics == ()
    assert tree.target_features == ()
