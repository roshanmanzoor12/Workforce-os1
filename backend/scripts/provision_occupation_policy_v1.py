"""Operator-only additive tenant feature migration. No credentials/URLs accepted.
Run from backend with its existing Python environment. Stop backend writes and take
an existing database backup before --apply. No Alembic or registry stamp changes.
"""
import argparse
import asyncio
from pathlib import Path
import sys
from uuid import UUID

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import sqlalchemy as sa
from app.core.database import ControlSessionLocal, control_engine
from app.db.tenant import get_tenant_engine, dispose_all_tenant_engines
from app.db.tenant_models import TenantMetadata
from app.modules.workspaces.models import Workspace, TenantDatabaseRegistry, TENANT_STATUS_READY, WORKSPACE_STATUS_READY
from app.modules.reports.occupation_policy_store import metadata, schema_state, LOCK_KEY

async def main(args):
    try:
        async with ControlSessionLocal() as control:
            q=sa.select(Workspace.id,Workspace.name,TenantDatabaseRegistry.database_name,TenantDatabaseRegistry.cluster_key,TenantDatabaseRegistry.schema_version).join(TenantDatabaseRegistry,TenantDatabaseRegistry.workspace_id==Workspace.id).where(Workspace.is_active.is_(True),Workspace.status==WORKSPACE_STATUS_READY,TenantDatabaseRegistry.status==TENANT_STATUS_READY)
            if args.list:
                for row in (await control.execute(q.order_by(Workspace.name,Workspace.id))).all(): print(f'{row.id}\t{row.name}')
                return
            row=(await control.execute(q.where(Workspace.id==args.workspace_id))).one_or_none()
            if row is None: raise RuntimeError('No matching active READY workspace and tenant registry.')
            if row.database_name != 'tenant_'+args.workspace_id.hex: raise RuntimeError('Unexpected tenant database identity; review registry manually.')
            engine=get_tenant_engine(row.database_name,cluster_key=row.cluster_key)
            if engine.dialect.name!='postgresql': raise RuntimeError('PostgreSQL required.')
            async with engine.begin() as conn:
                if args.apply: await conn.execute(sa.select(sa.func.pg_advisory_xact_lock(LOCK_KEY)))
                identities=(await conn.execute(sa.select(TenantMetadata.workspace_id,TenantMetadata.is_active,TenantMetadata.schema_version).limit(2))).all()
                if len(identities)!=1 or identities[0].workspace_id!=args.workspace_id or not identities[0].is_active or (row.schema_version is not None and identities[0].schema_version!=row.schema_version):
                    raise RuntimeError('Tenant identity or schema registry mismatch. No feature tables changed.')
                state=await conn.run_sync(schema_state)
                print(f'Workspace: {row.id} ({row.name}); feature schema: {state}')
                if state=='conflict': raise RuntimeError('Partial or incompatible feature schema; manual review required.')
                if state=='missing' and args.apply:
                    await conn.run_sync(lambda sync: metadata.create_all(sync,checkfirst=False))
                    if await conn.run_sync(schema_state)!='ready': raise RuntimeError('Feature schema validation failed.')
                    print('Feature tables created; transaction committing.')
                elif state=='missing': print('PLAN ONLY: three new feature tables. No DB change.')
                else: print('Feature schema already ready. No changes.')
            if args.apply: print('OCCUPATION POLICY FEATURE MIGRATION PASS')
    finally:
        await dispose_all_tenant_engines()
        await control_engine.dispose()

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    modes=parser.add_mutually_exclusive_group(required=True)
    modes.add_argument('--list',action='store_true')
    modes.add_argument('--workspace-id',type=UUID)
    parser.add_argument('--apply',action='store_true')
    parser.add_argument('--backup-confirmed',action='store_true')
    args=parser.parse_args()
    if args.apply and (args.list or not args.backup_confirmed): parser.error('--apply requires a single workspace and --backup-confirmed after a verified backup.')
    try: asyncio.run(main(args))
    except Exception as exc:
        # Do not print raw connection details or exception payloads from DB drivers.
        print('STOP:',str(exc) if type(exc) is RuntimeError else type(exc).__name__,file=sys.stderr)
        sys.exit(1)
