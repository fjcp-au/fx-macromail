"""
The files shipped with the package, under `shipped/`, such as the post office's `config.toml`: every setting lives there, not in code.
"""

import re

from importlib import resources


PLACEHOLDER = re.compile(r"\{\{\s*(\w+)\s*\}\}")


class TemplateError(Exception): ...  # pragma: no branch


def shipped(*parts: str) -> str:
    return resources.files(__package__).joinpath("shipped", *parts).read_text(encoding="utf-8")


def render(template: str, **values: str) -> str:
    """
    Fills each `{{name}}` with its value; a placeholder without one is a TemplateError, so nothing is written half-filled.
    """

    def value(match: re.Match[str]) -> str:
        if (name := match[1]) not in values:
            raise TemplateError(f"no value for {{{{{name}}}}}")

        return values[name]

    return PLACEHOLDER.sub(value, template)
