import io
from pathlib import Path
import fitz
import qrcode
from urllib.parse import urlsplit
from .core import ID_RE

PREFIX = "DocVerify reference: "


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


def stamp_pdf(source, target, base_url, doc_id):
    source, target = Path(source), Path(target)
    if source.resolve() == target.resolve() or target.exists():
        raise ValueError("Output must be a new file")
    url = verification_url(base_url, doc_id)
    with fitz.open(source) as pdf:
        if not pdf.is_pdf or pdf.needs_pass or pdf.page_count < 1:
            raise ValueError("An unlocked, nonempty PDF is required")
        if any(page.get_text().find(PREFIX) != -1 for page in pdf):
            raise ValueError("Document already contains a DocVerify reference")
        page = pdf.new_page(width=595, height=842)
        page.insert_text((55,80), "DocVerify - Verification certificate", fontsize=21)
        page.insert_text((55,118), PREFIX + doc_id, fontsize=11)
        img = qrcode.make(url)
        stream = io.BytesIO()
        img.save(stream, format="PNG")
        page.insert_image(fitz.Rect(55,155,275,375), stream=stream.getvalue())
        page.insert_textbox(fitz.Rect(55,400,540,500), url, fontsize=11)
        page.insert_textbox(fitz.Rect(55,500,540,650), "Scan to check registration and revocation status. For complete integrity verification, use the original digital PDF in the DocVerify local client. A QR code alone does not prove that the document is unchanged.", fontsize=12)
        pdf.save(target, garbage=4, deflate=True)


def extract_id(path):
    with fitz.open(path) as pdf:
        if not pdf.is_pdf or pdf.needs_pass or not pdf.page_count:
            raise ValueError("An unlocked, nonempty PDF is required")
        ids = [line[len(PREFIX):].strip() for line in pdf[-1].get_text().splitlines() if line.startswith(PREFIX)]
        if len(ids) != 1 or not ID_RE.fullmatch(ids[0]):
            raise ValueError("No unique DocVerify reference on the final PDF page")
        return ids[0]
