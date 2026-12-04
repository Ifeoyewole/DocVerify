from pathlib import Path

import fitz
import pytest
import qrcode

from docverify.reports import export_counts
from docverify.scanner import parse_reference, scan_reference

BASE = "https://verify.example.org"
ID = "a" * 32


@pytest.mark.parametrize("payload", [
    "https://other.example.org/verify/" + ID,
    BASE + "/verify/" + ID + "?tracking=true",
    BASE + "/verify/" + ID + "#fragment",
    "file:///tmp/" + ID,
    BASE + "/untrusted/" + ID,
])
def test_qr_rejects_untrusted_targets(payload):
    with pytest.raises(ValueError, match="configured server"):
        parse_reference(payload, BASE)


def test_qr_image_is_decoded_locally(tmp_path):
    pytest.importorskip("cv2")
    image = tmp_path / "qr.png"
    qrcode.make(BASE + "/verify/" + ID).save(image)
    assert scan_reference(BASE, image=image) == ID


def test_csv_and_pdf_aggregate_exports(tmp_path):
    rows = [{"day": "2026-12-04", "status": "active", "count": 3}]
    csv_output = Path(tmp_path) / "report.csv"
    pdf_output = Path(tmp_path) / "report.pdf"
    export_counts(csv_output, "registry", rows)
    export_counts(pdf_output, "registry", rows)
    assert csv_output.read_text().splitlines() == ["day,status,count", "2026-12-04,active,3"]
    with fitz.open(pdf_output) as pdf:
        assert "2026-12-04" in pdf[0].get_text()
        assert "active" in pdf[0].get_text()
    with pytest.raises(FileExistsError):
        export_counts(csv_output, "registry", rows)
