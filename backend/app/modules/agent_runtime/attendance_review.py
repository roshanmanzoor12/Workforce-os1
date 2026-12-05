"""Read-only attendance review. Never a presence tracker or payroll calculation."""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from collections import defaultdict
from fastapi import HTTPException
from sqlalchemy import select, func
from app.modules.attendance.models import AttendanceRecord
from app.modules.devices.models import Device
from app.modules.employees.models import Employee
from app.modules.shifts.models import SchedulePublication, SchedulePublicationStatus
from app.modules.shifts.publication_models import SchedulePublicationDay


def owner_allowed(role, permissions):
    return role == "owner" and isinstance(permissions, frozenset) and "attendance.all.read" in permissions


def utc(value):
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def own_login_stamp(stamp, now):
    # Authentication age only. Never proves workspace presence, activity or paid time.
    value = utc(stamp)
    return value.isoformat() if value is not None and value <= now else None


def project_record(record, schedule, day, now):
    state = "schedule_unavailable"
    if record and record["status"] in ("on_leave", "holiday"):
        state = "recorded_excused"
    elif schedule is not None:
        if schedule["is_holiday"] or not schedule["is_working_day"]:
            state = "not_scheduled"
        else:
            try:
                start = datetime.combine(day, schedule["start_time"], ZoneInfo(schedule["timezone"]))
                if now < start:
                    state = "shift_not_due"
                elif not record or not record["check_in_at"]:
                    state = "review_missing_check_in"
                elif record["check_out_at"]:
                    state = "recorded_closed"
                else:
                    state = "recorded_open"
            except (TypeError, ValueError, ZoneInfoNotFoundError):
                state = "schedule_unavailable"
    return {
        "review_state": state,
        "attendance_status": record["status"] if record else None,
        "check_in_at": utc(record["check_in_at"]).isoformat() if record and record["check_in_at"] else None,
        "check_out_at": utc(record["check_out_at"]).isoformat() if record and record["check_out_at"] else None,
        "worked_minutes": record["worked_minutes"] if record else None,
        "break_minutes": record["break_minutes"] if record else None,
        "scheduled_minutes": schedule["scheduled_minutes"] if schedule else None,
        "shift_timezone": schedule["timezone"] if schedule else None,
        "shift_start": schedule["start_time"].isoformat() if schedule and schedule["start_time"] else None,
        "shift_end": schedule["end_time"].isoformat() if schedule and schedule["end_time"] else None,
    }


async def read_owner_review(scope, *, day, now, limit=50, offset=0):
    if not owner_allowed(scope.role_key, scope.effective_permissions):
        raise HTTPException(403, "Owner attendance read permission required.")
    if not 1 <= limit <= 100 or not 0 <= offset <= 10000:
        raise HTTPException(422, "Invalid page.")
    session = scope.session  # trusted tenant scope, never a browser-supplied DB
    assigned = (Device.employee_id == Employee.id, Device.is_active.is_(True),
                Device.status.notin_(["disabled", "revoked"]))
    count = select(func.count(Device.id)).where(*assigned).scalar_subquery()
    ready = select(Device.id).where(*assigned, Device.status.in_(["active", "offline"]),
        Device.registered_at.is_not(None), Device.agent_identifier.is_not(None), Device.agent_identifier != "").exists()
    rows = (await session.execute(select(Employee.id, Employee.first_name, Employee.last_name).where(
        Employee.is_active.is_(True), Employee.employment_status == "active", Employee.user_id.is_not(None),
        count == 1, ready).order_by(Employee.id).offset(offset).limit(limit + 1))).mappings().all()
    page = rows[:limit]
    ids = [row["id"] for row in page]
    records = {}
    schedules = defaultdict(list)
    if ids:
        found = (await session.execute(select(AttendanceRecord.employee_id, AttendanceRecord.status,
            AttendanceRecord.check_in_at, AttendanceRecord.check_out_at, AttendanceRecord.worked_minutes,
            AttendanceRecord.break_minutes).where(AttendanceRecord.employee_id.in_(ids),
            AttendanceRecord.attendance_date == day))).mappings().all()
        records = {row["employee_id"]: row for row in found}
        D, P = SchedulePublicationDay, SchedulePublication
        # Select only the latest published snapshot per employee for the selected calendar day.
        # A tied latest timestamp is ambiguous and is never treated as missing attendance.
        ranked = select(D.employee_id, D.timezone, D.start_time, D.end_time, D.is_working_day,
            D.is_holiday, D.scheduled_minutes, func.rank().over(partition_by=D.employee_id,
            order_by=P.published_at.desc()).label("rank")).where(D.publication_id == P.id,
            D.employee_id.in_(ids), D.schedule_date == day,
            P.period_start <= day, P.period_end >= day,
            P.status == SchedulePublicationStatus.PUBLISHED, P.published_at.is_not(None),
            P.published_at <= now).subquery()
        found = (await session.execute(select(ranked).where(ranked.c.rank == 1))).mappings().all()
        for row in found:
            schedules[row["employee_id"]].append(row)
    items = []
    for row in page:
        eid = row["id"]
        choices = schedules[eid]
        items.append({"employee_id": str(eid), "employee_name": (row["first_name"] + " " + row["last_name"]).strip(),
            **project_record(records.get(eid), choices[0] if len(choices) == 1 else None, day, now)})
    return {"day": day.isoformat(), "checked_at": now.isoformat(), "scope": "owner_attendance_review",
            "has_more": len(rows) > limit, "items": items,
            "notice": "Recorded attendance only. No login-presence or productivity inference; review before correcting records."}
