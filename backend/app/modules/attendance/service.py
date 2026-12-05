from __future__ import annotations

import uuid
import hashlib
from datetime import date, datetime, timezone, timedelta
from zoneinfo import ZoneInfo
from sqlalchemy import select
from app.modules.employees.models import Employee
from app.modules.attendance.models import AttendanceRecord
from app.modules.attendance.enums import AttendanceSource, AttendanceEventType
from app.core.exceptions import PermissionDenied

from sqlalchemy.ext.asyncio import (
    AsyncSession,
)

from app.core.exceptions import (
    ResourceNotFound,
    ValidationError,
)
from app.modules.attendance.calculator import (
    AttendanceCalculationError,
    calculate_attendance_totals,
)
from app.modules.attendance.enums import (
    AttendanceStatus,
)
from app.modules.attendance.models import (
    AttendanceDay,
)
from app.modules.attendance.repository import (
    AttendanceRepository,
)
from app.modules.attendance.schemas import (
    AttendanceDayDetailResponse,
    AttendanceDayPublic,
    AttendanceDayResponse,
    AttendanceDayUpdateRequest,
    AttendanceEventCreateRequest,
    AttendanceEventPublic,
    AttendanceEventResponse,
    AttendanceListResponse,
    AttendanceSummaryResponse,
)
from app.modules.employees.models import (
    EMPLOYMENT_STATUS_TERMINATED,
)
from app.modules.employees.repository import (
    EmployeeRepository,
)


class AttendanceService:
    def __init__(
        self,
        session: AsyncSession,
    ) -> None:
        self.session = session

        self.repository = (
            AttendanceRepository(
                session
            )
        )

        self.employees = (
            EmployeeRepository(
                session
            )
        )

    async def _employee(self, actor_user_id, employee_id=None, *, lock=False):
        if actor_user_id is None:
            raise PermissionDenied("Employee authentication required.")
        statement = select(Employee).where(Employee.user_id == actor_user_id)
        if employee_id is not None:
            statement = statement.where(Employee.id == employee_id)
        if lock:
            statement = statement.with_for_update()
        employee = (await self.session.execute(statement)).scalar_one_or_none()
        if employee is None:
            raise PermissionDenied("Only your own linked employee record may be used.")
        return employee

    async def _target(self, employee, now, zone):
        # Preserve overnight sessions on their original day; never open a second day.
        open_rows = (await self.session.execute(select(AttendanceRecord).where(
            AttendanceRecord.employee_id == employee.id,
            AttendanceRecord.check_in_at.is_not(None),
            AttendanceRecord.check_out_at.is_(None),
        ).limit(2))).scalars().all()
        if len(open_rows) > 1:
            raise ValidationError("Multiple open attendance records need review.")
        if open_rows:
            return open_rows[0]
        return await self.repository.get_record(employee_id=employee.id,
            attendance_date=now.astimezone(zone).date())

    async def _ledger(self, record, employee, actor, now):
        if record is None:
            return [], "not_working"
        events = list(await self.repository.list_events(attendance_record_id=record.id))
        if (record.source != "web" or record.created_by_user_id != actor
                or record.status not in {"present", "late", "half_day"}
                or not events or any(e.employee_id != employee.id or e.actor_user_id != actor
                                    or e.source != "web" for e in events)):
            raise ValidationError("Existing attendance record needs review before self-service changes.")
        try:
            start, end, work, breaks = calculate_attendance_totals(events)
        except AttendanceCalculationError as exc:
            raise ValidationError("Existing attendance event sequence needs review.") from exc
        if (start != record.check_in_at or end != record.check_out_at
                or work != record.worked_minutes or breaks != record.break_minutes):
            raise ValidationError("Existing attendance totals need review.")
        last = events[-1]
        if last.occurred_at.tzinfo is None or last.occurred_at > now:
            raise ValidationError("Existing attendance timestamp needs review.")
        state = {"check_in":"working", "break_end":"working", "break_start":"break",
                 "check_out":"not_working"}[last.event_type]
        if state != "not_working" and now - start > timedelta(hours=24):
            raise ValidationError("Open attendance older than 24 hours needs manual review; no time was added.")
        return events, state

    @staticmethod
    def _revision(employee, record, events, now, zone):
        # Optimistic concurrency marker, not a credential. The server still
        # authenticates the actor and locks the employee before comparison.
        day = record.attendance_date if record else now.astimezone(zone).date()
        parts = (str(employee.id), str(day), str(record.id) if record else "-",
                 str(events[-1].id) if events else "-")
        return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()

    async def self_status(self, actor_user_id, zone):
        employee = await self._employee(actor_user_id)
        now = datetime.now(timezone.utc)
        record = await self._target(employee, now, zone)
        events, state = await self._ledger(record, employee, actor_user_id, now)
        return {"state": state, "employee_id": str(employee.id), "timezone": str(zone),
                "attendance": self._day_public(record) if record else None,
                "last_event_at": events[-1].occurred_at if events else None,
                "attendance_date": record.attendance_date if record else now.astimezone(zone).date(),
                "revision": self._revision(employee, record, events, now, zone),
                "server_time": now, "can_start": bool(employee.is_active and employee.employment_status == "active")}

    async def record_event(self, *, employee_id, actor_user_id, request, zone=None, expected_revision=None):
        """Explicit self-reported attendance only. No native permissions or collectors changed.

        All employee actions are serialized by the employee row. Use server time;
        caller cannot impersonate another employee or backdate a self-service event.
        """
        if zone is None:
            raise ValidationError("Workspace timezone required.")
        try:
            employee = await self._employee(actor_user_id, employee_id, lock=True)
            now = datetime.now(timezone.utc)
            if request.source != AttendanceSource.WEB:
                raise ValidationError("Self-service attendance source must be web.")
            if request.occurred_at.tzinfo is None or abs(now - request.occurred_at) > timedelta(seconds=60):
                raise ValidationError("Attendance event must be current; request a review for historical corrections.")
            record = await self._target(employee, now, zone)
            events, state = await self._ledger(record, employee, actor_user_id, now)
            if expected_revision is not None and expected_revision != self._revision(employee, record, events, now, zone):
                raise ValidationError("Attendance changed since your last view. Refresh and confirm the current status.")
            kind = request.event_type.value
            allowed = {"not_working": {"check_in"}, "working": {"break_start", "check_out"}, "break": {"break_end"}}
            # Direct checkout from break is available only through the
            # revision-checked self-service flow; legacy clients stay unchanged.
            if state == "break" and expected_revision is not None:
                allowed["break"].add("check_out")
            if kind not in allowed[state]:
                raise ValidationError("Invalid attendance transition. Refresh your current status.")
            if kind == "check_in" and (not employee.is_active or employee.employment_status != "active"):
                raise ValidationError("Active employment required to check in.")
            if record is None:
                record = await self.repository.create_record(employee_id=employee.id,
                    attendance_date=now.astimezone(zone).date(), status="present", source="web",
                    actor_user_id=actor_user_id)
            # Strict ordering even when the system clock is adjusted.
            if events and now <= events[-1].occurred_at:
                raise ValidationError("Attendance clock has not advanced; retry.")
            event = await self.repository.create_event(attendance_record_id=record.id,
                employee_id=employee.id, event_type=kind, source="web", occurred_at=now,
                actor_user_id=actor_user_id, notes=request.notes)
            # Avoid relationship cache; use the exact previously validated event sequence.
            first, last, worked, breaks = calculate_attendance_totals([*events, event])
            await self.repository.update_record(record, values={"check_in_at": first, "check_out_at": last,
                "worked_minutes": worked, "break_minutes": breaks, "updated_by_user_id": actor_user_id})
            response = AttendanceEventResponse(message="Attendance event recorded (self-reported).",
                event=AttendanceEventPublic.model_validate(event))
            await self.session.commit()
            return response
        except AttendanceCalculationError as exc:
            await self.session.rollback()
            raise ValidationError(str(exc)) from exc
        except Exception:
            await self.session.rollback()
            raise

    async def get_day(
        self,
        *,
        attendance_day_id: uuid.UUID,
    ) -> AttendanceDayDetailResponse:
        day = (
            await self.repository
            .get_day_by_id(
                attendance_day_id
            )
        )

        if day is None:
            raise ResourceNotFound(
                "Attendance day was not found."
            )

        return (
            AttendanceDayDetailResponse(
                attendance=(
                    self._day_public(
                        day
                    )
                ),
                events=[
                    AttendanceEventPublic
                    .model_validate(
                        event
                    )
                    for event
                    in day.events
                ],
            )
        )

    async def update_day(
        self,
        request: AttendanceDayUpdateRequest,
        *,
        attendance_day_id: uuid.UUID,
        actor_user_id: uuid.UUID | None = None,
    ) -> AttendanceDayResponse:
        day = (
            await self.repository
            .get_day_by_id(
                attendance_day_id
            )
        )

        if day is None:
            raise ResourceNotFound(
                "Attendance day was not found."
            )

        # Corrections are administrative, not a way to rewrite an open employee ledger.
        await self.session.execute(select(Employee.id).where(Employee.id == day.employee_id).with_for_update())
        await self.session.refresh(day)
        if day.check_in_at is not None and day.check_out_at is None:
            raise ValidationError("Open attendance requires review before administrative changes.")
        fields = request.model_fields_set

        if not fields:
            return AttendanceDayResponse(
                message="Attendance unchanged.",
                attendance=(
                    self._day_public(
                        day
                    )
                ),
            )

        values: dict[
            str,
            object,
        ] = {}

        if "status" in fields:
            if request.status is None:
                raise ValidationError(
                    "Attendance status "
                    "cannot be null."
                )

            values["status"] = (
                request.status.value
            )

        if "source" in fields:
            raise ValidationError("Attendance source cannot be rewritten.")
        if "notes" in fields:
            values["notes"] = request.notes
        if actor_user_id is not None:
            values["updated_by_user_id"] = actor_user_id

        try:
            day = (
                await self.repository.update_record(
                    day,
                    values=values,
                )
            )
            response = AttendanceDayResponse(message="Attendance updated.", attendance=self._day_public(day))
            await self.session.commit()

        except Exception:
            await self.session.rollback()
            raise

        return response

    async def list_days(
        self,
        *,
        employee_id: uuid.UUID | None = None,
        start_date: date | None = None,
        end_date: date | None = None,
        status: (
            AttendanceStatus | None
        ) = None,
    ) -> AttendanceListResponse:
        if (
            start_date is not None
            and end_date is not None
            and end_date < start_date
        ):
            raise ValidationError(
                "end_date cannot be "
                "before start_date."
            )

        records = (
            await self.repository.list_days(
                employee_id=employee_id,
                start_date=start_date,
                end_date=end_date,
                status=(
                    status.value
                    if status is not None
                    else None
                ),
            )
        )

        items = [
            self._day_public(
                item
            )
            for item in records
        ]

        return AttendanceListResponse(
            attendance=items,
            total=len(items),
        )

    async def employee_summary(
        self,
        *,
        employee_id: uuid.UUID,
        start_date: date,
        end_date: date,
    ) -> AttendanceSummaryResponse:
        if end_date < start_date:
            raise ValidationError(
                "end_date cannot be "
                "before start_date."
            )

        employee = (
            await self.employees
            .get_employee_by_id(
                employee_id
            )
        )

        if employee is None:
            raise ResourceNotFound(
                "Employee was not found."
            )

        records = list(
            await self.repository.list_days(
                employee_id=employee_id,
                start_date=start_date,
                end_date=end_date,
            )
        )

        counts = {
            item.value: 0
            for item in AttendanceStatus
        }

        worked_minutes = 0
        break_minutes = 0

        for record in records:
            if record.status in counts:
                counts[
                    record.status
                ] += 1

            worked_minutes += (
                record.worked_minutes
            )

            break_minutes += (
                record.break_minutes
            )

        return AttendanceSummaryResponse(
            employee_id=employee_id,
            start_date=start_date,
            end_date=end_date,
            present_days=counts[
                AttendanceStatus.PRESENT.value
            ],
            absent_days=counts[
                AttendanceStatus.ABSENT.value
            ],
            late_days=counts[
                AttendanceStatus.LATE.value
            ],
            half_days=counts[
                AttendanceStatus.HALF_DAY.value
            ],
            leave_days=counts[
                AttendanceStatus.ON_LEAVE.value
            ],
            holiday_days=counts[
                AttendanceStatus.HOLIDAY.value
            ],
            worked_minutes=worked_minutes,
            break_minutes=break_minutes,
        )

    @staticmethod
    def _day_public(
        day: AttendanceDay,
    ) -> AttendanceDayPublic:
        return (
            AttendanceDayPublic
            .model_validate(
                day
            )
        )


def get_attendance_service(
    session: AsyncSession,
) -> AttendanceService:
    return AttendanceService(
        session
    )


__all__ = [
    "AttendanceService",
    "get_attendance_service",
]