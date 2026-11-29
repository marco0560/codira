"""Scanner contract scenarios extracted from the ADR-004 suite."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, cast

import pytest
from codira_analyzer_bash import BashAnalyzer
from codira_analyzer_c import CAnalyzer
from codira_analyzer_python import PythonAnalyzer

from codira import scanner as scanner_module
from codira.config import RepositoryScopeConfig
from codira.models import AnalysisResult, ModuleArtifact
from codira.repository_scope import (
    discover_tracked_source_scope,
    is_scoped_source_excluded,
)
from codira.scanner import (
    discovery_file_globs,
    iter_canonical_project_files,
    iter_coverage_project_files,
    iter_project_files,
)

if TYPE_CHECKING:
    from codira.contracts import LanguageAnalyzer


class _FakeAnalyzer:
    """Small analyzer stub used to validate the protocol surface."""

    name = "fake-python"
    version = "1"
    discovery_globs: tuple[str, ...] = ("*.py",)

    def supports_path(self, path: Path) -> bool:
        """
        Report support for Python files.

        Parameters
        ----------
        path : pathlib.Path
            Candidate source path.

        Returns
        -------
        bool
            ``True`` for Python files.
        """
        return path.suffix == ".py"

    def analyze_file(self, path: Path, root: Path) -> AnalysisResult:
        """
        Analyze one file through the existing Python parser path.

        Parameters
        ----------
        path : pathlib.Path
            Source file to analyze.
        root : pathlib.Path
            Repository root used for module resolution.

        Returns
        -------
        codira.models.AnalysisResult
            Normalized analysis result for the file.
        """
        return PythonAnalyzer().analyze_file(path, root)


def test_discovery_file_globs_follow_analyzer_registration_order() -> None:
    """
    Derive deterministic scanner globs from analyzer metadata.

    Parameters
    ----------
    None

    Returns
    -------
    None
        The test asserts analyzer-registration order is preserved while
        duplicate globs are removed.
    """
    analyzers: list[LanguageAnalyzer] = [PythonAnalyzer(), CAnalyzer(), _FakeAnalyzer()]

    assert discovery_file_globs(analyzers) == ("*.py", "*.c", "*.h")


def test_iter_project_files_uses_analyzer_declared_globs(tmp_path: Path) -> None:
    """
    Discover files through analyzer-declared globs outside Git repositories.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary directory provided by pytest.

    Returns
    -------
    None
        The test asserts scanner discovery is not limited to the former
        hard-coded core glob tuple.
    """

    class _DemoAnalyzer:
        name = "demo"
        version = "1"
        discovery_globs: tuple[str, ...] = ("*.demo",)

        def supports_path(self, path: Path) -> bool:
            return path.suffix == ".demo"

        def analyze_file(self, path: Path, root: Path) -> AnalysisResult:
            del root
            return AnalysisResult(
                source_path=path,
                module=ModuleArtifact(
                    name=path.stem,
                    stable_id=f"demo:module:{path.stem}",
                    docstring=None,
                    has_docstring=0,
                ),
                classes=(),
                functions=(),
                declarations=(),
                imports=(),
            )

    demo_file = tmp_path / "src" / "sample.demo"
    ignored_file = tmp_path / "src" / "sample.py"
    demo_file.parent.mkdir()
    demo_file.write_text("demo\n", encoding="utf-8")
    ignored_file.write_text("print('ignored')\n", encoding="utf-8")

    discovered = list(iter_project_files(tmp_path, analyzers=[_DemoAnalyzer()]))

    assert discovered == [demo_file]


def test_iter_project_files_uses_analyzer_globs_with_git(tmp_path: Path) -> None:
    """
    Discover tracked files through analyzer-declared globs inside Git repos.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary directory provided by pytest.

    Returns
    -------
    None
        The test asserts Git-backed discovery follows analyzer metadata.
    """

    class _DemoAnalyzer:
        name = "demo"
        version = "1"
        discovery_globs: tuple[str, ...] = ("*.demo",)

        def supports_path(self, path: Path) -> bool:
            return path.suffix == ".demo"

        def analyze_file(self, path: Path, root: Path) -> AnalysisResult:
            del root
            return AnalysisResult(
                source_path=path,
                module=ModuleArtifact(
                    name=path.stem,
                    stable_id=f"demo:module:{path.stem}",
                    docstring=None,
                    has_docstring=0,
                ),
                classes=(),
                functions=(),
                declarations=(),
                imports=(),
            )

    subprocess.run(["git", "init"], cwd=tmp_path, check=True, capture_output=True)
    demo_file = tmp_path / "src" / "sample.demo"
    other_file = tmp_path / "src" / "sample.py"
    demo_file.parent.mkdir()
    demo_file.write_text("demo\n", encoding="utf-8")
    other_file.write_text("print('ignored')\n", encoding="utf-8")
    subprocess.run(
        ["git", "add", "src/sample.demo", "src/sample.py"],
        cwd=tmp_path,
        check=True,
        capture_output=True,
    )

    discovered = list(iter_project_files(tmp_path, analyzers=[_DemoAnalyzer()]))

    assert discovered == [demo_file]


def test_iter_project_files_rejects_tracked_symlinks_outside_repository(
    tmp_path: Path,
) -> None:
    """
    Reject tracked source symlinks before analyzer reads can follow them.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary repository root.

    Returns
    -------
    None
        The test asserts a supported tracked symlink targeting an external
        file is excluded from discovery.
    """

    class _DemoAnalyzer:
        name = "demo"
        version = "1"
        discovery_globs: tuple[str, ...] = ("*.demo",)

        def supports_path(self, path: Path) -> bool:
            return path.suffix == ".demo"

        def analyze_file(self, path: Path, root: Path) -> AnalysisResult:
            del root
            return AnalysisResult(
                source_path=path,
                module=ModuleArtifact(
                    name=path.stem,
                    stable_id=f"demo:module:{path.stem}",
                    docstring=None,
                    has_docstring=0,
                ),
                classes=(),
                functions=(),
                declarations=(),
                imports=(),
            )

    subprocess.run(["git", "init"], cwd=tmp_path, check=True, capture_output=True)
    external_file = tmp_path.parent / f"{tmp_path.name}-external.demo"
    external_file.write_text("private content\n", encoding="utf-8")
    symlink = tmp_path / "leak.demo"
    symlink.symlink_to(external_file)
    subprocess.run(
        ["git", "add", "leak.demo"],
        cwd=tmp_path,
        check=True,
        capture_output=True,
    )

    assert list(iter_project_files(tmp_path, analyzers=[_DemoAnalyzer()])) == []


def test_iter_project_files_filters_broad_globs_by_supports_path(
    tmp_path: Path,
) -> None:
    """
    Filter broad discovery globs through analyzer ownership checks.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary directory provided by pytest.

    Returns
    -------
    None
        The test asserts broad globs do not force unsupported files into the
        indexing set.
    """

    class _SelectiveJsonAnalyzer:
        name = "selective-json"
        version = "1"
        discovery_globs: tuple[str, ...] = ("*.json",)

        def supports_path(self, path: Path) -> bool:
            return path.name == "package.json"

        def analyze_file(self, path: Path, root: Path) -> AnalysisResult:
            del root
            return AnalysisResult(
                source_path=path,
                module=ModuleArtifact(
                    name=path.stem,
                    stable_id=f"json:module:{path.name}",
                    docstring=None,
                    has_docstring=0,
                ),
                classes=(),
                functions=(),
                declarations=(),
                imports=(),
            )

    package_file = tmp_path / "package.json"
    lockfile = tmp_path / "package-lock.json"
    package_file.write_text('{"name": "demo"}\n', encoding="utf-8")
    lockfile.write_text('{"name": "demo"}\n', encoding="utf-8")

    discovered = list(
        iter_project_files(tmp_path, analyzers=[_SelectiveJsonAnalyzer()])
    )

    assert discovered == [package_file]


def test_iter_project_files_scopes_tracked_excluded_trees_and_safe_symlinks(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Opt only listed tracked trees and safe in-root file aliases into scans.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary Git repository containing source and symlink candidates.
    monkeypatch : pytest.MonkeyPatch
        Supplies an isolated repository source-scope configuration.

    Returns
    -------
    None
        The assertions preserve default exclusions and the alias file identity.
    """

    class _DemoAnalyzer:
        name = "demo"
        version = "1"
        discovery_globs: tuple[str, ...] = ("*.demo",)

        def supports_path(self, path: Path) -> bool:
            return path.suffix == ".demo" or path.name == "run"

        def analyze_file(self, path: Path, root: Path) -> AnalysisResult:
            del root
            return AnalysisResult(
                source_path=path,
                module=ModuleArtifact(
                    name=path.stem,
                    stable_id=f"demo:module:{path}",
                    docstring=None,
                    has_docstring=0,
                ),
                classes=(),
                functions=(),
                declarations=(),
                imports=(),
            )

    subprocess.run(["git", "init"], cwd=tmp_path, check=True, capture_output=True)
    included = [
        "src/main.demo",
        "src/target.demo",
        "tests/fixtures/one.demo",
        "tests/fixtures/run",
        "build/generated/build.demo",
        "dist/generated/dist.demo",
        "outside/fixtures/not-included.demo",
        ".venv/hidden.demo",
    ]
    for relative in included:
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"source {relative}\n", encoding="utf-8")
    aliases = {
        "src/alias.demo": "target.demo",
        "src/chain.demo": "alias.demo",
        "src/external.demo": "../external.demo",
        "src/untracked-target.demo": "untracked.demo",
        "src/virtual.demo": "../.venv/hidden.demo",
        "src/loop.demo": "loop.demo",
    }
    outside = tmp_path.parent / f"{tmp_path.name}-external.demo"
    outside.write_text("external\n", encoding="utf-8")
    for relative, target in aliases.items():
        (tmp_path / relative).symlink_to(target)
    subprocess.run(
        ["git", "add", "-A", "-f", "--", "."],
        cwd=tmp_path,
        check=True,
        capture_output=True,
    )
    (tmp_path / "src" / "untracked.demo").write_text(
        "untracked target\n", encoding="utf-8"
    )
    (tmp_path / "src" / "directory-target").mkdir()
    (tmp_path / "src" / "directory-target" / "nested.demo").write_text(
        "nested source\n", encoding="utf-8"
    )
    (tmp_path / "src" / "directory-alias").symlink_to("directory-target")

    source_scope = RepositoryScopeConfig(
        include_tracked_paths=(
            "tests/fixtures",
            "build/generated",
            "dist",
            "outside/fixtures",
        ),
        include_tracked_file_symlinks=True,
    )
    monkeypatch.setattr(
        scanner_module,
        "load_effective_config",
        lambda *, root: SimpleNamespace(repository_scope=source_scope),
    )
    selected = list(iter_project_files(tmp_path, analyzers=[_DemoAnalyzer()]))

    expected = {
        tmp_path / "src" / "alias.demo",
        tmp_path / "src" / "chain.demo",
        tmp_path / "src" / "main.demo",
        tmp_path / "src" / "target.demo",
        tmp_path / "tests" / "fixtures" / "one.demo",
        tmp_path / "tests" / "fixtures" / "run",
        tmp_path / "build" / "generated" / "build.demo",
        tmp_path / "dist" / "generated" / "dist.demo",
        tmp_path / "outside" / "fixtures" / "not-included.demo",
    }
    assert set(selected) == expected
    assert tmp_path / "src" / "alias.demo" in selected
    assert (tmp_path / "src" / "alias.demo").resolve() == (
        tmp_path / "src" / "target.demo"
    )
    assert is_scoped_source_excluded(
        tmp_path / "src" / "directory-alias" / "nested.demo",
        tmp_path,
        include_tracked_file_symlinks=True,
        tracked_paths={
            "src/directory-alias/nested.demo",
            "src/directory-target/nested.demo",
        },
    )
    relative_root = Path(os.path.relpath(tmp_path, Path.cwd()))
    assert not is_scoped_source_excluded(
        relative_root / "src" / "alias.demo",
        relative_root,
        include_tracked_file_symlinks=True,
        tracked_paths={"src/alias.demo", "src/target.demo"},
    )

    default_scope = RepositoryScopeConfig()
    monkeypatch.setattr(
        scanner_module,
        "load_effective_config",
        lambda *, root: SimpleNamespace(repository_scope=default_scope),
    )
    default_selected = list(iter_project_files(tmp_path, analyzers=[_DemoAnalyzer()]))
    assert default_selected == [
        tmp_path / "src" / "main.demo",
        tmp_path / "src" / "target.demo",
    ]


def test_discover_tracked_source_scope_derives_minimal_safe_prefixes(
    tmp_path: Path,
) -> None:
    """Derive reproducible path prefixes from tracked repository contents.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary Git repository with source-like excluded tree paths.

    Returns
    -------
    None
        The test asserts nested prefixes collapse and hard exclusions stay out.
    """
    subprocess.run(["git", "init"], cwd=tmp_path, check=True, capture_output=True)
    relative_paths = (
        "src/fixtures/python/module.py",
        "src/fixtures/python/build/generated.py",
        "tests/fixtures/test.py",
        "dist/generated/script.sh",
        "build/generated/module.rs",
        ".venv/cache/fixtures/ignored.py",
    )
    for relative in relative_paths:
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("source\n", encoding="utf-8")
    subprocess.run(
        ["git", "add", "-A", "-f", "--", "."],
        cwd=tmp_path,
        check=True,
        capture_output=True,
    )

    scope = discover_tracked_source_scope(tmp_path)

    assert scope == RepositoryScopeConfig(
        include_tracked_paths=(
            "build",
            "dist",
            "src/fixtures",
            "tests/fixtures",
        ),
        include_tracked_file_symlinks=True,
    )


def test_iter_canonical_project_files_uses_git_tracked_directories(
    tmp_path: Path,
) -> None:
    """
    Discover tracked files under canonical directories through Git.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary directory provided by pytest.

    Returns
    -------
    None
        The test asserts canonical-directory discovery does not depend on the
        active analyzer set.
    """
    subprocess.run(["git", "init"], cwd=tmp_path, check=True, capture_output=True)
    src_file = tmp_path / "src" / "main.rs"
    test_file = tmp_path / "tests" / "test_main.py"
    docs_file = tmp_path / "docs" / "notes.md"
    src_file.parent.mkdir()
    test_file.parent.mkdir()
    docs_file.parent.mkdir()
    src_file.write_text("fn main() {}\n", encoding="utf-8")
    test_file.write_text("def test_demo():\n    pass\n", encoding="utf-8")
    docs_file.write_text("# ignored\n", encoding="utf-8")
    subprocess.run(
        ["git", "add", "src/main.rs", "tests/test_main.py", "docs/notes.md"],
        cwd=tmp_path,
        check=True,
        capture_output=True,
    )

    discovered = list(iter_canonical_project_files(tmp_path))

    assert discovered == [src_file, test_file]


def test_canonical_traversal_honors_source_scope_and_tracked_aliases(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Include opted-in tracked fixture paths and safe aliases in canonical scans.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary Git repository containing canonical source candidates.
    monkeypatch : pytest.MonkeyPatch
        Supplies the scoped effective configuration.

    Returns
    -------
    None
        The assertions verify canonical traversal applies the same source scope.
    """
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    for relative in ("tests/fixtures/valid.py", "src/target.py"):
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("pass\n", encoding="utf-8")
    (tmp_path / "src/alias.py").symlink_to("target.py")
    subprocess.run(["git", "add", "-f", "."], cwd=tmp_path, check=True)
    scope = RepositoryScopeConfig(
        include_tracked_paths=("tests/fixtures",),
        include_tracked_file_symlinks=True,
    )
    monkeypatch.setattr(
        scanner_module,
        "load_effective_config",
        lambda *, root: SimpleNamespace(repository_scope=scope),
    )

    assert set(iter_canonical_project_files(tmp_path)) == {
        tmp_path / "tests/fixtures/valid.py",
        tmp_path / "src/alias.py",
        tmp_path / "src/target.py",
    }


def test_filesystem_fallback_fails_closed_for_tracked_scope_opt_ins(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reject tracked-only opt-ins when Git cannot provide tracked paths.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Non-Git directory with a candidate source file.
    monkeypatch : pytest.MonkeyPatch
        Replaces Git discovery and effective configuration.

    Returns
    -------
    None
        The assertion prevents filesystem fallback from widening scope.
    """
    (tmp_path / "main.demo").write_text("source\n", encoding="utf-8")
    scope = RepositoryScopeConfig(include_tracked_paths=("tests/fixtures",))
    monkeypatch.setattr(
        scanner_module,
        "load_effective_config",
        lambda *, root: SimpleNamespace(repository_scope=scope),
    )
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            subprocess.CalledProcessError(128, args[0], stderr=b"not a git repository")
        ),
    )
    with pytest.raises(RuntimeError, match="requires Git tracked paths"):
        list(iter_project_files(tmp_path, analyzers=[PythonAnalyzer()]))


def test_all_tracked_scope_checks_analyzer_paths_outside_discovery_globs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Offer extensionless tracked paths to analyzer path acceptance.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary Git repository containing globbed and extensionless paths.
    monkeypatch : pytest.MonkeyPatch
        Supplies the all-tracked source-scope option.

    Returns
    -------
    None
        Only paths accepted by the analyzer survive all-tracked enumeration.
    """

    class _DemoAnalyzer:
        name = "demo"
        version = "1"
        discovery_globs = ("*.demo",)

        def supports_path(self, path: Path) -> bool:
            return path.suffix == ".demo" or path.name == "script"

        def analyze_file(self, path: Path, root: Path) -> AnalysisResult:
            del root
            return AnalysisResult(
                source_path=path,
                module=ModuleArtifact(
                    name=path.stem,
                    stable_id=f"demo:module:{path}",
                    docstring=None,
                    has_docstring=0,
                ),
                classes=(),
                functions=(),
                declarations=(),
                imports=(),
            )

    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    for relative in ("src/main.demo", "src/script", "src/README"):
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("content\n", encoding="utf-8")
    subprocess.run(["git", "add", "-f", "."], cwd=tmp_path, check=True)
    scope = RepositoryScopeConfig(include_all_tracked_analyzer_paths=True)
    monkeypatch.setattr(
        scanner_module,
        "load_effective_config",
        lambda *, root: SimpleNamespace(repository_scope=scope),
    )

    assert set(
        iter_project_files(
            tmp_path,
            analyzers=[cast("LanguageAnalyzer", _DemoAnalyzer())],
        )
    ) == {
        tmp_path / "src/main.demo",
        tmp_path / "src/script",
    }


def test_all_tracked_scope_finds_extensionless_bash_shebang_scripts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Discover a supported extensionless shell script through all-tracked opt-in.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary Git repository with shell and non-shell extensionless files.
    monkeypatch : pytest.MonkeyPatch
        Supplies the explicit all-tracked source-scope option.

    Returns
    -------
    None
        Only the extensionless shell script is selected for the Bash analyzer.
    """
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    shell_path = tmp_path / "src/run-task"
    other_path = tmp_path / "src/README"
    shell_path.parent.mkdir()
    shell_path.write_text("#!/usr/bin/env bash\necho ok\n", encoding="utf-8")
    other_path.write_text("A readme without a shebang\n", encoding="utf-8")
    subprocess.run(["git", "add", "-f", "."], cwd=tmp_path, check=True)
    scope = RepositoryScopeConfig(include_all_tracked_analyzer_paths=True)
    monkeypatch.setattr(
        scanner_module,
        "load_effective_config",
        lambda *, root: SimpleNamespace(repository_scope=scope),
    )

    assert list(iter_project_files(tmp_path, analyzers=[BashAnalyzer()])) == [
        shell_path
    ]


@pytest.mark.parametrize("traversal", ["canonical", "coverage"])
def test_non_git_fallback_decodes_git_error_bytes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    traversal: str,
) -> None:
    """Fall back only for Git's standard non-repository diagnostic.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Non-Git directory containing canonical source files.
    monkeypatch : pytest.MonkeyPatch
        Replaces Git discovery with a byte-valued non-repository error.
    traversal : str
        Canonical or coverage traversal under test.

    Returns
    -------
    None
        The assertions verify the filesystem fallback runs without type errors.
    """
    path = tmp_path / "src/main.py"
    path.parent.mkdir()
    path.write_text("pass\n", encoding="utf-8")
    monkeypatch.setattr(
        scanner_module,
        "load_effective_config",
        lambda *, root: SimpleNamespace(repository_scope=RepositoryScopeConfig()),
    )
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            subprocess.CalledProcessError(
                128,
                args[0],
                stderr=b"fatal: not a git repository (or any parent directory)",
            )
        ),
    )

    if traversal == "canonical":
        assert list(iter_canonical_project_files(tmp_path)) == [path]
    else:
        assert list(iter_coverage_project_files(tmp_path, ("src",))) == [path]


def test_coverage_traversal_propagates_unexpected_git_errors(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Do not treat arbitrary Git failures as a non-Git filesystem fallback.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary root for coverage discovery.
    monkeypatch : pytest.MonkeyPatch
        Replaces Git discovery with an unrelated failure.

    Returns
    -------
    None
        The assertion preserves actionable Git failures for callers.
    """
    monkeypatch.setattr(
        scanner_module,
        "load_effective_config",
        lambda *, root: SimpleNamespace(repository_scope=RepositoryScopeConfig()),
    )
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            subprocess.CalledProcessError(
                128, args[0], stderr=b"fatal: permission denied"
            )
        ),
    )

    with pytest.raises(subprocess.CalledProcessError, match="Command"):
        list(iter_coverage_project_files(tmp_path, ("src",)))
