"""One-use device-confirmed work-session transitions. No capture or consent grants."""
from datetime import timedelta
from app.modules.agent_runtime.login_binding import belongs_to_assignment, belongs_to_login, lease_key

CHALLENGE_SECONDS = 120
WORK_HEARTBEAT_SECONDS = 90
PENDING = "proof_pending"
CONFIRMED = "proof_confirmed"


def utc(value):
    from datetime import timezone
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def fresh(issued, now, seconds):
    return issued is not None and now - timedelta(seconds=seconds) <= utc(issued) <= now


def confirmable(row, *, device_id, employee_id, user_id, granted_at, now):
    return bool(row and row.state == PENDING and row.employee_id == employee_id
                and row.user_id == user_id and belongs_to_assignment(row.client_session_id, device_id)
                and granted_at is not None and utc(row.started_at) >= utc(granted_at)
                and fresh(row.started_at, now, CHALLENGE_SECONDS))


def startable(row, *, login_id, device_id, employee_id, user_id, client_id, granted_at, now):
    return bool(row and row.state == CONFIRMED and row.employee_id == employee_id
                and row.user_id == user_id and row.client_session_id == lease_key(login_id, device_id, client_id)
                and belongs_to_login(row.client_session_id, login_id)
                and granted_at is not None and utc(row.started_at) >= utc(granted_at)
                and fresh(row.started_at, now, CHALLENGE_SECONDS)
                and fresh(row.last_heartbeat_at, now, CHALLENGE_SECONDS)
                and utc(row.last_heartbeat_at) >= utc(row.started_at))


def work_fresh(row, now):
    return (row.started_at is not None and row.last_heartbeat_at is not None
            and utc(row.started_at) <= utc(row.last_heartbeat_at) <= now
            and fresh(row.last_heartbeat_at, now, WORK_HEARTBEAT_SECONDS))
