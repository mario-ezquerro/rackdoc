"""
Suite CI de Calidad Topológica y Motores Scanopy (`test_topology_layout_quality.py`):
- Garantiza 0 solapes de cajas en las 4 perspectivas (`l2_physical`, `l3_logical`, `workloads`, `applications`)
- Verifica detección Tarjan de anillos L2 (`>= 5` nodos) y metadatos de velocidad/puerto
- Verifica algoritmo multi-switch FDB `resolve_closest_fdb_ports`
- Verifica catálogo IT + OT/Industrial (`service_catalog.py`)
"""

from typing import Dict
from fastapi.testclient import TestClient

from app.services.passive_discovery_service import resolve_closest_fdb_ports
from app.services.service_catalog import has_ot_protocols, identify_services_from_ports


def _rects_overlap(a: dict, b: dict) -> bool:
    ax1, ay1 = float(a["x"]), float(a["y"])
    ax2, ay2 = ax1 + float(a["width"]), ay1 + float(a["height"])
    bx1, by1 = float(b["x"]), float(b["y"])
    bx2, by2 = bx1 + float(b["width"]), by1 + float(b["height"])
    return not (ax2 <= bx1 or bx2 <= ax1 or ay2 <= by1 or by2 <= ay1)


def test_service_catalog_identifies_it_and_ot_industrial_protocols() -> None:
    ot_svcs = identify_services_from_ports([502, 4840, 47808, 102, 5432])
    names = {s["name"] for s in ot_svcs}
    assert "Modbus TCP" in names
    assert "OPC UA" in names
    assert "BACnet/IP" in names
    assert "Siemens S7comm / ISO-TSAP" in names
    assert "PostgreSQL" in names
    assert has_ot_protocols([502, 80]) is True
    assert has_ot_protocols([80, 443, 5432]) is False


def test_resolve_closest_fdb_ports_prefers_access_over_core_trunk() -> None:
    mac_host = "AA:BB:CC:11:22:33"
    core_trunk_macs = {f"00:11:22:33:44:{i:02X}" for i in range(12)} | {mac_host}
    port_macs = {
        (1, "Te1/0/1"): core_trunk_macs,  # Core trunk ve 13 MACs
        (2, "Gi1/0/5"): {mac_host},       # Switch de acceso ve solo 1 MAC
    }
    closest = resolve_closest_fdb_ports(port_macs, lldp_trunk_ports={(1, "Te1/0/1")})
    assert closest[mac_host] == (2, "Gi1/0/5")


def test_topology_v4_perspectives_zero_overlap_and_ring_detection(
    client: TestClient,
    editor_headers: Dict[str, str],
    viewer_headers: Dict[str, str],
) -> None:
    # Crear 5 switches en anillo lógico confirmado para validar Tarjan + L2 + cero solapes
    sw_codes = [f"SW-RING-Q{i}" for i in range(1, 6)]
    sw_ids = []
    for idx, code in enumerate(sw_codes, start=1):
        resp = client.post(
            "/api/v1/cmdb/assets",
            headers=editor_headers,
            json={
                "code": code,
                "name": f"Switch Anillo {idx}",
                "hostname": code.lower(),
                "asset_class": "network_security",
                "environment": "production",
                "criticality": "high",
                "ip_addresses": [
                    {
                        "ip_address": f"10.220.1.{idx}",
                        "subnet_mask": "255.255.255.0",
                        "ip_role": "mgmt_heartbeat",
                        "interface_name": "Vlan1",
                    }
                ],
            },
        )
        assert resp.status_code == 200, resp.text
        created = next(a for a in resp.json()["assets"] if a["code"] == code)
        sw_ids.append(created["id"])

    # Conectar en bucle cerrado de 5 nodos (1->2->3->4->5->1) usando manual_override
    schema_all = client.get(
        "/api/v1/ai-agent/network-schema?scope_type=global_cpd&collapse_endpoints=false",
        headers=viewer_headers,
    ).json()
    node_id_by_code = {n["code"]: n["id"] for n in schema_all["nodes"]}
    ring_pairs = [(sw_codes[i], sw_codes[(i + 1) % 5]) for i in range(5)]

    try:
        for u_code, v_code in ring_pairs:
            r_add = client.post(
                "/api/v1/ai-agent/network-schema/link-override",
                headers=editor_headers,
                json={
                    "source_id": node_id_by_code[u_code],
                    "target_id": node_id_by_code[v_code],
                    "action": "add",
                    "label": "10G Ring Fiber",
                    "style": "thick",
                },
            )
            assert r_add.status_code == 200, r_add.text

        for view_mode in ("l2_physical", "l3_logical", "workloads", "applications"):
            resp = client.get(
                f"/api/v1/ai-agent/network-schema?scope_type=global_cpd&view_mode={view_mode}&collapse_endpoints=false",
                headers=viewer_headers,
            )
            assert resp.status_code == 200, resp.text
            data = resp.json()
            assert data["view_mode"] == view_mode
            assert "containers" in data
            nodes = data["nodes"]
            # Ninguna pareja de tarjetas calculadas por el backend debe solaparse
            for i in range(len(nodes)):
                for j in range(i + 1, len(nodes)):
                    assert not _rects_overlap(nodes[i], nodes[j]), (
                        f"Solape en {view_mode}: {nodes[i]['id']} vs {nodes[j]['id']}"
                    )

            if view_mode == "l2_physical":
                ring_sets = [set(r) for r in data.get("detected_rings", [])]
                expected_ring = {node_id_by_code[c] for c in sw_codes}
                assert any(expected_ring.issubset(rs) for rs in ring_sets)
                assert all("speed_mbps" in e and "source_port" in e for e in data["edges"])
    finally:
        for u_code, v_code in ring_pairs:
            client.post(
                "/api/v1/ai-agent/network-schema/link-override",
                headers=editor_headers,
                json={
                    "source_id": node_id_by_code[u_code],
                    "target_id": node_id_by_code[v_code],
                    "action": "restore",
                },
            )
