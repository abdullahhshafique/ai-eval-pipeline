"""Tests for the Config Loader.

PRD.md §6 requires malformed config to produce a clear error naming the
file, not a stack trace — every test here asserts on the shape of the
raised ConfigError, not just that *an* error occurred.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from eval_pipeline.core.config_loader import ConfigError, load_config

VALID_YAML = """
config_version: 1
project: demo
scorer: demo_project.eval:DemoScorer
cases:
  - id: case-1
    input:
      foo: bar
    golden:
      baz: qux
    metadata:
      note: hello
  - id: case-2
    input: {}
    golden: {}
"""


def test_loads_valid_config(tmp_path: Path) -> None:
    config_path = tmp_path / "eval_config.yaml"
    config_path.write_text(VALID_YAML, encoding="utf-8")

    config = load_config(config_path)

    assert config.project == "demo"
    assert config.config_version == 1
    assert config.scorer == "demo_project.eval:DemoScorer"
    assert len(config.cases) == 2
    assert config.cases[0].id == "case-1"
    assert config.cases[0].input == {"foo": "bar"}
    assert config.cases[0].metadata == {"note": "hello"}


def test_missing_file_raises_config_error_naming_the_path(tmp_path: Path) -> None:
    missing_path = tmp_path / "does_not_exist.yaml"
    with pytest.raises(ConfigError, match="not found"):
        load_config(missing_path)
    # The error message must name the actual path, not just say "missing".
    try:
        load_config(missing_path)
    except ConfigError as exc:
        assert str(missing_path) in str(exc)


def test_directory_instead_of_file_raises(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="not a file"):
        load_config(tmp_path)  # tmp_path itself is a directory


def test_unreadable_file_raises_config_error_not_os_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A file that exists and is a file but can't actually be read (e.g.
    a permissions error, a disk failure mid-read) must surface as
    ConfigError, not let the raw OSError propagate — PRD.md §6 requires
    a clear, harness-level error for every malformed-config path, not
    just the common ones.

    chmod(0o000) does not reproduce this when tests run as root (root
    bypasses Unix permission bits entirely), which is the case in this
    sandbox — so instead of relying on OS permissions, we monkeypatch
    Path.read_text to raise directly. This asserts the behavior the
    code path is actually meant to guarantee, independent of which user
    the test suite happens to run as.
    """

    config_path = tmp_path / "eval_config.yaml"
    config_path.write_text(VALID_YAML, encoding="utf-8")

    def _raise_os_error(self: Path, *args: object, **kwargs: object) -> str:
        raise OSError("simulated read failure")

    monkeypatch.setattr(Path, "read_text", _raise_os_error)

    with pytest.raises(ConfigError, match="Could not read config file"):
        load_config(config_path)


def test_empty_file_raises(tmp_path: Path) -> None:
    config_path = tmp_path / "eval_config.yaml"
    config_path.write_text("", encoding="utf-8")
    with pytest.raises(ConfigError, match="empty"):
        load_config(config_path)


def test_invalid_yaml_syntax_raises_with_yaml_error_detail(tmp_path: Path) -> None:
    config_path = tmp_path / "eval_config.yaml"
    # Deliberately broken YAML: unmatched bracket.
    config_path.write_text("project: [unterminated", encoding="utf-8")
    with pytest.raises(ConfigError, match="Invalid YAML"):
        load_config(config_path)


def test_non_mapping_top_level_raises(tmp_path: Path) -> None:
    config_path = tmp_path / "eval_config.yaml"
    config_path.write_text("- just\n- a\n- list\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="mapping"):
        load_config(config_path)


def test_missing_required_field_names_the_field(tmp_path: Path) -> None:
    config_path = tmp_path / "eval_config.yaml"
    config_path.write_text(
        "project: demo\ncases: []\n", encoding="utf-8"
    )  # missing config_version, empty cases
    with pytest.raises(ConfigError) as exc_info:
        load_config(config_path)
    message = str(exc_info.value)
    assert "config_version" in message


def test_empty_cases_list_raises(tmp_path: Path) -> None:
    config_path = tmp_path / "eval_config.yaml"
    config_path.write_text(
        "config_version: 1\nproject: demo\nscorer: d.e:S\ncases: []\n", encoding="utf-8"
    )
    with pytest.raises(ConfigError, match="cases"):
        load_config(config_path)


def test_duplicate_case_ids_raises(tmp_path: Path) -> None:
    config_path = tmp_path / "eval_config.yaml"
    config_path.write_text(
        """
config_version: 1
project: demo
scorer: demo_project.eval:DemoScorer
cases:
  - id: dup
    input: {}
    golden: {}
  - id: dup
    input: {}
    golden: {}
""",
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match="Duplicate"):
        load_config(config_path)


def test_missing_scorer_field_names_the_field(tmp_path: Path) -> None:
    config_path = tmp_path / "eval_config.yaml"
    config_path.write_text(
        """
config_version: 1
project: demo
cases:
  - id: case-1
    input: {}
    golden: {}
""",
        encoding="utf-8",
    )
    with pytest.raises(ConfigError) as exc_info:
        load_config(config_path)
    assert "scorer" in str(exc_info.value)


@pytest.mark.parametrize(
    "bad_scorer",
    [
        "no_colon_at_all",
        ":MissingModule",
        "missing_class:",
        "  :  ",
    ],
)
def test_malformed_scorer_path_raises_naming_the_file(
    tmp_path: Path, bad_scorer: str
) -> None:
    """A typo'd scorer path must fail at config-load time with an error
    naming the file (PRD §6), not surface later as a bare ImportError
    from somewhere deep inside the run."""
    config_path = tmp_path / "eval_config.yaml"
    config_path.write_text(
        f"""
config_version: 1
project: demo
scorer: "{bad_scorer}"
cases:
  - id: case-1
    input: {{}}
    golden: {{}}
""",
        encoding="utf-8",
    )
    with pytest.raises(ConfigError) as exc_info:
        load_config(config_path)
    message = str(exc_info.value)
    assert str(config_path) in message
    assert "scorer" in message
