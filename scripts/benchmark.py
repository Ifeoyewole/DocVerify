"""Run reproducible, serial timings with synthetic documents and a temporary registry."""
import argparse
import json
import platform
import statistics
import tempfile
from pathlib import Path
from time import perf_counter

import pymupdf
from fastapi.testclient import TestClient

from docverify.api import create_app
from docverify.core import new_id, sha256_file
from docverify.pdf import stamp_pdf
from docverify.storage import initialize


def timed(samples, name, operation):
    start = perf_counter()
    result = operation()
    samples[name].append((perf_counter() - start) * 1000)
    return result


def benchmark(iterations):
    samples = {name: [] for name in ("stamp_and_hash", "register", "registry_lookup", "compare_digest")}
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        home = root / "instance"
        initialize(home)
        source = root / "sample.pdf"
        with pymupdf.open() as pdf:
            pdf.new_page().insert_text((40, 40), "Synthetic academic certificate")
            pdf.save(source)
        token = (home / "admin.token").read_text()
        with TestClient(create_app(home)) as api:
            for index in range(iterations):
                reference = new_id()
                output = root / f"issued-{index}.pdf"

                def prepare():
                    stamp_pdf(source, output, "http://127.0.0.1:8000", reference)
                    return sha256_file(output)

                digest = timed(samples, "stamp_and_hash", prepare)
                response = timed(samples, "register", lambda: api.post(
                    "/api/documents", headers={"Authorization": "Bearer " + token},
                    json={"document_id": reference, "sha256": digest, "document_type": "Certificate"}))
                response.raise_for_status()
                route = f"/api/documents/{reference}"
                lookup = timed(samples, "registry_lookup", lambda: api.get(route))
                assert lookup.json()["integrity"] == "not_checked"
                check = timed(samples, "compare_digest", lambda: api.post(route + "/verify", json={"sha256": digest}))
                assert check.json()["result"] == "authentic"
    return {"platform": platform.platform(), "python": platform.python_version(), "iterations": iterations,
            "latency_ms": {name: {"median": round(statistics.median(values), 2), "max": round(max(values), 2)}
                           for name, values in samples.items()}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--iterations", type=int, default=50, choices=range(1, 1001), metavar="1–1000")
    print(json.dumps(benchmark(parser.parse_args().iterations), indent=2))
