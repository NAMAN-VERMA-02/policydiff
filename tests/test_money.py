import pytest

from app.money import Amount, format_amounts, is_blank, parse_amounts


@pytest.mark.parametrize("text,expected", [
    ("$1,000,000", [1_000_000]),
    ("1M", [1_000_000]),
    ("$1.5MM", [1_500_000]),
    ("1 million", [1_000_000]),
    ("500k", [500_000]),
    ("$2,500", [2_500]),
    ("$1,000,000 / $2,000,000", [1_000_000, 2_000_000]),
    ("$1M/$2M", [1_000_000, 2_000_000]),
    ("1,000,000 each occurrence 2,000,000 aggregate", [1_000_000, 2_000_000]),
    ("$1,000.50", [1000.5]),
])
def test_dollar_amounts(text, expected):
    assert [a.value for a in parse_amounts(text)] == expected


def test_percent_is_flagged():
    assert parse_amounts("2% of Coverage A") == [Amount(2.0, True)]


@pytest.mark.parametrize("text", ["", "Included", "N/A", "none given"])
def test_no_numbers(text):
    assert parse_amounts(text) == []


def test_months_are_not_millions():
    assert parse_amounts("5 months") == [Amount(5.0)]


@pytest.mark.parametrize("text", ["", "  ", "None", "N/A", "n/a", "-", "Not shown"])
def test_blank(text):
    assert is_blank(text)


def test_format():
    assert format_amounts(parse_amounts("1m / 2m")) == "$1,000,000 / $2,000,000"
    assert format_amounts(parse_amounts("2%")) == "2%"
