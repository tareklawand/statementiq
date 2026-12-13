import io
from fastapi.testclient import TestClient
import main


def test_report_endpoint_uses_one_server_fetch_and_skips_filing_text(monkeypatch):
    calls = []
    stock = {"server": "fetched evidence"}
    report = {"company_name": "Endpoint fixture", "symbol": "TEST",
              "metrics": {"health_score": None}, "ai_insights": {},
              "data_quality": {"warnings": ["Source coverage incomplete"]}}

    def fetch(symbol):
        calls.append(("fetch", symbol))
        return stock

    def validate(value):
        assert value is stock
        calls.append(("validate", True))

    def build(value, symbol, include_filing_review=True):
        assert value is stock
        assert symbol == "TEST"
        assert include_filing_review is False
        calls.append(("build", symbol))
        return report

    def render(**kwargs):
        assert kwargs["metrics"] is report["metrics"]
        assert kwargs["data_quality"] is report["data_quality"]
        assert kwargs["report_context"] is report
        calls.append(("render", kwargs["symbol"]))
        return io.BytesIO(b"%PDF-1.4\nserver-generated fixture\n%%EOF")

    monkeypatch.setattr(main, "fetch_stock_data", fetch)
    monkeypatch.setattr(main, "require_source_data", validate)
    monkeypatch.setattr(main, "build_analysis_payload", build)
    monkeypatch.setattr(main, "generate_pdf_report", render)
    response = TestClient(main.app).post("/api/download-pdf", json={"symbol": "test"})
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert "TEST_StatementIQ_Research_Report.pdf" in response.headers["content-disposition"]
    assert calls == [("fetch", "TEST"), ("validate", True), ("build", "TEST"), ("render", "TEST")]


def test_pdf_request_still_rejects_client_supplied_numbers(monkeypatch):
    def should_not_fetch(*args, **kwargs):
        raise AssertionError("Invalid requests must fail before source retrieval")
    monkeypatch.setattr(main, "fetch_stock_data", should_not_fetch)
    response = TestClient(main.app).post("/api/download-pdf", json={"symbol":"AAPL", "metrics":{"health_score":100}})
    assert response.status_code == 422
