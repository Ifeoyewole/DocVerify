"""Local PDF processing: no file contents are sent to the registry."""
import io
import shutil
import tempfile
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit
import fitz
import qrcode
from .core import ID_RE

PREFIX = "DocVerify reference: "
PLACEMENTS = ("append", "top-left", "top-right", "bottom-left", "bottom-right")
MAX_PDF_BYTES = 100 * 1024 * 1024
MAX_PAGES = 1000


def verification_url(base_url, doc_id):
    base = base_url.rstrip("/")
    parsed = urlsplit(base)
    if (parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment):
        raise ValueError("Use a valid HTTP(S) base URL without credentials, query or fragment")
    if parsed.scheme == "http" and parsed.hostname not in ("localhost", "127.0.0.1", "::1"):
        raise ValueError("HTTPS required except for loopback development")
    if not ID_RE.fullmatch(doc_id):
        raise ValueError("Invalid document ID")
    return f"{base}/verify/{doc_id}"


@contextmanager
def open_pdf(path):
    path = Path(path)
    if not path.is_file():
        raise ValueError("Select an existing PDF file")
    if not 0 < path.stat().st_size <= MAX_PDF_BYTES:
        raise ValueError("PDF must be nonempty and at most 100 MiB")
    try:
        pdf = fitz.open(stream=path.read_bytes(), filetype="pdf")
    except (RuntimeError, ValueError) as exc:
        raise ValueError("Unreadable or corrupted PDF") from exc
    with pdf:
        if not pdf.is_pdf or pdf.needs_pass or not 1 <= pdf.page_count <= MAX_PAGES:
            raise ValueError("An unlocked, nonempty PDF with at most 1000 pages is required")
        yield pdf


def copy_new(source, target):
    """Exclusive publication; never overwrite an existing file."""
    target = Path(target)
    created = False
    try:
        with Path(source).open("rb") as src, target.open("xb") as dst:
            created = True
            shutil.copyfileobj(src, dst)
    except BaseException:
        if created:
            target.unlink(missing_ok=True)
        raise


def preview_pdf(source, page_number=1):
    """Return a bounded PNG in memory for a one-based local page preview."""
    with open_pdf(source) as pdf:
        if not 1 <= page_number <= pdf.page_count:
            raise ValueError("Page number is outside the PDF")
        page = pdf[page_number - 1]
        if page.rect.width <= 0 or page.rect.height <= 0:
            raise ValueError("Invalid PDF page dimensions")
        scale = min(900 / page.rect.width, 1200 / page.rect.height, 2)
        return page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False).tobytes("png")


def _qr_image(url):
    image = qrcode.make(url)
    stream = io.BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


def _inline_area(page, placement):
    if page.rotation:
        raise ValueError("Inline QR placement requires an unrotated final page; use append instead")
    bounds = page.rect
    width, height, margin = 246, 148, 18
    if bounds.width < width + 2 * margin or bounds.height < height + 2 * margin:
        raise ValueError("Final page is too small for inline placement; use append instead")
    x = bounds.x0 + margin if placement.endswith("left") else bounds.x1 - margin - width
    y = bounds.y0 + margin if placement.startswith("top") else bounds.y1 - margin - height
    area = fitz.Rect(x, y, x + width, y + height)
    # Include drawn graphics, images, and text, not just text blocks.
    # A painted page-wide background also causes a conservative rejection.
    if any(fitz.Rect(item[1]).intersects(area) for item in page.get_bboxlog()):
        raise ValueError("Selected QR area overlaps existing page content; choose another corner or append")
    if any(annotation.rect.intersects(area) for annotation in (page.annots() or ())):
        raise ValueError("Selected QR area overlaps an annotation; choose another corner or append")
    if any(widget.rect.intersects(area) for widget in (page.widgets() or ())):
        raise ValueError("Selected QR area overlaps a form field; choose another corner or append")
    return area


def stamp_pdf(source, target, base_url, doc_id, placement="append"):
    source, target = Path(source), Path(target)
    if source.resolve() == target.resolve() or target.exists():
        raise ValueError("Output must be a new file")
    if placement not in PLACEMENTS:
        raise ValueError("Invalid QR placement")
    url = verification_url(base_url, doc_id)
    with open_pdf(source) as pdf:
        if any(PREFIX in page.get_text() for page in pdf):
            raise ValueError("Document already contains a DocVerify reference")
        if placement == "append":
            if pdf.page_count == MAX_PAGES:
                raise ValueError("Appending would exceed the 1000-page limit")
            page = pdf.new_page(width=595, height=842)
            page.insert_text((55,80), "DocVerify - Verification certificate", fontsize=21)
            page.insert_text((55,118), PREFIX + doc_id, fontsize=11)
            page.insert_image(fitz.Rect(55,155,275,375), stream=_qr_image(url))
            page.insert_textbox(fitz.Rect(55,400,540,500), url, fontsize=11)
            page.insert_textbox(fitz.Rect(55,500,540,650), "Scan to check registration and revocation status. For complete integrity verification, use the original digital PDF in the DocVerify local client. A QR code alone does not prove that the document is unchanged.", fontsize=12)
        else:
            page = pdf[-1]
            area = _inline_area(page, placement)
            x, y = area.x0, area.y0
            page.insert_image(fitz.Rect(x, y, x + 105, y + 105), stream=_qr_image(url))
            page.insert_text((x, y + 120), PREFIX + doc_id, fontsize=9)
            page.insert_text((x, y + 135), "QR: registration only. Verify the digital PDF.", fontsize=9)
        # Stage first, then publish exclusively. A failed write leaves no partial file.
        with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
            staged = Path(tmp) / "document.pdf"
            pdf.save(staged, garbage=4, deflate=True)
            if staged.stat().st_size > MAX_PDF_BYTES:
                raise ValueError("Final PDF exceeds the 100 MiB limit")
            if extract_id(staged) != doc_id:
                raise ValueError("Could not recover the embedded document reference")
            copy_new(staged, target)


def extract_id(path):
    with open_pdf(path) as pdf:
        ids = [line[len(PREFIX):].strip() for line in pdf[-1].get_text().splitlines() if line.startswith(PREFIX)]
        if len(ids) != 1 or not ID_RE.fullmatch(ids[0]):
            raise ValueError("No unique DocVerify reference on the final PDF page")
        return ids[0]
