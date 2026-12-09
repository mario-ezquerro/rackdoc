"""
Snapshots Históricos de Topología 2D (Auditoría de Drift / Digest) y Enlaces
de Compartición 100% Solo-Lectura (`Read-Only Share Links` con contraseña y expiración).
"""

from __future__ import annotations

from datetime import timedelta
import secrets
from typing import Any, Dict, List, Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from ..models import TopologyShareLink, TopologySnapshot
from ..security import hash_password, verify_password
from ..time_utils import utcnow
from .ai_agent_service import sanitize_context_payload
from .ai_network_schema_service import build_analyzed_network_schema


def _serialize_snapshot_summary(row: TopologySnapshot) -> Dict[str, Any]:
    return {
        "id": row.id,
        "code": row.code,
        "name": row.name,
        "scope_type": row.scope_type,
        "scope_target_id": row.scope_target_id,
        "view_mode": row.view_mode,
        "notes": row.notes or "",
        "node_count": int(row.node_count or 0),
        "edge_count": int(row.edge_count or 0),
        "created_by": row.created_by or "editor",
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def create_topology_snapshot(
    db: Session,
    scope_type: str = "global_cpd",
    scope_target_id: Optional[int] = None,
    view_mode: str = "overview",
    name: str = "",
    notes: str = "",
    created_by: str = "editor",
) -> Dict[str, Any]:
    schema = build_analyzed_network_schema(
        db=db,
        scope_type=scope_type,
        scope_target_id=scope_target_id,
        layout_mode="hierarchical",
        collapse_endpoints=False,
        view_mode=view_mode,
    )
    code = f"SNAP-{secrets.token_hex(4).upper()}"
    clean_name = (name or "").strip() or f"Instantánea {view_mode} ({code})"
    row = TopologySnapshot(
        code=code,
        name=clean_name[:180],
        scope_type=scope_type,
        scope_target_id=scope_target_id,
        view_mode=schema.get("view_mode") or view_mode or "overview",
        notes=(notes or "").strip(),
        node_count=len(schema.get("nodes") or []),
        edge_count=len(schema.get("edges") or []),
        schema_payload=schema,
        created_by=(created_by or "editor")[:120],
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _serialize_snapshot_summary(row)


def list_topology_snapshots(
    db: Session,
    scope_type: Optional[str] = None,
) -> List[Dict[str, Any]]:
    q = db.query(TopologySnapshot)
    if scope_type:
        q = q.filter(TopologySnapshot.scope_type == scope_type)
    rows = q.order_by(TopologySnapshot.id.desc()).limit(60).all()
    return [_serialize_snapshot_summary(r) for r in rows]


def get_topology_snapshot(db: Session, snapshot_id: int) -> Dict[str, Any]:
    row = db.query(TopologySnapshot).filter(TopologySnapshot.id == snapshot_id).first()
    if not row:
        raise HTTPException(status_code=404, detail="Snapshot topológico no encontrado.")
    out = _serialize_snapshot_summary(row)
    out["schema"] = row.schema_payload or {}
    return out


def delete_topology_snapshot(db: Session, snapshot_id: int) -> Dict[str, Any]:
    row = db.query(TopologySnapshot).filter(TopologySnapshot.id == snapshot_id).first()
    if not row:
        raise HTTPException(status_code=404, detail="Snapshot topológico no encontrado.")
    db.delete(row)
    db.commit()
    return {"status": "deleted", "id": snapshot_id}


def _edge_signature(edge: Dict[str, Any]) -> str:
    u = str(edge.get("source_id") or "")
    v = str(edge.get("target_id") or "")
    pair = f"{u}__{v}" if u <= v else f"{v}__{u}"
    return f"{pair}|{edge.get('edge_kind') or ''}"


def diff_topology_snapshots(
    db: Session,
    base_snapshot_id: int,
    compare_to_snapshot_id: Optional[int] = None,
) -> Dict[str, Any]:
    base_row = db.query(TopologySnapshot).filter(TopologySnapshot.id == base_snapshot_id).first()
    if not base_row:
        raise HTTPException(status_code=404, detail="Snapshot base no encontrado.")

    base_schema = base_row.schema_payload or {}
    if compare_to_snapshot_id is not None:
        target_row = db.query(TopologySnapshot).filter(TopologySnapshot.id == compare_to_snapshot_id).first()
        if not target_row:
            raise HTTPException(status_code=404, detail="Snapshot destino no encontrado.")
        target_schema = target_row.schema_payload or {}
        target_label = f"{target_row.name} ({target_row.code})"
    else:
        target_schema = build_analyzed_network_schema(
            db=db,
            scope_type=base_row.scope_type,
            scope_target_id=base_row.scope_target_id,
            layout_mode="hierarchical",
            collapse_endpoints=False,
            view_mode=base_row.view_mode or "overview",
        )
        target_label = "Estado Actual en Vivo"

    base_nodes = {str(n.get("id") or ""): n for n in (base_schema.get("nodes") or [])}
    curr_nodes = {str(n.get("id") or ""): n for n in (target_schema.get("nodes") or [])}

    added_nodes = [
        {
            "id": nid,
            "code": n.get("code", ""),
            "name": n.get("name", ""),
            "ip": n.get("ip", ""),
            "layer_key": n.get("layer_key", ""),
        }
        for nid, n in curr_nodes.items()
        if nid not in base_nodes
    ]
    removed_nodes = [
        {
            "id": nid,
            "code": n.get("code", ""),
            "name": n.get("name", ""),
            "ip": n.get("ip", ""),
            "layer_key": n.get("layer_key", ""),
        }
        for nid, n in base_nodes.items()
        if nid not in curr_nodes
    ]

    changed_nodes: List[Dict[str, Any]] = []
    tracked_fields = ("ip", "status", "layer_key", "device_kind")
    for nid, bn in base_nodes.items():
        cn = curr_nodes.get(nid)
        if cn is None:
            continue
        diffs: Dict[str, Any] = {}
        for field in tracked_fields:
            bv = bn.get(field)
            cv = cn.get(field)
            if bv != cv:
                diffs[field] = {"before": bv, "after": cv}
        b_ports = sorted(int(p) for p in (bn.get("listening_ports") or []))
        c_ports = sorted(int(p) for p in (cn.get("listening_ports") or []))
        if b_ports != c_ports:
            diffs["listening_ports"] = {"before": b_ports, "after": c_ports}
        b_risks = len(bn.get("risk_badges") or [])
        c_risks = len(cn.get("risk_badges") or [])
        if b_risks != c_risks:
            diffs["risk_count"] = {"before": b_risks, "after": c_risks}
        if diffs:
            changed_nodes.append(
                {
                    "id": nid,
                    "code": cn.get("code", ""),
                    "name": cn.get("name", ""),
                    "changes": diffs,
                }
            )

    base_edges = {_edge_signature(e): e for e in (base_schema.get("edges") or [])}
    curr_edges = {_edge_signature(e): e for e in (target_schema.get("edges") or [])}
    added_edges = [
        {
            "source_id": e.get("source_id"),
            "target_id": e.get("target_id"),
            "label": e.get("label"),
            "edge_kind": e.get("edge_kind"),
        }
        for sig, e in curr_edges.items()
        if sig not in base_edges
    ]
    removed_edges = [
        {
            "source_id": e.get("source_id"),
            "target_id": e.get("target_id"),
            "label": e.get("label"),
            "edge_kind": e.get("edge_kind"),
        }
        for sig, e in base_edges.items()
        if sig not in curr_edges
    ]

    summary = {
        "added_nodes": len(added_nodes),
        "removed_nodes": len(removed_nodes),
        "changed_nodes": len(changed_nodes),
        "added_edges": len(added_edges),
        "removed_edges": len(removed_edges),
        "has_drift": bool(added_nodes or removed_nodes or changed_nodes or added_edges or removed_edges),
    }

    md_lines = [
        f"## Digest de Drift Topológico — {base_row.name} ({base_row.code}) ➔ {target_label}",
        "",
        f"- **Nodos añadidos:** {summary['added_nodes']}",
        f"- **Nodos desaparecidos (stale/removed):** {summary['removed_nodes']}",
        f"- **Nodos modificados:** {summary['changed_nodes']}",
        f"- **Enlaces nuevos:** {summary['added_edges']} · **Enlaces caídos:** {summary['removed_edges']}",
    ]
    if added_nodes:
        md_lines.append("\n### Equipos Nuevos\n" + "\n".join(f"- `{n['code']}` ({n['ip']}) — {n['name']}" for n in added_nodes[:25]))
    if removed_nodes:
        md_lines.append("\n### Equipos Eliminados\n" + "\n".join(f"- `{n['code']}` ({n['ip']}) — {n['name']}" for n in removed_nodes[:25]))
    if changed_nodes:
        md_lines.append("\n### Cambios de Estado / Puertos / Rol\n" + "\n".join(f"- `{n['code']}`: {', '.join(n['changes'].keys())}" for n in changed_nodes[:25]))

    return {
        "base_snapshot": _serialize_snapshot_summary(base_row),
        "target_label": target_label,
        "summary": summary,
        "added_nodes": added_nodes,
        "removed_nodes": removed_nodes,
        "changed_nodes": changed_nodes,
        "added_edges": added_edges,
        "removed_edges": removed_edges,
        "markdown_digest": "\n".join(md_lines),
    }


def _serialize_share(row: TopologyShareLink) -> Dict[str, Any]:
    now = utcnow()
    expired = bool(row.expires_at and row.expires_at < now)
    return {
        "id": row.id,
        "token": row.token,
        "title": row.title,
        "scope_type": row.scope_type,
        "scope_target_id": row.scope_target_id,
        "view_mode": row.view_mode,
        "layout_mode": row.layout_mode,
        "edge_coloring": row.edge_coloring,
        "snapshot_id": row.snapshot_id,
        "has_password": bool(row.password_hash),
        "expires_at": row.expires_at.isoformat() if row.expires_at else None,
        "expired": expired,
        "is_active": bool(row.is_active),
        "view_count": int(row.view_count or 0),
        "created_by": row.created_by or "editor",
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def create_topology_share(
    db: Session,
    title: str,
    scope_type: str = "global_cpd",
    scope_target_id: Optional[int] = None,
    view_mode: str = "overview",
    layout_mode: str = "hierarchical",
    edge_coloring: str = "type",
    snapshot_id: Optional[int] = None,
    password: str = "",
    expires_in_hours: Optional[int] = 168,
    created_by: str = "editor",
) -> Dict[str, Any]:
    if snapshot_id is not None:
        snap = db.query(TopologySnapshot).filter(TopologySnapshot.id == snapshot_id).first()
        if not snap:
            raise HTTPException(status_code=404, detail="Snapshot referenciado no encontrado.")
    token = secrets.token_urlsafe(24)
    pw_clean = (password or "").strip()
    pw_hash = hash_password(pw_clean) if pw_clean else ""
    exp_at = None
    if expires_in_hours is not None and int(expires_in_hours) > 0:
        exp_at = utcnow() + timedelta(hours=min(8760, int(expires_in_hours)))

    row = TopologyShareLink(
        token=token,
        title=(title or "Topología Compartida RackDoc").strip()[:180],
        scope_type=scope_type or "global_cpd",
        scope_target_id=scope_target_id,
        view_mode=view_mode or "overview",
        layout_mode=layout_mode or "hierarchical",
        edge_coloring=edge_coloring or "type",
        snapshot_id=snapshot_id,
        password_hash=pw_hash,
        expires_at=exp_at,
        is_active=True,
        view_count=0,
        created_by=(created_by or "editor")[:120],
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _serialize_share(row)


def list_topology_shares(db: Session) -> List[Dict[str, Any]]:
    rows = db.query(TopologyShareLink).order_by(TopologyShareLink.id.desc()).limit(100).all()
    return [_serialize_share(r) for r in rows]


def revoke_topology_share(db: Session, share_id: int) -> Dict[str, Any]:
    row = db.query(TopologyShareLink).filter(TopologyShareLink.id == share_id).first()
    if not row:
        raise HTTPException(status_code=404, detail="Enlace compartido no encontrado.")
    row.is_active = False
    db.commit()
    return {"status": "revoked", "id": share_id}


def get_public_topology_share(
    db: Session,
    token: str,
    password: Optional[str] = None,
    require_access_check: bool = False,
) -> Dict[str, Any]:
    row = (
        db.query(TopologyShareLink)
        .filter(TopologyShareLink.token == (token or "").strip())
        .first()
    )
    if not row or not row.is_active:
        raise HTTPException(status_code=404, detail="Enlace compartido no encontrado o revocado.")
    if row.expires_at and row.expires_at < utcnow():
        raise HTTPException(status_code=410, detail="Este enlace compartido ha expirado.")

    if row.password_hash:
        if not password:
            if require_access_check:
                raise HTTPException(status_code=401, detail="Contraseña requerida.")
            return {
                "requires_password": True,
                "title": row.title,
                "view_mode": row.view_mode,
                "layout_mode": row.layout_mode,
                "edge_coloring": row.edge_coloring,
                "expires_at": row.expires_at.isoformat() if row.expires_at else None,
                "schema": None,
            }
        if not verify_password(password, row.password_hash):
            raise HTTPException(status_code=401, detail="Contraseña incorrecta.")

    if row.snapshot_id and row.snapshot:
        schema = dict(row.snapshot.schema_payload or {})
        snap_code = row.snapshot.code
    else:
        schema = build_analyzed_network_schema(
            db=db,
            scope_type=row.scope_type,
            scope_target_id=row.scope_target_id,
            layout_mode=row.layout_mode,
            collapse_endpoints=True,
            view_mode=row.view_mode,
        )
        snap_code = None

    row.view_count = int(row.view_count or 0) + 1
    db.commit()

    return {
        "requires_password": False,
        "title": row.title,
        "view_mode": row.view_mode,
        "layout_mode": row.layout_mode,
        "edge_coloring": row.edge_coloring,
        "snapshot_code": snap_code,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "expires_at": row.expires_at.isoformat() if row.expires_at else None,
        "schema": sanitize_context_payload(schema),
    }
