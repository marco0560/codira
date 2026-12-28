<img src="https://raw.githubusercontent.com/marco0560/codira/main/docs/badges/cartoon_cold-2.png" alt="codira badge" width="120">

# codira-analyzer-json

First-party JSON analyzer plugin for `codira`.

The analyzer preserves specialized extraction for JSON Schema, npm package
manifests, semantic-release configuration, and recognized generic manifests.
Other strict UTF-8 JSON documents are indexed as modules with a `json` facet;
the analyzer does not infer domain-specific meaning from their fields. Object,
array, and scalar roots are supported. Malformed JSON is routed to analysis so
it appears as a coverage failure. Parsing currently materializes each document
in memory; large documents can therefore require substantial memory.

JSONC is recognized as a distinct valid format. When strict parsing fails, the
analyzer uses a small lexical state machine to mask `//` and `/* ... */`
comments and remove trailing commas, then parses the normalized text with the
strict standard-library JSON decoder. String contents and escape sequences are
copied verbatim, so comment-looking text inside strings is not rewritten.
Unterminated comments, malformed normalized text, and non-standard numeric
constants remain visible analysis failures. JSONC files receive both `json` and
`jsonc` facets, including the workspace files under `.vscode`. Both `.json` and
`.jsonc` filenames are discovered.

Files ending in `.jsonl` are validated as one strict JSON value per nonblank
line and receive `json` and `jsonl` facets; record values are discarded rather
than expanded into declarations. A `.json` file is treated as JSON Lines only
when its path matches an explicit `jsonl_paths` analyzer configuration pattern
and strict JSON or JSONC parsing fails. This keeps concatenated JSON fixtures
visible as invalid by default. Empty streams and blank lines are accepted; any
malformed nonblank record fails analysis. JSON Lines source text is still read
in full, but decoded record objects are not retained.

Repository-local editable install:

```bash
source .venv/bin/activate
pip install -e ../codira
pip install -e ../codira/packages/codira-analyzer-json
```

After installation, verify discovery with:

```bash
codira plugins
codira cov
```

Package-local verification:

```bash
pytest -q packages/codira-analyzer-json/tests
```
