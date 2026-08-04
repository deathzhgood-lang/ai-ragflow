from backend.observability.runtime import MetricsCollector


def test_metrics_exports_json_and_prometheus():
    metrics = MetricsCollector()
    metrics.observe("GET", "/api/health", 200, 12.5)
    metrics.observe("POST", "/api/chat", 500, 20.0)
    snapshot = metrics.snapshot()
    assert snapshot["requests_total"] == 2
    assert snapshot["server_errors_total"] == 1
    output = metrics.prometheus({"documents": 3, "chunks": 10, "active_jobs": 1})
    assert "rag_http_requests_total" in output
    assert "rag_documents 3" in output
