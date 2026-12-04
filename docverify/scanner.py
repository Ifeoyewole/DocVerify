"""Decode QR references locally and bind them to the configured service."""
from urllib.parse import urlsplit

from .core import ID_RE
from .pdf import verification_url


def parse_reference(payload, base):
    value = payload.strip()
    reference = urlsplit(value).path.rsplit("/", 1)[-1]
    if not ID_RE.fullmatch(reference) or value != verification_url(base, reference):
        raise ValueError("QR must contain a DocVerify link for the configured server")
    return reference


def scan_reference(base, *, image=None, camera=0):
    try:
        import cv2
    except ImportError as exc:
        raise ValueError('Install the scanner extra with pip install ".[scanner]"') from exc
    detector = cv2.QRCodeDetector()

    def decode(frame):
        # Bound decoder work on large local images.
        height, width = frame.shape[:2]
        if max(height, width) > 1800:
            scale = 1800 / max(height, width)
            frame = cv2.resize(frame, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        value, _, _ = detector.detectAndDecode(frame)
        return value

    if image is not None:
        frame = cv2.imread(str(image), cv2.IMREAD_GRAYSCALE)
        if frame is None:
            raise ValueError("Could not read the QR image")
        value = decode(frame)
        if value:
            return parse_reference(value, base)
    else:
        capture = cv2.VideoCapture(camera)
        try:
            if not capture.isOpened():
                raise ValueError("Could not open the selected camera")
            for _ in range(24):
                ok, frame = capture.read()
                if not ok:
                    break
                value = decode(frame)
                if value:
                    return parse_reference(value, base)
        finally:
            capture.release()
    raise ValueError("No readable QR code found")
