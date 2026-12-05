# Phase 05F — Attendance Schema Recovery

The reported Promotix tenant has revision `runtime_agent_01`, a visible public.employees table and neither attendance table. This candidate adds a single revision `wfos_attendance_01` using the frozen ORM table definitions from the December 2 source archive. It adds two tables and eight indexes, and changes no existing table, attendance record, device setting, or UI. Alembic updates its tenant revision normally. Existing provisioning calls upgrade-to-head, so future tenants using the same valid migration chain receive this revision. Other existing tenants are not automatically upgraded. Tenants with partial or existing attendance tables need separate schema reconciliation; this migration refuses to overwrite them.

## Windows execution

Extract into C:\workforce-os\WorkforceOS-Phase-05F-Attendance-Schema-Recovery. Run from the isolated local administrator test environment. The preflight is read-only; Apply requires all application and native components stopped, collection disabled, and no payroll or work/sharing sessions. Keep PostgreSQL running. Do not terminate PID 4. Take a maintenance window and a tested backup/restore plan. The script makes a local custom-format tenant dump and checks that pg_restore can list it before writing the migration source. It does not restore the backup or prove recoverability. The backup may contain personal data; keep the directory private and do not upload it.

```
powershell -NoProfile -ExecutionPolicy Bypass -File .\Run-Recovery.ps1 -Preflight
powershell -NoProfile -ExecutionPolicy Bypass -File .\Run-Recovery.ps1 -Apply
powershell -NoProfile -ExecutionPolicy Bypass -File .\Run-Recovery.ps1 -Verify
```

If pg_dump and pg_restore are not on PATH, pass `-PgBin 'C:\Program Files\PostgreSQL\16\bin'` on Apply, using the actual client installation directory. Use a client version compatible with the server. This pilot supports loopback connection configurations with no URL query options; no Docker or remote backup fallback is implemented. Do not bypass the backup requirement.

If preflight reports a source hash mismatch or invalid Alembic graph, stop. The available archive omits at least one earlier migration referenced by the chain; the actual installed graph is the authority. No previous migration is recreated or stamped by this package. Preflight checks the real local graph, exact baseline hashes, registry identity, public schema, and revision. Do not edit the checks to make them pass.

Apply targets a single named workspace (default Promotix, exact unique ready name, database name bound to workspace UUID); it does not migrate every tenant. It requires explicit MIGRATE confirmation after showing the target workspace ID. Backup is under LOCALAPPDATA\WorkforceOS\DatabaseRecovery. A failed apply may leave the newly added migration file in the repository, even if transaction rolls back. Do not delete or downgrade automatically. Re-run preflight to inspect state; an identical installed migration is accepted, but unexpected states block. Destructive downgrade intentionally raises. Database recovery requires a reviewed backup restore/reconciliation plan, especially after new attendance data is recorded. No automatic rollback is provided.

## Acceptance

After Verify passes, start the backend and frontend using the normal project commands. Open /attendance in a synthetic test employee account. Confirm data loads; check in, start break, reload, check out from break and confirm correct recorded durations. Confirm stale-tab rejection and owner review using isolated synthetic records only, no payroll. Start Work is independent and is not fixed by this migration. Native collection stays disabled.

## Test scope

15 local fixture/DDL checks passed. The script's source checks use normalized LF/CRLF SHA256. `test_recovery.py` was run with an isolated fixture reconstructed from the source archive, including actual attendance ORM and tenant base, and a minimal employees FK target; graph fixture checks only the new edge, not the incomplete exported full graph. No PostgreSQL server/client, Windows PowerShell execution, live migration or browser E2E test occurred in this container. `test_recovery.py` is a development fixture test, not a live repair command. Existing Alembic environment/autogeneration metadata is not changed.
