"""
Motor Topológico v2 de Esquemas Visuales de Red según Análisis IA (`AiNetworkSchema`),
Auditoría FinOps / Capacidad con Prometheus TSDB y Publicación `Human-in-the-Loop`
hacia `4. Red & Host (Stacks Tecnológicos 2D)`.

Mejoras clave de ingeniería topológica (v2):
1. **Fusión canónica 1:1 (`RackDevice` ⇄ `CmdbAsset`)**: elimina duplicidades cuando un equipo
   de rack (`SW48-CORE-01`) tiene además ficha sincronizada en CMDB (`RK-DEMO-01-SW48-CORE-01`)
   o múltiples entradas descubiertas sobre el mismo `rack_device_id`.
2. **Exclusión de elementos no-red**: filtra tomas eléctricas (`TOMA-A/B`, `schuko`), pasivos
   y cajas auxiliares (`PLANTA-DC`, `FIBRA-EXT-*`), así como acometidas `power_ac`.
3. **Jerarquía Norte -> Sur real en 5 niveles de red**:
   `1. Perímetro, Gateways & Subredes L3` -> `2. Core / Distribución` ->
   `3. Switching de Acceso (agrupado por Rack)` -> `4. Servidores, VMs & BBDD` ->
   `5. Endpoints de Planta, Wi-Fi & Equipos IP`.
4. **Agregación de enlaces paralelos (LACP / Dual-Homed)** y **enrutamiento automático L3 por CIDR**
   (`ipaddress.ip_network`) para que ningún host ni subred quede huérfano en el plano.
"""

from __future__ import annotations

import ipaddress
import json
import math
import os
import random
import re
import secrets
from typing import Any, Dict, List, Optional, Set, Tuple

import httpx
from sqlalchemy.orm import Session, joinedload

from ..models import (
    AiPassiveDiscoverySnapshot,
    CmdbAsset,
    CmdbSubnet,
    Connection,
    Location,
    LogicalTopologyLink,
    MonitoredServiceCheck,
    Port,
    Rack,
    RackDevice,
    SwitchSnmpPort,
    TechStackDiagram,
    TechStackEdge,
    TechStackNode,
    TopologyOverride,
)
from .ai_agent_service import (
    ALLOWED_SCOPES,
    build_federated_readonly_snapshot,
    get_or_create_ai_settings,
    invoke_llm_async,
    sanitize_context_payload,
)
from .passive_discovery_service import reconcile_global_fdb_topology
from .service_catalog import has_ot_protocols, identify_services_from_ports
from ..time_utils import utcnow

PROMETHEUS_INTERNAL_URL = (
    os.getenv("PROMETHEUS_URL", "http://rackdoc-prometheus:9090") or "http://rackdoc-prometheus:9090"
).rstrip("/")

# Categorías y códigos sintéticos del editor de Rack que NO son nodos L2/L3 de topología IP
NON_NETWORK_CATEGORIES = frozenset({
    "cable_manager",
    "patch_panel",
    "patchbox",
    "rack_tray",
    "pdu",
    "schuko",
    "external_power_feed",
})
SYNTHETIC_RACK_CODES = ("PLANTA-DC", "FIBRA-EXT", "TOMA-A", "TOMA-B")


def is_auxiliary_rack_item(code: str, category: str) -> bool:
    cu = (code or "").upper().strip()
    cat = (category or "").lower().strip()
    if cat in NON_NETWORK_CATEGORIES:
        return True
    return any(cu == p or cu.startswith(p + "-") or cu.endswith("-" + p) for p in SYNTHETIC_RACK_CODES)


# ==============================================================================
# 1. TELEMETRÍA FINOPS Y CAPACIDAD DESDE PROMETHEUS (100% SOLO-LECTURA)
# ==============================================================================


def _query_prom_metric_by_code(client: httpx.Client, metric_name: str) -> Dict[str, float]:
    out: Dict[str, float] = {}
    try:
        resp = client.get(
            f"{PROMETHEUS_INTERNAL_URL}/api/v1/query",
            params={"query": metric_name},
        )
        if resp.status_code != 200:
            return out
        results = ((resp.json().get("data") or {}).get("result") or [])
        for row in results:
            labels = row.get("metric") or {}
            code = str(labels.get("code") or labels.get("host_code") or labels.get("instance") or "").strip()
            val_pair = row.get("value") or []
            if code and len(val_pair) >= 2:
                try:
                    out[code] = round(float(val_pair[1]), 1)
                except (TypeError, ValueError):
                    pass
    except Exception:
        pass
    return out


def collect_finops_telemetry_and_findings(db: Session) -> Tuple[Dict[str, Dict[str, float]], List[Dict[str, Any]]]:
    telemetry_by_code: Dict[str, Dict[str, float]] = {}

    checks = db.query(MonitoredServiceCheck).all()
    assets = db.query(CmdbAsset).filter(CmdbAsset.lifecycle_status != "decommissioned").all()
    asset_by_id = {a.id: a for a in assets}

    for chk in checks:
        a_obj = asset_by_id.get(chk.asset_id)
        if not a_obj or not isinstance(chk.metrics_snapshot, dict):
            continue
        ms = chk.metrics_snapshot
        entry = telemetry_by_code.setdefault(a_obj.code, {})
        for k_src, k_dst in (
            ("cpu_percent", "cpu_pct"),
            ("cpu_usage_percent", "cpu_pct"),
            ("ram_percent", "ram_pct"),
            ("memory_usage_percent", "ram_pct"),
            ("disk_percent", "disk_pct"),
            ("disk_usage_percent", "disk_pct"),
        ):
            if ms.get(k_src) is not None:
                try:
                    entry[k_dst] = round(float(ms[k_src]), 1)
                except (TypeError, ValueError):
                    pass

    try:
        with httpx.Client(timeout=2.2) as client:
            cpu_map = _query_prom_metric_by_code(client, "rackdoc_host_cpu_usage_percent")
            ram_map = _query_prom_metric_by_code(client, "rackdoc_host_ram_usage_percent")
            disk_map = _query_prom_metric_by_code(client, "rackdoc_host_disk_usage_percent")
            for c, val in cpu_map.items():
                telemetry_by_code.setdefault(c, {})["cpu_pct"] = val
            for c, val in ram_map.items():
                telemetry_by_code.setdefault(c, {})["ram_pct"] = val
            for c, val in disk_map.items():
                telemetry_by_code.setdefault(c, {})["disk_pct"] = val
    except Exception:
        pass

    finops_findings: List[Dict[str, Any]] = []
    for a in assets:
        tel = telemetry_by_code.get(a.code)
        if not tel:
            continue
        cpu = tel.get("cpu_pct")
        ram = tel.get("ram_pct")
        disk = tel.get("disk_pct")

        if (cpu is not None and cpu >= 85.0) or (ram is not None and ram >= 88.0) or (disk is not None and disk >= 85.0):
            finops_findings.append(
                {
                    "severity": "high",
                    "category": "Capacidad / Saturación",
                    "target_code": a.code,
                    "title": f"Riesgo de saturación en '{a.code}' (CPU {cpu or 0}% · RAM {ram or 0}% · Disco {disk or 0}%)",
                    "detail": (
                        f"El activo '{a.name}' presenta consumo elevado frente a su dotación CMDB "
                        f"({a.cpu_cores} vCPU, {a.ram_gb} GB RAM, {a.storage_gb} GB Disco)."
                    ),
                }
            )
        elif (
            (a.cpu_cores >= 8 or a.ram_gb >= 32.0)
            and cpu is not None
            and ram is not None
            and cpu <= 10.0
            and ram <= 18.0
        ):
            finops_findings.append(
                {
                    "severity": "info",
                    "category": "FinOps / Sobredimensionamiento",
                    "target_code": a.code,
                    "title": f"Activo '{a.code}' sobredimensionado ({a.cpu_cores} vCPU / {a.ram_gb} GB RAM con uso < 10%)",
                    "detail": (
                        f"Uso medido: CPU {cpu}%, RAM {ram}%. Candidato a ajuste de recursos (right-sizing) "
                        "en mantenimiento programado."
                    ),
                }
            )

    return telemetry_by_code, finops_findings


# ==============================================================================
# 2. GENERADOR DE ESQUEMA TOPOLÓGICO 2D (FUSIÓN 1:1 + 5 NIVELES NORTE-SUR)
# ==============================================================================

LAYER_DEFINITIONS: List[Tuple[str, str, str, str]] = [
    (
        "wan_perimetro",
        "NIVEL 1 • PERÍMETRO, ROUTERS / GATEWAYS Y SEGMENTOS DE SUBRED L3 (IPAM)",
        "Enrutamiento principal, cortafuegos y pasarelas VLAN",
        "#DC2626",
    ),
    (
        "core_distribution",
        "NIVEL 2 • CONMUTACIÓN CORE / AGREGACIÓN ALTA DISPONIBILIDAD (LACP / FIBRA)",
        "Switches troncales de distribución entre bastidores",
        "#0284C7",
    ),
    (
        "access_switching",
        "NIVEL 3 • CONMUTACIÓN DE ACCESO POR BASTIDOR RACK (ToR / ACCESO)",
        "Switches de acceso ordenados por Rack físico",
        "#2563EB",
    ),
    (
        "compute_and_services",
        "NIVEL 4 • SERVIDORES, HIPERVISORES, MÁQUINAS VIRTUALES, APPS Y DATOS",
        "Cómputo físico/virtual, contenedores, bases de datos y SAI gestionado",
        "#7C3AED",
    ),
    (
        "endpoints_and_iot",
        "NIVEL 5 • DISPOSITIVOS DE PLANTA, APs WI-FI, IMPRESORAS Y HOSTS DESCUBIERTOS",
        "Equipos finales e IPs activas en subredes de usuario/planta",
        "#0D9488",
    ),
]


def _classify_canonical_layer(
    code: str,
    name: str,
    asset_class: str,
    rack_category: str,
    ips: List[str],
    gateway_ips: Set[str],
    switch_peer_degree: int,
    listening_ports: List[int],
) -> str:
    text = f"{code} {name}".lower()
    aclass = (asset_class or "").lower()
    rcat = (rack_category or "").lower()

    # SAIs / UPS nunca son Firewalls aunque su código empiece por FIR*
    if rcat == "ups" or any(w in text for w in ("sai", "ups ", "ups/", "apc ")):
        return "compute_and_services"

    # Nivel 1: Routers, Gateways reales de subred, Firewalls y VIPs
    if (
        rcat in ("router", "firewall", "gateway")
        or aclass == "cluster_vip"
        or any(ip in gateway_ips for ip in ips)
        or any(w in text for w in ("mikrotik", "router", "ccr", "forti", "paloalto", "pfsense", "wan", "haproxy"))
    ):
        return "wan_perimetro"

    # Nivel 2 vs Nivel 3: Switches Core/Agregación frente a Switches de Acceso
    is_switch = (
        rcat == "switch"
        or any(w in text for w in ("switch", "sw48", "sw24", "catalyst", "nexus", "aruba"))
    )
    if is_switch:
        is_explicit_access = any(w in text for w in ("acc", "acceso", "tor"))
        if not is_explicit_access and (
            any(w in text for w in ("core", "agreg", "dist", "spine"))
            or switch_peer_degree >= 6
        ):
            return "core_distribution"
        return "access_switching"

    # Nivel 5: Dispositivos finales de planta, APs, impresoras o nodos autodescubiertos DISC-*
    is_auto_disc = code.upper().startswith("DISC-")
    if (
        aclass in ("floor_endpoint", "other_machine")
        or any(
            w in text
            for w in (
                "printer",
                "impresora",
                "iphone",
                "android",
                "pixel",
                "samsung",
                "ipad",
                "tab-",
                "google-home",
                "u6-",
                "unifi",
                "desktop",
                "macbook",
                "mcbook",
                "equipo detectado",
            )
        )
        or (is_auto_disc and aclass == "virtual_machine" and not listening_ports)
    ):
        return "endpoints_and_iot"

    return "compute_and_services"


def _infer_device_kind(
    code: str,
    name: str,
    asset_class: str,
    rack_category: str,
    layer_key: str,
    ips: List[str],
    gateway_ips: Set[str],
    listening_ports: List[int],
) -> str:
    """Determina un tipo visual fino para icono y color en topología 2D."""
    text = f"{code} {name}".lower()
    aclass = (asset_class or "").lower()
    rcat = (rack_category or "").lower()

    if rcat == "ups" or any(w in text for w in ("sai", "ups ", "ups/", "apc ")):
        return "ups"
    if layer_key == "core_distribution":
        return "switch_core"
    if layer_key == "access_switching" or rcat == "switch":
        return "switch_access"

    if layer_key == "endpoints_and_iot" or aclass in ("floor_endpoint", "other_machine"):
        if any(w in text for w in ("printer", "impresora", "hp ", "epson", "canon")) or any(
            p in listening_ports for p in (9100, 515)
        ):
            return "printer"
        if any(w in text for w in ("u6-", "unifi", "wifi", "ap ", "wireless", "aruba-ap")):
            return "wifi"
        if any(w in text for w in ("iphone", "android", "pixel", "samsung", "ipad", "tab-", "mobile")):
            return "mobile"
        if any(w in text for w in ("desktop", "macbook", "mcbook", "laptop", "workstation", "pc-")):
            return "pc"
        if any(w in text for w in ("synology", "nas", "diskstation", "server", "proxmox", "esxi")):
            return "server"
        return "pc" if (ips or code.upper().startswith("DISC-")) else "unknown"

    if rcat == "router" or any(ip in gateway_ips for ip in ips) or any(
        w in text for w in ("mikrotik", "router", "ccr", "vyos")
    ):
        return "router"
    if rcat == "firewall" or aclass == "cluster_vip" or any(
        w in text for w in ("forti", "paloalto", "pfsense", "firewall", "waf", "haproxy")
    ):
        return "firewall"
    if any(w in text for w in ("postgres", "mysql", "mariadb", "redis", "mongo", "oracle", "db")) or any(
        p in listening_ports for p in (5432, 3306, 6379, 27017, 1521)
    ):
        return "database"
    if aclass in ("virtual_machine", "container"):
        return "vm"
    if rcat in ("server", "storage_san", "storage_nas") or aclass in ("physical_server", "hypervisor"):
        return "server"
    if layer_key == "wan_perimetro":
        return "router"
    if layer_key == "compute_and_services":
        return "server"
    return "unknown"


def _match_subnet_meta(
    ips: List[str],
    all_parsed_subnets: List[Tuple[CmdbSubnet, ipaddress.IPv4Network]],
) -> Tuple[Optional[int], str, str]:
    """Devuelve `(subnet_id, cidr, name)` para la primera IP coincidente en IPAM."""
    for ip_s in ips:
        for sub, net_obj in all_parsed_subnets:
            if _ip_in_net(ip_s, net_obj):
                return sub.id, sub.cidr, sub.name
    return None, "", ""


def _compute_hierarchical_layout(
    raw_nodes_by_layer: Dict[str, List[Dict[str, Any]]],
    edges_out: List[Dict[str, Any]],
    spacing: float = 150.0,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], float, float]:
    """
    Layout jerárquico Sugiyama ligero con:
    - 4 pasadas de ordenación por baricentro (top-down y bottom-up)
    - Filas amplias (hasta 10 nodos) para evitar apilar demasiadas subfilas
    - Centrado de padres sobre el baricentro X de sus hijos conectados + resolución de colisiones
    """
    node_w = 232.0
    node_h = 84.0
    gap_x = max(18.0, min(68.0, spacing * 0.22))
    gap_y = max(24.0, min(72.0, spacing * 0.24))
    layer_gap = max(46.0, min(98.0, spacing * 0.40))
    margin_x = 32.0
    max_cols = 10

    active_layers: List[Tuple[str, str, str, str]] = [
        ld for ld in LAYER_DEFINITIONS if raw_nodes_by_layer.get(ld[0])
    ]
    if not active_layers:
        return [], [], 1400.0, 780.0

    # Matriz de adyacencia no dirigida entre nodos visibles
    adj: Dict[str, List[str]] = {}
    for e in edges_out:
        s_id = str(e["source_id"])
        t_id = str(e["target_id"])
        if s_id == t_id:
            continue
        adj.setdefault(s_id, []).append(t_id)
        adj.setdefault(t_id, []).append(s_id)

    layer_of: Dict[str, int] = {}
    ordered_by_layer: List[List[Dict[str, Any]]] = []
    for l_idx, (lkey, _t, _s, _c) in enumerate(active_layers):
        items = sorted(
            raw_nodes_by_layer[lkey],
            key=lambda x: str(x.get("sort_group") or x["code"]),
        )
        ordered_by_layer.append(items)
        for item in items:
            layer_of[str(item["id"])] = l_idx

    # Índice normalizado [0..1] por nodo para cálculo de baricentro
    pos_norm: Dict[str, float] = {}

    def _refresh_norms() -> None:
        for items in ordered_by_layer:
            cnt = max(1, len(items))
            for i, item in enumerate(items):
                pos_norm[str(item["id"])] = (i + 0.5) / cnt

    _refresh_norms()

    # 4 pasadas de baricentro (top-down y bottom-up)
    for _pass in range(2):
        # Top-down
        for l_idx in range(1, len(ordered_by_layer)):
            items = ordered_by_layer[l_idx]
            def _bary_up(it: Dict[str, Any], cur_layer: int = l_idx) -> Tuple[float, str]:
                nid = str(it["id"])
                nbrs = [pos_norm[nb] for nb in adj.get(nid, ()) if layer_of.get(nb, -1) < cur_layer and nb in pos_norm]
                val = (sum(nbrs) / len(nbrs)) if nbrs else pos_norm.get(nid, 0.5)
                return (round(val, 6), str(it.get("sort_group") or it["code"]))
            ordered_by_layer[l_idx] = sorted(items, key=_bary_up)
            _refresh_norms()

        # Bottom-up
        for l_idx in range(len(ordered_by_layer) - 2, -1, -1):
            items = ordered_by_layer[l_idx]
            def _bary_down(it: Dict[str, Any], cur_layer: int = l_idx) -> Tuple[float, str]:
                nid = str(it["id"])
                nbrs = [pos_norm[nb] for nb in adj.get(nid, ()) if layer_of.get(nb, -1) > cur_layer and nb in pos_norm]
                val = (sum(nbrs) / len(nbrs)) if nbrs else pos_norm.get(nid, 0.5)
                return (round(val, 6), str(it.get("sort_group") or it["code"]))
            ordered_by_layer[l_idx] = sorted(items, key=_bary_down)
            _refresh_norms()

    max_row_nodes = max(min(len(items), max_cols) for items in ordered_by_layer)
    canvas_width = max(
        1400.0,
        margin_x * 2 + max_row_nodes * node_w + max(0, max_row_nodes - 1) * gap_x + 48.0,
    )
    zone_width = canvas_width - margin_x * 2

    zones_out: List[Dict[str, Any]] = []
    node_coords: Dict[str, Tuple[float, float]] = {}
    row_buckets_by_layer: List[List[List[Dict[str, Any]]]] = []
    cursor_y = 26.0

    for l_idx, (layer_key, layer_title, layer_sub, layer_hex) in enumerate(active_layers):
        items = ordered_by_layer[l_idx]
        rows_count = max(1, (len(items) + max_cols - 1) // max_cols)
        zone_h = 54.0 + rows_count * node_h + (rows_count - 1) * gap_y + 24.0

        zones_out.append(
            {
                "id": layer_key,
                "title": layer_title,
                "subtitle": f"{layer_sub} ({len(items)} nodos)",
                "x": margin_x,
                "y": cursor_y,
                "width": zone_width,
                "height": zone_h,
                "color_hex": layer_hex,
            }
        )

        layer_rows: List[List[Dict[str, Any]]] = []
        for r_idx in range(rows_count):
            row_items = items[r_idx * max_cols : (r_idx + 1) * max_cols]
            layer_rows.append(row_items)
            row_w = len(row_items) * node_w + max(0, len(row_items) - 1) * gap_x
            start_x = margin_x + (zone_width - row_w) / 2.0
            ny = round(cursor_y + 48.0 + r_idx * (node_h + gap_y), 1)
            for c_idx, item in enumerate(row_items):
                nx = round(start_x + c_idx * (node_w + gap_x), 1)
                node_coords[str(item["id"])] = (nx, ny)
        row_buckets_by_layer.append(layer_rows)
        cursor_y += zone_h + layer_gap

    # Centrado de padres sobre el baricentro X de sus hijos conectados (parent_centralization)
    min_x_bound = margin_x + 12.0
    max_x_bound = margin_x + zone_width - node_w - 12.0
    for _ref in range(2):
        for l_idx in range(len(active_layers) - 2, -1, -1):
            for row_items in row_buckets_by_layer[l_idx]:
                if len(row_items) <= 1:
                    if len(row_items) == 1:
                        nid = str(row_items[0]["id"])
                        child_xs = [
                            node_coords[nb][0]
                            for nb in adj.get(nid, ())
                            if layer_of.get(nb, -1) > l_idx and nb in node_coords
                        ]
                        if child_xs:
                            cx = sum(child_xs) / len(child_xs)
                            nx = max(min_x_bound, min(max_x_bound, cx))
                            node_coords[nid] = (round(nx, 1), node_coords[nid][1])
                    continue

                desired: List[Tuple[Dict[str, Any], float]] = []
                for item in row_items:
                    nid = str(item["id"])
                    child_xs = [
                        node_coords[nb][0]
                        for nb in adj.get(nid, ())
                        if layer_of.get(nb, -1) > l_idx and nb in node_coords
                    ]
                    target_x = (sum(child_xs) / len(child_xs)) if child_xs else node_coords[nid][0]
                    desired.append((item, max(min_x_bound, min(max_x_bound, target_x))))

                # Resolver colisiones izquierda->derecha y luego derecha->izquierda manteniendo el orden
                xs = [d[1] for d in desired]
                step = node_w + gap_x
                for i in range(1, len(xs)):
                    if xs[i] < xs[i - 1] + step:
                        xs[i] = xs[i - 1] + step
                if xs[-1] > max_x_bound:
                    xs[-1] = max_x_bound
                    for i in range(len(xs) - 2, -1, -1):
                        if xs[i] > xs[i + 1] - step:
                            xs[i] = xs[i + 1] - step
                for i, (item, _) in enumerate(desired):
                    nid = str(item["id"])
                    clamped_x = max(min_x_bound, min(max_x_bound, xs[i]))
                    node_coords[nid] = (round(clamped_x, 1), node_coords[nid][1])

    nodes_out: List[Dict[str, Any]] = []
    for l_idx, (layer_key, _t, _s, _c) in enumerate(active_layers):
        for item in ordered_by_layer[l_idx]:
            nid = str(item["id"])
            nx, ny = node_coords[nid]
            clean_item = {k: v for k, v in item.items() if k != "sort_group"}
            nodes_out.append(
                {
                    **clean_item,
                    "layer_key": layer_key,
                    "x": nx,
                    "y": ny,
                    "width": node_w,
                    "height": node_h,
                }
            )

    canvas_height = max(780.0, cursor_y + 20.0)
    return zones_out, nodes_out, canvas_width, canvas_height


def _compute_grouped_layout(
    raw_nodes_by_layer: Dict[str, List[Dict[str, Any]]],
    edges_out: List[Dict[str, Any]],
    spacing: float = 150.0,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], float, float]:
    """Agrupa nodos por Rack físico y por Subred IPAM debajo de la banda Core/Perímetro."""
    node_w = 232.0
    node_h = 84.0
    gap_x = max(18.0, min(56.0, spacing * 0.20))
    gap_y = max(20.0, min(56.0, spacing * 0.20))
    margin_x = 32.0

    top_items: List[Tuple[str, Dict[str, Any]]] = []
    groups: Dict[str, List[Tuple[str, Dict[str, Any]]]] = {}
    group_meta: Dict[str, Tuple[str, str, str]] = {}

    for lkey, _t, _s, _c in LAYER_DEFINITIONS:
        for item in raw_nodes_by_layer.get(lkey, []):
            if lkey in ("wan_perimetro", "core_distribution"):
                top_items.append((lkey, item))
                continue
            cid_n = str(item.get("container_id") or "").strip()
            ctype_n = str(item.get("container_type") or "").strip()
            clbl_n = str(item.get("container_label") or "").strip()
            rk = str(item.get("rack_code") or "").strip()
            sub_lbl = str(item.get("subnet_label") or "").strip()
            sub_cidr = str(item.get("subnet_cidr") or "").strip()
            if cid_n and ctype_n in ("hypervisor", "stack", "subnet") and clbl_n:
                gkey = f"CNT_{cid_n}"
                col_map = {"hypervisor": "#4F46E5", "stack": "#7C3AED", "subnet": "#0D9488"}
                group_meta[gkey] = (clbl_n.upper(), f"Contenedor {ctype_n}", col_map.get(ctype_n, "#2563EB"))
            elif rk:
                gkey = f"RACK_{rk}"
                group_meta[gkey] = (f"BASTIDOR RACK {rk}", "Equipos físicos y cargas alojadas", "#2563EB")
            elif sub_lbl or sub_cidr:
                gkey = f"NET_{sub_cidr or sub_lbl}"
                group_meta[gkey] = (
                    f"SUBRED {sub_lbl or sub_cidr}",
                    sub_cidr or "Segmento L3 IPAM",
                    "#0D9488",
                )
            else:
                gkey = "LOGICAL_OTHER"
                group_meta[gkey] = ("NODOS LÓGICOS / SIN RACK", "Servicios y endpoints independientes", "#7C3AED")
            groups.setdefault(gkey, []).append((lkey, item))

    zones_out: List[Dict[str, Any]] = []
    nodes_out: List[Dict[str, Any]] = []
    cursor_y = 26.0

    # Calcular ancho total según columnas de grupos (2 nodos de ancho máximo por grupo)
    group_keys = sorted(groups.keys())
    col_groups = min(3, max(1, len(group_keys)))
    cols_per_group = 2
    group_w = 24.0 + cols_per_group * node_w + gap_x + 24.0
    group_gap_x = max(28.0, spacing * 0.24)
    total_groups_w = col_groups * group_w + max(0, col_groups - 1) * group_gap_x

    top_cols = max(1, min(8, len(top_items)))
    top_needed_w = top_cols * node_w + max(0, top_cols - 1) * gap_x + 48.0
    canvas_width = max(1400.0, margin_x * 2 + max(total_groups_w, top_needed_w))
    zone_width = canvas_width - margin_x * 2

    if top_items:
        top_rows = max(1, (len(top_items) + top_cols - 1) // top_cols)
        top_h = 54.0 + top_rows * node_h + max(0, top_rows - 1) * gap_y + 24.0
        zones_out.append(
            {
                "id": "top_backbone",
                "title": "TRONCAL PERÍMETRO, GATEWAYS Y CORE SWITCHING",
                "subtitle": f"Infraestructura central L3/L2 ({len(top_items)} nodos)",
                "x": margin_x,
                "y": cursor_y,
                "width": zone_width,
                "height": top_h,
                "color_hex": "#DC2626",
            }
        )
        for idx, (lkey, item) in enumerate(top_items):
            r_idx = idx // top_cols
            c_idx = idx % top_cols
            row_cnt = min(top_cols, len(top_items) - r_idx * top_cols)
            row_w = row_cnt * node_w + max(0, row_cnt - 1) * gap_x
            sx = margin_x + (zone_width - row_w) / 2.0
            nx = round(sx + c_idx * (node_w + gap_x), 1)
            ny = round(cursor_y + 48.0 + r_idx * (node_h + gap_y), 1)
            clean_item = {k: v for k, v in item.items() if k != "sort_group"}
            nodes_out.append({**clean_item, "layer_key": lkey, "x": nx, "y": ny, "width": node_w, "height": node_h})
        cursor_y += top_h + 44.0

    # Pintar grupos en rejilla de bandas de `col_groups` columnas
    for row_start in range(0, len(group_keys), col_groups):
        row_gkeys = group_keys[row_start : row_start + col_groups]
        max_rows_in_band = max(
            max(1, (len(groups[gk]) + cols_per_group - 1) // cols_per_group)
            for gk in row_gkeys
        )
        band_h = 54.0 + max_rows_in_band * node_h + max(0, max_rows_in_band - 1) * gap_y + 24.0
        band_total_w = len(row_gkeys) * group_w + max(0, len(row_gkeys) - 1) * group_gap_x
        band_start_x = margin_x + (zone_width - band_total_w) / 2.0

        for g_col, gk in enumerate(row_gkeys):
            gx = band_start_x + g_col * (group_w + group_gap_x)
            title, sub_txt, hex_col = group_meta[gk]
            g_items = groups[gk]
            zones_out.append(
                {
                    "id": gk,
                    "title": title,
                    "subtitle": f"{sub_txt} ({len(g_items)} nodos)",
                    "x": round(gx, 1),
                    "y": round(cursor_y, 1),
                    "width": round(group_w, 1),
                    "height": round(band_h, 1),
                    "color_hex": hex_col,
                }
            )
            for idx, (lkey, item) in enumerate(g_items):
                r_idx = idx // cols_per_group
                c_idx = idx % cols_per_group
                nx = round(gx + 20.0 + c_idx * (node_w + gap_x), 1)
                ny = round(cursor_y + 48.0 + r_idx * (node_h + gap_y), 1)
                clean_item = {k: v for k, v in item.items() if k != "sort_group"}
                nodes_out.append({**clean_item, "layer_key": lkey, "x": nx, "y": ny, "width": node_w, "height": node_h})
        cursor_y += band_h + 36.0

    canvas_height = max(780.0, cursor_y + 20.0)
    return zones_out, nodes_out, canvas_width, canvas_height


def _compute_force_layout(
    raw_nodes_by_layer: Dict[str, List[Dict[str, Any]]],
    edges_out: List[Dict[str, Any]],
    spacing: float = 150.0,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], float, float]:
    """Layout Force-Directed (Fruchterman-Reingold determinista) con anti-solapamiento."""
    node_w = 232.0
    node_h = 84.0
    flat_items: List[Tuple[str, Dict[str, Any]]] = []
    for lkey, _t, _s, _c in LAYER_DEFINITIONS:
        for item in raw_nodes_by_layer.get(lkey, []):
            flat_items.append((lkey, item))
    if not flat_items:
        return [], [], 1400.0, 780.0

    n_cnt = len(flat_items)
    canvas_w = max(1480.0, math.sqrt(n_cnt) * (node_w + max(70.0, spacing * 0.75)))
    canvas_h = max(920.0, math.sqrt(n_cnt) * (node_h + max(90.0, spacing * 0.85)))
    rng = random.Random(42)

    layer_y_frac = {
        "wan_perimetro": 0.14,
        "core_distribution": 0.30,
        "access_switching": 0.50,
        "compute_and_services": 0.70,
        "endpoints_and_iot": 0.86,
    }
    pos_x: Dict[str, float] = {}
    pos_y: Dict[str, float] = {}
    layer_of: Dict[str, str] = {}
    for idx, (lkey, item) in enumerate(flat_items):
        nid = str(item["id"])
        layer_of[nid] = lkey
        pos_x[nid] = canvas_w * (0.15 + 0.70 * rng.random())
        base_yf = layer_y_frac.get(lkey, 0.5)
        pos_y[nid] = canvas_h * max(0.08, min(0.92, base_yf + (rng.random() - 0.5) * 0.12))

    k_ideal = math.sqrt((canvas_w * canvas_h) / max(1, n_cnt)) * (spacing / 150.0)
    k_ideal = max(170.0, k_ideal)
    ids = [str(it["id"]) for _lk, it in flat_items]

    for it in range(120):
        disp_x = {nid: 0.0 for nid in ids}
        disp_y = {nid: 0.0 for nid in ids}
        temp = canvas_w * 0.08 * (1.0 - it / 125.0)

        # Repulsión entre pares
        for i in range(n_cnt):
            u = ids[i]
            for j in range(i + 1, n_cnt):
                v = ids[j]
                dx = pos_x[u] - pos_x[v]
                dy = pos_y[u] - pos_y[v]
                dist = math.hypot(dx, dy) or 0.01
                force = (k_ideal * k_ideal) / dist
                rx = (dx / dist) * force
                ry = (dy / dist) * force
                disp_x[u] += rx
                disp_y[u] += ry
                disp_x[v] -= rx
                disp_y[v] -= ry

        # Atracción por aristas
        for e in edges_out:
            u = str(e["source_id"])
            v = str(e["target_id"])
            if u not in pos_x or v not in pos_x or u == v:
                continue
            dx = pos_x[u] - pos_x[v]
            dy = pos_y[u] - pos_y[v]
            dist = math.hypot(dx, dy) or 0.01
            force = (dist * dist) / k_ideal
            ax = (dx / dist) * force
            ay = (dy / dist) * force
            disp_x[u] -= ax
            disp_y[u] -= ay
            disp_x[v] += ax
            disp_y[v] += ay

        # Gravedad suave hacia la banda natural + centro horizontal
        for nid in ids:
            disp_x[nid] += (canvas_w * 0.5 - pos_x[nid]) * 0.03
            target_y = canvas_h * layer_y_frac.get(layer_of[nid], 0.5)
            disp_y[nid] += (target_y - pos_y[nid]) * 0.05

        for nid in ids:
            dlen = math.hypot(disp_x[nid], disp_y[nid]) or 0.01
            step = min(dlen, temp)
            pos_x[nid] = max(node_w * 0.6, min(canvas_w - node_w * 0.6, pos_x[nid] + (disp_x[nid] / dlen) * step))
            pos_y[nid] = max(node_h * 0.8, min(canvas_h - node_h * 0.8, pos_y[nid] + (disp_y[nid] / dlen) * step))

    # Resolución final de solapamiento de tarjetas
    min_dx = node_w + max(20.0, spacing * 0.16)
    min_dy = node_h + max(20.0, spacing * 0.16)
    for _sep in range(25):
        moved = False
        for i in range(n_cnt):
            u = ids[i]
            for j in range(i + 1, n_cnt):
                v = ids[j]
                dx = pos_x[v] - pos_x[u]
                dy = pos_y[v] - pos_y[u]
                ox = min_dx - abs(dx)
                oy = min_dy - abs(dy)
                if ox > 0 and oy > 0:
                    moved = True
                    if ox < oy:
                        push = (ox / 2.0) * (1.0 if dx >= 0 else -1.0)
                        pos_x[u] -= push
                        pos_x[v] += push
                    else:
                        push = (oy / 2.0) * (1.0 if dy >= 0 else -1.0)
                        pos_y[u] -= push
                        pos_y[v] += push
        if not moved:
            break

    # Normalizar margen positivo
    min_px = min(pos_x[nid] - node_w / 2 for nid in ids)
    min_py = min(pos_y[nid] - node_h / 2 for nid in ids)
    shift_x = 48.0 - min_px
    shift_y = 64.0 - min_py

    nodes_out: List[Dict[str, Any]] = []
    max_x_end = 1400.0
    max_y_end = 780.0
    for lkey, item in flat_items:
        nid = str(item["id"])
        nx = round(pos_x[nid] - node_w / 2 + shift_x, 1)
        ny = round(pos_y[nid] - node_h / 2 + shift_y, 1)
        max_x_end = max(max_x_end, nx + node_w + 48.0)
        max_y_end = max(max_y_end, ny + node_h + 48.0)
        clean_item = {k: v for k, v in item.items() if k != "sort_group"}
        nodes_out.append({**clean_item, "layer_key": lkey, "x": nx, "y": ny, "width": node_w, "height": node_h})

    zones_out = [
        {
            "id": "force_cluster_zone",
            "title": "TOPOLOGÍA FORCE-DIRECTED (AGRUPACIÓN NATURAL POR ENLACES)",
            "subtitle": f"{len(nodes_out)} nodos organizados por conectividad física y lógica",
            "x": 24.0,
            "y": 20.0,
            "width": round(max_x_end - 48.0, 1),
            "height": round(max_y_end - 40.0, 1),
            "color_hex": "#6366F1",
        }
    ]
    return zones_out, nodes_out, round(max_x_end, 1), round(max_y_end, 1)


VALID_VIEW_MODES = {"overview", "l2_physical", "l3_logical", "workloads", "applications"}


def _infer_cable_speed_mbps(cable_type: str) -> Optional[int]:
    ct = (cable_type or "").lower()
    if any(k in ct for k in ("40g", "qsfp")):
        return 40000
    if "25g" in ct:
        return 25000
    if any(k in ct for k in ("fiber", "fibra", "sfp", "dac", "10g", "cat6a")):
        return 10000
    if "2.5g" in ct or "2500" in ct:
        return 2500
    if any(k in ct for k in ("cat6", "cat5e", "utp", "rj45")):
        return 1000
    if "cat5" in ct or "100m" in ct:
        return 100
    return 1000


def _detect_ring_nodes(
    node_ids: Set[str],
    edges: List[Dict[str, Any]],
    min_nodes: int = 5,
) -> List[List[str]]:
    """
    Detecta bloques biconectados de >= `min_nodes` nodos (anillos físicos L2 reales)
    mediante algoritmo iterativo de Tarjan (inspirado en Scanopy `ring-layout.ts`).
    """
    adj: Dict[str, List[str]] = {nid: [] for nid in node_ids}
    for e in edges:
        u = str(e.get("source_id") or "")
        v = str(e.get("target_id") or "")
        if u in adj and v in adj and u != v:
            if v not in adj[u]:
                adj[u].append(v)
            if u not in adj[v]:
                adj[v].append(u)

    index_map: Dict[str, int] = {}
    low_map: Dict[str, int] = {}
    counter = 0
    rings: List[List[str]] = []

    for root in sorted(adj.keys()):
        if root in index_map:
            continue
        index_map[root] = low_map[root] = counter
        counter += 1
        edge_stack: List[Tuple[str, str]] = []
        dfs_stack: List[Tuple[str, Optional[str], List[str], int]] = [(root, None, sorted(adj[root]), 0)]

        while dfs_stack:
            u, parent, nbrs, idx = dfs_stack[-1]
            if idx < len(nbrs):
                w = nbrs[idx]
                dfs_stack[-1] = (u, parent, nbrs, idx + 1)
                if w == parent:
                    continue
                if w not in index_map:
                    edge_stack.append((u, w))
                    index_map[w] = low_map[w] = counter
                    counter += 1
                    dfs_stack.append((w, u, sorted(adj[w]), 0))
                elif index_map[w] < index_map[u]:
                    edge_stack.append((u, w))
                    low_map[u] = min(low_map[u], index_map[w])
            else:
                dfs_stack.pop()
                if parent is not None:
                    low_map[parent] = min(low_map[parent], low_map[u])
                    if low_map[u] >= index_map[parent]:
                        block_nodes: Set[str] = set()
                        while edge_stack:
                            eu, ev = edge_stack.pop()
                            block_nodes.add(eu)
                            block_nodes.add(ev)
                            if (eu == parent and ev == u) or (eu == u and ev == parent):
                                break
                        if len(block_nodes) >= min_nodes:
                            rings.append(sorted(block_nodes))
    return rings


def _make_scope_key(scope_type: str, scope_target_id: Optional[int]) -> str:
    return f"{scope_type or 'global_cpd'}:{int(scope_target_id or 0)}"


def _canonical_pair_key(u: str, v: str) -> str:
    su, sv = str(u).strip(), str(v).strip()
    return f"{su}__{sv}" if su <= sv else f"{sv}__{su}"


def _load_topology_overrides(
    db: Session,
    scope_type: str,
    scope_target_id: Optional[int],
) -> Tuple[
    Dict[str, TopologyOverride],
    Dict[str, TopologyOverride],
    Dict[str, TopologyOverride],
    Set[str],
]:
    scope_key = _make_scope_key(scope_type, scope_target_id)
    rows = (
        db.query(TopologyOverride)
        .filter(TopologyOverride.scope_key.in_(["*", scope_key]))
        .all()
    )
    node_meta: Dict[str, TopologyOverride] = {}
    node_pos: Dict[str, TopologyOverride] = {}
    links_add: Dict[str, TopologyOverride] = {}
    links_suppress: Set[str] = set()

    for r in rows:
        if r.override_kind == "node_meta":
            node_meta[r.target_key] = r
        elif r.override_kind == "node_pos" and r.scope_key == scope_key:
            node_pos[r.target_key] = r
        elif r.override_kind == "link_suppress" and r.suppressed:
            links_suppress.add(r.target_key)
        elif r.override_kind == "link_add" and not r.suppressed:
            links_add[r.target_key] = r
    return node_meta, node_pos, links_add, links_suppress


def build_analyzed_network_schema(
    db: Session,
    scope_type: str = "global_cpd",
    scope_target_id: Optional[int] = None,
    layout_mode: str = "hierarchical",
    collapse_endpoints: bool = True,
    expanded_groups: Optional[Set[str]] = None,
    spacing: float = 150.0,
    view_mode: str = "overview",
) -> Dict[str, Any]:
    if scope_type not in ALLOWED_SCOPES:
        scope_type = "global_cpd"
    eff_view_mode = (view_mode or "overview").strip().lower()
    if eff_view_mode not in VALID_VIEW_MODES:
        eff_view_mode = "overview"

    base_snap = build_federated_readonly_snapshot(
        db=db,
        scope_type=scope_type,
        scope_target_id=scope_target_id,
    )
    telemetry_map, finops_findings = collect_finops_telemetry_and_findings(db)

    all_findings = list(base_snap.get("findings") or []) + finops_findings
    risks_by_code: Dict[str, List[Dict[str, str]]] = {}
    for f in all_findings:
        tcode = str(f.get("target_code") or "").strip()
        if tcode:
            risks_by_code.setdefault(tcode, []).append(
                {
                    "severity": str(f.get("severity") or "info"),
                    "category": str(f.get("category") or ""),
                    "title": str(f.get("title") or ""),
                }
            )

    # Cargar inventario completo desde SQLAlchemy (sin recortes [:40] que partan uplinks)
    locations = db.query(Location).options(joinedload(Location.floors)).all()
    floor_to_loc_id = {fl.id: loc.id for loc in locations for fl in loc.floors}

    racks = (
        db.query(Rack)
        .options(
            joinedload(Rack.room),
            joinedload(Rack.devices).joinedload(RackDevice.template),
        )
        .order_by(Rack.code.asc())
        .all()
    )
    connections = (
        db.query(Connection)
        .options(
            joinedload(Connection.source_port).joinedload(Port.device),
            joinedload(Connection.target_port).joinedload(Port.device),
        )
        .all()
    )
    assets = (
        db.query(CmdbAsset)
        .options(joinedload(CmdbAsset.ip_addresses))
        .filter(CmdbAsset.lifecycle_status != "decommissioned")
        .order_by(CmdbAsset.id.asc())
        .all()
    )
    subnets = db.query(CmdbSubnet).order_by(CmdbSubnet.id.asc()).all()
    logical_links = db.query(LogicalTopologyLink).all()
    snmp_ports = db.query(SwitchSnmpPort).all()
    tech_stacks_by_id = {ts.id: ts for ts in db.query(TechStackDiagram).all()}
    tech_stack_nodes_all = db.query(TechStackNode).all()
    ro_rows = (
        db.query(AiPassiveDiscoverySnapshot)
        .options(joinedload(AiPassiveDiscoverySnapshot.asset))
        .filter(AiPassiveDiscoverySnapshot.status == "completed")
        .order_by(AiPassiveDiscoverySnapshot.id.desc())
        .limit(80)
        .all()
    )
    snmp_port_speed_map: Dict[Tuple[int, str], int] = {
        (int(sp_row.asset_id), str(sp_row.if_name or "").strip().lower()): int(sp_row.speed_mbps or 1000)
        for sp_row in snmp_ports
        if sp_row.asset_id and sp_row.if_name
    }
    stack_meta_by_asset_id: Dict[int, Tuple[int, str]] = {}
    for tnode in tech_stack_nodes_all:
        ts = tech_stacks_by_id.get(tnode.stack_id)
        if ts and tnode.asset_id and int(tnode.asset_id) not in stack_meta_by_asset_id:
            stack_meta_by_asset_id[int(tnode.asset_id)] = (ts.id, ts.name)

    # Filtrado de Racks/Activos según el alcance solicitado
    allowed_rack_ids: Optional[Set[int]] = None
    allowed_asset_ids: Optional[Set[int]] = None
    if scope_type == "location" and scope_target_id is not None:
        allowed_rack_ids = {
            rk.id
            for rk in racks
            if rk.room and floor_to_loc_id.get(rk.room.floor_id) == scope_target_id
        }
    elif scope_type == "rack" and scope_target_id is not None:
        allowed_rack_ids = {int(scope_target_id)}
    elif scope_type == "logical_stack" and scope_target_id is not None:
        st_asset_codes = {
            n["asset_code"]
            for s in (base_snap.get("tech_stacks") or [])
            for n in s.get("nodes", [])
            if n.get("asset_code")
        }
        allowed_asset_ids = {a.id for a in assets if a.code in st_asset_codes}
        allowed_rack_ids = set()
    elif scope_type == "host" and scope_target_id is not None:
        focus_id = int(scope_target_id)
        neighbor_ids = {focus_id}
        for lk in logical_links:
            if lk.source_asset_id == focus_id:
                neighbor_ids.add(lk.target_asset_id)
            elif lk.target_asset_id == focus_id:
                neighbor_ids.add(lk.source_asset_id)
        allowed_asset_ids = neighbor_ids
        allowed_rack_ids = set()

    rack_by_id: Dict[int, Rack] = {rk.id: rk for rk in racks}
    rack_dev_by_id: Dict[int, RackDevice] = {
        dv.id: dv for rk in racks for dv in rk.devices
    }

    # Calcular grado de interconexión física/lógica por equipo para distinguir Core vs Acceso
    rd_peer_set: Dict[int, Set[int]] = {}
    for conn in connections:
        sp, tp = conn.source_port, conn.target_port
        if not sp or not tp or not sp.device or not tp.device:
            continue
        if conn.cable_type == "power_ac" or "power" in (sp.port_type or "") or "power" in (tp.port_type or ""):
            continue
        d1, d2 = sp.device.id, tp.device.id
        if d1 != d2:
            rd_peer_set.setdefault(d1, set()).add(d2)
            rd_peer_set.setdefault(d2, set()).add(d1)

    asset_peer_set: Dict[int, Set[int]] = {}
    for lk in logical_links:
        if lk.source_asset_id != lk.target_asset_id:
            asset_peer_set.setdefault(lk.source_asset_id, set()).add(lk.target_asset_id)
            asset_peer_set.setdefault(lk.target_asset_id, set()).add(lk.source_asset_id)

    ro_by_key: Dict[str, AiPassiveDiscoverySnapshot] = {}
    for rs in ro_rows:
        if rs.asset and rs.asset.code not in ro_by_key:
            ro_by_key[rs.asset.code] = rs
        if rs.target_host and rs.target_host not in ro_by_key:
            ro_by_key[rs.target_host] = rs

    gateway_ips: Set[str] = {
        s.gateway.strip() for s in subnets if (s.gateway or "").strip()
    }
    all_parsed_subnets: List[Tuple[CmdbSubnet, ipaddress.IPv4Network]] = []
    for sub in subnets:
        try:
            net_obj = ipaddress.ip_network(sub.cidr.strip(), strict=False)
            if isinstance(net_obj, ipaddress.IPv4Network):
                all_parsed_subnets.append((sub, net_obj))
        except ValueError:
            continue

    # --- Agrupar activos CMDB que apuntan al mismo `rack_device_id` (evita duplicados 100%) ---
    assets_by_rd_id: Dict[int, List[CmdbAsset]] = {}
    standalone_assets: List[CmdbAsset] = []
    for a in assets:
        if allowed_asset_ids is not None and a.id not in allowed_asset_ids:
            continue
        if a.rack_device_id and a.rack_device_id in rack_dev_by_id:
            rd = rack_dev_by_id[a.rack_device_id]
            if allowed_rack_ids is not None and rd.rack_id not in allowed_rack_ids and allowed_asset_ids is None:
                continue
            assets_by_rd_id.setdefault(a.rack_device_id, []).append(a)
        else:
            if allowed_rack_ids is not None and allowed_asset_ids is None:
                if not (a.host_rack_device_id and a.host_rack_device_id in rack_dev_by_id and rack_dev_by_id[a.host_rack_device_id].rack_id in allowed_rack_ids):
                    continue
            standalone_assets.append(a)

    raw_nodes_by_layer: Dict[str, List[Dict[str, Any]]] = {k[0]: [] for k in LAYER_DEFINITIONS}
    node_id_by_asset_id: Dict[int, str] = {}
    node_id_by_rd_id: Dict[int, str] = {}
    node_id_by_code: Dict[str, str] = {}
    node_ips_map: Dict[str, List[str]] = {}
    node_layer_map: Dict[str, str] = {}

    # 1) Nodos físicos enracados (fusionando su(s) ficha(s) CMDB si existen)
    for rk in racks:
        if allowed_rack_ids is not None and rk.id not in allowed_rack_ids:
            continue
        for dv in sorted(rk.devices, key=lambda d: (-d.start_u, d.code)):
            cat = dv.template.category if dv.template else "miscellaneous"
            if is_auxiliary_rack_item(dv.code, cat):
                continue

            linked_cis = assets_by_rd_id.get(dv.id, [])
            # Elegir como CI primario el que tenga IP o no empiece por DISC-
            primary_ci: Optional[CmdbAsset] = None
            if linked_cis:
                linked_cis_sorted = sorted(
                    linked_cis,
                    key=lambda c: (0 if c.ip_addresses else 1, 1 if c.code.startswith("DISC-") else 0, c.id),
                )
                primary_ci = linked_cis_sorted[0]

            all_ips: List[str] = []
            if dv.ip_address and dv.ip_address.strip():
                all_ips.append(dv.ip_address.strip())
            for ci in linked_cis:
                for ip_row in ci.ip_addresses:
                    if ip_row.ip_address and ip_row.ip_address.strip() not in all_ips:
                        all_ips.append(ip_row.ip_address.strip())

            ro_snap = ro_by_key.get(dv.code)
            if not ro_snap and primary_ci:
                ro_snap = ro_by_key.get(primary_ci.code)
            if not ro_snap and all_ips:
                ro_snap = ro_by_key.get(all_ips[0])

            listen_ports = [
                int(p.get("port") or 0)
                for p in ((ro_snap.listening_ports if ro_snap else None) or [])
                if p.get("port")
            ]
            containers = [
                f"{c.get('name')} ({c.get('image')})"
                for c in ((ro_snap.containers if ro_snap else None) or [])[:6]
            ]
            snmp_up = sum(
                1
                for iface in ((ro_snap.snmp_interfaces if ro_snap else None) or [])
                if iface.get("oper_status") == "up"
            )

            deg = len(rd_peer_set.get(dv.id, set()))
            if primary_ci:
                deg = max(deg, len(asset_peer_set.get(primary_ci.id, set())))

            layer_key = _classify_canonical_layer(
                code=dv.code,
                name=dv.name,
                asset_class=primary_ci.asset_class if primary_ci else "network_security",
                rack_category=cat,
                ips=all_ips,
                gateway_ips=gateway_ips,
                switch_peer_degree=deg,
                listening_ports=listen_ports,
            )

            node_risks: List[Dict[str, str]] = list(risks_by_code.get(dv.code, []))
            for ci in linked_cis:
                for rk_badge in risks_by_code.get(ci.code, []):
                    if rk_badge not in node_risks:
                        node_risks.append(rk_badge)

            layer_color = next(c for k, _t, _s, c in LAYER_DEFINITIONS if k == layer_key)
            border_hex = (
                "#DC2626"
                if any(r["severity"] in ("critical", "high") for r in node_risks)
                else ("#D97706" if node_risks else layer_color)
            )

            nid = f"DEV_{dv.id}"
            node_id_by_rd_id[dv.id] = nid
            node_id_by_code[dv.code] = nid
            for ci in linked_cis:
                node_id_by_asset_id[ci.id] = nid
                node_id_by_code[ci.code] = nid

            tel = telemetry_map.get(primary_ci.code, {}) if primary_ci else {}
            uh = dv.template.u_height if dv.template else 1
            u_lbl = f"U{dv.start_u}-U{dv.start_u + uh - 1}" if uh > 1 else f"U{dv.start_u}"
            model_txt = (
                f"{dv.template.manufacturer} {dv.template.model_name}"
                if dv.template
                else (primary_ci.os_or_firmware if primary_ci else cat)
            )

            node_ips_map[nid] = all_ips
            node_layer_map[nid] = layer_key
            dev_kind = _infer_device_kind(
                code=dv.code,
                name=dv.name,
                asset_class=primary_ci.asset_class if primary_ci else "network_security",
                rack_category=cat,
                layer_key=layer_key,
                ips=all_ips,
                gateway_ips=gateway_ips,
                listening_ports=listen_ports,
            )
            sub_id, sub_cidr, sub_lbl = _match_subnet_meta(all_ips, all_parsed_subnets)
            raw_nodes_by_layer[layer_key].append(
                {
                    "id": nid,
                    "asset_id": primary_ci.id if primary_ci else None,
                    "rack_id": rk.id,
                    "rack_device_id": dv.id,
                    "rack_code": rk.code,
                    "subnet_id": sub_id,
                    "subnet_cidr": sub_cidr,
                    "subnet_label": sub_lbl,
                    "device_kind": dev_kind,
                    "is_cluster_group": False,
                    "group_members": [],
                    "manually_positioned": False,
                    "sort_group": f"{rk.code}_{dv.code}",
                    "code": dv.code,
                    "name": dv.name,
                    "ip": all_ips[0] if all_ips else "",
                    "subtitle": f"Rack {rk.code} ({u_lbl})"
                    + (f" · :{',:'.join(str(p) for p in listen_ports[:3])}" if listen_ports else ""),
                    "model_name": model_txt,
                    "serial_number": dv.serial_number or "",
                    "status": primary_ci.status if primary_ci else (dv.status or "online"),
                    "color_hex": border_hex,
                    "listening_ports": listen_ports[:12],
                    "detected_services": identify_services_from_ports(listen_ports),
                    "is_ot_device": has_ot_protocols(listen_ports),
                    "containers": containers,
                    "snmp_ports_up": snmp_up,
                    "cpu_pct": tel.get("cpu_pct"),
                    "ram_pct": tel.get("ram_pct"),
                    "disk_pct": tel.get("disk_pct"),
                    "risk_badges": node_risks[:5],
                }
            )

    # 2) Activos lógicos / VMs / Endpoints sin `rack_device_id` directo
    ip_already_drawn = {ip for ips in node_ips_map.values() for ip in ips}
    for a in standalone_assets:
        a_ips = [ip.ip_address.strip() for ip in a.ip_addresses if (ip.ip_address or "").strip()]
        # Evitar duplicar un DISC-* cuya IP ya pertenece a un equipo enracado arriba
        if a.code.upper().startswith("DISC-") and a_ips and all(ip in ip_already_drawn for ip in a_ips):
            continue

        ro_snap = ro_by_key.get(a.code) or (ro_by_key.get(a_ips[0]) if a_ips else None)
        listen_ports = [
            int(p.get("port") or 0)
            for p in ((ro_snap.listening_ports if ro_snap else None) or [])
            if p.get("port")
        ]
        containers = [
            f"{c.get('name')} ({c.get('image')})"
            for c in ((ro_snap.containers if ro_snap else None) or [])[:6]
        ]

        layer_key = _classify_canonical_layer(
            code=a.code,
            name=a.name,
            asset_class=a.asset_class,
            rack_category="",
            ips=a_ips,
            gateway_ips=gateway_ips,
            switch_peer_degree=len(asset_peer_set.get(a.id, set())),
            listening_ports=listen_ports,
        )

        node_risks = list(risks_by_code.get(a.code, []))
        layer_color = next(c for k, _t, _s, c in LAYER_DEFINITIONS if k == layer_key)
        border_hex = (
            "#DC2626"
            if any(r["severity"] in ("critical", "high") for r in node_risks)
            else ("#D97706" if node_risks else layer_color)
        )

        host_rk_id: Optional[int] = None
        host_rk_code = ""
        if a.host_rack_device_id and a.host_rack_device_id in rack_dev_by_id:
            hrd = rack_dev_by_id[a.host_rack_device_id]
            host_rk_id = hrd.rack_id
            host_rk_code = rack_by_id[hrd.rack_id].code if hrd.rack_id in rack_by_id else ""

        nid = f"CI_{a.id}"
        node_id_by_asset_id[a.id] = nid
        node_id_by_code[a.code] = nid
        node_ips_map[nid] = a_ips
        node_layer_map[nid] = layer_key

        tel = telemetry_map.get(a.code, {})
        sub_parts = []
        if host_rk_code:
            sub_parts.append(f"Host en {host_rk_code}")
        if a.ip_addresses and a_ips and a_ips[0] in gateway_ips:
            sub_parts.append("Gateway L3")
        elif listen_ports:
            sub_parts.append(f"RO :{',:'.join(str(p) for p in listen_ports[:3])}")
        elif a.cpu_cores and layer_key == "compute_and_services":
            sub_parts.append(f"{a.cpu_cores}vCPU/{a.ram_gb}GB")
        else:
            sub_parts.append(a.asset_class)

        dev_kind = _infer_device_kind(
            code=a.code,
            name=a.name,
            asset_class=a.asset_class,
            rack_category="",
            layer_key=layer_key,
            ips=a_ips,
            gateway_ips=gateway_ips,
            listening_ports=listen_ports,
        )
        sub_id, sub_cidr, sub_lbl = _match_subnet_meta(a_ips, all_parsed_subnets)
        raw_nodes_by_layer[layer_key].append(
            {
                "id": nid,
                "asset_id": a.id,
                "rack_id": host_rk_id,
                "rack_device_id": None,
                "rack_code": host_rk_code,
                "subnet_id": sub_id,
                "subnet_cidr": sub_cidr,
                "subnet_label": sub_lbl,
                "device_kind": dev_kind,
                "is_cluster_group": False,
                "group_members": [],
                "manually_positioned": False,
                "sort_group": f"{a_ips[0] if a_ips else '999'}_{a.code}",
                "code": a.code,
                "name": a.name,
                "ip": a_ips[0] if a_ips else "",
                "subtitle": " • ".join(sub_parts),
                "model_name": a.os_or_firmware or "",
                "serial_number": "",
                "status": a.status or "online",
                "color_hex": border_hex,
                "listening_ports": listen_ports[:12],
                "detected_services": identify_services_from_ports(listen_ports),
                "is_ot_device": has_ot_protocols(listen_ports),
                "containers": containers,
                "snmp_ports_up": 0,
                "cpu_pct": tel.get("cpu_pct"),
                "ram_pct": tel.get("ram_pct"),
                "disk_pct": tel.get("disk_pct"),
                "risk_badges": node_risks[:5],
            }
        )

    # 3) Nodos de Subred L3 (`CmdbSubnet`) en Nivel 1 cuando existen equipos en su rango CIDR
    parsed_subnets: List[Tuple[str, CmdbSubnet, ipaddress.IPv4Network]] = []
    if scope_type in ("global_cpd", "location"):
        for sub in subnets:
            try:
                net_obj = ipaddress.ip_network(sub.cidr.strip(), strict=False)
                if not isinstance(net_obj, ipaddress.IPv4Network):
                    continue
            except ValueError:
                continue
            sub_nid = f"SUB_{sub.id}"
            parsed_subnets.append((sub_nid, sub, net_obj))
            vlan_lbl = f"VLAN-{sub.vlan_id}" if sub.vlan_id else f"NET-{sub.id}"
            raw_nodes_by_layer["wan_perimetro"].append(
                {
                    "id": sub_nid,
                    "asset_id": None,
                    "rack_id": None,
                    "rack_device_id": None,
                    "rack_code": "",
                    "subnet_id": sub.id,
                    "subnet_cidr": sub.cidr,
                    "subnet_label": sub.name,
                    "device_kind": "subnet",
                    "is_cluster_group": False,
                    "group_members": [],
                    "manually_positioned": False,
                    "sort_group": f"ZZ_SUB_{sub.id}",
                    "code": vlan_lbl,
                    "name": sub.name,
                    "ip": sub.cidr,
                    "subtitle": f"GW {sub.gateway or '—'} · Segmento L3",
                    "model_name": "Subred IPAM",
                    "serial_number": "",
                    "status": "online",
                    "color_hex": "#DC2626",
                    "listening_ports": [],
                    "detected_services": [],
                    "is_ot_device": False,
                    "containers": [],
                    "snmp_ports_up": 0,
                    "cpu_pct": None,
                    "ram_pct": None,
                    "disk_pct": None,
                    "risk_badges": [],
                }
            )
            node_layer_map[sub_nid] = "wan_perimetro"

    # Cargar overrides persistentes (Feedback Loop: metadatos, posiciones y enlaces)
    meta_overrides, pos_overrides, added_link_overrides, suppressed_pair_keys = _load_topology_overrides(
        db=db,
        scope_type=scope_type,
        scope_target_id=scope_target_id,
    )

    # Aplicar overrides de metadatos (`node_meta`) antes de construir enlaces y layout
    layer_color_map = {k[0]: k[3] for k in LAYER_DEFINITIONS}
    if meta_overrides:
        reassigned: List[Tuple[str, str, Dict[str, Any]]] = []
        for lkey in list(raw_nodes_by_layer.keys()):
            kept = []
            for item in raw_nodes_by_layer[lkey]:
                nid = str(item["id"])
                ov = meta_overrides.get(nid)
                if ov is not None:
                    if ov.device_kind:
                        item["device_kind"] = ov.device_kind
                    if ov.custom_label:
                        item["name"] = ov.custom_label
                    target_lk = ov.layer_key if ov.layer_key in raw_nodes_by_layer else lkey
                    if target_lk != lkey:
                        node_layer_map[nid] = target_lk
                        if not item.get("risk_badges"):
                            item["color_hex"] = layer_color_map.get(target_lk, item["color_hex"])
                        reassigned.append((lkey, target_lk, item))
                        continue
                kept.append(item)
            raw_nodes_by_layer[lkey] = kept
        for _old_lk, new_lk, item in reassigned:
            raw_nodes_by_layer[new_lk].append(item)

    # Ordenar inicialmente dentro de cada nivel por `sort_group`
    for lkey in raw_nodes_by_layer:
        raw_nodes_by_layer[lkey].sort(key=lambda x: str(x.get("sort_group") or x["code"]))

    visible_node_ids: Set[str] = {
        str(item["id"])
        for items in raw_nodes_by_layer.values()
        for item in items
    }
    node_obj_by_id: Dict[str, Dict[str, Any]] = {
        str(item["id"]): item
        for items in raw_nodes_by_layer.values()
        for item in items
    }
    layer_rank = {k[0]: idx for idx, k in enumerate(LAYER_DEFINITIONS)}

    # --- Consolidación de Aristas por Par de Nodos ANTES del layout ---
    pair_bundles: Dict[Tuple[str, str], Dict[str, Any]] = {}
    connected_nodes: Set[str] = set()
    l2_connected_nodes: Set[str] = set()

    def _orient_north_south(u: str, v: str) -> Tuple[str, str]:
        ru = layer_rank.get(node_layer_map.get(u, ""), 99)
        rv = layer_rank.get(node_layer_map.get(v, ""), 99)
        if ru < rv:
            return (u, v)
        if rv < ru:
            return (v, u)
        return (u, v) if u < v else (v, u)

    def _register_link(
        u_opt: Optional[str],
        v_opt: Optional[str],
        edge_kind: str,
        label: str,
        detail: str,
        color_hex: str,
        dashed: bool = False,
        speed_mbps: Optional[int] = None,
        source_speed_mbps: Optional[int] = None,
        target_speed_mbps: Optional[int] = None,
        source_port: str = "",
        target_port: str = "",
        protocol: str = "",
    ) -> None:
        if not u_opt or not v_opt or u_opt == v_opt:
            return
        if u_opt not in visible_node_ids or v_opt not in visible_node_ids:
            return
        src, dst = _orient_north_south(u_opt, v_opt)
        flipped = src != u_opt
        sp_port_eff = target_port if flipped else source_port
        tp_port_eff = source_port if flipped else target_port
        sp_spd_eff = target_speed_mbps if flipped else source_speed_mbps
        tp_spd_eff = source_speed_mbps if flipped else target_speed_mbps
        eff_speed = speed_mbps
        if eff_speed is None:
            known_ends = [x for x in (sp_spd_eff, tp_spd_eff) if x is not None and x > 0]
            if known_ends:
                eff_speed = min(known_ends)

        if _canonical_pair_key(src, dst) in suppressed_pair_keys:
            return
        connected_nodes.add(src)
        connected_nodes.add(dst)
        if edge_kind != "subnet_l3":
            l2_connected_nodes.add(src)
            l2_connected_nodes.add(dst)
        bkey = (src, dst)
        bundle = pair_bundles.get(bkey)
        if bundle is None:
            pair_bundles[bkey] = {
                "source_id": src,
                "target_id": dst,
                "edge_kind": edge_kind,
                "labels": [label] if label else [],
                "details": [detail] if detail else [],
                "color_hex": color_hex,
                "dashed": dashed,
                "count": 1,
                "speed_mbps": eff_speed,
                "source_speed_mbps": sp_spd_eff,
                "target_speed_mbps": tp_spd_eff,
                "source_port": sp_port_eff,
                "target_port": tp_port_eff,
                "protocol": protocol,
            }
        else:
            bundle["count"] += 1
            if label and label not in bundle["labels"]:
                bundle["labels"].append(label)
            if detail and detail not in bundle["details"]:
                bundle["details"].append(detail)
            if eff_speed is not None:
                prev_spd = bundle.get("speed_mbps")
                bundle["speed_mbps"] = max(prev_spd, eff_speed) if prev_spd is not None else eff_speed
            if sp_port_eff and not bundle.get("source_port"):
                bundle["source_port"] = sp_port_eff
            if tp_port_eff and not bundle.get("target_port"):
                bundle["target_port"] = tp_port_eff
            if sp_spd_eff is not None and bundle.get("source_speed_mbps") is None:
                bundle["source_speed_mbps"] = sp_spd_eff
            if tp_spd_eff is not None and bundle.get("target_speed_mbps") is None:
                bundle["target_speed_mbps"] = tp_spd_eff
            if protocol and not bundle.get("protocol"):
                bundle["protocol"] = protocol
            # Priorizar color de fibra / físico si coexiste con enlace lógico duplicado
            if edge_kind == "physical_cabling":
                bundle["edge_kind"] = "physical_cabling"
                bundle["color_hex"] = color_hex
                bundle["dashed"] = False
            elif edge_kind == "passive_ro_discovered" and bundle["edge_kind"] not in ("physical_cabling", "logical_confirmed"):
                bundle["dashed"] = True

    # A) Cableado físico de datos (`Connection`, excluyendo cables eléctricos `power_ac`)
    for conn in connections:
        sp, tp = conn.source_port, conn.target_port
        if not sp or not tp or not sp.device or not tp.device:
            continue
        ctype = str(conn.cable_type or "utp_cat6")
        if ctype == "power_ac" or "power" in (sp.port_type or "") or "power" in (tp.port_type or ""):
            continue
        u_nid = node_id_by_rd_id.get(sp.device.id)
        v_nid = node_id_by_rd_id.get(tp.device.id)
        col = "#0284C7" if "fiber" in ctype else "#2563EB"
        base_spd = _infer_cable_speed_mbps(ctype)
        u_aid = node_obj_by_id[u_nid].get("asset_id") if u_nid in node_obj_by_id else None
        v_aid = node_obj_by_id[v_nid].get("asset_id") if v_nid in node_obj_by_id else None
        sp_spd = snmp_port_speed_map.get((int(u_aid), str(sp.port_number).lower())) if u_aid else base_spd
        tp_spd = snmp_port_speed_map.get((int(v_aid), str(tp.port_number).lower())) if v_aid else base_spd
        _register_link(
            u_nid,
            v_nid,
            "physical_cabling",
            f"{sp.port_number}⇄{tp.port_number}",
            f"Cable {ctype}",
            col,
            dashed=False,
            speed_mbps=min(sp_spd or base_spd or 1000, tp_spd or base_spd or 1000),
            source_speed_mbps=sp_spd or base_spd,
            target_speed_mbps=tp_spd or base_spd,
            source_port=str(sp.port_number or ""),
            target_port=str(tp.port_number or ""),
            protocol=ctype,
        )

    # B) Alojamiento Hipervisor Físico -> VM Huésped
    for a in assets:
        vm_nid = node_id_by_asset_id.get(a.id)
        hyp_nid: Optional[str] = None
        if a.host_rack_device_id:
            hyp_nid = node_id_by_rd_id.get(a.host_rack_device_id)
        elif a.parent_asset_id:
            hyp_nid = node_id_by_asset_id.get(a.parent_asset_id)
        if hyp_nid:
            _register_link(
                hyp_nid,
                vm_nid,
                "hosting_parent",
                "Host VM",
                "Alojamiento virtualización",
                "#4F46E5",
                dashed=False,
                protocol="hypervisor_vm",
            )

    # C) Enlaces lógicos confirmados (`LogicalTopologyLink`)
    for lk in logical_links:
        u_nid = node_id_by_asset_id.get(lk.source_asset_id)
        v_nid = node_id_by_asset_id.get(lk.target_asset_id)
        short_lbl = str(lk.protocol_label or lk.link_type).split("(")[0].strip()[:26]
        _register_link(
            u_nid,
            v_nid,
            "logical_confirmed",
            short_lbl,
            f"Lógico ({lk.link_type})",
            "#16A34A",
            dashed=False,
        )

    # D) Descubrimiento Pasivo RO (Fase 2: conexiones TCP establecidas + vecinos LLDP + Proxmox/UniFi)
    for rs in ro_rows:
        if_speed_by_name = {
            str(ifc.get("if_name") or "").strip(): int(ifc.get("speed_mbps") or 1000)
            for ifc in (rs.snmp_interfaces or [])
            if isinstance(ifc, dict) and ifc.get("if_name")
        }
        for dep in (rs.inferred_dependencies or []):
            s_nid = (
                node_id_by_asset_id.get(int(dep["source_asset_id"]))
                if dep.get("source_asset_id")
                else node_id_by_code.get(str(dep.get("source_code") or ""))
            )
            t_nid = (
                node_id_by_asset_id.get(int(dep["target_asset_id"]))
                if dep.get("target_asset_id")
                else node_id_by_code.get(str(dep.get("target_code") or ""))
            )
            ltype = str(dep.get("link_type") or "")
            src_ifc = str(dep.get("source_interface") or "")
            dst_ifc = str(dep.get("target_interface") or "")
            spd_hint = if_speed_by_name.get(src_ifc)
            _register_link(
                s_nid,
                t_nid,
                "hosting_parent" if ltype == "hypervisor_vm" else "passive_ro_discovered",
                f"RO {dep.get('protocol_label') or 'TCP'}",
                f"Descubierto RO ({rs.collector_type})",
                "#4F46E5" if ltype == "hypervisor_vm" else "#06B6D4",
                dashed=(ltype != "hypervisor_vm"),
                speed_mbps=spd_hint,
                source_speed_mbps=spd_hint,
                source_port=src_ifc,
                target_port=dst_ifc,
                protocol=ltype or rs.collector_type,
            )

    # D2) Reconciliación FDB Multi-Switch (`closest_ports` inspirado en Scanopy fdb.rs)
    for fdb_link in reconcile_global_fdb_topology(db):
        s_nid = node_id_by_asset_id.get(int(fdb_link["source_asset_id"]))
        t_nid = node_id_by_asset_id.get(int(fdb_link["target_asset_id"]))
        if not s_nid or not t_nid:
            continue
        oriented = _orient_north_south(s_nid, t_nid)
        if oriented in pair_bundles:
            continue
        _register_link(
            s_nid,
            t_nid,
            "passive_ro_discovered",
            f"RO {fdb_link.get('protocol_label') or 'FDB'}",
            f"FDB Multi-Switch MAC {fdb_link.get('mac', '')}",
            "#06B6D4",
            dashed=True,
            speed_mbps=fdb_link.get("speed_mbps"),
            source_speed_mbps=fdb_link.get("speed_mbps"),
            source_port=str(fdb_link.get("source_interface") or ""),
            target_port=str(fdb_link.get("target_interface") or ""),
            protocol="fdb_closest_port",
        )

    # E) Topología IP L3 automática (`Gateway -> Subred` y `Subred -> Nodos sin enlace físico directo`)
    for sub_nid, sub, net_obj in parsed_subnets:
        gw_ip = (sub.gateway or "").strip()
        # 1. Conectar el Gateway o los Core Switches de esa subred con el nodo Subred
        gw_connected = False
        for nid, ips in node_ips_map.items():
            if gw_ip and gw_ip in ips:
                _register_link(
                    nid,
                    sub_nid,
                    "subnet_l3",
                    f"GW {gw_ip}",
                    f"Pasarela L3 de {sub.cidr}",
                    "#DC2626",
                    dashed=False,
                )
                gw_connected = True

        # Si no hay router con la IP exacta del gateway, enlazar la subred con los Core Switches presentes en ella
        for nid, ips in node_ips_map.items():
            if node_layer_map.get(nid) == "core_distribution":
                if any(
                    _ip_in_net(ip_s, net_obj)
                    for ip_s in ips
                ):
                    _register_link(
                        sub_nid,
                        nid,
                        "subnet_l3",
                        f"VLAN {sub.vlan_id or 'Mgmt'}",
                        f" Troncal L3 {sub.cidr}",
                        "#0284C7",
                        dashed=False,
                    )
                    gw_connected = True

        # 2. Enlazar cualquier host/servidor/endpoint cuya IP pertenezca a esta subred y aún esté sin cable L2
        for nid, ips in node_ips_map.items():
            if nid == sub_nid or nid in connected_nodes:
                continue
            if any(_ip_in_net(ip_s, net_obj) for ip_s in ips):
                _register_link(
                    sub_nid,
                    nid,
                    "subnet_l3",
                    "IP LAN",
                    f"Miembro L3 de {sub.cidr}",
                    "#64748B",
                    dashed=True,
                )

    # F) Colapso inteligente de endpoints sin enlace L2 por Subred (evita cortina de líneas L3)
    collapsed_groups_count = 0
    expanded_set = expanded_groups or set()
    if collapse_endpoints and raw_nodes_by_layer["endpoints_and_iot"]:
        by_sub_id: Dict[int, List[Dict[str, Any]]] = {}
        for item in raw_nodes_by_layer["endpoints_and_iot"]:
            nid = str(item["id"])
            sid = item.get("subnet_id")
            if sid is not None and nid not in l2_connected_nodes:
                by_sub_id.setdefault(int(sid), []).append(item)

        sub_by_id = {sub.id: sub for sub, _net in all_parsed_subnets}
        collapsed_member_ids: Set[str] = set()

        for sid, members in sorted(by_sub_id.items()):
            grp_id = f"GRP_SUB_{sid}"
            if len(members) <= 3 or grp_id in expanded_set:
                continue
            sub_obj = sub_by_id.get(sid)
            if not sub_obj:
                continue
            for m in members:
                collapsed_member_ids.add(str(m["id"]))

            vlan_tag = f"LAN-{sub_obj.vlan_id}" if sub_obj.vlan_id else f"NET-{sid}"
            grp_node = {
                "id": grp_id,
                "asset_id": None,
                "rack_id": None,
                "rack_device_id": None,
                "rack_code": "",
                "subnet_id": sid,
                "subnet_cidr": sub_obj.cidr,
                "subnet_label": sub_obj.name,
                "device_kind": "endpoint_group",
                "is_cluster_group": True,
                "group_members": [
                    {
                        "id": m["id"],
                        "code": m["code"],
                        "name": m["name"],
                        "ip": m.get("ip", ""),
                        "status": m.get("status", "online"),
                        "device_kind": m.get("device_kind", "pc"),
                        "model_name": m.get("model_name", ""),
                    }
                    for m in members
                ],
                "manually_positioned": False,
                "sort_group": f"ZZ_GRP_{sid}",
                "code": vlan_tag,
                "name": f"{sub_obj.name} ({len(members)} equipos)",
                "ip": sub_obj.cidr,
                "subtitle": f"Clic para expandir {len(members)} endpoints",
                "model_name": "Grupo Colapsado L3",
                "serial_number": "",
                "status": "offline" if any(m.get("status") == "offline" for m in members) else "online",
                "color_hex": "#0D9488",
                "listening_ports": [],
                "containers": [],
                "snmp_ports_up": 0,
                "cpu_pct": None,
                "ram_pct": None,
                "disk_pct": None,
                "risk_badges": [],
            }
            raw_nodes_by_layer["endpoints_and_iot"].append(grp_node)
            visible_node_ids.add(grp_id)
            node_layer_map[grp_id] = "endpoints_and_iot"
            collapsed_groups_count += 1

            # Enlazar al nodo Subred o en su defecto a un Core/Router de la subred
            parent_nid: Optional[str] = f"SUB_{sid}" if f"SUB_{sid}" in visible_node_ids else None
            if not parent_nid:
                sub_net = next((net for s, net in all_parsed_subnets if s.id == sid), None)
                if sub_net is not None:
                    for cand_id, cand_ips in node_ips_map.items():
                        if node_layer_map.get(cand_id) in ("wan_perimetro", "core_distribution") and any(
                            _ip_in_net(ip_s, sub_net) for ip_s in cand_ips
                        ):
                            parent_nid = cand_id
                            break
            if parent_nid:
                _register_link(
                    parent_nid,
                    grp_id,
                    "subnet_l3",
                    f"{len(members)} equipos LAN",
                    f"Grupo colapsado de {sub_obj.cidr}",
                    "#0D9488",
                    dashed=True,
                )
                bkey_grp = _orient_north_south(parent_nid, grp_id)
                if bkey_grp in pair_bundles:
                    pair_bundles[bkey_grp]["count"] = len(members)

        if collapsed_member_ids:
            raw_nodes_by_layer["endpoints_and_iot"] = [
                it for it in raw_nodes_by_layer["endpoints_and_iot"] if str(it["id"]) not in collapsed_member_ids
            ]
            visible_node_ids -= collapsed_member_ids
            for bk in list(pair_bundles.keys()):
                if bk[0] in collapsed_member_ids or bk[1] in collapsed_member_ids:
                    del pair_bundles[bk]

    # G) Inyectar enlaces manuales persistidos (`TopologyOverride` link_add)
    manual_edge_styles: Dict[Tuple[str, str], str] = {}
    for pkey, ov in added_link_overrides.items():
        if pkey in suppressed_pair_keys:
            continue
        if "->" in (ov.custom_label or ""):
            parts = ov.custom_label.split("->", 1)
        else:
            parts = pkey.split("__", 1)
        if len(parts) != 2:
            continue
        u_id, v_id = parts[0].strip(), parts[1].strip()
        if u_id not in visible_node_ids or v_id not in visible_node_ids or u_id == v_id:
            continue
        _register_link(
            u_id,
            v_id,
            "manual_override",
            ov.link_label or "Enlace Manual",
            "Enlace manual guardado (Feedback Loop)",
            "#8B5CF6",
            dashed=(ov.link_style == "dotted"),
        )
        bkey_m = _orient_north_south(u_id, v_id)
        if bkey_m in pair_bundles:
            pair_bundles[bkey_m]["edge_kind"] = "manual_override"
            pair_bundles[bkey_m]["color_hex"] = "#8B5CF6"
            pair_bundles[bkey_m]["dashed"] = ov.link_style == "dotted"
            manual_edge_styles[bkey_m] = ov.link_style or "medium"

    edges_out: List[Dict[str, Any]] = []
    for idx, b in enumerate(pair_bundles.values(), start=1):
        cnt = int(b["count"])
        labels = b["labels"]
        if cnt >= 2:
            if len(labels) == 1 and "equipos LAN" in labels[0]:
                agg_label = labels[0][:36]
            else:
                sample = ", ".join(labels[:2])
                agg_label = f"{cnt}x Enlaces ({sample})"[:36]
        else:
            agg_label = (labels[0] if labels else "Enlace")[:36]
        bkey_cur = (b["source_id"], b["target_id"])
        eff_style = manual_edge_styles.get(
            bkey_cur,
            "thick" if cnt >= 2 and b["edge_kind"] == "physical_cabling" else ("dotted" if b["dashed"] else "medium"),
        )
        edges_out.append(
            {
                "id": f"E_{idx}",
                "source_id": b["source_id"],
                "target_id": b["target_id"],
                "edge_kind": b["edge_kind"],
                "label": agg_label,
                "detail": " | ".join(b["details"][:4])[:160],
                "color_hex": b["color_hex"],
                "dashed": bool(b["dashed"]),
                "bundle_count": cnt,
                "style": eff_style,
                "speed_mbps": b.get("speed_mbps"),
                "source_speed_mbps": b.get("source_speed_mbps"),
                "target_speed_mbps": b.get("target_speed_mbps"),
                "source_port": b.get("source_port") or "",
                "target_port": b.get("target_port") or "",
                "protocol": b.get("protocol") or "",
            }
        )

    # Enriquecer metadatos de contenedor (`container_id`, `container_label`, `container_type`) y aplicar vista
    all_raw_by_id: Dict[str, Tuple[str, Dict[str, Any]]] = {
        str(item["id"]): (lkey, item)
        for lkey, items in raw_nodes_by_layer.items()
        for item in items
    }
    hosting_parent_by_child: Dict[str, str] = {}
    for e in edges_out:
        if e["edge_kind"] == "hosting_parent":
            hosting_parent_by_child[str(e["target_id"])] = str(e["source_id"])

    if eff_view_mode == "l2_physical":
        l2_edges = [
            e
            for e in edges_out
            if e["edge_kind"] in ("physical_cabling", "manual_override")
            or (
                e["edge_kind"] == "passive_ro_discovered"
                and (
                    e.get("protocol") in ("lldp_trunk", "fdb_access_port", "fdb_closest_port", "snmp_if_lldp_ro", "unifi_ro")
                    or "lldp" in str(e.get("label") or "").lower()
                    or "fdb" in str(e.get("label") or "").lower()
                )
            )
        ]
        l2_incident = {str(e["source_id"]) for e in l2_edges} | {str(e["target_id"]) for e in l2_edges}
        keep_ids = {
            nid
            for nid, (lk, item) in all_raw_by_id.items()
            if (lk in ("core_distribution", "access_switching") and not item.get("is_cluster_group"))
            or (lk == "wan_perimetro" and not nid.startswith("SUB_") and not item.get("is_cluster_group"))
            or nid in l2_incident
        }
        edges_out = [e for e in l2_edges if str(e["source_id"]) in keep_ids and str(e["target_id"]) in keep_ids]
        for lkey in list(raw_nodes_by_layer.keys()):
            kept = []
            for item in raw_nodes_by_layer[lkey]:
                nid = str(item["id"])
                if nid not in keep_ids:
                    continue
                rk = str(item.get("rack_code") or "").strip()
                item["container_id"] = f"RACK_{rk}" if rk else lkey
                item["container_label"] = f"Rack {rk}" if rk else "Infraestructura L2"
                item["container_type"] = "rack" if rk else "layer"
                kept.append(item)
            raw_nodes_by_layer[lkey] = kept

    elif eff_view_mode == "l3_logical":
        l3_edges = [
            e
            for e in edges_out
            if e["edge_kind"] in ("subnet_l3", "logical_confirmed", "manual_override")
            or (e["edge_kind"] == "physical_cabling" and (str(e["source_id"]).startswith("SUB_") or str(e["target_id"]).startswith("SUB_")))
        ]
        edges_out = l3_edges
        for lkey in list(raw_nodes_by_layer.keys()):
            for item in raw_nodes_by_layer[lkey]:
                sid = item.get("subnet_id")
                slbl = str(item.get("subnet_label") or item.get("subnet_cidr") or "").strip()
                if sid is not None:
                    item["container_id"] = f"SUB_{sid}"
                    item["container_label"] = slbl or f"Subred #{sid}"
                    item["container_type"] = "subnet"
                else:
                    item["container_id"] = "SUB_UNASSIGNED"
                    item["container_label"] = "Sin Subred Asignada"
                    item["container_type"] = "subnet"

    elif eff_view_mode == "workloads":
        wl_edges = [
            e
            for e in edges_out
            if e["edge_kind"] in ("hosting_parent", "logical_confirmed", "manual_override")
            or (e["edge_kind"] == "passive_ro_discovered" and e.get("protocol") not in ("lldp_trunk", "fdb_access_port", "fdb_closest_port"))
        ]
        # Añadir nodos de contenedor descubiertos pasivamente si collapse_endpoints=False
        if not collapse_endpoints:
            extra_ctr_nodes: List[Dict[str, Any]] = []
            for lkey, items in list(raw_nodes_by_layer.items()):
                for host_item in items:
                    host_nid = str(host_item["id"])
                    for c_idx, c_name in enumerate((host_item.get("containers") or [])[:8], start=1):
                        ctr_nid = f"CTR_{host_nid}_{c_idx}"
                        if ctr_nid in all_raw_by_id:
                            continue
                        ctr_node = {
                            "id": ctr_nid,
                            "asset_id": host_item.get("asset_id"),
                            "rack_id": host_item.get("rack_id"),
                            "rack_device_id": None,
                            "rack_code": host_item.get("rack_code", ""),
                            "subnet_id": host_item.get("subnet_id"),
                            "subnet_cidr": host_item.get("subnet_cidr", ""),
                            "subnet_label": host_item.get("subnet_label", ""),
                            "device_kind": "server",
                            "is_cluster_group": False,
                            "group_members": [],
                            "manually_positioned": False,
                            "sort_group": f"ZZ_{host_nid}_{c_idx}",
                            "code": f"CTR-{c_idx}",
                            "name": str(c_name)[:80],
                            "ip": host_item.get("ip", ""),
                            "subtitle": f"Contenedor en {host_item.get('code', host_nid)}",
                            "model_name": "Container Workload",
                            "serial_number": "",
                            "status": "online",
                            "color_hex": "#4F46E5",
                            "listening_ports": [],
                            "detected_services": [],
                            "is_ot_device": False,
                            "containers": [],
                            "snmp_ports_up": 0,
                            "cpu_pct": None,
                            "ram_pct": None,
                            "disk_pct": None,
                            "risk_badges": [],
                            "container_id": f"HV_{host_nid}",
                            "container_label": f"Host {host_item.get('code', host_nid)}",
                            "container_type": "hypervisor",
                        }
                        extra_ctr_nodes.append(ctr_node)
                        hosting_parent_by_child[ctr_nid] = host_nid
                        wl_edges.append(
                            {
                                "id": f"E_CTR_{len(wl_edges) + 1}",
                                "source_id": host_nid,
                                "target_id": ctr_nid,
                                "edge_kind": "hosting_parent",
                                "label": "Contenedor",
                                "detail": f"Contenedor alojado en {host_item.get('code', host_nid)}",
                                "color_hex": "#4F46E5",
                                "dashed": True,
                                "bundle_count": 1,
                                "style": "thin",
                                "speed_mbps": None,
                                "source_speed_mbps": None,
                                "target_speed_mbps": None,
                                "source_port": "",
                                "target_port": "",
                                "protocol": "container_runtime",
                            }
                        )
            raw_nodes_by_layer["endpoints_and_iot"].extend(extra_ctr_nodes)
            for ctr_node in extra_ctr_nodes:
                all_raw_by_id[ctr_node["id"]] = ("endpoints_and_iot", ctr_node)

        incident_wl = {str(e["source_id"]) for e in wl_edges} | {str(e["target_id"]) for e in wl_edges}
        keep_wl = {
            nid
            for nid, (lk, item) in all_raw_by_id.items()
            if lk == "compute_and_services"
            or bool(item.get("containers"))
            or nid in incident_wl
            or nid.startswith("CTR_")
        }
        edges_out = [e for e in wl_edges if str(e["source_id"]) in keep_wl and str(e["target_id"]) in keep_wl]
        for lkey in list(raw_nodes_by_layer.keys()):
            kept = []
            for item in raw_nodes_by_layer[lkey]:
                nid = str(item["id"])
                if nid not in keep_wl:
                    continue
                if "container_id" not in item:
                    par_nid = hosting_parent_by_child.get(nid)
                    if par_nid and par_nid in all_raw_by_id:
                        par_item = all_raw_by_id[par_nid][1]
                        item["container_id"] = f"HV_{par_nid}"
                        item["container_label"] = f"Hipervisor {par_item.get('code', par_nid)}"
                        item["container_type"] = "hypervisor"
                    elif item.get("containers") or nid in hosting_parent_by_child.values():
                        item["container_id"] = f"HV_{nid}"
                        item["container_label"] = f"Hipervisor {item.get('code', nid)}"
                        item["container_type"] = "hypervisor"
                    else:
                        item["container_id"] = "WL_STANDALONE"
                        item["container_label"] = "Cargas Independientes"
                        item["container_type"] = "hypervisor"
                kept.append(item)
            raw_nodes_by_layer[lkey] = kept

    elif eff_view_mode == "applications":
        app_edges = [
            e
            for e in edges_out
            if e["edge_kind"] in ("logical_confirmed", "manual_override", "hosting_parent")
            or (
                e["edge_kind"] == "passive_ro_discovered"
                and e.get("protocol") not in ("lldp_trunk", "fdb_access_port", "fdb_closest_port")
            )
        ]
        app_incident = {str(e["source_id"]) for e in app_edges} | {str(e["target_id"]) for e in app_edges}
        keep_app = {
            nid
            for nid, (lk, item) in all_raw_by_id.items()
            if lk == "compute_and_services"
            or (item.get("asset_id") and int(item["asset_id"]) in stack_meta_by_asset_id)
            or bool(item.get("listening_ports"))
            or bool(item.get("risk_badges"))
            or nid in app_incident
        }
        edges_out = [e for e in app_edges if str(e["source_id"]) in keep_app and str(e["target_id"]) in keep_app]
        for lkey in list(raw_nodes_by_layer.keys()):
            kept = []
            for item in raw_nodes_by_layer[lkey]:
                nid = str(item["id"])
                if nid not in keep_app:
                    continue
                aid = item.get("asset_id")
                st_meta = stack_meta_by_asset_id.get(int(aid)) if aid else None
                if st_meta:
                    item["container_id"] = f"STACK_{st_meta[0]}"
                    item["container_label"] = f"Stack {st_meta[1]}"
                    item["container_type"] = "stack"
                else:
                    item["container_id"] = lkey
                    item["container_label"] = next((t for k, t, _s, _c in LAYER_DEFINITIONS if k == lkey), lkey)
                    item["container_type"] = "layer"
                kept.append(item)
            raw_nodes_by_layer[lkey] = kept
    else:
        for lkey, items in raw_nodes_by_layer.items():
            for item in items:
                rk = str(item.get("rack_code") or "").strip()
                sid = item.get("subnet_id")
                if rk:
                    item["container_id"] = f"RACK_{rk}"
                    item["container_label"] = f"Rack {rk}"
                    item["container_type"] = "rack"
                elif sid is not None:
                    item["container_id"] = f"SUB_{sid}"
                    item["container_label"] = str(item.get("subnet_label") or f"Subred #{sid}")
                    item["container_type"] = "subnet"
                else:
                    item["container_id"] = lkey
                    item["container_label"] = next((t for k, t, _s, _c in LAYER_DEFINITIONS if k == lkey), lkey)
                    item["container_type"] = "layer"

    eff_mode = (layout_mode or "hierarchical").strip().lower()
    eff_spacing = max(60.0, min(300.0, float(spacing or 150.0)))
    if eff_mode == "grouped":
        zones_out, nodes_out, canvas_width, canvas_height = _compute_grouped_layout(
            raw_nodes_by_layer, edges_out, spacing=eff_spacing
        )
    elif eff_mode == "force":
        zones_out, nodes_out, canvas_width, canvas_height = _compute_force_layout(
            raw_nodes_by_layer, edges_out, spacing=eff_spacing
        )
    else:
        zones_out, nodes_out, canvas_width, canvas_height = _compute_hierarchical_layout(
            raw_nodes_by_layer, edges_out, spacing=eff_spacing
        )

    # Aplicar posiciones manuales guardadas para este alcance (`node_pos`)
    if pos_overrides:
        for n in nodes_out:
            ov_p = pos_overrides.get(str(n["id"]))
            if ov_p and ov_p.pos_x is not None and ov_p.pos_y is not None:
                n["x"] = round(max(8.0, float(ov_p.pos_x)), 1)
                n["y"] = round(max(8.0, float(ov_p.pos_y)), 1)
                n["manually_positioned"] = True
                if n["x"] + n["width"] + 48.0 > canvas_width:
                    canvas_width = round(n["x"] + n["width"] + 48.0, 1)
                if n["y"] + n["height"] + 48.0 > canvas_height:
                    canvas_height = round(n["y"] + n["height"] + 48.0, 1)

    containers_agg: Dict[str, Dict[str, Any]] = {}
    for n in nodes_out:
        cid = str(n.get("container_id") or "")
        if not cid:
            continue
        c_entry = containers_agg.get(cid)
        if c_entry is None:
            containers_agg[cid] = {
                "id": cid,
                "label": str(n.get("container_label") or cid),
                "container_type": str(n.get("container_type") or "layer"),
                "member_count": 1,
            }
        else:
            c_entry["member_count"] += 1

    detected_rings = _detect_ring_nodes(
        {str(n["id"]) for n in nodes_out},
        edges_out,
        min_nodes=5,
    ) if eff_view_mode in ("l2_physical", "overview") else []

    view_titles = {
        "overview": "Esquema Topológico Global (5 Niveles)",
        "l2_physical": "Topología Física L2 (Switches, Puertos, LLDP & FDB)",
        "l3_logical": "Topología Lógica L3 (Subredes IPAM, Gateways & Rutas)",
        "workloads": "Mapa de Workloads (Hipervisores ➔ VMs ➔ Contenedores)",
        "applications": "Mapa de Aplicaciones, Servicios & Riesgo SRE/OT",
    }

    return sanitize_context_payload(
        {
            "scope_type": scope_type,
            "scope_target_id": scope_target_id,
            "view_mode": eff_view_mode,
            "layout_mode": eff_mode,
            "collapse_endpoints": bool(collapse_endpoints),
            "title": f"{view_titles.get(eff_view_mode, view_titles['overview'])} — {base_snap['scope_label']}",
            "subtitle": "Jerarquía Norte-Sur optimizada (Perímetro L3 ➔ Core HA ➔ Acceso por Rack ➔ Servidores ➔ Endpoints)",
            "canvas_width": canvas_width,
            "canvas_height": canvas_height,
            "zones": zones_out,
            "containers": list(containers_agg.values()),
            "detected_rings": detected_rings,
            "nodes": nodes_out,
            "edges": edges_out,
            "overrides_summary": {
                "node_positions": len(pos_overrides),
                "node_meta": len(meta_overrides),
                "links_added": len(added_link_overrides),
                "links_suppressed": len(suppressed_pair_keys),
            },
            "summary": {
                "zones_count": len(zones_out),
                "nodes_count": len(nodes_out),
                "edges_total": len(edges_out),
                "edges_physical": sum(1 for e in edges_out if e["edge_kind"] == "physical_cabling"),
                "edges_hosting": sum(1 for e in edges_out if e["edge_kind"] == "hosting_parent"),
                "edges_logical": sum(1 for e in edges_out if e["edge_kind"] == "logical_confirmed"),
                "edges_subnet_l3": sum(1 for e in edges_out if e["edge_kind"] == "subnet_l3"),
                "edges_passive_ro": sum(1 for e in edges_out if e["edge_kind"] == "passive_ro_discovered"),
                "edges_manual": sum(1 for e in edges_out if e["edge_kind"] == "manual_override"),
                "nodes_with_risks": sum(1 for n in nodes_out if n.get("risk_badges")),
                "collapsed_groups_count": collapsed_groups_count,
            },
            "finops_findings": finops_findings,
        }
    )


def _ip_in_net(ip_str: str, net_obj: ipaddress.IPv4Network) -> bool:
    try:
        addr = ipaddress.ip_address(ip_str.strip())
        return isinstance(addr, ipaddress.IPv4Address) and addr in net_obj
    except ValueError:
        return False


# ==============================================================================
# 3. PUBLICACIÓN HUMAN-IN-THE-LOOP HACIA `4. RED & HOST` (`TechStackDiagram`)
# ==============================================================================


def publish_analyzed_schema_to_tech_stack(
    db: Session,
    scope_type: str = "global_cpd",
    scope_target_id: Optional[int] = None,
    stack_name: str = "",
    include_passive_ro_edges: bool = True,
    published_by: str = "editor",
) -> Dict[str, Any]:
    schema = build_analyzed_network_schema(
        db=db,
        scope_type=scope_type,
        scope_target_id=scope_target_id,
        layout_mode="hierarchical",
        collapse_endpoints=False,
        spacing=170.0,
    )
    cw = max(1600.0, float(schema["canvas_width"]))
    ch = max(960.0, float(schema["canvas_height"]))

    clean_title = (stack_name or "").strip() or f"[IA] {schema['title']}"
    stack_code = f"STACK-AI-{scope_type.upper()[:6]}-{secrets.token_hex(2).upper()}"

    canvas_boxes = [
        {
            "id": z["id"],
            "title": z["title"],
            "corner_data": z["subtitle"],
            "pos_x": round(min(0.95, max(0.01, float(z["x"]) / cw)), 4),
            "pos_y": round(min(0.95, max(0.01, float(z["y"]) / ch)), 4),
            "width_rel": round(min(0.96, max(0.12, float(z["width"]) / cw)), 4),
            "height_rel": round(min(0.95, max(0.14, float(z["height"]) / ch)), 4),
            "width_px": float(z["width"]),
            "height_px": float(z["height"]),
            "color_hex": z["color_hex"],
        }
        for z in schema["zones"]
    ]

    stack = TechStackDiagram(
        code=stack_code,
        name=clean_title[:180],
        description=f"Generado a partir del análisis topológico solo-lectura de RackDoc AI por {published_by}.",
        business_service=schema["title"][:140],
        environment="production",
        owner_team="Arquitectura & IA",
        criticality="critical",
        map_scale=1.0,
        canvas_boxes=canvas_boxes,
    )
    db.add(stack)
    db.flush()

    stack_node_by_schema_id: Dict[str, TechStackNode] = {}
    for n in schema["nodes"]:
        aid = n.get("asset_id")
        if not aid:
            continue
        ts_node = TechStackNode(
            stack_id=stack.id,
            asset_id=int(aid),
            role_layer=str(n.get("layer_key") or "general")[:48],
            custom_label=f"{n['code']} · {n['name']}"[:140],
            pos_x=round(min(0.96, max(0.01, float(n["x"]) / cw)), 4),
            pos_y=round(min(0.95, max(0.01, float(n["y"]) / ch)), 4),
            width_px=210.0,
            height_px=105.0,
        )
        db.add(ts_node)
        db.flush()
        stack_node_by_schema_id[str(n["id"])] = ts_node

    edges_created = 0
    for e in schema["edges"]:
        if e["edge_kind"] == "passive_ro_discovered" and not include_passive_ro_edges:
            continue
        sn = stack_node_by_schema_id.get(str(e["source_id"]))
        tn = stack_node_by_schema_id.get(str(e["target_id"]))
        if not sn or not tn or sn.id == tn.id:
            continue
        port_match = re.search(r":(\d{2,5})", str(e.get("label") or ""))
        port_num = int(port_match.group(1)) if port_match else 443
        db.add(
            TechStackEdge(
                stack_id=stack.id,
                source_node_id=sn.id,
                target_node_id=tn.id,
                protocol_label=str(e.get("label") or "TCP/IP")[:120],
                port=port_num,
                notes=str(e.get("detail") or ""),
            )
        )
        edges_created += 1

    db.commit()
    db.refresh(stack)
    return {
        "stack_id": stack.id,
        "stack_code": stack.code,
        "stack_name": stack.name,
        "nodes_created": len(stack_node_by_schema_id),
        "edges_created": edges_created,
    }


# ==============================================================================
# 4. OVERRIDES PERSISTENTES (POSICIÓN, METADATOS, ENLACES) E INFERENCIA IA
# ==============================================================================

VALID_LAYER_KEYS = {k for k, _, _, _ in LAYER_DEFINITIONS}
VALID_DEVICE_KINDS = {
    "subnet_gateway",
    "firewall",
    "router",
    "core_switch",
    "access_switch",
    "ups",
    "database",
    "hypervisor",
    "server",
    "ap_wifi",
    "printer",
    "laptop",
    "workstation",
    "cluster_group",
}


def save_topology_node_positions(
    db: Session,
    scope_type: str,
    scope_target_id: Optional[int],
    positions: List[Dict[str, Any]],
    updated_by: str = "editor",
) -> Dict[str, Any]:
    scope_key = _make_scope_key(scope_type, scope_target_id)
    now = utcnow()
    saved = 0
    existing = {
        r.target_key: r
        for r in db.query(TopologyOverride)
        .filter(
            TopologyOverride.scope_key == scope_key,
            TopologyOverride.override_kind == "node_pos",
        )
        .all()
    }
    for item in positions:
        nid = str(item.get("node_id") or "").strip()
        if not nid:
            continue
        px = float(item.get("x") or 0.0)
        py = float(item.get("y") or 0.0)
        row = existing.get(nid)
        if row is not None:
            row.pos_x = px
            row.pos_y = py
            row.updated_by = updated_by[:120]
            row.updated_at = now
        else:
            row = TopologyOverride(
                scope_key=scope_key,
                override_kind="node_pos",
                target_key=nid[:160],
                pos_x=px,
                pos_y=py,
                updated_by=updated_by[:120],
                updated_at=now,
            )
            db.add(row)
            existing[nid] = row
        saved += 1
    db.commit()
    return {"status": "ok", "scope_key": scope_key, "saved": saved}


def rearrange_topology_layout(
    db: Session,
    scope_type: str = "global_cpd",
    scope_target_id: Optional[int] = None,
    preserve_manual: bool = True,
    layout_mode: str = "hierarchical",
    collapse_endpoints: bool = True,
    spacing: float = 150.0,
) -> Dict[str, Any]:
    if not preserve_manual:
        scope_key = _make_scope_key(scope_type, scope_target_id)
        (
            db.query(TopologyOverride)
            .filter(
                TopologyOverride.scope_key == scope_key,
                TopologyOverride.override_kind == "node_pos",
            )
            .delete(synchronize_session=False)
        )
        db.commit()
    return build_analyzed_network_schema(
        db=db,
        scope_type=scope_type,
        scope_target_id=scope_target_id,
        layout_mode=layout_mode,
        collapse_endpoints=collapse_endpoints,
        spacing=spacing,
    )


def upsert_topology_node_override(
    db: Session,
    node_id: str,
    layer_key: str = "",
    device_kind: str = "",
    custom_label: str = "",
    reset: bool = False,
    updated_by: str = "editor",
) -> Dict[str, Any]:
    nid = str(node_id or "").strip()[:160]
    if not nid:
        raise ValueError("node_id es obligatorio.")

    existing = (
        db.query(TopologyOverride)
        .filter(
            TopologyOverride.scope_key == "*",
            TopologyOverride.override_kind == "node_meta",
            TopologyOverride.target_key == nid,
        )
        .first()
    )

    if reset:
        if existing is not None:
            db.delete(existing)
            db.commit()
        return {"status": "reset", "node_id": nid}

    clean_layer = (layer_key or "").strip()
    if clean_layer and clean_layer not in VALID_LAYER_KEYS:
        raise ValueError(f"layer_key inválido: {clean_layer}")

    clean_kind = (device_kind or "").strip()
    if clean_kind and clean_kind not in VALID_DEVICE_KINDS:
        raise ValueError(f"device_kind inválido: {clean_kind}")

    clean_label = (custom_label or "").strip()[:180]
    now = utcnow()
    if existing is None:
        existing = TopologyOverride(
            scope_key="*",
            override_kind="node_meta",
            target_key=nid,
            layer_key=clean_layer,
            device_kind=clean_kind,
            custom_label=clean_label,
            updated_by=updated_by[:120],
            updated_at=now,
        )
        db.add(existing)
    else:
        if layer_key != "":
            existing.layer_key = clean_layer
        if device_kind != "":
            existing.device_kind = clean_kind
        if custom_label != "":
            existing.custom_label = clean_label
        existing.updated_by = updated_by[:120]
        existing.updated_at = now
    db.commit()
    return {
        "status": "ok",
        "node_id": nid,
        "layer_key": existing.layer_key,
        "device_kind": existing.device_kind,
        "custom_label": existing.custom_label,
    }


def upsert_topology_link_override(
    db: Session,
    source_id: str,
    target_id: str,
    action: str = "add",
    label: str = "",
    style: str = "medium",
    updated_by: str = "editor",
) -> Dict[str, Any]:
    src = str(source_id or "").strip()
    dst = str(target_id or "").strip()
    if not src or not dst or src == dst:
        raise ValueError("source_id y target_id deben ser nodos distintos.")

    pair_key = _canonical_pair_key(src, dst)
    clean_action = (action or "add").strip().lower()
    if clean_action not in {"add", "suppress", "restore"}:
        raise ValueError("action debe ser add, suppress o restore.")

    clean_style = (style or "medium").strip().lower()
    if clean_style not in {"thin", "medium", "thick", "dotted"}:
        clean_style = "medium"

    rows = (
        db.query(TopologyOverride)
        .filter(
            TopologyOverride.scope_key == "*",
            TopologyOverride.target_key == pair_key,
            TopologyOverride.override_kind.in_(["link_add", "link_suppress"]),
        )
        .all()
    )
    now = utcnow()

    if clean_action == "restore":
        deleted = 0
        for r in rows:
            db.delete(r)
            deleted += 1
        db.commit()
        return {"status": "restored", "pair_key": pair_key, "deleted": deleted}

    if clean_action == "suppress":
        add_row = next((r for r in rows if r.override_kind == "link_add"), None)
        if add_row is not None:
            db.delete(add_row)
        sup_row = next((r for r in rows if r.override_kind == "link_suppress"), None)
        if sup_row is None:
            sup_row = TopologyOverride(
                scope_key="*",
                override_kind="link_suppress",
                target_key=pair_key,
                suppressed=True,
                updated_by=updated_by[:120],
                updated_at=now,
            )
            db.add(sup_row)
        else:
            sup_row.suppressed = True
            sup_row.updated_by = updated_by[:120]
            sup_row.updated_at = now
        db.commit()
        return {"status": "suppressed", "pair_key": pair_key}

    # action == "add"
    sup_row = next((r for r in rows if r.override_kind == "link_suppress"), None)
    if sup_row is not None:
        db.delete(sup_row)
    add_row = next((r for r in rows if r.override_kind == "link_add"), None)
    clean_label = (label or "Enlace manual").strip()[:120]
    directional = f"{src}->{dst}"[:180]
    if add_row is None:
        add_row = TopologyOverride(
            scope_key="*",
            override_kind="link_add",
            target_key=pair_key,
            custom_label=directional,
            link_label=clean_label,
            link_style=clean_style,
            suppressed=False,
            updated_by=updated_by[:120],
            updated_at=now,
        )
        db.add(add_row)
    else:
        add_row.custom_label = directional
        add_row.link_label = clean_label
        add_row.link_style = clean_style
        add_row.suppressed = False
        add_row.updated_by = updated_by[:120]
        add_row.updated_at = now
    db.commit()
    return {
        "status": "added",
        "pair_key": pair_key,
        "source_id": src,
        "target_id": dst,
        "label": clean_label,
        "style": clean_style,
    }


def _extract_json_block(text: str) -> Optional[Dict[str, Any]]:
    raw = (text or "").strip()
    if not raw:
        return None
    raw = re.sub(r"^```(?:json)?\s*", "", raw, flags=re.IGNORECASE)
    raw = re.sub(r"\s*```$", "", raw)
    start = raw.find("{")
    end = raw.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        parsed = json.loads(raw[start : end + 1])
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


async def infer_topology_with_ai_async(
    db: Session,
    scope_type: str = "global_cpd",
    scope_target_id: Optional[int] = None,
    apply_directly: bool = False,
    updated_by: str = "ai_infer",
) -> Dict[str, Any]:
    schema = build_analyzed_network_schema(
        db=db,
        scope_type=scope_type,
        scope_target_id=scope_target_id,
        collapse_endpoints=False,
    )
    node_meta, _, _, links_suppress = _load_topology_overrides(db, scope_type, scope_target_id)
    existing_pairs = {
        _canonical_pair_key(str(e.get("source_id") or ""), str(e.get("target_id") or ""))
        for e in schema.get("edges") or []
    }
    nodes = list(schema.get("nodes") or [])
    nodes_by_id = {str(n.get("id") or ""): n for n in nodes}

    snapshots = (
        db.query(AiPassiveDiscoverySnapshot)
        .filter(AiPassiveDiscoverySnapshot.status == "completed")
        .order_by(AiPassiveDiscoverySnapshot.id.desc())
        .limit(20)
        .all()
    )
    passive_evidence: List[Dict[str, Any]] = []
    for snap in snapshots:
        fdb_data = snap.snmp_arp_fdb or {}
        if fdb_data or snap.inferred_dependencies:
            passive_evidence.append(
                {
                    "asset_id": snap.asset_id,
                    "collector": snap.collector_type,
                    "fdb_entries": (fdb_data.get("fdb_entries") or [])[:120] if isinstance(fdb_data, dict) else [],
                    "arp_entries": (fdb_data.get("arp_entries") or [])[:25] if isinstance(fdb_data, dict) else [],
                    "inferred_dependencies": (snap.inferred_dependencies or [])[:20],
                }
            )

    override_history = [
        {
            "kind": r.override_kind,
            "target_key": r.target_key,
            "layer_key": r.layer_key,
            "device_kind": r.device_kind,
            "suppressed": bool(r.suppressed),
        }
        for r in db.query(TopologyOverride)
        .filter(TopologyOverride.override_kind.in_(["node_meta", "link_add", "link_suppress"]))
        .order_by(TopologyOverride.id.desc())
        .limit(80)
        .all()
    ]

    # Sugerencias deterministas base (siempre disponibles y fallback si no hay LLM)
    det_node_suggestions: List[Dict[str, Any]] = []
    det_link_suggestions: List[Dict[str, Any]] = []

    subnet_nodes = [n for n in nodes if str(n.get("id") or "").startswith("SUB_")]
    core_or_access = [
        n
        for n in nodes
        if n.get("layer_key") in {"core_distribution", "access_switching"}
    ]
    gateway_ips: Set[str] = set()
    for s in db.query(CmdbSubnet).all():
        if s.gateway:
            gateway_ips.add(str(s.gateway).strip())

    for n in nodes:
        nid = str(n.get("id") or "")
        if nid in node_meta or n.get("is_cluster_group"):
            continue
        text = f"{n.get('code', '')} {n.get('name', '')}".lower()
        ips = {str(ip).strip() for ip in (n.get("ips") or [])}
        # Detectar falsos firewalls/perímetro (ej. macbook, desktop, printer sin IP de gateway)
        if n.get("layer_key") == "wan_perimetro" and not (ips & gateway_ips):
            if any(k in text for k in ("macbook", "mcbook", "laptop", "portatil", "portátil")):
                det_node_suggestions.append(
                    {
                        "node_id": nid,
                        "label": f"{n.get('code')} · {n.get('name')}",
                        "layer_key": "endpoints_and_iot",
                        "device_kind": "laptop",
                        "reason": "Nombre de portátil sin IP de gateway; reclasificar de Perímetro a Endpoints.",
                    }
                )
            elif any(k in text for k in ("printer", "impresora", "epson", "hp-laser", "ricoh", "canon")):
                det_node_suggestions.append(
                    {
                        "node_id": nid,
                        "label": f"{n.get('code')} · {n.get('name')}",
                        "layer_key": "endpoints_and_iot",
                        "device_kind": "printer",
                        "reason": "Impresora clasificada en Perímetro sin IP de gateway.",
                    }
                )
            elif any(k in text for k in ("pc-", "workstation", "desktop", "imac", "cliente")):
                det_node_suggestions.append(
                    {
                        "node_id": nid,
                        "label": f"{n.get('code')} · {n.get('name')}",
                        "layer_key": "endpoints_and_iot",
                        "device_kind": "workstation",
                        "reason": "Estación de trabajo sin IP de gateway en capa Perímetro.",
                    }
                )

        # Switches de acceso huérfanos -> sugerir enlace hacia switch core o gateway de su subred
        if n.get("layer_key") == "access_switching":
            has_uplink = any(
                (str(e.get("source_id")) == nid or str(e.get("target_id")) == nid)
                for e in (schema.get("edges") or [])
            )
            if not has_uplink and core_or_access:
                candidate = next(
                    (c for c in core_or_access if c.get("id") != nid and c.get("layer_key") == "core_distribution"),
                    None,
                ) or (subnet_nodes[0] if subnet_nodes else None)
                if candidate is not None:
                    cid = str(candidate.get("id"))
                    pkey = _canonical_pair_key(nid, cid)
                    if pkey not in links_suppress and pkey not in existing_pairs:
                        det_link_suggestions.append(
                            {
                                "source_id": cid,
                                "target_id": nid,
                                "label": "Uplink sugerido",
                                "style": "medium",
                                "reason": f"Switch de acceso '{n.get('code')}' sin enlace upstream visible.",
                            }
                        )

    # Evidencias FDB pasivas no reflejadas aún en edges
    node_by_asset_id = {
        int(n["asset_id"]): str(n["id"])
        for n in nodes
        if n.get("asset_id") is not None
    }
    for ev in passive_evidence:
        src_nid = node_by_asset_id.get(int(ev.get("asset_id") or 0))
        if not src_nid:
            continue
        raw_fdb = ev.get("fdb_entries") or []
        fdb_counts: Dict[str, int] = {}
        for fe in raw_fdb:
            if isinstance(fe, dict):
                ifn = str(fe.get("if_name") or "")
                fdb_counts[ifn] = fdb_counts.get(ifn, 0) + 1
        for fdb in raw_fdb:
            if not isinstance(fdb, dict):
                continue
            ifn = str(fdb.get("if_name") or "")
            if fdb_counts.get(ifn, 0) > 4:
                continue
            dst_aid = fdb.get("asset_id")
            if not dst_aid:
                continue
            dst_nid = node_by_asset_id.get(int(dst_aid))
            if not dst_nid or dst_nid == src_nid:
                continue
            pkey = _canonical_pair_key(src_nid, dst_nid)
            if pkey not in links_suppress and pkey not in existing_pairs:
                det_link_suggestions.append(
                    {
                        "source_id": src_nid,
                        "target_id": dst_nid,
                        "label": f"FDB p.{fdb.get('bridge_port', '?')}",
                        "style": "thin",
                        "reason": f"Tabla MAC FDB SNMP detectó MAC {fdb.get('mac', '')} en puerto acceso.",
                    }
                )

    llm_node_suggestions: List[Dict[str, Any]] = []
    llm_link_suggestions: List[Dict[str, Any]] = []
    mode = "deterministic"

    try:
        cfg = get_or_create_ai_settings(db)
        compact_nodes = [
            {
                "id": n.get("id"),
                "code": n.get("code"),
                "name": n.get("name"),
                "layer_key": n.get("layer_key"),
                "device_kind": n.get("device_kind"),
                "ips": (n.get("ips") or [])[:3],
            }
            for n in nodes[:60]
            if not n.get("is_cluster_group")
        ]
        prompt_payload = sanitize_context_payload(
            {
                "nodes": compact_nodes,
                "passive_evidence": passive_evidence[:10],
                "operator_override_history": override_history[:40],
                "existing_pair_count": len(existing_pairs),
            }
        )
        system_prompt = (
            "Eres un arquitecto de redes NOC analizando topología de RackDoc. "
            "Devuelve EXCLUSIVAMENTE un objeto JSON válido con las claves exactas "
            '{"node_suggestions": [{"node_id": "...", "layer_key": "...", "device_kind": "...", "reason": "..."}], '
            '"link_suggestions": [{"source_id": "...", "target_id": "...", "label": "...", "style": "thin|medium|thick", "reason": "..."}]}. '
            f"Capas válidas: {sorted(VALID_LAYER_KEYS)}. "
            f"Tipos válidos: {sorted(VALID_DEVICE_KINDS)}. "
            "Respeta estrictamente las correcciones previas del operador en operator_override_history."
        )
        raw_text, provider_used, _model_used = await invoke_llm_async(
            cfg,
            system_prompt,
            [{"role": "user", "content": json.dumps(prompt_payload, ensure_ascii=False)}],
        )
        parsed = _extract_json_block(raw_text)
        if parsed is not None:
            mode = f"llm:{provider_used}"
            llm_node_suggestions = list(parsed.get("node_suggestions") or [])
            llm_link_suggestions = list(parsed.get("link_suggestions") or [])
    except Exception:
        mode = "deterministic"

    # Unificar, validar y filtrar respetando node_meta y link_suppress
    merged_nodes: Dict[str, Dict[str, Any]] = {}
    for s in det_node_suggestions + llm_node_suggestions:
        if not isinstance(s, dict):
            continue
        nid = str(s.get("node_id") or "").strip()
        if not nid or nid not in nodes_by_id or nid in node_meta:
            continue
        lk = str(s.get("layer_key") or "").strip()
        dk = str(s.get("device_kind") or "").strip()
        if lk and lk not in VALID_LAYER_KEYS:
            lk = ""
        if dk and dk not in VALID_DEVICE_KINDS:
            dk = ""
        if not lk and not dk:
            continue
        nobj = nodes_by_id[nid]
        merged_nodes[nid] = {
            "node_id": nid,
            "label": str(s.get("label") or f"{nobj.get('code', '')} · {nobj.get('name', '')}").strip(),
            "layer_key": lk or str(nobj.get("layer_key") or ""),
            "device_kind": dk or str(nobj.get("device_kind") or ""),
            "reason": str(s.get("reason") or "Clasificación sugerida según nombre/rol de red.")[:220],
        }

    merged_links: Dict[str, Dict[str, Any]] = {}
    for s in det_link_suggestions + llm_link_suggestions:
        if not isinstance(s, dict):
            continue
        src = str(s.get("source_id") or "").strip()
        dst = str(s.get("target_id") or "").strip()
        if not src or not dst or src == dst:
            continue
        if src not in nodes_by_id or dst not in nodes_by_id:
            continue
        pkey = _canonical_pair_key(src, dst)
        if pkey in links_suppress or pkey in existing_pairs:
            continue
        style = str(s.get("style") or "medium").strip().lower()
        if style not in {"thin", "medium", "thick", "dotted"}:
            style = "medium"
        merged_links[pkey] = {
            "source_id": src,
            "target_id": dst,
            "label": str(s.get("label") or "Enlace inferido")[:120],
            "style": style,
            "reason": str(s.get("reason") or "Inferencia topológica por evidencia pasiva/subred.")[:220],
        }

    final_nodes = list(merged_nodes.values())[:25]
    final_links = list(merged_links.values())[:25]

    applied_count = 0
    if apply_directly:
        for ns in final_nodes:
            upsert_topology_node_override(
                db=db,
                node_id=ns["node_id"],
                layer_key=ns["layer_key"],
                device_kind=ns["device_kind"],
                updated_by=updated_by,
            )
            applied_count += 1
        for ls in final_links:
            upsert_topology_link_override(
                db=db,
                source_id=ls["source_id"],
                target_id=ls["target_id"],
                action="add",
                label=ls["label"],
                style=ls["style"],
                updated_by=updated_by,
            )
            applied_count += 1

    return {
        "mode": mode,
        "applied": applied_count,
        "node_suggestions": final_nodes,
        "link_suggestions": final_links,
        "history_respected": {
            "node_meta_count": len(node_meta),
            "suppressed_links_count": len(links_suppress),
        },
    }

