import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
from google.auth.exceptions import GoogleAuthError
from google.auth.transport.requests import Request
from google.oauth2.service_account import Credentials
from pydantic import BaseModel, ValidationError

from app.schemas import SiteCount, SiteStats, SiteTotals

API = "https://analyticsdata.googleapis.com/v1beta/properties"
SCOPE = "https://www.googleapis.com/auth/analytics.readonly"
DAYS = 7
TOP_ROWS = 5
WEEK = {"startDate": f"{DAYS}daysAgo", "endDate": "yesterday", "name": "week"}
PERIODS = [
    WEEK,
    {"startDate": f"{DAYS * 2}daysAgo", "endDate": f"{DAYS + 1}daysAgo", "name": "previous"},
    {"startDate": "today", "endDate": "today", "name": "today"},
]
USERS, SESSIONS, VIEWS = "activeUsers", "sessions", "screenPageViews"

NO_ACCESS_MESSAGE = "У ключа нет доступа к этому сайту в Google Analytics"
UNAVAILABLE_MESSAGE = "Google Analytics не отвечает. Попробуй позже"


class AnalyticsError(Exception):
    pass


class ReportValue(BaseModel):
    value: str


class ReportRow(BaseModel):
    dimensionValues: list[ReportValue] = []
    metricValues: list[ReportValue]


class ReportMetadata(BaseModel):
    timeZone: str = "UTC"


class Report(BaseModel):
    rows: list[ReportRow] = []
    metadata: ReportMetadata = ReportMetadata()

    def totals(self, period: str) -> SiteTotals:
        for row in self.rows:
            if row.dimensionValues[0].value == period:
                users, sessions, views = (int(metric.value) for metric in row.metricValues)
                return SiteTotals(users=users, sessions=sessions, views=views)
        return SiteTotals(users=0, sessions=0, views=0)

    def counts(self) -> list[SiteCount]:
        return [
            SiteCount(name=row.dimensionValues[0].value, total=int(row.metricValues[0].value))
            for row in self.rows
        ]


class ReportBatch(BaseModel):
    reports: list[Report]


def _metrics(*names: str) -> list[dict[str, str]]:
    return [{"name": name} for name in names]


def _top(dimension: str, metric: str) -> dict[str, object]:
    return {
        "dateRanges": [WEEK],
        "dimensions": [{"name": dimension}],
        "metrics": _metrics(metric),
        "orderBys": [{"metric": {"metricName": metric}, "desc": True}],
        "limit": TOP_ROWS,
    }


REPORTS = [
    {"dateRanges": PERIODS, "metrics": _metrics(USERS, SESSIONS, VIEWS)},
    {"dateRanges": [WEEK], "dimensions": [{"name": "date"}], "metrics": _metrics(USERS)},
    _top("pagePath", VIEWS),
    _top("sessionSource", USERS),
    _top("country", USERS),
]


def service_account_token(key: str) -> Callable[[], str]:
    credentials = Credentials.from_service_account_info(  # type: ignore[no-untyped-call]
        json.loads(key), scopes=[SCOPE]
    )

    def token() -> str:
        if not credentials.valid:
            try:
                credentials.refresh(Request())
            except GoogleAuthError as exc:
                raise AnalyticsError(UNAVAILABLE_MESSAGE) from exc
        return str(credentials.token)

    return token


class GoogleAnalytics:
    def __init__(
        self,
        property_id: str,
        site: str,
        token: Callable[[], str],
        http: httpx.Client,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._url = f"{API}/{property_id}"
        self._site = site
        self._token = token
        self._http = http
        self._now = now

    def stats(self) -> SiteStats:
        try:
            batch = ReportBatch.model_validate_json(
                self._ask("batchRunReports", {"requests": REPORTS})
            )
            totals, days, pages, sources, countries = batch.reports
            online = Report.model_validate_json(
                self._ask("runRealtimeReport", {"metrics": _metrics(USERS)})
            )
        except (ValidationError, ValueError) as exc:
            raise AnalyticsError(UNAVAILABLE_MESSAGE) from exc
        return SiteStats(
            site=self._site,
            time_zone=totals.metadata.timeZone,
            online=int(online.rows[0].metricValues[0].value) if online.rows else 0,
            today=totals.totals("today"),
            week=totals.totals("week"),
            previous_week=totals.totals("previous"),
            days=self._every_day(days, totals.metadata.timeZone),
            pages=pages.counts(),
            sources=sources.counts(),
            countries=countries.counts(),
        )

    def _every_day(self, report: Report, time_zone: str) -> list[SiteCount]:
        found = {day.name: day.total for day in report.counts()}
        today = self._now().astimezone(ZoneInfo(time_zone)).date()
        days = [today - timedelta(days=back) for back in range(DAYS, 0, -1)]
        return [SiteCount(name=str(day), total=found.get(f"{day:%Y%m%d}", 0)) for day in days]

    def _ask(self, method: str, body: dict[str, object]) -> bytes:
        headers = {"Authorization": f"Bearer {self._token()}"}
        try:
            response = self._http.post(f"{self._url}:{method}", json=body, headers=headers)
        except httpx.HTTPError as exc:
            raise AnalyticsError(UNAVAILABLE_MESSAGE) from exc
        if response.status_code in (httpx.codes.UNAUTHORIZED, httpx.codes.FORBIDDEN):
            raise AnalyticsError(NO_ACCESS_MESSAGE)
        if response.is_error:
            raise AnalyticsError(UNAVAILABLE_MESSAGE)
        return response.content
