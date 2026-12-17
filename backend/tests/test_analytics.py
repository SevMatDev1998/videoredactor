import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.analytics import AnalyticsError, GoogleAnalytics
from app.schemas import SiteCount, SiteTotals
from tests.conftest import FakeTranscriber
from tests.test_api import make_client

NOW = datetime(2026, 12, 17, 5, tzinfo=UTC)


def row(values: list[int], *names: str) -> dict[str, Any]:
    return {
        "dimensionValues": [{"value": name} for name in names],
        "metricValues": [{"value": str(value)} for value in values],
    }


REPORTS = {
    "reports": [
        {
            "rows": [row([32, 60, 256], "week"), row([30, 46, 278], "previous")],
            "metadata": {"timeZone": "America/Los_Angeles"},
        },
        {"rows": [row([5], "20261210"), row([10], "20261215")]},
        {"rows": [row([88], "/"), row([27], "/login")]},
        {"rows": [row([23], "(direct)")]},
        {},
    ]
}


def connect(
    reports: httpx.Response | None = None, online: dict[str, Any] | None = None
) -> tuple[GoogleAnalytics, list[httpx.Request]]:
    sent: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        if request.url.path.endswith(":runRealtimeReport"):
            return httpx.Response(200, json=online or {})
        return reports or httpx.Response(200, json=REPORTS)

    http = httpx.Client(transport=httpx.MockTransport(answer))
    return GoogleAnalytics("555", "maxuplife.com", lambda: "key", http, lambda: NOW), sent


def test_reads_the_site_numbers() -> None:
    analytics, sent = connect(online={"rows": [row([3])]})
    stats = analytics.stats()
    assert (stats.site, stats.online, stats.time_zone) == (
        "maxuplife.com",
        3,
        "America/Los_Angeles",
    )
    assert stats.week == SiteTotals(users=32, sessions=60, views=256)
    assert stats.previous_week == SiteTotals(users=30, sessions=46, views=278)
    assert stats.today == SiteTotals(users=0, sessions=0, views=0)
    assert stats.pages == [SiteCount(name="/", total=88), SiteCount(name="/login", total=27)]
    assert stats.sources == [SiteCount(name="(direct)", total=23)]
    assert stats.countries == []
    assert {request.headers["authorization"] for request in sent} == {"Bearer key"}
    assert all("/properties/555:" in str(request.url) for request in sent)
    assert len(json.loads(sent[0].content)["requests"]) == 5


def test_fills_quiet_days_with_zeros_in_the_site_time_zone() -> None:
    days = connect()[0].stats().days
    assert [day.name for day in days] == [f"2026-12-{day:02}" for day in range(9, 16)]
    assert [day.total for day in days] == [0, 5, 0, 0, 0, 0, 10]


@pytest.mark.parametrize(
    ("status", "message"),
    [(403, "нет доступа"), (429, "Попробуй позже"), (500, "Попробуй позже")],
)
def test_explains_a_refusal(status: int, message: str) -> None:
    refusal = httpx.Response(status, json={"error": {"message": "no"}})
    with pytest.raises(AnalyticsError, match=message):
        connect(refusal)[0].stats()


def test_the_api_returns_the_numbers(tmp_path: Path) -> None:
    with make_client(tmp_path, FakeTranscriber([]), analytics=connect()[0]) as client:
        assert client.get("/api/analytics").json()["week"]["users"] == 32
    refusal = connect(httpx.Response(403, json={}))[0]
    with make_client(tmp_path, FakeTranscriber([]), analytics=refusal) as client:
        assert client.get("/api/analytics").status_code == 502


def test_there_are_no_numbers_without_a_key(tmp_path: Path) -> None:
    with make_client(tmp_path, FakeTranscriber([])) as client:
        assert client.get("/api/analytics").json() is None
