"""
Conectores Nativos Solo-Lectura (`Read-Only`) para hipervisores, contenedores y switches:
- `proxmox_ve`: consulta `/api2/json/cluster/resources` vía Token API o Ticket RO.
- `docker_engine`: consulta `/containers/json?all=1` vía API HTTP/HTTPS RO.
- `unifi_controller`: consulta `/api/s/{site}/stat/device` + `stat/sta` o API oficial Integration.

Todos los conectores guardan su resultado en `ai_passive_discovery_snapshots` con
respeto estricto al modelo `Human-in-the-Loop` antes de modificar tablas operativas.
"""

from __future__ import annotations

import secrets
from typing import Any, Dict, List, Optional, Tuple

import httpx
from sqlalchemy.orm import Session, joinedload

from ..models import AiPassiveDiscoverySnapshot, CmdbAsset, InfraConnector
from ..time_utils import utcnow
from .passive_discovery_service import (
    _build_cmdb_lookup_maps,
    _build_cmdb_mac_lookup,
    _normalize_mac_value,
    serialize_passive_snapshot,
)


def _match_connector_asset(db: Session, conn: InfraConnector) -> Optional[CmdbAsset]:
    if conn.linked_asset_id:
        row = db.query(CmdbAsset).filter(CmdbAsset.id == conn.linked_asset_id).first()
        if row:
            return row
    by_ip, by_name = _build_cmdb_lookup_maps(db)
    host_clean = (conn.endpoint_host or "").strip()
    return by_ip.get(host_clean) or by_name.get(host_clean.lower())


def sync_proxmox_ve_connector(
    db: Session,
    conn: InfraConnector,
    timeout_sec: float = 6.0,
) -> Dict[str, Any]:
    """Sincroniza nodos, VMs QEMU y contenedores LXC desde Proxmox VE en modo RO."""
    host = (conn.endpoint_host or "").strip()
    port = int(conn.endpoint_port or 8006)
    base_url = f"https://{host}:{port}"
    verify_tls = bool((conn.extra_settings or {}).get("verify_tls", False))

    user_or_token = (conn.auth_username_or_community or "").strip()
    secret = (conn.auth_secret or "").strip()
    headers: Dict[str, str] = {"Accept": "application/json"}
    if "!" in user_or_token and secret:
        headers["Authorization"] = f"PVEAPIToken={user_or_token}={secret}"
    elif "=" in user_or_token:
        headers["Authorization"] = f"PVEAPIToken={user_or_token}"
    elif secret.startswith("PVEAPIToken="):
        headers["Authorization"] = secret

    with httpx.Client(verify=verify_tls, timeout=timeout_sec) as client:
        if "Authorization" not in headers and user_or_token and secret:
            login_resp = client.post(
                f"{base_url}/api2/json/access/ticket",
                data={"username": user_or_token, "password": secret},
            )
            login_resp.raise_for_status()
            ticket_data = (login_resp.json().get("data") or {})
            ticket = ticket_data.get("ticket")
            if ticket:
                client.cookies.set("PVEAuthCookie", str(ticket))

        res_resp = client.get(f"{base_url}/api2/json/cluster/resources", headers=headers)
        res_resp.raise_for_status()
        items = list((res_resp.json() or {}).get("data") or [])

    matched_hv = _match_connector_asset(db, conn)
    _by_ip, by_name = _build_cmdb_lookup_maps(db)

    nodes_summary: List[str] = []
    containers: List[Dict[str, Any]] = []
    deps: List[Dict[str, Any]] = []
    running_count = 0

    for item in items:
        if not isinstance(item, dict):
            continue
        rtype = str(item.get("type") or "").lower()
        name = str(item.get("name") or item.get("node") or "").strip()
        status = str(item.get("status") or "unknown").lower()
        if rtype == "node":
            nodes_summary.append(f"node:{name} ({status})")
        elif rtype in {"qemu", "lxc"}:
            if status == "running":
                running_count += 1
            vmid = item.get("vmid")
            node_name = str(item.get("node") or "")
            containers.append(
                {
                    "id": str(vmid or name),
                    "name": name or f"{rtype}-{vmid}",
                    "image": f"proxmox:{rtype}@{node_name}",
                    "status": status,
                    "ports": "",
                }
            )
            guest_asset = by_name.get(name.lower()) or by_name.get(name.lower().split(".")[0])
            if matched_hv and guest_asset and int(guest_asset.id) != int(matched_hv.id):
                deps.append(
                    {
                        "link_type": "hypervisor_vm",
                        "source_asset_id": matched_hv.id,
                        "source_code": matched_hv.code,
                        "source_interface": node_name or "pve",
                        "target_asset_id": guest_asset.id,
                        "target_code": guest_asset.code,
                        "target_interface": f"{rtype}/{vmid}",
                        "protocol_label": f"Proxmox {rtype.upper()} ({status})",
                    }
                )

    run_code = f"RO-PVE-{secrets.token_hex(3).upper()}"
    snap = AiPassiveDiscoverySnapshot(
        run_code=run_code,
        collector_type="proxmox_ve_ro",
        target_host=host,
        asset_id=matched_hv.id if matched_hv else None,
        status="completed",
        hostname_detected=conn.name[:180],
        os_or_sysdescr=f"Proxmox VE Cluster ({len(nodes_summary)} nodos, {len(containers)} VMs/LXC, {running_count} activos)",
        running_services=nodes_summary[:40],
        containers=containers[:120],
        inferred_dependencies=deps[:100],
        collected_by="connector:proxmox_ve",
    )
    db.add(snap)
    conn.last_sync_status = "ok"
    conn.last_sync_at = utcnow()
    conn.discovered_items_count = len(containers)
    conn.last_sync_summary = (
        f"Proxmox VE sincronizado ({run_code}): {len(containers)} cargas QEMU/LXC "
        f"({running_count} en ejecución), {len(deps)} enlaces CMDB inferidos."
    )
    return {
        "discovered": len(containers),
        "dependencies": len(deps),
        "snapshot": serialize_passive_snapshot(snap),
    }


def sync_docker_engine_connector(
    db: Session,
    conn: InfraConnector,
    timeout_sec: float = 5.0,
) -> Dict[str, Any]:
    """Sincroniza contenedores y puertos publicados desde Docker Engine / Portainer HTTP API RO."""
    host = (conn.endpoint_host or "").strip()
    port = int(conn.endpoint_port or 2375)
    scheme = "https" if port in {2376, 443, 9443} or bool((conn.extra_settings or {}).get("use_tls")) else "http"
    verify_tls = bool((conn.extra_settings or {}).get("verify_tls", False))
    headers: Dict[str, str] = {"Accept": "application/json"}
    if (conn.auth_secret or "").strip():
        headers["Authorization"] = f"Bearer {conn.auth_secret.strip()}"

    with httpx.Client(verify=verify_tls, timeout=timeout_sec) as client:
        resp = client.get(f"{scheme}://{host}:{port}/containers/json?all=1", headers=headers)
        resp.raise_for_status()
        raw_containers = list(resp.json() or [])

    matched_host = _match_connector_asset(db, conn)
    containers: List[Dict[str, Any]] = []
    listening_ports: List[Dict[str, Any]] = []
    seen_ports: set = set()

    for c in raw_containers:
        if not isinstance(c, dict):
            continue
        names = c.get("Names") or []
        cname = str(names[0] if names else c.get("Id", "")[:12]).lstrip("/")
        image = str(c.get("Image") or "")
        state = str(c.get("State") or c.get("Status") or "running")
        port_strs: List[str] = []
        for p in c.get("Ports") or []:
            if not isinstance(p, dict):
                continue
            pub = p.get("PublicPort")
            priv = p.get("PrivatePort")
            proto = str(p.get("Type") or "tcp")
            if pub:
                port_strs.append(f"{pub}->{priv}/{proto}")
                if int(pub) not in seen_ports:
                    seen_ports.add(int(pub))
                    listening_ports.append(
                        {"port": int(pub), "proto": proto, "process": f"docker:{cname}", "banner": image[:80]}
                    )
        containers.append(
            {
                "id": str(c.get("Id") or "")[:12],
                "name": cname,
                "image": image,
                "status": state,
                "ports": ", ".join(port_strs[:6]),
            }
        )

    run_code = f"RO-DOCKER-{secrets.token_hex(3).upper()}"
    snap = AiPassiveDiscoverySnapshot(
        run_code=run_code,
        collector_type="docker_engine_ro",
        target_host=host,
        asset_id=matched_host.id if matched_host else None,
        status="completed",
        hostname_detected=conn.name[:180],
        os_or_sysdescr=f"Docker Engine RO ({len(containers)} contenedores, {len(listening_ports)} puertos publicados)",
        listening_ports=listening_ports[:120],
        containers=containers[:150],
        collected_by="connector:docker_engine",
    )
    db.add(snap)
    conn.last_sync_status = "ok"
    conn.last_sync_at = utcnow()
    conn.discovered_items_count = len(containers)
    conn.last_sync_summary = (
        f"Docker Engine sincronizado ({run_code}): {len(containers)} contenedores, "
        f"{len(listening_ports)} puertos públicos."
    )
    return {
        "discovered": len(containers),
        "ports": len(listening_ports),
        "snapshot": serialize_passive_snapshot(snap),
    }


def sync_unifi_controller_connector(
    db: Session,
    conn: InfraConnector,
    timeout_sec: float = 6.0,
) -> Dict[str, Any]:
    """Sincroniza switches, APs, velocidades de puerto y clientes desde UniFi Controller RO."""
    host = (conn.endpoint_host or "").strip()
    port = int(conn.endpoint_port or 8443)
    site = str((conn.extra_settings or {}).get("site") or "default").strip() or "default"
    verify_tls = bool((conn.extra_settings or {}).get("verify_tls", False))
    base_url = f"https://{host}:{port}"

    username = (conn.auth_username_or_community or "").strip()
    secret = (conn.auth_secret or "").strip()

    with httpx.Client(verify=verify_tls, timeout=timeout_sec) as client:
        headers: Dict[str, str] = {"Accept": "application/json"}
        if secret and not username:
            # Modo UniFi Integration API v1 / API Key
            headers["X-API-KEY"] = secret
        elif username and secret:
            login_resp = client.post(
                f"{base_url}/api/login",
                json={"username": username, "password": secret},
            )
            login_resp.raise_for_status()

        dev_resp = client.get(f"{base_url}/api/s/{site}/stat/device", headers=headers)
        dev_resp.raise_for_status()
        devices = list((dev_resp.json() or {}).get("data") or [])

        sta_rows: List[Dict[str, Any]] = []
        try:
            sta_resp = client.get(f"{base_url}/api/s/{site}/stat/sta", headers=headers)
            if sta_resp.status_code == 200:
                sta_rows = list((sta_resp.json() or {}).get("data") or [])
        except Exception:
            sta_rows = []

    matched_ctrl = _match_connector_asset(db, conn)
    by_ip, by_name = _build_cmdb_lookup_maps(db)
    by_mac = _build_cmdb_mac_lookup(db)

    interfaces_list: List[Dict[str, Any]] = []
    fdb_entries: List[Dict[str, Any]] = []
    deps: List[Dict[str, Any]] = []
    dev_by_mac: Dict[str, Dict[str, Any]] = {}

    for d in devices:
        if not isinstance(d, dict):
            continue
        d_mac = _normalize_mac_value(d.get("mac"))
        d_ip = str(d.get("ip") or "").strip()
        d_name = str(d.get("name") or d.get("hostname") or d_mac or "UniFi").strip()
        d_asset = (by_mac.get(d_mac) if d_mac else None) or (by_ip.get(d_ip) if d_ip else None) or by_name.get(d_name.lower())
        if d_mac:
            dev_by_mac[d_mac] = {"asset": d_asset, "name": d_name, "ip": d_ip}

        for p in d.get("port_table") or []:
            if not isinstance(p, dict):
                continue
            p_idx = int(p.get("port_idx") or 0)
            if_name = str(p.get("name") or f"Port {p_idx}")
            speed = int(p.get("speed") or 1000)
            up = bool(p.get("up", False))
            interfaces_list.append(
                {
                    "if_index": p_idx,
                    "if_name": f"{d_name}:{if_name}",
                    "if_alias": str(d.get("model") or "UniFi"),
                    "admin_status": "up" if p.get("enable", True) else "down",
                    "oper_status": "up" if up else "down",
                    "speed_mbps": speed,
                    "mac_address": d_mac,
                    "lldp_neighbor_sysname": "",
                    "lldp_neighbor_port": "",
                    "lldp_neighbor_ip": "",
                    "lldp_neighbor_asset_id": None,
                    "lldp_neighbor_asset_code": "",
                }
            )

        uplink = d.get("uplink") or {}
        if isinstance(uplink, dict) and uplink.get("uplink_mac"):
            up_mac = _normalize_mac_value(uplink.get("uplink_mac"))
            up_asset = by_mac.get(up_mac) if up_mac else None
            if up_asset and d_asset and int(up_asset.id) != int(d_asset.id):
                deps.append(
                    {
                        "link_type": "lldp_trunk",
                        "source_asset_id": up_asset.id,
                        "source_code": up_asset.code,
                        "source_interface": f"port {uplink.get('uplink_remote_port', '?')}",
                        "target_asset_id": d_asset.id,
                        "target_code": d_asset.code,
                        "target_interface": "uplink",
                        "protocol_label": f"UniFi Uplink ({uplink.get('speed', 1000)}M)",
                    }
                )

    for sta in sta_rows:
        if not isinstance(sta, dict):
            continue
        s_mac = _normalize_mac_value(sta.get("mac"))
        s_ip = str(sta.get("ip") or "").strip()
        sw_mac = _normalize_mac_value(sta.get("sw_mac") or sta.get("ap_mac"))
        sw_port = sta.get("sw_port") or 1
        sw_meta = dev_by_mac.get(sw_mac, {})
        sw_asset = sw_meta.get("asset") or matched_ctrl
        sta_asset = (by_mac.get(s_mac) if s_mac else None) or (by_ip.get(s_ip) if s_ip else None)
        fdb_entries.append(
            {
                "mac": s_mac,
                "bridge_port": int(sw_port) if str(sw_port).isdigit() else 1,
                "if_index": int(sw_port) if str(sw_port).isdigit() else 1,
                "if_name": f"{sw_meta.get('name', 'UniFi')}:p{sw_port}",
                "ip": s_ip,
                "asset_id": sta_asset.id if sta_asset else None,
                "asset_code": sta_asset.code if sta_asset else "",
            }
        )
        if sw_asset and sta_asset and int(sw_asset.id) != int(sta_asset.id):
            deps.append(
                {
                    "link_type": "fdb_access_port",
                    "source_asset_id": sw_asset.id,
                    "source_code": sw_asset.code,
                    "source_interface": f"Port {sw_port}",
                    "target_asset_id": sta_asset.id,
                    "target_code": sta_asset.code,
                    "target_interface": s_mac,
                    "protocol_label": f"UniFi FDB (p.{sw_port})",
                }
            )

    run_code = f"RO-UNIFI-{secrets.token_hex(3).upper()}"
    snap = AiPassiveDiscoverySnapshot(
        run_code=run_code,
        collector_type="unifi_ro",
        target_host=host,
        asset_id=matched_ctrl.id if matched_ctrl else None,
        status="completed",
        hostname_detected=conn.name[:180],
        os_or_sysdescr=f"UniFi Controller (site '{site}': {len(devices)} dispositivos, {len(sta_rows)} estaciones)",
        snmp_interfaces=interfaces_list[:200],
        snmp_arp_fdb={"arp_entries": [], "fdb_entries": fdb_entries[:250], "tcp_listening_ports": []},
        inferred_dependencies=deps[:150],
        collected_by="connector:unifi_controller",
    )
    db.add(snap)
    conn.last_sync_status = "ok"
    conn.last_sync_at = utcnow()
    conn.discovered_items_count = len(devices) + len(sta_rows)
    conn.last_sync_summary = (
        f"UniFi sincronizado ({run_code}): {len(devices)} equipos de red, "
        f"{len(sta_rows)} estaciones, {len(deps)} enlaces inferidos."
    )
    return {
        "discovered": len(devices) + len(sta_rows),
        "dependencies": len(deps),
        "snapshot": serialize_passive_snapshot(snap),
    }
