import pytest

from fx_macromail.templates import TemplateError, patterns, render, shipped


def test_render_fills_every_placeholder() -> None:
    assert render("a = {{x}}, b = {{ y }}, a again = {{x}}", x="1", y="2") == "a = 1, b = 2, a again = 1"


def test_render_refuses_a_placeholder_without_a_value() -> None:
    with pytest.raises(TemplateError, match=r"no value for \{\{y\}\}"):
        render("{{x}} {{y}}", x="1")


def test_render_leaves_single_braces_alone() -> None:
    assert render("{x} {{x}}", x="1") == "{x} 1"


def test_shipped_files_are_readable() -> None:
    assert "exclude" in shipped("config.toml")
    assert "{{address}}" in shipped("microspace", "mail.toml")


def test_patterns_skip_blanks_and_comments() -> None:
    assert patterns("# a comment\n\n.lock\n  \n.*.part\n") == [".lock", ".*.part"]
