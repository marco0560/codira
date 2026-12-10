"""JSON analyzer for deterministic structured document indexing.

Responsibilities
----------------
- Classify recognized JSON document families through explicit path and shape rules.
- Index otherwise valid JSON documents without inferring domain-specific symbols.
- Parse claimed JSON files and emit normalized module and declaration artifacts.
- Reject malformed JSON deterministically without inventing symbols.

Design principles
-----------------
Known families retain their specialized symbols. Other JSON documents receive a
module and JSON facet. JSONC documents are recognized separately after comments
and trailing commas are removed by a lexical pass and the result is parsed
strictly.

Architectural role
------------------
This module belongs to the **language analyzer layer** and implements the
first-party JSON analyzer distribution for Phase 2 packaging.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from io import StringIO
from json import JSONDecodeError
from typing import TYPE_CHECKING, Literal, cast

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping
    from pathlib import Path

    from codira.contracts import LanguageAnalyzer

from codira.contracts import (
    AnalyzerCapabilityDeclaration,
    AnalyzerConcurrencyDeclaration,
)
from codira.models import (
    AnalysisResult,
    DeclarationArtifact,
    DeclarationKind,
    ModuleArtifact,
)
from codira.plugin_config import (
    AnalyzerPathFilters,
    analyzer_json_schema,
    analyzer_path_allowed,
    analyzer_path_filters_from_config,
    boolean_property,
    plugin_configuration_fingerprint,
    string_enum_array_property,
)

JsonFamily = Literal[
    "json_schema",
    "npm_package_manifest",
    "semantic_release_config",
    "generic_manifest",
    "generic_json",
    "generic_jsonc",
    "generic_jsonl",
]
JsonFamilyOrNone = JsonFamily | None
JsonFacet = Literal[
    "json",
    "jsonc",
    "jsonl",
    "schema",
    "manifest",
    "package_metadata",
    "build_configuration",
    "configuration",
]
JsonKnownEcosystem = Literal["npm", "semantic_release"]
_CONFIG_FAMILY_TO_JSON_FAMILY: dict[str, JsonFamily] = {
    "schema": "json_schema",
    "package": "npm_package_manifest",
    "release": "semantic_release_config",
    "manifest": "generic_manifest",
    "document": "generic_json",
    "jsonc": "generic_jsonc",
    "jsonl": "generic_jsonl",
}
JsonDocumentFormat = Literal["json", "jsonc", "jsonl"]
JsonScalar = str | int | float | bool | None
_GENERIC_MANIFEST_CONTEXT_DIRECTORIES = frozenset(
    {".github", "config", "deploy", "infra", "manifests", "packages"}
)
_GENERIC_MANIFEST_FILENAME_TOKENS = ("manifest", "descriptor")
_GENERIC_MANIFEST_SCORE_THRESHOLD = 3
_GENERIC_FACT_MAX_DEPTH = 4
_GENERIC_FACT_MAX_CONTAINER_ENTRIES = 32
_GENERIC_FACT_MAX_SCALAR_LENGTH = 256
_GENERIC_FACT_MAX_DECLARATIONS = 200


@dataclass(frozen=True)
class JsonClassification:
    """
    Deterministic semantic classification for one JSON document.

    Parameters
    ----------
    primary_family : JsonFamily
        Existing analyzer family that owns family-specific declaration output.
    facets : tuple[JsonFacet, ...]
        Ordered semantic facets supported by the document evidence.
    known_ecosystem : JsonKnownEcosystem | None
        Known ecosystem identity when deterministic recognizers establish one.
    evidence : tuple[str, ...]
        Ordered evidence identifiers contributing to the classification.
    score : int
        Deterministic generic-manifest evidence score.

    Returns
    -------
    None
        Instances describe classification results only.
    """

    primary_family: JsonFamily
    facets: tuple[JsonFacet, ...]
    known_ecosystem: JsonKnownEcosystem | None
    evidence: tuple[str, ...]
    score: int


def _sanitize_module_segment(segment: str) -> str:
    """
    Normalize one path segment for JSON module naming.

    Parameters
    ----------
    segment : str
        Raw repository-relative path segment.

    Returns
    -------
    str
        Segment rewritten to avoid ambiguous dotted module names.
    """
    normalized = segment.strip().replace("-", "_").replace(".", "_")
    return normalized.lstrip("_") or "json"


def _module_name_for_path(path: Path, root: Path) -> str:
    """
    Derive the logical module name for one supported JSON file.

    Parameters
    ----------
    path : pathlib.Path
        JSON file being analyzed.
    root : pathlib.Path
        Repository root used for relative naming.

    Returns
    -------
    str
        Dotted module identity derived from the repository-relative path.
    """
    relative = path.relative_to(root)
    parent_segments = [
        _sanitize_module_segment(part) for part in relative.parent.parts if part
    ]
    filename_segment = _sanitize_module_segment(path.stem)
    return ".".join((*parent_segments, filename_segment))


def _module_stable_id(path: Path, root: Path) -> str:
    """
    Build the durable identity for one JSON-backed module.

    Parameters
    ----------
    path : pathlib.Path
        Source path being analyzed.
    root : pathlib.Path
        Repository root used for relative identity derivation.

    Returns
    -------
    str
        Durable JSON module identity.
    """
    return f"json:module:{path.relative_to(root).as_posix()}"


def _reject_non_json_constant(token: str) -> object:
    """Reject Python's non-standard NaN and Infinity JSON extensions.

    Parameters
    ----------
    token : str
        Non-standard numeric token supplied by the standard JSON decoder.

    Returns
    -------
    object
        This function never returns.

    Raises
    ------
    ValueError
        Always, because NaN and Infinity are not valid JSON values.
    """
    msg = f"non-standard numeric token {token}"
    raise ValueError(msg)


def _parse_json_text(text: str) -> object:
    """Parse text with strict JSON constants and recursion handling.

    Parameters
    ----------
    text : str
        JSON text to decode.

    Returns
    -------
    object
        Parsed JSON value.

    Raises
    ------
    ValueError
        If the text is not strict JSON.
    """
    try:
        return json.loads(text, parse_constant=_reject_non_json_constant)
    except JSONDecodeError as exc:
        msg = f"{exc.msg} at line {exc.lineno} column {exc.colno}"
        raise ValueError(msg) from exc
    except RecursionError as exc:
        raise ValueError("nesting exceeds parser limit") from exc
    except ValueError as exc:
        raise ValueError(str(exc)) from exc


def _normalize_jsonc(text: str) -> tuple[str, bool]:
    """Remove JSONC comments and trailing commas with lexical shielding.

    Parameters
    ----------
    text : str
        Candidate JSON or JSONC source text.

    Returns
    -------
    tuple[str, bool]
        Text suitable for strict JSON parsing and whether JSONC syntax was
        removed.

    Raises
    ------
    ValueError
        If a block comment is unterminated.

    Notes
    -----
    Strings and their escape sequences are copied verbatim. Comment markers
    and commas inside strings therefore cannot alter the normalized document.
    Non-comment slash characters are also copied and remain subject to the
    strict JSON parser.
    """
    output: list[str] = []
    state = "normal"
    changed = False
    index = 0
    while index < len(text):
        char = text[index]
        following = text[index + 1] if index + 1 < len(text) else ""
        if state == "normal":
            if char == '"':
                output.append(char)
                state = "string"
                index += 1
            elif char == "/" and following == "/":
                output.extend((" ", " "))
                state = "line_comment"
                changed = True
                index += 2
            elif char == "/" and following == "*":
                output.extend((" ", " "))
                state = "block_comment"
                changed = True
                index += 2
            else:
                output.append(char)
                index += 1
        elif state == "string":
            output.append(char)
            if char == "\\":
                state = "escape"
            elif char == '"':
                state = "normal"
            index += 1
        elif state == "escape":
            output.append(char)
            state = "string"
            index += 1
        elif state == "line_comment":
            if char in "\r\n":
                output.append(char)
                state = "normal"
            else:
                output.append(" ")
            index += 1
        else:
            if char == "*" and following == "/":
                output.extend((" ", " "))
                state = "normal"
                index += 2
            else:
                output.append(char if char in "\r\n" else " ")
                index += 1

    if state == "block_comment":
        raise ValueError("unterminated JSONC block comment")

    index = 0
    state = "normal"
    while index < len(output):
        char = output[index]
        if state == "normal":
            if char == '"':
                state = "string"
            elif char == ",":
                lookahead = index + 1
                previous = index - 1
                while previous >= 0 and output[previous].isspace():
                    previous -= 1
                while (
                    index < len(output)
                    and lookahead < len(output)
                    and output[lookahead].isspace()
                ):
                    lookahead += 1
                if (
                    previous >= 0
                    and output[previous] not in "[{,:"
                    and lookahead < len(output)
                    and output[lookahead] in "]}"
                ):
                    output[index] = " "
                    changed = True
            index += 1
        elif state == "string":
            if char == "\\":
                state = "escape"
            elif char == '"':
                state = "normal"
            index += 1
        else:
            state = "string"
            index += 1

    return "".join(output), changed


def _parse_jsonl_text(text: str, *, minimum_records: int) -> list[object]:
    """Validate JSON Lines records without retaining their decoded values.

    Parameters
    ----------
    text : str
        Candidate JSON Lines source text.
    minimum_records : int
        Minimum number of complete records required for recognition.

    Returns
    -------
    list[object]
        Empty list after all records have been validated. JSON Lines receives
        generic indexing, so record values are intentionally discarded.

    Raises
    ------
    ValueError
        If a record is blank or invalid, or there are too few records.
    """
    record_count = 0
    for line_number, line in enumerate(StringIO(text), start=1):
        if not line.strip():
            raise ValueError(f"blank JSON Lines record at line {line_number}")
        try:
            _parse_json_text(line)
        except ValueError as exc:
            msg = f"invalid JSON Lines record at line {line_number}: {exc}"
            raise ValueError(msg) from exc
        record_count += 1
    if record_count < minimum_records:
        raise ValueError(f"expected at least {minimum_records} JSON Lines records")
    return []


def _load_json_document_with_format(
    path: Path,
    *,
    allow_jsonl: bool = False,
) -> tuple[object, JsonDocumentFormat]:
    """Parse strict JSON, JSONC, or explicitly scoped JSON Lines.

    Parameters
    ----------
    path : pathlib.Path
        JSON, JSONC, or JSON Lines file to parse.
    allow_jsonl : bool, optional
        Whether a ``.json`` file may use JSON Lines fallback recognition.

    Returns
    -------
    tuple[object, JsonDocumentFormat]
        Parsed value and the syntax format accepted for the source.

    Raises
    ------
    ValueError
        If the enabled JSON formats do not parse the source.
    """
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        msg = f"Unsupported JSON document in {path}: input is not UTF-8"
        raise ValueError(msg) from exc

    if path.suffix == ".jsonl":
        try:
            return _parse_jsonl_text(text, minimum_records=1), "jsonl"
        except ValueError as exc:
            msg = f"Unsupported JSON Lines document in {path}: {exc}"
            raise ValueError(msg) from exc

    try:
        document_format: JsonDocumentFormat = (
            "jsonc" if path.suffix == ".jsonc" else "json"
        )
        return _parse_json_text(text), document_format
    except ValueError as strict_error:
        jsonc_error: ValueError | None = None
        changed = False
        try:
            normalized, changed = _normalize_jsonc(text)
        except ValueError as exc:
            jsonc_error = exc
        if changed:
            try:
                payload = _parse_json_text(normalized)
            except ValueError as exc:
                jsonc_error = exc
            else:
                return payload, "jsonc"
        if allow_jsonl:
            try:
                # An explicit path scope can identify an empty fixture as an
                # empty JSON Lines stream. Unscoped files retain the strict
                # JSON/JSONC behavior above.
                return _parse_jsonl_text(text, minimum_records=0), "jsonl"
            except ValueError:
                pass
        if jsonc_error is not None:
            msg = f"Unsupported JSONC document in {path}: {jsonc_error}"
            raise ValueError(msg) from jsonc_error
        msg = f"Unsupported JSON document in {path}: {strict_error}"
        raise ValueError(msg) from strict_error


def _load_json_document(path: Path) -> object:
    """
    Parse one JSON document.

    Parameters
    ----------
    path : pathlib.Path
        JSON file to parse.

    Returns
    -------
    object
        Parsed JSON value, which may be an object, array, string, number,
        boolean, or null.

    Raises
    ------
    ValueError
        If the file is not valid JSON.
    """
    return _load_json_document_with_format(path)[0]


def _load_json_mapping(path: Path) -> dict[str, object]:
    """Parse one JSON file and require an object-valued document root.

    Parameters
    ----------
    path : pathlib.Path
        JSON file to parse.

    Returns
    -------
    dict[str, object]
        Parsed top-level JSON object.

    Raises
    ------
    TypeError
        If the top-level JSON value is not an object.
    ValueError
        If the file is not valid JSON.
    """
    payload = _load_json_document(path)
    if not isinstance(payload, dict):
        msg = f"Unsupported JSON document in {path}: top-level value must be an object"
        raise TypeError(msg)
    return cast("dict[str, object]", payload)


def _classify_json_path(path: Path) -> JsonFamilyOrNone:
    """
    Classify a JSON path through explicit repo-relative filename rules.

    Parameters
    ----------
    path : pathlib.Path
        Candidate JSON file path.

    Returns
    -------
    {"json_schema", "npm_package_manifest", "semantic_release_config", "generic_manifest"} | None
        Deterministic family chosen by the path rule, or ``None`` when the path
        is not conclusive.
    """
    if path.name in {"package-lock.json", "package-lock.jsonc"}:
        return None
    if ".vscode" in path.parts:
        return None
    if path.name in {"package.json", "package.jsonc"}:
        return "npm_package_manifest"
    if path.name in {".releaserc.json", ".releaserc.jsonc"}:
        return "semantic_release_config"
    if path.suffix in {".json", ".jsonc"} and (
        path.parent.name == "schema" or "schema" in path.stem.lower()
    ):
        return "json_schema"
    return None


def _is_json_schema_document(payload: dict[str, object]) -> bool:
    """
    Decide whether one parsed JSON object is a JSON Schema document.

    Parameters
    ----------
    payload : dict[str, object]
        Parsed JSON object to classify.

    Returns
    -------
    bool
        ``True`` when the document exposes deterministic JSON Schema markers.
    """
    schema_uri = payload.get("$schema")
    schema_markers = {"properties", "$defs", "definitions", "items"}
    marker_count = sum(1 for marker in schema_markers if marker in payload)
    return (
        isinstance(schema_uri, str)
        and bool(schema_uri.strip())
        or marker_count >= 2
        or ("type" in payload and "properties" in payload)
    )


def _is_package_manifest(payload: dict[str, object]) -> bool:
    """
    Decide whether one parsed JSON object is an npm-style package manifest.

    Parameters
    ----------
    payload : dict[str, object]
        Parsed JSON object to classify.

    Returns
    -------
    bool
        ``True`` when the document exposes deterministic package-manifest
        markers.
    """
    name = payload.get("name")
    version = payload.get("version")
    manifest_markers = {
        "scripts",
        "dependencies",
        "devDependencies",
        "peerDependencies",
        "optionalDependencies",
        "bin",
    }
    return (
        isinstance(name, str)
        and bool(name.strip())
        and (
            isinstance(version, str)
            or any(marker in payload for marker in manifest_markers)
        )
    )


def _is_semantic_release_config(payload: dict[str, object]) -> bool:
    """
    Decide whether one parsed JSON object is a semantic-release config file.

    Parameters
    ----------
    payload : dict[str, object]
        Parsed JSON object to classify.

    Returns
    -------
    bool
        ``True`` when the document exposes deterministic semantic-release
        configuration markers.
    """
    return "plugins" in payload and ("branches" in payload or "tagFormat" in payload)


def _generic_manifest_evidence(
    path: Path,
    payload: dict[str, object],
) -> tuple[tuple[str, ...], int, bool, bool]:
    """
    Score bounded, inspectable evidence for an unknown JSON manifest.

    Parameters
    ----------
    path : pathlib.Path
        Candidate JSON file path.
    payload : dict[str, object]
        Parsed object-root JSON payload.

    Returns
    -------
    tuple[tuple[str, ...], int, bool, bool]
        Ordered evidence, score, structural-signal flag, and corroboration flag.

    Notes
    -----
    Generic manifests require both structural evidence and independent
    corroboration. Filename evidence is intentionally corroborating only.
    """
    evidence: list[str] = []
    score = 0
    structural = False
    corroboration = False

    compound_values = [
        value for value in payload.values() if isinstance(value, (dict, list))
    ]
    if len(compound_values) >= 2:
        evidence.append("structural:multiple_compound_top_level_values")
        score += 2
        structural = True
    elif len(compound_values) == 1 and len(payload) >= 3:
        evidence.append("structural:compound_top_level_value")
        score += 1
        structural = True

    if "$ref" in payload and isinstance(payload["$ref"], str):
        evidence.append("structural:top_level_reference")
        score += 1
        structural = True

    schema_uri = payload.get("$schema")
    if isinstance(schema_uri, str) and schema_uri.strip():
        evidence.append("corroboration:schema_uri")
        score += 2
        corroboration = True

    if any(part in _GENERIC_MANIFEST_CONTEXT_DIRECTORIES for part in path.parts):
        evidence.append("corroboration:repository_context")
        score += 1
        corroboration = True

    normalized_name = path.stem.lower()
    if any(token in normalized_name for token in _GENERIC_MANIFEST_FILENAME_TOKENS):
        evidence.append("corroboration:filename")
        score += 1
        corroboration = True

    for value in payload.values():
        if isinstance(value, str) and (
            value.startswith(("http://", "https://", "./", "../")) or "/" in value
        ):
            evidence.append("corroboration:meaningful_url_or_path")
            score += 1
            corroboration = True
            break

    return tuple(evidence), score, structural, corroboration


def _classify_generic_manifest(
    path: Path,
    payload: dict[str, object],
) -> JsonClassification | None:
    """
    Classify an unknown JSON document as a conservative generic manifest.

    Parameters
    ----------
    path : pathlib.Path
        Candidate JSON file path.
    payload : dict[str, object]
        Parsed object-root JSON payload.

    Returns
    -------
    JsonClassification | None
        Generic-manifest classification when the evidence contract is met.
    """
    evidence, score, structural, corroboration = _generic_manifest_evidence(
        path, payload
    )
    if score < _GENERIC_MANIFEST_SCORE_THRESHOLD or not structural or not corroboration:
        return None
    return JsonClassification(
        primary_family="generic_manifest",
        facets=("json", "manifest"),
        known_ecosystem=None,
        evidence=evidence,
        score=score,
    )


def _classify_json_payload(payload: dict[str, object]) -> JsonFamilyOrNone:
    """
    Classify one parsed JSON object through strong structural markers.

    Parameters
    ----------
    payload : dict[str, object]
        Parsed JSON object to classify.

    Returns
    -------
    {"json_schema", "npm_package_manifest", "semantic_release_config", "generic_manifest"} | None
        Deterministic family chosen by content, or ``None`` when the payload is
        not a supported JSON family.
    """
    if _is_json_schema_document(payload):
        return "json_schema"
    if _is_package_manifest(payload):
        return "npm_package_manifest"
    if _is_semantic_release_config(payload):
        return "semantic_release_config"
    return None


def _classify_json_document(path: Path, payload: dict[str, object]) -> JsonFamilyOrNone:
    """
    Classify one JSON file through path-first then shape-based rules.

    Parameters
    ----------
    path : pathlib.Path
        Candidate JSON file path.
    payload : dict[str, object]
        Parsed JSON object to classify.

    Returns
    -------
    {"json_schema", "npm_package_manifest", "semantic_release_config", "generic_manifest"} | None
        Deterministic supported family, or ``None`` when the file stays
        intentionally unsupported.
    """
    path_family = _classify_json_path(path)
    if path_family == "json_schema" and _is_json_schema_document(payload):
        return path_family
    if path_family == "npm_package_manifest" and _is_package_manifest(payload):
        return path_family
    if path_family == "semantic_release_config" and _is_semantic_release_config(
        payload
    ):
        return path_family
    return _classify_json_payload(payload)


def _classify_json_document_with_facets(
    path: Path,
    payload: object,
    *,
    document_format: JsonDocumentFormat = "json",
) -> JsonClassification:
    """
    Classify one JSON document into composable semantic facets.

    Parameters
    ----------
    path : pathlib.Path
        Candidate JSON file path.
    payload : object
        Parsed JSON payload.
    document_format : {"json", "jsonc", "jsonl"}, optional
        Syntax format accepted for the source.

    Returns
    -------
    JsonClassification
        Faceted classification for a recognized family or valid JSON document.
    """
    if document_format == "jsonl":
        return JsonClassification(
            primary_family="generic_jsonl",
            facets=("json", "jsonl"),
            known_ecosystem=None,
            evidence=("recognizer:valid_json_lines",),
            score=0,
        )

    if path.name == "package-lock.json":
        return JsonClassification(
            primary_family=(
                "generic_jsonc" if document_format == "jsonc" else "generic_json"
            ),
            facets=("json", "jsonc") if document_format == "jsonc" else ("json",),
            known_ecosystem=None,
            evidence=("filename:package_lock",),
            score=0,
        )

    object_payload = payload if isinstance(payload, dict) else None
    family = (
        _classify_json_document(path, cast("dict[str, object]", object_payload))
        if object_payload is not None
        else None
    )
    if family == "json_schema":
        return JsonClassification(
            primary_family=family,
            facets=("json", "schema", "jsonc")
            if document_format == "jsonc"
            else ("json", "schema"),
            known_ecosystem=None,
            evidence=("recognizer:json_schema",),
            score=0,
        )
    if family == "npm_package_manifest":
        facets: tuple[JsonFacet, ...] = (
            ("json", "manifest", "package_metadata", "jsonc")
            if document_format == "jsonc"
            else ("json", "manifest", "package_metadata")
        )
        if object_payload is not None and "scripts" in object_payload:
            facets = (*facets, "build_configuration")
        return JsonClassification(
            primary_family=family,
            facets=facets,
            known_ecosystem="npm",
            evidence=("recognizer:npm_package_manifest",),
            score=0,
        )
    if family == "semantic_release_config":
        return JsonClassification(
            primary_family=family,
            facets=("json", "configuration", "build_configuration", "jsonc")
            if document_format == "jsonc"
            else ("json", "configuration", "build_configuration"),
            known_ecosystem="semantic_release",
            evidence=("recognizer:semantic_release_config",),
            score=0,
        )
    if object_payload is not None:
        manifest = _classify_generic_manifest(
            path,
            cast("dict[str, object]", object_payload),
        )
        if manifest is not None:
            if document_format == "jsonc":
                manifest = JsonClassification(
                    primary_family=manifest.primary_family,
                    facets=(*manifest.facets, "jsonc"),
                    known_ecosystem=manifest.known_ecosystem,
                    evidence=manifest.evidence,
                    score=manifest.score,
                )
            return manifest
    return JsonClassification(
        primary_family=(
            "generic_jsonc" if document_format == "jsonc" else "generic_json"
        ),
        facets=("json", "jsonc") if document_format == "jsonc" else ("json",),
        known_ecosystem=None,
        evidence=("recognizer:valid_json_document",),
        score=0,
    )


def _scalar_text(value: object) -> str | None:
    """
    Convert one JSON scalar into deterministic text.

    Parameters
    ----------
    value : object
        Candidate scalar value.

    Returns
    -------
    str | None
        Text representation for supported scalar values, or ``None`` when the
        value is not a scalar.
    """
    if isinstance(value, str):
        stripped = value.strip()
        return stripped or None
    if value is None:
        return None
    if isinstance(value, (int, float, bool)):
        return str(cast("JsonScalar", value))
    return None


def _schema_docstring(payload: dict[str, object]) -> str:
    """
    Build the module summary used for one JSON Schema document.

    Parameters
    ----------
    payload : dict[str, object]
        Parsed JSON Schema document.

    Returns
    -------
    str
        Concise module summary for indexing and explain output.
    """
    title = payload.get("title")
    description = payload.get("description")

    if isinstance(title, str) and title.strip():
        summary = f"JSON Schema: {title.strip()}."
    else:
        summary = "JSON Schema document."

    if isinstance(description, str) and description.strip():
        return f"{summary} {description.strip()}"
    return summary


def _package_docstring(payload: dict[str, object]) -> str:
    """
    Build the module summary used for one package manifest.

    Parameters
    ----------
    payload : dict[str, object]
        Parsed package manifest.

    Returns
    -------
    str
        Concise package-manifest summary.
    """
    package_name = _scalar_text(payload.get("name")) or "unnamed package"
    version = _scalar_text(payload.get("version"))
    if version is None:
        return f"Package manifest: {package_name}."
    return f"Package manifest: {package_name} version {version}."


def _release_docstring(payload: dict[str, object]) -> str:
    """
    Build the module summary used for one semantic-release config.

    Parameters
    ----------
    payload : dict[str, object]
        Parsed semantic-release config.

    Returns
    -------
    str
        Concise semantic-release configuration summary.
    """
    branches = payload.get("branches")
    plugins = payload.get("plugins")
    branch_count = len(branches) if isinstance(branches, list) else 0
    plugin_count = len(plugins) if isinstance(plugins, list) else 0
    return (
        "semantic-release config with "
        f"{branch_count} branch entries and {plugin_count} plugin entries."
    )


def _join_path_segments(segments: Iterable[str]) -> str:
    """
    Join normalized schema path segments into one symbol name.

    Parameters
    ----------
    segments : collections.abc.Iterable[str]
        Ordered path fragments to join.

    Returns
    -------
    str
        Dotted path string for symbol naming.
    """
    return ".".join(segment for segment in segments if segment)


def _extract_schema_property_declarations(
    path: Path,
    payload: dict[str, object],
) -> tuple[DeclarationArtifact, ...]:
    """
    Extract deterministic property-path symbols from one JSON Schema document.

    Parameters
    ----------
    path : pathlib.Path
        Schema file being analyzed.
    payload : dict[str, object]
        Parsed JSON Schema payload.

    Returns
    -------
    tuple[codira.models.DeclarationArtifact, ...]
        Property-path declarations in deterministic order.
    """
    declarations: list[DeclarationArtifact] = []

    def walk_schema(node: object, prefix: tuple[str, ...]) -> None:
        if not isinstance(node, dict):
            return

        properties = node.get("properties")
        if isinstance(properties, dict):
            for property_name in sorted(properties):
                child = properties[property_name]
                property_path = (*prefix, str(property_name))
                if isinstance(child, dict):
                    description = _scalar_text(child.get("description"))
                    type_name = _scalar_text(child.get("type")) or "unknown"
                else:
                    description = None
                    type_name = "unknown"
                dotted_path = _join_path_segments(property_path)
                declarations.append(
                    DeclarationArtifact(
                        name=dotted_path,
                        stable_id=(
                            f"json:schema_property:{path.as_posix()}:{dotted_path}"
                        ),
                        kind="json_schema_property",
                        lineno=1,
                        signature=f"property path={dotted_path} type={type_name}",
                        docstring=description,
                    )
                )
                walk_schema(child, property_path)

        items = node.get("items")
        if isinstance(items, dict):
            walk_schema(items, (*prefix, "[]"))

    walk_schema(payload, ())
    return tuple(declarations)


def _extract_schema_definition_declarations(
    path: Path,
    payload: dict[str, object],
) -> tuple[DeclarationArtifact, ...]:
    """
    Extract deterministic definition symbols from one JSON Schema document.

    Parameters
    ----------
    path : pathlib.Path
        Schema file being analyzed.
    payload : dict[str, object]
        Parsed JSON Schema payload.

    Returns
    -------
    tuple[codira.models.DeclarationArtifact, ...]
        Definition declarations in deterministic order.
    """
    declarations: list[DeclarationArtifact] = []
    for section_name in ("$defs", "definitions"):
        section = payload.get(section_name)
        if not isinstance(section, dict):
            continue
        for definition_name in sorted(section):
            definition = section[definition_name]
            description = (
                _scalar_text(definition.get("description"))
                if isinstance(definition, dict)
                else None
            )
            type_name = (
                _scalar_text(definition.get("type"))
                if isinstance(definition, dict)
                else None
            ) or "unknown"
            declarations.append(
                DeclarationArtifact(
                    name=str(definition_name),
                    stable_id=(
                        f"json:schema_definition:{path.as_posix()}:{definition_name}"
                    ),
                    kind="json_schema_definition",
                    lineno=1,
                    signature=f"definition {definition_name} type={type_name}",
                    docstring=description,
                )
            )
    return tuple(declarations)


def _extract_package_declarations(
    path: Path,
    payload: dict[str, object],
) -> tuple[DeclarationArtifact, ...]:
    """
    Extract deterministic symbols from one package manifest.

    Parameters
    ----------
    path : pathlib.Path
        Package manifest file being analyzed.
    payload : dict[str, object]
        Parsed package manifest.

    Returns
    -------
    tuple[codira.models.DeclarationArtifact, ...]
        Manifest declarations in deterministic order.
    """
    declarations: list[DeclarationArtifact] = []
    package_name = _scalar_text(payload.get("name"))
    version = _scalar_text(payload.get("version"))

    if package_name is not None:
        declarations.append(
            DeclarationArtifact(
                name=package_name,
                stable_id=f"json:package_name:{path.as_posix()}:{package_name}",
                kind="json_manifest_name",
                lineno=1,
                signature=(
                    f"package name={package_name}"
                    if version is None
                    else f"package name={package_name} version={version}"
                ),
                docstring=None,
            )
        )

    scripts = payload.get("scripts")
    if isinstance(scripts, dict):
        for script_name in sorted(scripts):
            script_body = _scalar_text(scripts[script_name])
            declarations.append(
                DeclarationArtifact(
                    name=str(script_name),
                    stable_id=f"json:package_script:{path.as_posix()}:{script_name}",
                    kind="json_manifest_script",
                    lineno=1,
                    signature=(
                        f"package script {script_name}"
                        if script_body is None
                        else f"package script {script_name}: {script_body}"
                    ),
                    docstring=None,
                )
            )

    dependency_sections = (
        "dependencies",
        "devDependencies",
        "peerDependencies",
        "optionalDependencies",
    )
    for section_name in dependency_sections:
        section = payload.get(section_name)
        if not isinstance(section, dict):
            continue
        for dependency_name in sorted(section):
            version_range = _scalar_text(section[dependency_name]) or "unknown"
            declarations.append(
                DeclarationArtifact(
                    name=str(dependency_name),
                    stable_id=(
                        "json:package_dependency:"
                        f"{path.as_posix()}:{section_name}:{dependency_name}"
                    ),
                    kind="json_manifest_dependency",
                    lineno=1,
                    signature=(
                        f"package dependency section={section_name} "
                        f"name={dependency_name} version={version_range}"
                    ),
                    docstring=None,
                )
            )

    return tuple(declarations)


def _generic_fact_scalar(value: object) -> str | None:
    """
    Normalize one bounded scalar value for generic manifest facts.

    Parameters
    ----------
    value : object
        Candidate JSON scalar.

    Returns
    -------
    str | None
        Normalized scalar within the fact-size limit, or ``None`` when omitted.
    """
    scalar = _scalar_text(value)
    if scalar is None or len(scalar) > _GENERIC_FACT_MAX_SCALAR_LENGTH:
        return None
    return scalar


def _is_meaningful_manifest_path(value: str) -> bool:
    """
    Decide whether a scalar is a repository-oriented relative path value.

    Parameters
    ----------
    value : str
        Normalized scalar candidate.

    Returns
    -------
    bool
        ``True`` when the value is a non-URL path-like relative locator.
    """
    return not value.startswith(("http://", "https://")) and (
        value.startswith(("./", "../")) or "/" in value
    )


def _extract_generic_manifest_declarations(
    path: Path,
    payload: dict[str, object],
) -> tuple[DeclarationArtifact, ...]:
    """
    Extract bounded structural facts from one recognized generic manifest.

    Parameters
    ----------
    path : pathlib.Path
        Generic manifest file being analyzed.
    payload : dict[str, object]
        Parsed generic-manifest payload.

    Returns
    -------
    tuple[codira.models.DeclarationArtifact, ...]
        Deterministically ordered structural declarations capped by module limits.

    Notes
    -----
    The extractor reports structure and explicit locator values only. It never
    promotes arbitrary field names into ecosystem-specific semantics.
    """
    declarations: list[DeclarationArtifact] = []
    source = path.as_posix()
    truncated = False

    def append_fact(
        *,
        kind: str,
        name: str,
        signature: str,
        identity: str,
    ) -> None:
        """
        Append one bounded generic fact when declaration capacity remains.

        Parameters
        ----------
        kind : str
            Generic JSON declaration kind.
        name : str
            Canonical JSON path used as the fact name.
        signature : str
            Deterministic semantic text for the fact.
        identity : str
            Stable-ID suffix that differentiates facts at one JSON path.

        Returns
        -------
        None
            The declaration is appended only while the fixed capacity remains.
        """
        nonlocal truncated
        if len(declarations) >= _GENERIC_FACT_MAX_DECLARATIONS - 1:
            truncated = True
            return
        declarations.append(
            DeclarationArtifact(
                name=name,
                stable_id=f"json:generic_manifest:{kind}:{source}:{identity}",
                kind=cast("DeclarationKind", kind),
                lineno=1,
                signature=signature,
                docstring=None,
            )
        )

    for top_level_key in sorted(payload):
        append_fact(
            kind="json_manifest_top_level_key",
            name=top_level_key,
            signature=f"manifest top-level key {top_level_key}",
            identity=f"top_level:{top_level_key}",
        )
    if len(payload) > _GENERIC_FACT_MAX_CONTAINER_ENTRIES:
        truncated = True

    def walk(value: object, segments: tuple[str, ...], depth: int) -> None:
        """
        Traverse bounded JSON containers and emit generic structural facts.

        Parameters
        ----------
        value : object
            Current parsed JSON value.
        segments : tuple[str, ...]
            Canonical path to the current value.
        depth : int
            Current container depth beneath the document root.

        Returns
        -------
        None
            Facts are appended through the enclosing bounded collector.
        """
        nonlocal truncated
        if len(declarations) >= _GENERIC_FACT_MAX_DECLARATIONS - 1:
            truncated = True
            return
        dotted_path = _join_path_segments(segments)
        if isinstance(value, dict):
            if depth > 1:
                append_fact(
                    kind="json_manifest_object_path",
                    name=dotted_path,
                    signature=f"manifest object path={dotted_path}",
                    identity=f"object:{dotted_path}",
                )
            if depth >= _GENERIC_FACT_MAX_DEPTH:
                if value:
                    truncated = True
                return
            sorted_keys = sorted(value)
            if len(sorted_keys) > _GENERIC_FACT_MAX_CONTAINER_ENTRIES:
                truncated = True
            for key in sorted_keys[:_GENERIC_FACT_MAX_CONTAINER_ENTRIES]:
                child = value[key]
                child_segments = (*segments, str(key))
                child_path = _join_path_segments(child_segments)
                if key == "$ref":
                    reference = _generic_fact_scalar(child)
                    if reference is not None:
                        append_fact(
                            kind="json_manifest_reference",
                            name=child_path,
                            signature=(
                                f"manifest reference path={child_path} target={reference}"
                            ),
                            identity=f"reference:{child_path}:{reference}",
                        )
                walk(child, child_segments, depth + 1)
            return

        if isinstance(value, list):
            append_fact(
                kind="json_manifest_array",
                name=dotted_path,
                signature=f"manifest array path={dotted_path} entries={len(value)}",
                identity=f"array:{dotted_path}",
            )
            if depth >= _GENERIC_FACT_MAX_DEPTH:
                if value:
                    truncated = True
                return
            if len(value) > _GENERIC_FACT_MAX_CONTAINER_ENTRIES:
                truncated = True
            for index, child in enumerate(value[:_GENERIC_FACT_MAX_CONTAINER_ENTRIES]):
                walk(child, (*segments, f"[{index}]"), depth + 1)
            return

        raw_scalar = _scalar_text(value)
        if raw_scalar is not None and len(raw_scalar) > _GENERIC_FACT_MAX_SCALAR_LENGTH:
            truncated = True
            return
        scalar = _generic_fact_scalar(value)
        if scalar is None:
            return
        if scalar.startswith(("http://", "https://")):
            append_fact(
                kind="json_manifest_url",
                name=dotted_path,
                signature=f"manifest URL path={dotted_path} value={scalar}",
                identity=f"url:{dotted_path}:{scalar}",
            )
        elif _is_meaningful_manifest_path(scalar):
            append_fact(
                kind="json_manifest_path",
                name=dotted_path,
                signature=f"manifest path path={dotted_path} value={scalar}",
                identity=f"path:{dotted_path}:{scalar}",
            )

    walk(payload, (), 0)
    if truncated:
        declarations.append(
            DeclarationArtifact(
                name="truncated",
                stable_id=f"json:generic_manifest:truncation:{source}",
                kind="json_manifest_truncation",
                lineno=1,
                signature=(
                    "manifest fact extraction truncated "
                    f"depth={_GENERIC_FACT_MAX_DEPTH} "
                    f"container_entries={_GENERIC_FACT_MAX_CONTAINER_ENTRIES} "
                    f"scalar_length={_GENERIC_FACT_MAX_SCALAR_LENGTH} "
                    f"declarations={_GENERIC_FACT_MAX_DECLARATIONS}"
                ),
                docstring=None,
            )
        )
    return tuple(declarations)


def _extract_classification_declarations(
    path: Path,
    classification: JsonClassification,
) -> tuple[DeclarationArtifact, ...]:
    """Persist generic JSON facets and known ecosystem identity as facts.

    Parameters
    ----------
    path : pathlib.Path
        Classified JSON document path.
    classification : JsonClassification
        Deterministic faceted classification result.

    Returns
    -------
    tuple[codira.models.DeclarationArtifact, ...]
        Ordered analyzer-owned facet and ecosystem declarations.

    Notes
    -----
    These declarations make facets available to ordinary indexed consumers
    without teaching those consumers JSON-family-specific rendering behavior.
    """
    source = path.as_posix()
    declarations = [
        DeclarationArtifact(
            name=facet,
            stable_id=f"json:facet:{source}:{facet}",
            kind="json_manifest_facet",
            lineno=1,
            signature=f"json facet {facet}",
            docstring=None,
        )
        for facet in classification.facets
    ]
    if classification.known_ecosystem is not None:
        declarations.append(
            DeclarationArtifact(
                name=classification.known_ecosystem,
                stable_id=(
                    f"json:known_ecosystem:{source}:{classification.known_ecosystem}"
                ),
                kind="json_manifest_ecosystem",
                lineno=1,
                signature=f"json known ecosystem {classification.known_ecosystem}",
                docstring=None,
            )
        )
    return tuple(declarations)


def _release_plugin_name(entry: object) -> str | None:
    """
    Extract one semantic-release plugin name from a plugin entry.

    Parameters
    ----------
    entry : object
        Plugin entry from the ``plugins`` array.

    Returns
    -------
    str | None
        Plugin identifier when one is present.
    """
    if isinstance(entry, str):
        stripped = entry.strip()
        return stripped or None
    if (
        isinstance(entry, list)
        and entry
        and isinstance(entry[0], str)
        and entry[0].strip()
    ):
        return entry[0].strip()
    return None


def _release_branch_name(entry: object) -> str | None:
    """
    Extract one semantic-release branch name from a branch entry.

    Parameters
    ----------
    entry : object
        Branch entry from the ``branches`` array.

    Returns
    -------
    str | None
        Branch identifier when one is present.
    """
    if isinstance(entry, str):
        stripped = entry.strip()
        return stripped or None
    if isinstance(entry, dict):
        branch_name = entry.get("name")
        if isinstance(branch_name, str) and branch_name.strip():
            return branch_name.strip()
    return None


def _extract_release_declarations(
    path: Path,
    payload: dict[str, object],
) -> tuple[DeclarationArtifact, ...]:
    """
    Extract deterministic symbols from one semantic-release config.

    Parameters
    ----------
    path : pathlib.Path
        semantic-release config file being analyzed.
    payload : dict[str, object]
        Parsed semantic-release config.

    Returns
    -------
    tuple[codira.models.DeclarationArtifact, ...]
        semantic-release declarations in deterministic order.
    """
    declarations: list[DeclarationArtifact] = []

    branches = payload.get("branches")
    if isinstance(branches, list):
        branch_names = sorted(
            {
                branch_name
                for entry in branches
                if (branch_name := _release_branch_name(entry)) is not None
            }
        )
        for branch_name in branch_names:
            declarations.append(
                DeclarationArtifact(
                    name=branch_name,
                    stable_id=f"json:release_branch:{path.as_posix()}:{branch_name}",
                    kind="json_release_branch",
                    lineno=1,
                    signature=f"semantic-release branch {branch_name}",
                    docstring=None,
                )
            )

    plugins = payload.get("plugins")
    if isinstance(plugins, list):
        plugin_names = sorted(
            {
                plugin_name
                for entry in plugins
                if (plugin_name := _release_plugin_name(entry)) is not None
            }
        )
        for plugin_name in plugin_names:
            declarations.append(
                DeclarationArtifact(
                    name=plugin_name,
                    stable_id=f"json:release_plugin:{path.as_posix()}:{plugin_name}",
                    kind="json_release_plugin",
                    lineno=1,
                    signature=f"semantic-release plugin {plugin_name}",
                    docstring=None,
                )
            )

    return tuple(declarations)


def _module_docstring_for_family(
    family: JsonFamily,
    payload: object,
) -> str:
    """
    Build one module summary for the resolved JSON family.

    Parameters
    ----------
    family : JsonFamily
        Resolved JSON family for the file.
    payload : object
        Parsed JSON value.

    Returns
    -------
    str
        Family-specific module summary.
    """
    if family == "json_schema":
        return _schema_docstring(cast("dict[str, object]", payload))
    if family == "npm_package_manifest":
        return _package_docstring(cast("dict[str, object]", payload))
    if family == "semantic_release_config":
        return _release_docstring(cast("dict[str, object]", payload))
    if family == "generic_json":
        return "Valid JSON document."
    if family == "generic_jsonc":
        return "Valid JSONC document."
    if family == "generic_jsonl":
        return "Valid JSON Lines document."
    return "Generic JSON manifest with conservative structural evidence."


def _declarations_for_family(
    family: JsonFamily,
    *,
    path: Path,
    payload: dict[str, object],
) -> tuple[DeclarationArtifact, ...]:
    """
    Return declaration artifacts for one classified JSON family.

    Parameters
    ----------
    family : JsonFamily
        Resolved JSON family for the file.
    path : pathlib.Path
        JSON file being analyzed.
    payload : dict[str, object]
        Parsed family payload.

    Returns
    -------
    tuple[codira.models.DeclarationArtifact, ...]
        Family-specific declarations in deterministic order.
    """
    if family == "json_schema":
        return (
            *_extract_schema_definition_declarations(path, payload),
            *_extract_schema_property_declarations(path, payload),
        )
    if family == "npm_package_manifest":
        return _extract_package_declarations(path, payload)
    if family == "semantic_release_config":
        return _extract_release_declarations(path, payload)
    return ()


class JsonAnalyzer:
    """
    Concrete JSON analyzer for deterministic structured documents.

    Parameters
    ----------
    None

    Notes
    -----
    Supported document families are:

    - JSON Schema documents
    - npm-style ``package.json`` manifests
    - semantic-release ``.releaserc.json`` files
    - conservatively recognized generic manifests
    - valid JSON documents without a recognized domain-specific family
    - JSONC documents with comments or trailing commas
    - JSON Lines documents with one strict JSON value per line

    Generic documents receive a module and JSON facet without inferred
    domain-specific facts. Malformed JSON files fail visibly.
    """

    name = "json"
    version = "8"
    discovery_globs: tuple[str, ...] = ("*.json", "*.jsonc", "*.jsonl")
    default_coverage_roots: tuple[str, ...] = ("config", ".github", "scripts")

    def __init__(self) -> None:
        self._path_filters = AnalyzerPathFilters()
        self._jsonl_paths: tuple[str, ...] = ()
        self._enabled_families = frozenset(_CONFIG_FAMILY_TO_JSON_FAMILY.values())
        self._emit_dependencies = True
        self._emit_scripts = True
        self._emit_schema_properties = True
        self._emit_generic_facts = True
        self.configuration_fingerprint = plugin_configuration_fingerprint({})

    def configuration_json_schema(self) -> Mapping[str, object]:
        """
        Return the JSON analyzer configuration schema.

        Parameters
        ----------
        None

        Returns
        -------
        collections.abc.Mapping[str, object]
            Strict JSON Schema for JSON analyzer options.
        """

        return analyzer_json_schema(
            {
                "enabled_families": string_enum_array_property(
                    _CONFIG_FAMILY_TO_JSON_FAMILY
                ),
                "emit_dependencies": boolean_property(True),
                "emit_scripts": boolean_property(True),
                "emit_schema_properties": boolean_property(True),
                "emit_generic_facts": boolean_property(True),
                "jsonl_paths": {
                    "type": "array",
                    "items": {"type": "string"},
                    "default": [],
                },
            }
        )

    def configure(self, config: Mapping[str, object]) -> None:
        """
        Apply JSON analyzer configuration.

        Parameters
        ----------
        config : collections.abc.Mapping[str, object]
            Namespaced analyzer configuration table.

        Returns
        -------
        None
            Analyzer options are stored on this instance.
        """

        self._path_filters = analyzer_path_filters_from_config(config)
        jsonl_paths = config.get("jsonl_paths", [])
        self._jsonl_paths = (
            tuple(item for item in jsonl_paths if isinstance(item, str))
            if isinstance(jsonl_paths, list)
            else ()
        )
        enabled_families = config.get("enabled_families")
        if isinstance(enabled_families, list):
            self._enabled_families = frozenset(
                _CONFIG_FAMILY_TO_JSON_FAMILY[str(item)] for item in enabled_families
            )
        self._emit_dependencies = bool(config.get("emit_dependencies", True))
        self._emit_scripts = bool(config.get("emit_scripts", True))
        self._emit_schema_properties = bool(config.get("emit_schema_properties", True))
        self._emit_generic_facts = bool(config.get("emit_generic_facts", True))
        self.configuration_fingerprint = plugin_configuration_fingerprint(config)

    def analyzer_capability_declaration(self) -> AnalyzerCapabilityDeclaration:
        """
        Return JSON analyzer ontology coverage.

        Parameters
        ----------
        None

        Returns
        -------
        codira.contracts.AnalyzerCapabilityDeclaration
            Explicit mapping from JSON artifacts to canonical ontology types.
        """
        return AnalyzerCapabilityDeclaration(
            analyzer_name=self.name,
            analyzer_version=self.version,
            source="first_party",
            entrypoint="codira_analyzer_json:build_analyzer",
            supports=(
                "module",
                "type",
                "callable",
                "import",
                "constant",
                "variable",
            ),
            does_not_support=("namespace", "documentation"),
            mappings={
                "module": "module",
                "json_schema_definition": "type",
                "json_schema_property": "variable",
                "json_manifest_name": "constant",
                "json_manifest_script": "callable",
                "json_manifest_dependency": "import",
                "json_manifest_facet": "constant",
                "json_manifest_ecosystem": "constant",
                "json_manifest_top_level_key": "constant",
                "json_manifest_object_path": "variable",
                "json_manifest_array": "variable",
                "json_manifest_reference": "import",
                "json_manifest_url": "constant",
                "json_manifest_path": "constant",
                "json_manifest_truncation": "constant",
                "json_release_plugin": "import",
                "json_release_branch": "constant",
            },
        )

    def analyzer_concurrency_declaration(self) -> AnalyzerConcurrencyDeclaration:
        """
        Return analyzer execution-safety guarantees.

        Parameters
        ----------
        None

        Returns
        -------
        codira.contracts.AnalyzerConcurrencyDeclaration
            Declaration permitting isolated process and thread workers.
        """

        return AnalyzerConcurrencyDeclaration(
            analyzer_name=self.name,
            analyzer_version=self.version,
            supports_process_workers=True,
            supports_thread_workers=True,
            reentrant_after_configure=True,
        )

    def supports_path(self, path: Path) -> bool:
        """
        Decide whether the analyzer accepts a JSON source path.

        Parameters
        ----------
        path : pathlib.Path
            Candidate repository file.

        Returns
        -------
        bool
            ``True`` when the JSON path should be routed for analysis.
        """
        if path.suffix not in {".json", ".jsonc", ".jsonl"}:
            return False
        if "generic_json" in self._enabled_families:
            return True
        try:
            payload, document_format = _load_json_document_with_format(
                path,
                allow_jsonl=self._allows_jsonl_path(path),
            )
        except (TypeError, ValueError):
            return True
        classification = _classify_json_document_with_facets(
            path,
            payload,
            document_format=document_format,
        )
        return classification.primary_family in self._enabled_families

    def _allows_jsonl_path(self, path: Path) -> bool:
        """Check whether a JSON path is explicitly scoped for JSON Lines.

        Parameters
        ----------
        path : pathlib.Path
            Candidate JSON source path.

        Returns
        -------
        bool
            ``True`` when a configured path pattern matches the source.
        """
        return any(path.match(pattern) for pattern in self._jsonl_paths)

    def allows_path(self, path: Path, root: Path) -> bool:
        """
        Decide whether configured path filters allow a supported JSON path.

        Parameters
        ----------
        path : pathlib.Path
            Candidate repository file.
        root : pathlib.Path
            Repository root used for relative path evaluation.

        Returns
        -------
        bool
            ``True`` when the path is allowed by include/exclude filters.
        """

        return analyzer_path_allowed(path=path, root=root, filters=self._path_filters)

    def analyze_file(self, path: Path, root: Path) -> AnalysisResult:
        """
        Analyze one supported JSON file into normalized artifacts.

        Parameters
        ----------
        path : pathlib.Path
            JSON file to analyze.
        root : pathlib.Path
            Repository root used for module naming.

        Returns
        -------
        codira.models.AnalysisResult
            Normalized analysis result for the JSON file.

        Raises
        ------
        ValueError
            If the JSON/JSONC is malformed or disabled by configuration.
        """
        payload, document_format = _load_json_document_with_format(
            path,
            allow_jsonl=self._allows_jsonl_path(path),
        )
        classification = _classify_json_document_with_facets(
            path,
            payload,
            document_format=document_format,
        )

        if classification.primary_family not in self._enabled_families:
            msg = f"Unsupported JSON document in {path}: JSON family disabled"
            raise ValueError(msg)

        declarations = _declarations_for_family(
            classification.primary_family,
            path=path,
            payload=cast("dict[str, object]", payload),
        )
        if (
            classification.primary_family == "generic_manifest"
            and self._emit_generic_facts
        ):
            declarations = _extract_generic_manifest_declarations(
                path,
                cast("dict[str, object]", payload),
            )
        declarations = (
            *declarations,
            *_extract_classification_declarations(path, classification),
        )
        declarations = tuple(
            declaration
            for declaration in declarations
            if (
                self._emit_dependencies
                or declaration.kind != "json_manifest_dependency"
            )
            and (self._emit_scripts or declaration.kind != "json_manifest_script")
            and (
                self._emit_schema_properties
                or declaration.kind != "json_schema_property"
            )
        )
        return AnalysisResult(
            source_path=path,
            module=ModuleArtifact(
                name=_module_name_for_path(path, root),
                stable_id=_module_stable_id(path, root),
                docstring=_module_docstring_for_family(
                    classification.primary_family,
                    payload,
                ),
                has_docstring=1,
            ),
            classes=(),
            functions=(),
            declarations=declarations,
            imports=(),
        )


__all__ = ["JsonAnalyzer", "build_analyzer"]


def build_analyzer() -> LanguageAnalyzer:
    """
    Build the first-party JSON analyzer plugin instance.

    Parameters
    ----------
    None

    Returns
    -------
    codira.contracts.LanguageAnalyzer
        Fresh JSON analyzer instance for registry discovery.
    """
    return JsonAnalyzer()
