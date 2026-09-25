"""Tabular output, isolated behind one function.

Why this module exists: the project's target format is Parquet, but pyarrow is not
installed (see docs/environment/offline_packages.md). Run 0 produces a few thousand
rows, where Parquet buys nothing. Keeping every tabular write behind write_table()
means the format swap is a change here and nowhere else.
"""

import csv
from pathlib import Path


def write_table(path_without_ext: Path, columns: list, rows: list) -> Path:
    """Write rows (list of dicts) with an explicit column order. Returns the path written.

    Explicit column order matters: it is part of the artifact's schema, and relying
    on dict insertion order would make the file depend on code structure.
    """
    path = Path(str(path_without_ext) + ".csv")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=columns, extrasaction="raise")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)
    return path


def read_table(path: Path) -> list:
    """Read back a table written by write_table. Used by the validator."""
    with Path(path).open("r", newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))
