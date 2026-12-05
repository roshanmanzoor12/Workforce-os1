"""Persist verified purchased device bundles on control subscriptions."""
from alembic import op
import sqlalchemy as sa

revision = "wfos_purchased_devices_01"
down_revision = "ws_builtin_roles_20261021_01"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("billing_subscriptions", sa.Column("purchased_device_limit", sa.Integer(), nullable=True))
    op.create_check_constraint(op.f("ck_billing_subscriptions_purchased_device_limit_range"), "billing_subscriptions", "purchased_device_limit IS NULL OR purchased_device_limit BETWEEN 1 AND 1000000")


def downgrade():
    # A downgrade would discard purchased contract quantities. Explicit operator review required.
    raise RuntimeError("Purchased device grants must be exported and reviewed before schema downgrade.")
