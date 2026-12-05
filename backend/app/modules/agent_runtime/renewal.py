"""Short-lived, single-heartbeat receipts, separate from login credentials.
No observation collection or screen authorization. A receipt is valid only for
one current row version, tenant, device and browser binding.
"""
import hashlib
import hmac
from datetime import datetime, timezone
from .work_proof import utc

RECEIPT_SECONDS = 25

def _signature(secret, row, workspace_id, device_id, issued):
    if not isinstance(secret, str) or len(secret) < 32 or secret.startswith("CHANGE_THIS"):
        raise ValueError("Invalid receipt signing configuration")
    fields = ("wfos-work-renewal-v1", str(workspace_id), str(device_id), str(row.id),
              str(row.user_id), str(row.employee_id), row.client_session_id,
              utc(row.started_at).astimezone(timezone.utc).isoformat(),
              utc(row.last_heartbeat_at).astimezone(timezone.utc).isoformat(), str(issued))
    return hmac.new(secret.encode(), "|".join(fields).encode(), hashlib.sha256).hexdigest()


def issue_receipt(row, workspace_id, device_id, now, secret):
    issued = int(now.timestamp())
    return f"{issued}.{_signature(secret, row, workspace_id, device_id, issued)}"


def verify_receipt(receipt, row, workspace_id, device_id, now, secret):
    try:
        stamp, signature = receipt.split(".")
        if not stamp.isascii() or not stamp.isdecimal() or len(stamp) > 12 or len(signature) != 64:
            return False
        issued = int(stamp)
        age = now.timestamp() - issued
        if not 0 <= age <= RECEIPT_SECONDS:
            return False
        return hmac.compare_digest(signature, _signature(secret, row, workspace_id, device_id, issued))
    except (ValueError, TypeError, AttributeError, OverflowError):
        return False


def signing_secret():
    from app.config import settings
    return settings.jwt_secret
