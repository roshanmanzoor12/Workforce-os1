from __future__ import annotations

import uuid

from fastapi import (
    APIRouter,
)
from fastapi.responses import (
    Response,
)

from app.db.tenant_dependency import (
    TenantScope,
)
from app.modules.reports.execution import (
    ReportExecutionService,
)
from app.modules.reports.exporter import (
    report_filename,
    report_to_csv,
)
from app.modules.reports.permissions import (
    require_report_export,
    resolve_reports_access,
)
from app.modules.reports.schemas import (
    ReportCatalogResponse,
    ReportRunRequest,
    ReportRunResponse,
    ReportsCapabilitiesResponse,
)
from app.modules.reports.service import (
    ReportsService,
)


router = APIRouter(
    prefix=(
        "/workspaces/"
        "{workspace_id}/reports"
    ),
    tags=[
        "Reports",
    ],
)


@router.get(
    "/catalog",
    response_model=(
        ReportCatalogResponse
    ),
)
async def report_catalog(
    workspace_id: uuid.UUID,
    scope: TenantScope,
) -> ReportCatalogResponse:
    del workspace_id

    access = resolve_reports_access(
        scope
    )

    return ReportsService.catalog(
        access
    )


@router.get(
    "/capabilities",
    response_model=(
        ReportsCapabilitiesResponse
    ),
)
async def report_capabilities(
    workspace_id: uuid.UUID,
    scope: TenantScope,
) -> ReportsCapabilitiesResponse:
    del workspace_id

    access = resolve_reports_access(
        scope
    )

    return (
        ReportsService
        .capabilities(
            access
        )
    )


@router.post(
    "/run",
    response_model=(
        ReportRunResponse
    ),
)
async def run_report(
    workspace_id: uuid.UUID,
    request: ReportRunRequest,
    scope: TenantScope,
) -> ReportRunResponse:
    access = resolve_reports_access(
        scope
    )

    service = (
        ReportExecutionService(
            workspace_id=workspace_id,
            scope=scope,
            reports_access=access,
        )
    )

    return await service.run(
        request
    )


@router.post(
    "/export",
    response_class=Response,
)
async def export_report(
    workspace_id: uuid.UUID,
    request: ReportRunRequest,
    scope: TenantScope,
) -> Response:
    access = resolve_reports_access(
        scope
    )

    require_report_export(
        access
    )

    service = (
        ReportExecutionService(
            workspace_id=workspace_id,
            scope=scope,
            reports_access=access,
        )
    )

    result = await service.run(
        request
    )

    content = report_to_csv(
        result
    )

    filename = report_filename(
        result
    )

    return Response(
        content=content,
        media_type=(
            "text/csv; charset=utf-8"
        ),
        headers={
            "Content-Disposition": (
                "attachment; "
                f'filename="{filename}"'
            ),
        },
    )


__all__ = [
    "router",
]


# WFOS_UNIFIED_V12: reuse existing report scope and domain permission checks.
from typing import Literal
from fastapi import HTTPException
from app.modules.reports.employee_intelligence import EmployeeIntelligenceRequest, build_employee_intelligence

@router.post("/employee-intelligence", response_class=Response)
async def employee_intelligence(workspace_id: uuid.UUID, request: EmployeeIntelligenceRequest, scope: TenantScope, format: Literal["json", "pdf"] = "json"):
    from fastapi.responses import JSONResponse
    access = resolve_reports_access(scope)
    if format == "pdf":
        require_report_export(access)
    service = ReportExecutionService(workspace_id=workspace_id, scope=scope, reports_access=access)
    result = await build_employee_intelligence(service, request)
    if format == "json":
        return JSONResponse(result, headers={"Cache-Control": "no-store"})
    from app.modules.reports.intelligence_pdf import report_pdf
    try:
        from starlette.concurrency import run_in_threadpool
        content = await run_in_threadpool(report_pdf, result)
    except ImportError:
        raise HTTPException(503, "PDF renderer is not installed.")
    except ValueError as exc:
        raise HTTPException(413, str(exc))
    return Response(content=content, media_type="application/pdf", headers={"Content-Disposition": 'attachment; filename="workforceos-employee-intelligence.pdf"', "Cache-Control": "no-store"})

# WFOS_R5_OCCUPATION_REVIEW: read-only review of explicit rules.
from app.modules.reports.occupation_review import OccupationReviewRequest, build_occupation_review

@router.post("/occupation-review", response_class=Response)
async def occupation_review(workspace_id: uuid.UUID, request: OccupationReviewRequest, scope: TenantScope):
    from fastapi.responses import JSONResponse
    access = resolve_reports_access(scope)
    service = ReportExecutionService(workspace_id=workspace_id, scope=scope, reports_access=access)
    result = await build_occupation_review(service, request)
    return JSONResponse(result, headers={"Cache-Control": "no-store"})

# WFOS_R8_PERSISTENT_OCCUPATION_POLICIES: explicit owner review, no collection.
from fastapi import Query
from app.modules.reports import occupation_policy_store as occupation_store


def _occupation_policy_service(workspace_id, scope):
    return ReportExecutionService(workspace_id=workspace_id, scope=scope, reports_access=resolve_reports_access(scope))


@router.get("/occupation-policies")
async def read_occupation_policy(workspace_id: uuid.UUID, scope: TenantScope, response: Response, occupation: str = Query(min_length=1, max_length=150)):
    response.headers["Cache-Control"] = "no-store"
    return await occupation_store.read_policy(_occupation_policy_service(workspace_id, scope), occupation)


@router.post("/occupation-policies")
async def publish_occupation_policy(workspace_id: uuid.UUID, request: occupation_store.PolicyInput, scope: TenantScope, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return await occupation_store.publish(_occupation_policy_service(workspace_id, scope), request)


@router.post("/occupation-policy-reviews")
async def run_occupation_policy_review(workspace_id: uuid.UUID, request: occupation_store.RunInput, scope: TenantScope, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return await occupation_store.run_saved_review(_occupation_policy_service(workspace_id, scope), request)


@router.get("/occupation-policy-alerts")
async def list_occupation_policy_alerts(workspace_id: uuid.UUID, employee_id: uuid.UUID, scope: TenantScope, response: Response, offset: int = Query(0, ge=0, le=10000)):
    response.headers["Cache-Control"] = "no-store"
    return await occupation_store.list_alerts(_occupation_policy_service(workspace_id, scope), employee_id, offset)


@router.post("/occupation-policy-alerts/{alert_id}/decision")
async def decide_occupation_policy_alert(workspace_id: uuid.UUID, alert_id: uuid.UUID, request: occupation_store.DecisionInput, scope: TenantScope, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return await occupation_store.decide(_occupation_policy_service(workspace_id, scope), alert_id, request)
