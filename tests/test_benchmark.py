from scripts.benchmark import benchmark, latency


def test_nearest_rank_latency_summary():
    assert latency(list(range(1, 21))) == {"median": 10.5, "p95": 19, "max": 20}


def test_benchmark_exercises_concurrent_registry_requests():
    result = benchmark(iterations=3, pages=2, workers=2)
    assert result["source_pages"] == 2
    assert result["registry_workers"] == 2
    assert result["registry_requests_per_second"] > 0
    assert set(result["latency_ms"]) == {"stamp_and_hash", "register", "registry_lookup", "compare_digest"}
