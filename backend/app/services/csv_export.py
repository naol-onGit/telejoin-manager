"""Safe CSV file generation for local exports.

Cells beginning with spreadsheet formula markers are prefixed with an
apostrophe so exported history messages cannot become formulas when opened in
Excel. Callers decide whether a file includes sensitive data (the queue export
does include plaintext invitation links by design and requires confirmation).
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Iterable


@dataclass(frozen=True)
class CsvExport:
    filename: str
    content: str
    row_count: int
    truncated: bool = False
    includes_plaintext_invites: bool = False


def sanitize_csv_cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.isoformat()
    text = str(value)
    if text and text[0] in {"=", "+", "-", "@", "\t", "\r"}:
        return f"'{text}"
    return text


def build_csv(
    filename_prefix: str,
    header: Iterable[str],
    rows: Iterable[Iterable[Any]],
    *,
    now: datetime | None = None,
    truncated: bool = False,
    includes_plaintext_invites: bool = False,
) -> CsvExport:
    timestamp = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    filename = f"{filename_prefix}-{timestamp.strftime('%Y%m%d-%H%M%S')}.csv"
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow([sanitize_csv_cell(cell) for cell in header])
    row_count = 0
    for row in rows:
        writer.writerow([sanitize_csv_cell(cell) for cell in row])
        row_count += 1
    return CsvExport(
        filename=filename,
        content=buffer.getvalue(),
        row_count=row_count,
        truncated=truncated,
        includes_plaintext_invites=includes_plaintext_invites,
    )
