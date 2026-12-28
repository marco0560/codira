"""Package-local tests for the first-party JSON analyzer distribution."""

from __future__ import annotations

import json
import tomllib
from pathlib import Path

import pytest

from codira_analyzer_json import (
    JsonAnalyzer,
    _classify_json_document_with_facets,
    _load_json_mapping,
    build_analyzer,
)


def test_json_package_declares_expected_entry_point() -> None:
    """
    Keep package metadata aligned to the analyzer entry-point contract.

    Parameters
    ----------
    None

    Returns
    -------
    None
        The test asserts the package advertises the expected analyzer factory.
    """
    pyproject_path = Path(__file__).resolve().parents[1] / "pyproject.toml"
    project = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))

    assert project["project"]["version"] == "2.0.0"
    assert project["project"]["dependencies"] == ["codira>=2.0.0,<3.0.0"]
    assert project["project"]["entry-points"]["codira.analyzers"] == {
        "json": "codira_analyzer_json:build_analyzer"
    }


def test_json_package_builds_expected_analyzer() -> None:
    """
    Keep the package-local factory aligned to the published analyzer name.

    Parameters
    ----------
    None

    Returns
    -------
    None
        The test asserts the factory returns the expected analyzer type and name.
    """
    analyzer = build_analyzer()

    assert isinstance(analyzer, JsonAnalyzer)
    assert analyzer.name == "json"
    assert analyzer.version == "9"


def test_json_analyzer_applies_configuration_options(tmp_path: Path) -> None:
    """
    Apply JSON analyzer family and artifact toggles.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary repository root.

    Returns
    -------
    None
        The test asserts configured JSON options prune optional artifacts.
    """

    schema_path = tmp_path / "schema" / "example.schema.json"
    schema_path.parent.mkdir()
    schema_path.write_text(
        '{"$schema":"https://json-schema.org/draft/2020-12/schema",'
        '"definitions":{"Thing":{"type":"object"}},'
        '"properties":{"name":{"type":"string"}}}',
        encoding="utf-8",
    )
    package_path = tmp_path / "package.json"
    package_path.write_text(
        '{"name":"demo","scripts":{"test":"pytest"},"dependencies":{"codira":"1.0.0"}}',
        encoding="utf-8",
    )

    analyzer = JsonAnalyzer()
    schema = analyzer.configuration_json_schema()
    properties = schema["properties"]
    assert isinstance(properties, dict)
    analyzer.configure(
        {
            "enabled_families": ["schema"],
            "emit_schema_properties": False,
            "emit_scripts": False,
            "emit_dependencies": False,
        }
    )

    result = analyzer.analyze_file(schema_path, tmp_path)

    assert "enabled_families" in properties
    assert analyzer.supports_path(schema_path) is True
    assert analyzer.supports_path(package_path) is False
    assert [declaration.kind for declaration in result.declarations] == [
        "json_schema_definition",
        "json_manifest_facet",
        "json_manifest_facet",
    ]


def test_json_analyzer_classifies_known_documents_with_composable_facets(
    tmp_path: Path,
) -> None:
    """
    Preserve npm recognition while adding its independent semantic facets.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary repository root.

    Returns
    -------
    None
        The test asserts known documents retain deterministic facet evidence.
    """
    source = tmp_path / "package.json"
    source.write_text(
        '{"name":"demo","version":"1.0.0","scripts":{"test":"pytest"}}',
        encoding="utf-8",
    )

    classification = _classify_json_document_with_facets(
        source,
        _load_json_mapping(source),
    )

    assert classification is not None
    assert classification.primary_family == "npm_package_manifest"
    assert classification.facets == (
        "json",
        "manifest",
        "package_metadata",
        "build_configuration",
    )
    assert classification.known_ecosystem == "npm"
    assert classification.evidence == ("recognizer:npm_package_manifest",)


def test_json_analyzer_claims_only_evidenced_generic_manifests(tmp_path: Path) -> None:
    """
    Require structural and corroborating evidence for generic manifest support.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary repository root.

    Returns
    -------
    None
        The test asserts generic-manifest evidence is deterministic and bounded.
    """
    source = tmp_path / "config" / "service-manifest.json"
    source.parent.mkdir()
    source.write_text(
        """{
        "services": {"api": {"path": "src/api"}},
        "deployments": [{"name": "production"}],
        "homepage": "https://example.invalid/service"
        }""",
        encoding="utf-8",
    )

    classification = _classify_json_document_with_facets(
        source,
        _load_json_mapping(source),
    )

    assert classification is not None
    assert classification.primary_family == "generic_manifest"
    assert classification.facets == ("json", "manifest")
    assert classification.known_ecosystem is None
    assert classification.evidence == (
        "structural:multiple_compound_top_level_values",
        "corroboration:repository_context",
        "corroboration:filename",
        "corroboration:meaningful_url_or_path",
    )
    assert classification.score == 5
    assert JsonAnalyzer().supports_path(source) is True


def test_json_analyzer_rejects_filename_only_generic_manifest(tmp_path: Path) -> None:
    """
    Keep a manifest-like filename from becoming sufficient classification evidence.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary repository root.

    Returns
    -------
    None
    The test asserts ordinary valid JSON is covered without inventing manifest
    semantics.
    """
    source = tmp_path / "manifest.json"
    source.write_text('{"task":"build"}', encoding="utf-8")

    classification = _classify_json_document_with_facets(
        source,
        _load_json_mapping(source),
    )

    assert classification is not None
    assert classification.primary_family == "generic_json"
    assert classification.facets == ("json",)
    assert classification.known_ecosystem is None
    assert JsonAnalyzer().supports_path(source) is True


@pytest.mark.parametrize(
    "document", ['{"value":1}', '[1, "two", null]', '"text"', "42", "true", "null"]
)
def test_json_analyzer_accepts_any_valid_json_root(
    tmp_path: Path,
    document: str,
) -> None:
    """Index strict JSON documents with object, array, and scalar roots.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary repository root.
    document : str
        Strict JSON document text.

    Returns
    -------
    None
        The test asserts generic documents become modules with only a JSON facet.
    """
    source = tmp_path / "data.json"
    source.write_text(document, encoding="utf-8")
    analyzer = JsonAnalyzer()

    assert analyzer.supports_path(source) is True
    result = analyzer.analyze_file(source, tmp_path)

    assert result.module.name == "data"
    assert [(item.kind, item.name) for item in result.declarations] == [
        ("json_manifest_facet", "json")
    ]


def test_json_analyzer_accepts_strict_json_under_vscode_path(tmp_path: Path) -> None:
    """Accept strict JSON by syntax even under a conventional JSONC directory.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary repository root.

    Returns
    -------
    None
        The test asserts a path does not exclude otherwise valid JSON.
    """
    source = tmp_path / ".vscode" / "settings.json"
    source.parent.mkdir()
    source.write_text('{"editor.fontSize": 12}', encoding="utf-8")
    analyzer = JsonAnalyzer()

    assert analyzer.supports_path(source) is True
    assert analyzer.analyze_file(source, tmp_path).module.name == "vscode.settings"


def test_jsonc_suffix_receives_jsonc_facet_without_comments(tmp_path: Path) -> None:
    """Treat strict JSON text with a JSONC suffix as a JSONC source.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary repository root.

    Returns
    -------
    None
        The test asserts JSONC extension metadata is independent of whether
        the document uses optional JSONC syntax.
    """
    source = tmp_path / "settings.jsonc"
    source.write_text('{"editor.fontSize": 12}', encoding="utf-8")

    result = JsonAnalyzer().analyze_file(source, tmp_path)

    assert [item.name for item in result.declarations] == ["json", "jsonc"]


def test_jsonl_suffix_discovers_a_single_strict_record(tmp_path: Path) -> None:
    """Discover explicit JSON Lines files, including a single record.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary repository root.

    Returns
    -------
    None
        The test asserts suffix-based JSON Lines recognition and facets.
    """
    source = tmp_path / "events.jsonl"
    source.write_text('{"message":"line\\nbreak"}\n', encoding="utf-8")
    analyzer = JsonAnalyzer()

    assert "*.jsonl" in analyzer.discovery_globs
    assert analyzer.supports_path(source)
    result = analyzer.analyze_file(source, tmp_path)
    assert [item.name for item in result.declarations] == ["json", "jsonl"]


@pytest.mark.parametrize(
    "contents", ['\n  \n{"value":1}\n\n{"value":2}\n', "\n \t\n", ""]
)
def test_jsonl_accepts_blank_lines(tmp_path: Path, contents: str) -> None:
    """Accept blank lines and empty streams in explicit JSON Lines files.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary repository root.
    contents : str
        Record stream containing blank lines or no records.

    Returns
    -------
    None
        The test asserts the JSON Lines facets are preserved.
    """
    source = tmp_path / "events.jsonl"
    source.write_text(contents, encoding="utf-8")

    result = JsonAnalyzer().analyze_file(source, tmp_path)

    assert [item.name for item in result.declarations] == ["json", "jsonl"]


def test_jsonl_blank_lines_do_not_hide_invalid_records(tmp_path: Path) -> None:
    """Report the physical line of an invalid record after blank lines.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary repository root.

    Returns
    -------
    None
        The test asserts malformed nonblank records remain failures.
    """
    source = tmp_path / "events.jsonl"
    source.write_text('\n{"valid":1}\n \n{"broken":}\n', encoding="utf-8")

    with pytest.raises(ValueError, match="invalid JSON Lines record at line 4"):
        JsonAnalyzer().analyze_file(source, tmp_path)


def test_jsonl_path_scope_accepts_records_in_a_json_file(tmp_path: Path) -> None:
    """Recognize JSONL content under an explicitly configured path scope.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary repository root.

    Returns
    -------
    None
        The test asserts explicit path configuration enables JSONL fallback.
    """
    source = tmp_path / "crates" / "vim" / "test_data" / "test_a.json"
    source.parent.mkdir(parents=True)
    source.write_text(
        '\n{"Put":{"state":"line\\n1"}}\n\n{"Key":"a"}\n', encoding="utf-8"
    )
    analyzer = JsonAnalyzer()
    analyzer.configure({"jsonl_paths": ["**/crates/vim/test_data/*.json"]})

    result = analyzer.analyze_file(source, tmp_path)

    assert analyzer.supports_path(source)
    assert [item.name for item in result.declarations] == ["json", "jsonl"]


def test_jsonl_path_scope_accepts_an_empty_fixture(tmp_path: Path) -> None:
    """Recognize an empty JSON Lines fixture within an explicit path scope.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary repository root.

    Returns
    -------
    None
        The test asserts an empty scoped stream receives JSON Lines facets.
    """
    source = tmp_path / "crates" / "vim" / "test_data" / "empty.json"
    source.parent.mkdir(parents=True)
    source.write_text("", encoding="utf-8")
    analyzer = JsonAnalyzer()
    analyzer.configure({"jsonl_paths": ["**/crates/vim/test_data/*.json"]})

    result = analyzer.analyze_file(source, tmp_path)

    assert analyzer.supports_path(source)
    assert [item.name for item in result.declarations] == ["json", "jsonl"]


def test_jsonl_fallback_rejects_pretty_printed_json(tmp_path: Path) -> None:
    """Do not treat a multiline JSON object as line-delimited records.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary repository root.

    Returns
    -------
    None
        The test asserts each physical line must independently be JSON.
    """
    source = tmp_path / "test_data" / "pretty.json"
    source.parent.mkdir()
    source.write_text('{\n  "value": 1\n}\n', encoding="utf-8")
    analyzer = JsonAnalyzer()
    analyzer.configure({"jsonl_paths": ["**/test_data/*.json"]})

    result = analyzer.analyze_file(source, tmp_path)

    assert [item.name for item in result.declarations] == ["json"]


def test_jsonl_fallback_rejects_any_invalid_record(tmp_path: Path) -> None:
    """Reject JSON Lines candidates when any record is malformed.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary repository root.

    Returns
    -------
    None
        The test asserts JSONL fallback never accepts a valid prefix only.
    """
    source = tmp_path / "test_data" / "broken.json"
    source.parent.mkdir()
    source.write_text('{"valid":1}\n{"invalid":}\n', encoding="utf-8")
    analyzer = JsonAnalyzer()
    analyzer.configure({"jsonl_paths": ["**/test_data/*.json"]})

    with pytest.raises(ValueError, match="Unsupported JSON"):
        analyzer.analyze_file(source, tmp_path)


def test_unscoped_concatenated_json_remains_malformed(tmp_path: Path) -> None:
    """Keep concatenated JSON documents invalid without an explicit scope.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary repository root.

    Returns
    -------
    None
        The test asserts JSONL-like contents are not globally reinterpreted.
    """
    source = tmp_path / "concatenated.json"
    source.write_text('{"one":1}\n{"two":2}\n', encoding="utf-8")

    with pytest.raises(ValueError, match="Unsupported JSON document"):
        JsonAnalyzer().analyze_file(source, tmp_path)


def test_jsonl_validation_handles_many_records_without_emitting_them(
    tmp_path: Path,
) -> None:
    """Validate a long record stream with output bounded to the generic module.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary repository root.

    Returns
    -------
    None
        The test asserts records are not expanded into analyzer declarations.
    """
    source = tmp_path / "events.jsonl"
    source.write_text(
        "".join(f'{{"sequence":{number}}}\n' for number in range(5000)),
        encoding="utf-8",
    )

    result = JsonAnalyzer().analyze_file(source, tmp_path)

    assert [item.name for item in result.declarations] == ["json", "jsonl"]


@pytest.mark.parametrize("filename", ["settings.json", "settings.jsonc"])
def test_json_analyzer_accepts_jsonc_without_rewriting_string_contents(
    tmp_path: Path,
    filename: str,
) -> None:
    """Recognize JSONC comments while shielding strings and escapes.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary repository root.
    filename : str
        Supported JSON or JSONC source filename.

    Returns
    -------
    None
        The test asserts JSONC comments and trailing commas are accepted while
        comment-looking string values remain ordinary JSON strings.
    """
    source = tmp_path / ".vscode" / filename
    source.parent.mkdir()
    source.write_text(
        r"""{
            // A line comment.
            "url": "https://example.invalid/a//b",
            "text": "/* not a comment */ and a quote: \"",
            "nested": [1, 2,], /* a block comment */
        }""",
        encoding="utf-8",
    )
    analyzer = JsonAnalyzer()
    assert analyzer.supports_path(source)
    assert "*.jsonc" in analyzer.discovery_globs

    result = analyzer.analyze_file(source, tmp_path)

    assert [declaration.name for declaration in result.declarations] == [
        "json",
        "jsonc",
    ]


@pytest.mark.parametrize(
    ("relative_path", "contents", "expected_family"),
    [
        (
            "package.jsonc",
            '{"name":"demo", "version":"1.0.0", "scripts":{"test":"x"},}',
            "npm_package_manifest",
        ),
        (
            ".releaserc.jsonc",
            '{"plugins": [], "branches": ["main"],}',
            "semantic_release_config",
        ),
        (
            "schema/example.jsonc",
            '{"$schema":"https://json-schema.org/draft/2020-12/schema",'
            '"definitions":{"Thing":{"type":"object"}},}',
            "json_schema",
        ),
    ],
)
def test_json_analyzer_preserves_known_families_for_jsonc_paths(
    tmp_path: Path,
    relative_path: str,
    contents: str,
    expected_family: str,
) -> None:
    """Keep specialized extraction when a known document uses a JSONC suffix.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary repository root.
    relative_path : str
        JSONC filename and optional directory.
    contents : str
        Valid JSONC document text.
    expected_family : str
        Specialized family expected from the recognizer.

    Returns
    -------
    None
        The test asserts JSONC suffix support does not discard known semantics.
    """
    source = tmp_path / relative_path
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text(contents, encoding="utf-8")
    analyzer = JsonAnalyzer()

    result = analyzer.analyze_file(source, tmp_path)

    assert analyzer.supports_path(source)
    assert any(item.name == "jsonc" for item in result.declarations)
    assert any(item.name == "json" for item in result.declarations)
    if expected_family == "npm_package_manifest":
        assert any(item.kind == "json_manifest_script" for item in result.declarations)
    elif expected_family == "semantic_release_config":
        assert result.module.docstring is not None
        assert result.module.docstring.startswith("semantic-release config with")
    else:
        assert any(
            item.kind == "json_schema_definition" for item in result.declarations
        )


@pytest.mark.parametrize(
    "contents", ['{"value": 1, // missing closing object\n', "[,]", "{,}"]
)
def test_json_analyzer_keeps_malformed_jsonc_visible(
    tmp_path: Path, contents: str
) -> None:
    """Reject JSONC whose normalized text still fails strict JSON parsing.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary repository root.
    contents : str
        Malformed JSON or JSONC candidate.

    Returns
    -------
    None
        The test asserts malformed JSONC is not silently accepted as a valid
        document.
    """
    source = tmp_path / ".vscode" / "settings.json"
    source.parent.mkdir()
    source.write_text(contents, encoding="utf-8")

    assert JsonAnalyzer().supports_path(source) is True
    with pytest.raises(ValueError, match="Unsupported JSON"):
        JsonAnalyzer().analyze_file(source, tmp_path)


def test_json_analyzer_rejects_unterminated_jsonc_comment(tmp_path: Path) -> None:
    """Reject an unterminated block comment instead of truncating input.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary repository root.

    Returns
    -------
    None
        The test asserts the lexical JSONC state machine reports the error.
    """
    source = tmp_path / "settings.json"
    source.write_text('{"value": 1 /* unterminated', encoding="utf-8")

    with pytest.raises(ValueError, match="unterminated JSONC block comment"):
        JsonAnalyzer().analyze_file(source, tmp_path)


def test_json_analyzer_reports_malformed_json_in_analysis(tmp_path: Path) -> None:
    """Route malformed JSON to analysis so coverage records its failure.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary repository root.

    Returns
    -------
    None
        The test asserts malformed data is reported instead of dropped.
    """
    source = tmp_path / "broken.json"
    source.write_text('{"value":', encoding="utf-8")
    analyzer = JsonAnalyzer()

    assert analyzer.supports_path(source) is True
    with pytest.raises(ValueError, match="Unsupported JSON document"):
        analyzer.analyze_file(source, tmp_path)


def test_json_analyzer_reports_malformed_json_when_document_family_is_disabled(
    tmp_path: Path,
) -> None:
    """Keep malformed JSON visible when generic document parsing is disabled.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary repository root.

    Returns
    -------
    None
        The test asserts a malformed JSON path does not disappear from coverage.
    """
    source = tmp_path / "broken.json"
    source.write_text('{"value":', encoding="utf-8")
    analyzer = JsonAnalyzer()
    analyzer.configure({"enabled_families": ["schema"]})

    assert analyzer.supports_path(source) is True
    with pytest.raises(ValueError, match="Unsupported JSON document"):
        analyzer.analyze_file(source, tmp_path)


def test_json_analyzer_accepts_large_valid_document(tmp_path: Path) -> None:
    """Do not reject valid documents at an arbitrary size threshold.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary repository root.
    Returns
    -------
    None
        A valid document larger than 32 MiB is analyzed successfully.
    """
    source = tmp_path / "large.json"
    source.write_text('"' + "x" * (33 * 1024 * 1024) + '"', encoding="utf-8")

    assert JsonAnalyzer().supports_path(source) is True
    assert JsonAnalyzer().analyze_file(source, tmp_path).module is not None


def test_json_analyzer_extracts_bounded_generic_manifest_facts(tmp_path: Path) -> None:
    """
    Emit generic structure without assigning an unknown manifest an ecosystem.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary repository root.

    Returns
    -------
    None
        The test asserts bounded keys, paths, arrays, references, and locators.
    """
    source = tmp_path / "config" / "service-manifest.json"
    source.parent.mkdir()
    source.write_text(
        """{
        "services": {"api": {"path": "src/api", "$ref": "schemas/api.json"}},
        "deployments": [{"name": "production"}],
        "homepage": "https://example.invalid/service"
        }""",
        encoding="utf-8",
    )

    result = JsonAnalyzer().analyze_file(source, tmp_path)
    declaration_rows = {
        (declaration.kind, declaration.name, declaration.signature)
        for declaration in result.declarations
    }

    assert (
        "json_manifest_top_level_key",
        "services",
        "manifest top-level key services",
    ) in declaration_rows
    assert (
        "json_manifest_object_path",
        "services.api",
        "manifest object path=services.api",
    ) in declaration_rows
    assert (
        "json_manifest_array",
        "deployments",
        "manifest array path=deployments entries=1",
    ) in declaration_rows
    assert (
        "json_manifest_reference",
        "services.api.$ref",
        "manifest reference path=services.api.$ref target=schemas/api.json",
    ) in declaration_rows
    assert (
        "json_manifest_url",
        "homepage",
        "manifest URL path=homepage value=https://example.invalid/service",
    ) in declaration_rows
    assert (
        "json_manifest_path",
        "services.api.path",
        "manifest path path=services.api.path value=src/api",
    ) in declaration_rows
    assert all(
        declaration.kind != "json_manifest_name" for declaration in result.declarations
    )


def test_json_analyzer_can_disable_generic_manifest_fact_emission(
    tmp_path: Path,
) -> None:
    """
    Keep generic-manifest admission independent from optional fact emission.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary repository root.

    Returns
    -------
    None
    The test asserts disabled structural facts preserve persisted facets.
    """
    source = tmp_path / "config" / "service-manifest.json"
    source.parent.mkdir()
    source.write_text(
        '{"services":{"api":{}},"deployments":[],"homepage":"https://example.invalid"}',
        encoding="utf-8",
    )
    analyzer = JsonAnalyzer()
    analyzer.configure({"emit_generic_facts": False})

    assert analyzer.supports_path(source) is True
    assert [
        declaration.name
        for declaration in analyzer.analyze_file(source, tmp_path).declarations
    ] == ["json", "manifest"]


def test_json_analyzer_persists_facets_and_known_ecosystem(tmp_path: Path) -> None:
    """Expose classification facts through ordinary declaration artifacts.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary repository root.

    Returns
    -------
    None
        The test asserts facets and the known ecosystem have stable kinds.
    """
    source = tmp_path / "package.json"
    source.write_text(
        '{"name":"demo","version":"1.0.0","scripts":{"test":"pytest"}}',
        encoding="utf-8",
    )

    declarations = JsonAnalyzer().analyze_file(source, tmp_path).declarations

    assert ("json_manifest_facet", "json") in {
        (declaration.kind, declaration.name) for declaration in declarations
    }
    assert ("json_manifest_ecosystem", "npm") in {
        (declaration.kind, declaration.name) for declaration in declarations
    }


def test_json_analyzer_reports_generic_manifest_fact_truncation(tmp_path: Path) -> None:
    """
    Make bounded generic fact extraction observable to downstream consumers.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary repository root.

    Returns
    -------
    None
        The test asserts depth limits emit one deterministic truncation fact.
    """
    source = tmp_path / "config" / "service-manifest.json"
    source.parent.mkdir()
    source.write_text(
        json.dumps(
            {
                "services": {"api": {"nested": {"again": {"deep": {}}}}},
                "deployments": [],
                "homepage": "https://example.invalid",
            }
        ),
        encoding="utf-8",
    )

    truncation = [
        declaration
        for declaration in JsonAnalyzer().analyze_file(source, tmp_path).declarations
        if declaration.kind == "json_manifest_truncation"
    ]

    assert len(truncation) == 1
    assert "depth=4" in truncation[0].signature
