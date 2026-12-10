"""Extract the Atbasar spring window from a locally supplied 2017 Esil yearbook."""

import argparse
import csv
import hashlib
import re
import subprocess
from datetime import date, timedelta
from decimal import Decimal
from io import StringIO
from pathlib import Path

SOURCE_SHA256 = "f37bafd7f72dce428050723ed58cc0ed95844ae7d97b6d982e7c28d0170de334"
PDF_PAGE = 45
GAUGE_ZERO = Decimal("270.48")
START = date(2017, 3, 25)
END = date(2017, 5, 5)
# Columns in Poppler's -layout rendering of table 1.2, page 45.
MONTH_COLUMNS = {3: slice(46, 61), 4: slice(61, 70), 5: slice(70, 80)}
FIELDS = (
    "date",
    "station_id",
    "daily_mean_cm",
    "annual_max_observed_cm",
    "gauge_zero_m_bs",
    "daily_mean_m_bs",
    "source_cell",
    "source_flags",
    "source_pdf_page",
    "source_sha256",
)


def parse_page(page: str) -> str:
    markers = (
        "ТАБЛИЦА 1.2. УРОВЕНЬ ВОДЫ",
        "11433. р. Жабай - г. Атбасар",
        "Отметка нуля поста 270.48 м БС",
        "ВЫП. 02 2017",
    )
    if not all(marker in page for marker in markers):
        raise ValueError("Missing station, gauge zero, year or table identification on PDF page 45")
    annual = re.search(r"^За год\s+\d+\s+(\d+)\s+(\d\d\.\d\d)\s+1\s", page, re.MULTILINE)
    if not annual or annual.groups() != ("912", "17.04"):
        raise ValueError("Annual maximum and date on page 45 failed validation")
    days = {}
    for line in page.splitlines():
        match = re.match(r"^\s*(\d{1,2})\s+\d{3}", line)
        if match:
            day = int(match[1])
            if day in days:
                raise ValueError(f"Duplicate source day {day}")
            days[day] = line
    if days.keys() != set(range(1, 32)):
        raise ValueError("Expected source rows 1 through 31")

    buffer = StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(FIELDS)
    for offset in range((END - START).days + 1):
        when = START + timedelta(days=offset)
        raw = days[when.day][MONTH_COLUMNS[when.month]].strip()
        cell = re.fullmatch(r"(\d{3})\s*([I~(ПР#^_]*)", raw)
        if not cell:
            raise ValueError(f"Invalid source cell for {when}: {raw!r}")
        daily_mean = int(cell[1])
        peak = when.strftime("%d.%m") == annual[2]
        if peak and daily_mean != 886:
            raise ValueError("Expected daily mean of 886 cm on the annual maximum date")
        elevation = GAUGE_ZERO + Decimal(daily_mean) / 100
        writer.writerow(
            (
                when,
                "11433",
                daily_mean,
                annual[1] if peak else "",
                GAUGE_ZERO,
                f"{elevation:.2f}",
                raw,
                cell[2],
                PDF_PAGE,
                SOURCE_SHA256,
            )
        )
    return buffer.getvalue()


def extract(source: Path, output: Path) -> None:
    data = source.read_bytes()
    if hashlib.sha256(data).hexdigest() != SOURCE_SHA256:
        raise ValueError(f"Unexpected yearbook SHA-256. Expected {SOURCE_SHA256}")
    try:
        result = subprocess.run(
            [
                "pdftotext",
                "-layout",
                "-enc",
                "UTF-8",
                "-f",
                str(PDF_PAGE),
                "-l",
                str(PDF_PAGE),
                "-",
                "-",
            ],
            input=data,
            capture_output=True,
            check=True,
        )
    except FileNotFoundError as exc:
        raise ValueError("Install Poppler's pdftotext executable to extract the yearbook") from exc
    except subprocess.CalledProcessError as exc:
        raise ValueError(
            f"pdftotext failed: {exc.stderr.decode(errors='replace').strip()}"
        ) from exc
    content = parse_page(result.stdout.decode("utf-8"))
    with output.open("x", encoding="utf-8", newline="") as handle:
        handle.write(content)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path, help="2017 Esil yearbook PDF")
    parser.add_argument("output", type=Path, help="new output CSV path")
    args = parser.parse_args()
    try:
        extract(args.pdf, args.output)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"Yearbook extraction failed: {exc}\n")


if __name__ == "__main__":
    main()
