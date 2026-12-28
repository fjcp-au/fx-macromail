import pytest

from fx_macromail.config   import ConfigError
from fx_macromail.tomltext import with_table


MAIL = '[mail]\naddress = "mica"\n'


def test_a_table_is_added_at_the_end_a_blank_line_apart() -> None:
    assert with_table('# top\nformat = "x"\n', "mail", MAIL) == f'# top\nformat = "x"\n\n{MAIL}'


def test_a_table_is_added_to_an_empty_text() -> None:
    assert with_table("", "mail", MAIL) == MAIL


def test_a_table_is_replaced_in_place_keeping_everything_else() -> None:
    text = (
        'format = "x" # mine\n\n'
        '[mail]\naddress = "old"\nother = 1\n\n'
        '# about the next table\n'
        '[toolbox]\nrules = [\n  "[not a header]",\n]\n'
    )

    assert with_table(text, "mail", MAIL) == (
        'format = "x" # mine\n\n'
        f'{MAIL}\n'
        '# about the next table\n'
        '[toolbox]\nrules = [\n  "[not a header]",\n]\n'
    )


def test_a_table_at_the_end_is_replaced() -> None:
    assert with_table('a = 1\n\n[ mail ] # here\naddress = "old"\n', "mail", MAIL) == f"a = 1\n\n{MAIL}"


def test_a_table_is_removed() -> None:
    assert with_table(f'a = 1\n\n{MAIL}\n[b]\nc = 2\n', "mail", "") == "a = 1\n\n[b]\nc = 2\n"
    assert with_table(MAIL, "mail", "") == ""


def test_removing_a_missing_table_changes_nothing_but_blank_lines() -> None:
    assert with_table("a = 1\n\n\n", "mail", "") == "a = 1\n"


@pytest.mark.parametrize(("text", "table"), [
    ('mail.address = "old"\n',                      MAIL),
    ('[mail]\naddress = "old"\n[mail.sub]\nx = 1\n',  MAIL),
    ("[mail.x]\ny = 1\n",                           ""),
    ('[[mail]]\naddress = "old"\n',                  MAIL),
    ('[[mail]]\naddress = "old"\n',                  ""),
])
def test_a_table_that_cannot_be_changed_alone_is_refused(text: str, table: str) -> None:
    with pytest.raises(ConfigError, match=r"cannot change \[mail\] here without changing something else"):
        with_table(text, "mail", table)


def test_invalid_toml_is_refused() -> None:
    with pytest.raises(ConfigError, match="invalid TOML"):
        with_table("a = ", "mail", MAIL)
