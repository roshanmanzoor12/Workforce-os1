"""Create only the existing R8 additive feature schema during tenant provisioning."""
from sqlalchemy import func, select

from app.db.tenant import get_tenant_engine
from app.db.tenant_models import TenantMetadata


async def ensure_occupation_feature_schema(*, workspace_id, database_name, cluster_key, schema_version):
    # Import lazily to avoid a provisioning/report service import cycle at startup.
    from app.modules.reports.occupation_policy_store import LOCK_KEY, metadata, schema_state

    engine = get_tenant_engine(database_name, cluster_key=cluster_key)
    if engine.dialect.name != "postgresql":
        raise RuntimeError("PostgreSQL is required for tenant occupation schema provisioning.")
    async with engine.begin() as conn:
        await conn.execute(select(func.pg_advisory_xact_lock(LOCK_KEY)))
        rows = (await conn.execute(select(TenantMetadata.workspace_id,
                                         TenantMetadata.is_active,
                                         TenantMetadata.schema_version).limit(2))).all()
        if (len(rows) != 1 or rows[0].workspace_id != workspace_id
                or not rows[0].is_active or rows[0].schema_version != schema_version):
            raise RuntimeError("Tenant identity or schema version mismatch.")
        state = await conn.run_sync(schema_state)
        if state == "conflict":
            raise RuntimeError("Conflicting occupation schema; provisioning stopped.")
        if state == "missing":
            await conn.run_sync(lambda sync: metadata.create_all(sync, checkfirst=False))
        if await conn.run_sync(schema_state) != "ready":
            raise RuntimeError("Occupation schema verification failed.")
    # No Alembic version or registry state is changed by this function.
