"""Export aggregate counts locally without including document or account identifiers."""
import csv
import io

import fitz

from .storage import private_write


def export_counts(path, kind, rows):
    if kind not in {"registry", "audit"}:
        raise ValueError("Unsupported report")
    dimension = "status" if kind == "registry" else "event"
    fields = ("day", dimension, "count")
    if path.suffix.lower() == ".csv":
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(fields)
        for row in rows:
            # Spreadsheet programs may interpret cells with these prefixes as formulas.
            writer.writerow("'" + value if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r", "\n"))
                            else value for value in (row[field] for field in fields))
        data = output.getvalue().encode()
    elif path.suffix.lower() == ".pdf":
        with fitz.open() as document:
            for offset in range(0, max(len(rows), 1), 36):
                page = document.new_page()
                page.insert_text((50, 52), f"DocVerify {kind} report", fontsize=17)
                page.insert_text((50, 80), f"{'UTC date':<14}{dimension:<31}count", fontname="cour", fontsize=10)
                for index, row in enumerate(rows[offset:offset + 36]):
                    page.insert_text((50, 100 + index * 18),
                                     f"{row['day']:<14}{row[dimension]:<31}{row['count']}",
                                     fontname="cour", fontsize=10)
            data = document.tobytes()
    else:
        raise ValueError("Choose a .csv or .pdf output")
    private_write(path, data)
