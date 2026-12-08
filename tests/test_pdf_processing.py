import io
import fitz
import pytest
from PIL import Image
from docverify.core import new_id, sha256_file
from docverify.pdf import stamp_pdf, extract_id, preview_pdf, copy_new


def test_image_heavy_multipage_roundtrip(tmp_path):
    source, issued = tmp_path / "scan.pdf", tmp_path / "issued.pdf"
    image = Image.effect_noise((1100, 1500), 60).convert("RGB")
    stream = io.BytesIO()
    image.save(stream, format="PNG")
    with fitz.open() as pdf:
        for _ in range(5):
            page = pdf.new_page()
            page.insert_image(page.rect, stream=stream.getvalue())
        pdf.save(source)
    before = sha256_file(source)
    reference = new_id()
    stamp_pdf(source, issued, "https://example.test", reference)
    assert extract_id(issued) == reference
    assert sha256_file(source) == before
    with fitz.open(issued) as pdf:
        assert pdf.page_count == 6
        assert all(pdf[i].get_images() for i in range(5))
    preview = Image.open(io.BytesIO(preview_pdf(issued, 5)))
    assert preview.width <= 900 and preview.height <= 1200
    with pytest.raises(ValueError, match="outside"):
        preview_pdf(issued, 7)
    with pytest.raises(ValueError, match="overlaps"):
        stamp_pdf(source, tmp_path / "inline.pdf", "https://example.test", new_id(), "bottom-right")


def test_reject_encrypted_and_corrupt(tmp_path):
    source = tmp_path / "locked.pdf"
    with fitz.open() as pdf:
        pdf.new_page()
        pdf.save(source, encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw="owner-only", user_pw="private")
    with pytest.raises(ValueError, match="unlocked"):
        preview_pdf(source)
    broken = tmp_path / "broken.pdf"
    broken.write_bytes(b"corrupted content")
    output = tmp_path / "result.pdf"
    with pytest.raises(ValueError, match="Unreadable|unlocked"):
        stamp_pdf(broken, output, "https://example.test", new_id())
    assert not output.exists()


def test_copy_never_overwrites_and_cleans_partial(tmp_path, monkeypatch):
    source, target = tmp_path / "source", tmp_path / "target"
    source.write_bytes(b"source")
    target.write_bytes(b"keep")
    with pytest.raises(FileExistsError):
        copy_new(source, target)
    assert target.read_bytes() == b"keep"
    target.unlink()
    def fail(src, dst):
        dst.write(b"partial")
        raise OSError("disk failure")
    monkeypatch.setattr("docverify.pdf.shutil.copyfileobj", fail)
    with pytest.raises(OSError, match="disk failure"):
        copy_new(source, target)
    assert not target.exists()
