import csv
from io import StringIO
from pathlib import Path

import pytest

from trace_atbasar.yearbook_2017 import extract, parse_page


def synthetic_page() -> str:
    header = (
        "ТАБЛИЦА 1.2. УРОВЕНЬ ВОДЫ ВЫП. 02 2017\n"
        "11433. р. Жабай - г. Атбасар\nОтметка нуля поста 270.48 м БС"
    )
    rows = []
    for day in range(1, 32):
        april = "886^Р" if day == 17 else "333"
        prefix = f" {day} 111".ljust(46)
        rows.append(prefix + "222 ~".ljust(15) + april.ljust(9) + "444")
    return "\n".join([header, *rows, "За год 222 912 17.04 1 123"])


def test_window_provenance_and_peak() -> None:
    rows = list(csv.DictReader(StringIO(parse_page(synthetic_page()))))
    assert len(rows) == 42
    assert (rows[0]["date"], rows[-1]["date"]) == ("2017-03-25", "2017-05-05")
    assert rows[0]["source_cell"] == "222 ~"
    assert rows[-1]["daily_mean_cm"] == "444"
    (peak,) = [row for row in rows if row["annual_max_observed_cm"]]
    assert peak["date"] == "2017-04-17"
    assert peak["daily_mean_m_bs"] == "279.34"
    assert peak["annual_max_observed_cm"] == "912"
    assert peak["source_flags"] == "^Р"


@pytest.mark.parametrize(
    "before,after",
    [
        ("270.48", "270.40"),
        ("17.04 1", "18.04 1"),
        ("886^Р", "887^Р"),
        ("222 ~", "222 ?"),
        (" 31 111", " 30 111"),
        (" 31 111", "missing"),
    ],
)
def test_incompatible_layout_fails(before: str, after: str) -> None:
    with pytest.raises(ValueError):
        parse_page(synthetic_page().replace(before, after))


def test_unrecognized_input_preserves_output(tmp_path: Path) -> None:
    source = tmp_path / "other.pdf"
    source.write_bytes(b"not the yearbook")
    output = tmp_path / "observations.csv"
    output.write_text("original")
    with pytest.raises(ValueError, match="SHA-256"):
        extract(source, output)
    assert output.read_text() == "original"
