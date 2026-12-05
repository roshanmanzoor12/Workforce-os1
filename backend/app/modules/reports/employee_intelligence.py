"""Read-only composition of existing authorized report services; no new collectors."""
from datetime import datetime, timedelta
from typing import Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.modules.reports.schemas import ReportKey, ReportRunRequest, ReportScope


from app.modules.reports.occupation_review import Rule, OccupationReviewRequest, build_occupation_review


class OccupationReportOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")
    occupation: str = Field(min_length=1, max_length=150)
    rules: list[Rule] = Field(min_length=1, max_length=100)
    review_threshold_seconds: int = Field(default=300, ge=60, le=86400)


class EmployeeIntelligenceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    employee_id: UUID
    scope: Literal["self", "workspace"]
    start_at: datetime
    end_at: datetime
    include_usage_details: bool = False
    include_screen_history: bool = False
    occupation_review: OccupationReportOptions | None = None
    include_policy_review_history: bool = False

    def review_request(self):
        if self.occupation_review is None:
            return None
        return OccupationReviewRequest(employee_id=self.employee_id,
            start_at=self.start_at, end_at=self.end_at,
            **self.occupation_review.model_dump())

    @model_validator(mode="after")
    def validate_period(self):
        if self.start_at.utcoffset() is None or self.end_at.utcoffset() is None:
            raise ValueError("Date range must include a time zone.")
        if not timedelta(0) < self.end_at - self.start_at <= timedelta(days=31):
            raise ValueError("Choose a date range of at most 31 days.")
        if self.include_policy_review_history and self.scope != "workspace":
            raise ValueError("Policy review history requires workspace scope.")
        if self.occupation_review is not None:
            if self.scope != "workspace":
                raise ValueError("Occupation review requires workspace scope.")
            self.review_request()  # Reuse duplicate-rule, normalization and period validation.
        return self


SECTION_KEYS = (ReportKey.ATTENDANCE, ReportKey.PRODUCTIVITY, ReportKey.MONITORING_SUMMARY, ReportKey.DEVICE_HEALTH)


async def build_employee_intelligence(service, request: EmployeeIntelligenceRequest):
    # All sections use existing run(), which checks report scope and domain permissions.
    # Reject out-of-scope or inactive employees; never fall back to workspace totals.
    queries = [ReportRunRequest(report=key, scope=ReportScope(request.scope),
                               employee_id=request.employee_id, start_at=request.start_at,
                               end_at=request.end_at, limit=500) for key in SECTION_KEYS]
    from app.modules.reports.permissions import require_report_scope
    require_report_scope(service.reports_access, queries[0].scope)
    for query in queries:
        service._require_domain_permission(request=query)
    allowed = await service._filtered_employee_ids(queries[0])
    if allowed != frozenset({request.employee_id}):
        raise HTTPException(404, "Employee is not available in the selected report scope.")
    sections = {}
    review_request = request.review_request()
    # Check review authorization before running any additional report queries.
    review = await build_occupation_review(service, review_request) if review_request is not None else None
    if request.include_policy_review_history:
        from app.modules.reports.occupation_policy_store import report_review_history
        sections["policy_review_history"] = await report_review_history(service, request)
    for query in queries:
        result = await service.run(query)
        sections[query.report.value] = result.model_dump(mode="json")
    # Additional sections remain opt-in; the R3 request contract remains valid.
    if request.include_usage_details or request.include_screen_history:
        from app.modules.reports.intelligence_details import usage_details, screen_history
        monitoring_query = next(q for q in queries if q.report == ReportKey.MONITORING_SUMMARY)
        if request.include_usage_details:
            sections["usage_details"] = await usage_details(service, monitoring_query)
        if request.include_screen_history:
            sections["screen_history"] = await screen_history(service, monitoring_query)
    if review is not None:
        sections["occupation_review"] = review
    return {"report_revision": "Integrated", "employee_id": str(request.employee_id), "scope": request.scope,
            "start_at": request.start_at.isoformat(), "end_at": request.end_at.isoformat(),
            "coverage_note": "Device health is a current snapshot; activity counts are not durations. Missing data is not idle time. No screen media. Optional saved review history covers fully contained windows and current review status. Optional occupation review uses current job title and request-time rules, not historical published policies. Optional detail sections enforce additional authorization; recorded screen status is not live availability.",
            "sections": sections}
