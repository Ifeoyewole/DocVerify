"""Benchmark synthetic PDF preparation and concurrent in-process registry requests."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import math
import platform
import statistics
import tempfile
from pathlib import Path
from time import perf_counter

import pymupdf
from fastapi.testclient import TestClient

from docverify.api import create_app
from docverify.core import new_id, sha256_file
from docverify.identity import LEGACY, bootstrap
from docverify.pdf import stamp_pdf
from docverify.storage import initialize


def latency(values):
    ordered = sorted(values)
    return {
        "median": round(statistics.median(ordered), 2),
        "p95": round(ordered[math.ceil(0.95 * len(ordered)) - 1], 2),
        "max": round(ordered[-1], 2),
    }


def issuer_headers(api):
    # These credentials exist only in the disposable benchmark instance.
    password = "synthetic benchmark passphrase"

    def login(username):
        response = api.post("/api/auth/login", json={"username": username, "password": password})
        response.raise_for_status()
        return {"Authorization": "Bearer " + response.json()["token"]}

    response = api.post(
        f"/api/institutions/{LEGACY}/accounts",
        headers=login("benchmark-admin"),
        json={"username": "benchmark-issuer", "password": password, "role": "issuer"},
    )
    response.raise_for_status()
    return login("benchmark-issuer")


def benchmark(iterations, pages=1, workers=1):
    pdf_samples = []
    registrations = []
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        home = root / "instance"
        initialize(home)
        bootstrap(home, "Benchmark institution", "benchmark-admin", "synthetic benchmark passphrase")
        source = root / "sample.pdf"
        with pymupdf.open() as pdf:
            for page in range(pages):
                pdf.new_page().insert_text(
                    (40, 40), f"Synthetic academic record, page {page + 1}\n" + "Synthetic fixture\n" * 30
                )
            pdf.save(source)
        source_bytes = source.stat().st_size

        # PyMuPDF work stays serial and outside the measured registry batch.
        output = root / "issued.pdf"
        for _ in range(iterations):
            reference = new_id()
            start = perf_counter()
            stamp_pdf(source, output, "http://127.0.0.1:8000", reference)
            digest = sha256_file(output)
            pdf_samples.append((perf_counter() - start) * 1000)
            registrations.append({"document_id": reference, "sha256": digest, "document_type": "Certificate"})
            output.unlink()

        with TestClient(create_app(home)) as api:
            headers = issuer_headers(api)

            def exercise(registration):
                route = f"/api/documents/{registration['document_id']}"
                start = perf_counter()
                issued = api.post("/api/documents", headers=headers, json=registration)
                registered = perf_counter()
                issued.raise_for_status()
                lookup = api.get(route)
                looked_up = perf_counter()
                lookup.raise_for_status()
                if lookup.json()["integrity"] != "not_checked":
                    raise RuntimeError("Registry lookup unexpectedly claimed file integrity")
                check = api.post(route + "/verify", json={"sha256": registration["sha256"]})
                verified = perf_counter()
                check.raise_for_status()
                if check.json()["result"] != "authentic":
                    raise RuntimeError("Synthetic document did not verify")
                return tuple((end - begin) * 1000 for begin, end in (
                    (start, registered), (registered, looked_up), (looked_up, verified)
                ))

            with ThreadPoolExecutor(max_workers=workers) as pool:
                start = perf_counter()
                measurements = list(pool.map(exercise, registrations))
                elapsed = perf_counter() - start

    steps = ("register", "registry_lookup", "compare_digest")
    return {
        "platform": platform.platform(),
        "python": platform.python_version(),
        "iterations": iterations,
        "source_pages": pages,
        "source_bytes": source_bytes,
        "registry_workers": workers,
        "registry_elapsed_seconds": round(elapsed, 3),
        "registry_requests_per_second": round(3 * iterations / elapsed, 2),
        "latency_ms": {
            "stamp_and_hash": latency(pdf_samples),
            **{name: latency(values) for name, values in zip(steps, zip(*measurements))},
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iterations", type=int, default=50, choices=range(1, 1001), metavar="1–1000")
    parser.add_argument("--pages", type=int, default=1, choices=range(1, 101), metavar="1–100")
    parser.add_argument("--workers", type=int, default=1, choices=range(1, 17), metavar="1–16")
    args = parser.parse_args()
    print(json.dumps(benchmark(args.iterations, args.pages, args.workers), indent=2))
