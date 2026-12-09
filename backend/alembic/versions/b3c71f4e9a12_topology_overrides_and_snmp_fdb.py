"""Tabla topology_overrides (feedback loop de mapa 2D) y columna snmp_arp_fdb en ai_passive_discovery_snapshots.

Revision ID: b3c71f4e9a12
Revises: a2b94e1c8d05
Create Date: 2026-12-09 09:45:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b3c71f4e9a12"
down_revision: Union[str, None] = "a2b94e1c8d05"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "ai_passive_discovery_snapshots" in existing_tables:
        existing_cols = {
            c["name"]
            for c in inspector.get_columns("ai_passive_discovery_snapshots")
        }
        if "snmp_arp_fdb" not in existing_cols:
            with op.batch_alter_table("ai_passive_discovery_snapshots", schema=None) as batch_op:
                batch_op.add_column(sa.Column("snmp_arp_fdb", sa.JSON(), nullable=True))

    if "topology_overrides" not in existing_tables:
        op.create_table(
            "topology_overrides",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("scope_key", sa.String(length=80), nullable=False),
            sa.Column("override_kind", sa.String(length=24), nullable=False),
            sa.Column("target_key", sa.String(length=160), nullable=False),
            sa.Column("pos_x", sa.Float(), nullable=True),
            sa.Column("pos_y", sa.Float(), nullable=True),
            sa.Column("layer_key", sa.String(length=48), nullable=True),
            sa.Column("device_kind", sa.String(length=48), nullable=True),
            sa.Column("custom_label", sa.String(length=180), nullable=True),
            sa.Column("link_label", sa.String(length=120), nullable=True),
            sa.Column("link_style", sa.String(length=24), nullable=True),
            sa.Column("suppressed", sa.Boolean(), nullable=True),
            sa.Column("updated_by", sa.String(length=120), nullable=True),
            sa.Column("updated_at", sa.DateTime(), nullable=True),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_topology_overrides_id", "topology_overrides", ["id"], unique=False)
        op.create_index("ix_topology_overrides_scope_key", "topology_overrides", ["scope_key"], unique=False)
        op.create_index("ix_topology_overrides_override_kind", "topology_overrides", ["override_kind"], unique=False)
        op.create_index("ix_topology_overrides_target_key", "topology_overrides", ["target_key"], unique=False)


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "topology_overrides" in existing_tables:
        for idx_name in (
            "ix_topology_overrides_target_key",
            "ix_topology_overrides_override_kind",
            "ix_topology_overrides_scope_key",
            "ix_topology_overrides_id",
        ):
            try:
                op.drop_index(idx_name, table_name="topology_overrides")
            except Exception:
                pass
        op.drop_table("topology_overrides")

    if "ai_passive_discovery_snapshots" in existing_tables:
        existing_cols = {
            c["name"]
            for c in inspector.get_columns("ai_passive_discovery_snapshots")
        }
        if "snmp_arp_fdb" in existing_cols:
            with op.batch_alter_table("ai_passive_discovery_snapshots", schema=None) as batch_op:
                batch_op.drop_column("snmp_arp_fdb")
