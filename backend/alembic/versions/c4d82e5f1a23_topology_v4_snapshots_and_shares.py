"""Tablas topology_snapshots y topology_share_links para Motor Topológico v4.

Revision ID: c4d82e5f1a23
Revises: b3c71f4e9a12
Create Date: 2026-12-09 10:25:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c4d82e5f1a23"
down_revision: Union[str, None] = "b3c71f4e9a12"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "topology_snapshots" not in existing_tables:
        op.create_table(
            "topology_snapshots",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("code", sa.String(length=64), nullable=False),
            sa.Column("name", sa.String(length=180), nullable=False),
            sa.Column("scope_type", sa.String(length=40), nullable=False),
            sa.Column("scope_target_id", sa.Integer(), nullable=True),
            sa.Column("view_mode", sa.String(length=32), nullable=False),
            sa.Column("notes", sa.Text(), nullable=True),
            sa.Column("node_count", sa.Integer(), nullable=True),
            sa.Column("edge_count", sa.Integer(), nullable=True),
            sa.Column("schema_payload", sa.JSON(), nullable=True),
            sa.Column("created_by", sa.String(length=120), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_topology_snapshots_id", "topology_snapshots", ["id"], unique=False)
        op.create_index("ix_topology_snapshots_code", "topology_snapshots", ["code"], unique=True)
        op.create_index("ix_topology_snapshots_created_at", "topology_snapshots", ["created_at"], unique=False)

    if "topology_share_links" not in existing_tables:
        op.create_table(
            "topology_share_links",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("token", sa.String(length=64), nullable=False),
            sa.Column("title", sa.String(length=180), nullable=False),
            sa.Column("scope_type", sa.String(length=40), nullable=False),
            sa.Column("scope_target_id", sa.Integer(), nullable=True),
            sa.Column("view_mode", sa.String(length=32), nullable=False),
            sa.Column("layout_mode", sa.String(length=32), nullable=False),
            sa.Column("edge_coloring", sa.String(length=24), nullable=False),
            sa.Column("snapshot_id", sa.Integer(), nullable=True),
            sa.Column("password_hash", sa.String(length=255), nullable=True),
            sa.Column("expires_at", sa.DateTime(), nullable=True),
            sa.Column("is_active", sa.Boolean(), nullable=True),
            sa.Column("view_count", sa.Integer(), nullable=True),
            sa.Column("created_by", sa.String(length=120), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(["snapshot_id"], ["topology_snapshots.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_topology_share_links_id", "topology_share_links", ["id"], unique=False)
        op.create_index("ix_topology_share_links_token", "topology_share_links", ["token"], unique=True)
        op.create_index("ix_topology_share_links_is_active", "topology_share_links", ["is_active"], unique=False)


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "topology_share_links" in existing_tables:
        for idx_name in (
            "ix_topology_share_links_is_active",
            "ix_topology_share_links_token",
            "ix_topology_share_links_id",
        ):
            try:
                op.drop_index(idx_name, table_name="topology_share_links")
            except Exception:
                pass
        op.drop_table("topology_share_links")

    if "topology_snapshots" in existing_tables:
        for idx_name in (
            "ix_topology_snapshots_created_at",
            "ix_topology_snapshots_code",
            "ix_topology_snapshots_id",
        ):
            try:
                op.drop_index(idx_name, table_name="topology_snapshots")
            except Exception:
                pass
        op.drop_table("topology_snapshots")
