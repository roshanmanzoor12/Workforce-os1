"""Pure capacity projection; no device or subscription mutations."""


def workspace_availability(*, account_limit, counts, workspace_id, limits, active, exempt):
    key = str(workspace_id)
    if key not in counts:
        raise ValueError("Workspace capacity cannot be verified.")
    registered = sum(counts.values())
    workspace_registered = counts[key]
    if exempt:
        return dict(licensed_slots=None, registered_devices=registered,
                    available_slots=None, account_available_slots=None,
                    workspace_registered_devices=workspace_registered,
                    workspace_allocated_slots=None, allocation_enabled=False,
                    can_enroll=active)
    account_available = None if account_limit is None else max(0, account_limit - registered)
    workspace_limit = None if limits is None else limits.get(key, 0)
    available = account_available
    if limits is not None and account_limit is not None:
        available = min(account_available, max(0, workspace_limit - workspace_registered))
        if sum(limits.values()) > account_limit:
            available = 0
    if not active:
        available = 0
    return dict(licensed_slots=account_limit, registered_devices=registered,
                available_slots=available, account_available_slots=account_available,
                workspace_registered_devices=workspace_registered,
                workspace_allocated_slots=workspace_limit, allocation_enabled=limits is not None,
                can_enroll=active and available is not None and available > 0)
