"""Pruebas de `4. Red & Host`, `8. Alarmas SRE` (5 columnas + borrado) y Webhooks Ansible/Prometheus."""

from typing import Dict
from fastapi.testclient import TestClient


def test_network_hosts_and_sre_alarms_crud(
    client: TestClient, admin_headers: Dict[str, str]
) -> None:
    """
    Verifica el overview unificado de `4. Red & Host` y `8. Alarmas SRE`:
    - Presencia de `hosts` con `overall_alarm_state` y `known_users` (columna 5).
    - Alta y borrado (`DELETE`) de `HostGroup`, `AlertContact` y `AlertContactGroup`.
    """
    ov_resp = client.get("/api/v1/network-hosts/overview", headers=admin_headers)
    assert ov_resp.status_code == 200, ov_resp.text
    ov = ov_resp.json()
    assert "hosts" in ov
    assert "known_directory_users" in ov
    assert isinstance(ov["known_directory_users"], list)

    # 1. Crear y borrar Contacto SRE
    c_resp = client.post(
        "/api/v1/network-hosts/alert-contacts",
        headers=admin_headers,
        json={
            "code": "USR-PYTEST-01",
            "full_name": "Laura Guardia SRE",
            "email": "laura.sre@rackdoc.test",
            "schedule_period": "24x7",
        },
    )
    assert c_resp.status_code == 200, c_resp.text
    contact = next(
        x for x in c_resp.json()["alert_contacts"] if x["code"] == "USR-PYTEST-01"
    )

    # 2. Crear Grupo de Guardia con ese miembro
    cg_resp = client.post(
        "/api/v1/network-hosts/alert-contact-groups",
        headers=admin_headers,
        json={
            "code": "CG-PYTEST-GUARDIA",
            "name": "Guardia SRE Pytest",
            "group_email": "guardia-pytest@rackdoc.test",
            "member_contact_ids": [contact["id"]],
        },
    )
    assert cg_resp.status_code == 200, cg_resp.text
    cg = next(
        g for g in cg_resp.json()["alert_contact_groups"] if g["code"] == "CG-PYTEST-GUARDIA"
    )
    assert contact["id"] in cg["member_contact_ids"]

    # 3. Crear Grupo de Hosts
    hg_resp = client.post(
        "/api/v1/network-hosts/host-groups",
        headers=admin_headers,
        json={
            "code": "HG-PYTEST-CORE",
            "name": "Core Routers Pytest",
            "category": "network",
        },
    )
    assert hg_resp.status_code == 200, hg_resp.text
    hg = next(g for g in hg_resp.json()["host_groups"] if g["code"] == "HG-PYTEST-CORE")

    # 4. Borrar Contacto -> debe limpiarse automáticamente de member_contact_ids del grupo
    del_c = client.delete(
        f"/api/v1/network-hosts/alert-contacts/{contact['id']}",
        headers=admin_headers,
    )
    assert del_c.status_code == 200
    cg_after = next(
        g for g in del_c.json()["alert_contact_groups"] if g["id"] == cg["id"]
    )
    assert contact["id"] not in cg_after["member_contact_ids"]

    # 5. Borrar Grupo de Guardia y Grupo de Hosts
    assert (
        client.delete(
            f"/api/v1/network-hosts/alert-contact-groups/{cg['id']}",
            headers=admin_headers,
        ).status_code
        == 200
    )
    assert (
        client.delete(
            f"/api/v1/network-hosts/host-groups/{hg['id']}",
            headers=admin_headers,
        ).status_code
        == 200
    )


def test_automation_webhooks_prometheus_metrics_and_ai_context(
    client: TestClient,
    automation_headers: Dict[str, str],
) -> None:
    """Verifica autenticación por `X-API-Key`, alta Ansible, `/metrics` Prometheus y `/ai-context`."""
    # Sin X-API-Key debe rechazar con 401
    assert client.get("/api/v1/metrics").status_code == 401

    upsert_resp = client.post(
        "/api/v1/automation/webhook/host-upsert",
        headers=automation_headers,
        json={
            "code": "ANSIBLE-WEB-01",
            "name": "Frontend Nginx Ansible",
            "hostname": "ansible-web-01",
            "fqdn": "ansible-web-01.corp.local",
            "primary_ip": "10.252.30.10",
            "asset_class": "virtual_machine",
            "host_groups": ["HG-WEB-AUTO"],
            "exporters": [{"type": "node_exporter", "port": 9100}],
        },
    )
    assert upsert_resp.status_code == 200, upsert_resp.text

    metrics_resp = client.get("/api/v1/metrics", headers=automation_headers)
    assert metrics_resp.status_code == 200
    assert "rackdoc_" in metrics_resp.text

    ai_resp = client.get("/api/v1/automation/ai-context", headers=automation_headers)
    assert ai_resp.status_code == 200
    assert "ANSIBLE-WEB-01" in ai_resp.text


def test_tech_stack_batch_layout_endpoint(
    client: TestClient,
    admin_headers: Dict[str, str],
) -> None:
    """Verifica `PUT /api/v1/network-hosts/tech-stacks/{stack_id}/layout` en lote."""
    # Crear 2 activos y un TechStack con 2 nodos
    asset_ids = []
    for code in ("STK-BATCH-A", "STK-BATCH-B"):
        a_resp = client.post(
            "/api/v1/cmdb/assets",
            headers=admin_headers,
            json={
                "code": code,
                "name": f"Nodo {code}",
                "asset_class": "virtual_machine",
                "environment": "production",
                "criticality": "medium",
            },
        )
        assert a_resp.status_code == 200, a_resp.text
        created = next(a for a in a_resp.json()["assets"] if a["code"] == code)
        asset_ids.append(created["id"])

    st_resp = client.post(
        "/api/v1/network-hosts/tech-stacks",
        headers=admin_headers,
        json={"code": "STACK-BATCH-TEST", "name": "Stack Batch Test"},
    )
    assert st_resp.status_code == 200, st_resp.text
    stack = next(s for s in st_resp.json()["tech_stacks"] if s["code"] == "STACK-BATCH-TEST")
    stack_id = stack["id"]

    for idx, aid in enumerate(asset_ids):
        n_resp = client.post(
            "/api/v1/network-hosts/tech-stacks/nodes",
            headers=admin_headers,
            json={
                "stack_id": stack_id,
                "asset_id": aid,
                "role_layer": "services_apps",
                "custom_label": f"Node {idx}",
                "pos_x": 0.1,
                "pos_y": 0.1,
            },
        )
        assert n_resp.status_code == 200, n_resp.text

    ov = client.get("/api/v1/network-hosts/overview", headers=admin_headers).json()
    stack_now = next(s for s in ov["tech_stacks"] if s["id"] == stack_id)
    node_ids = [n["id"] for n in stack_now["nodes"]]
    assert len(node_ids) == 2

    batch_resp = client.put(
        f"/api/v1/network-hosts/tech-stacks/{stack_id}/layout",
        headers=admin_headers,
        json={
            "positions": [
                {"node_id": node_ids[0], "pos_x": 0.25, "pos_y": 0.35},
                {"node_id": node_ids[1], "pos_x": 0.65, "pos_y": 0.72},
            ],
            "canvas_boxes": [
                {
                    "id": "z1",
                    "title": "Zona Auto",
                    "pos_x": 0.05,
                    "pos_y": 0.05,
                    "width_rel": 0.8,
                    "height_rel": 0.8,
                    "color_hex": "#2563EB",
                }
            ],
            "map_scale": 1.15,
        },
    )
    assert batch_resp.status_code == 200, batch_resp.text
    updated_stack = next(s for s in batch_resp.json()["tech_stacks"] if s["id"] == stack_id)
    pos_by_id = {n["id"]: (n["pos_x"], n["pos_y"]) for n in updated_stack["nodes"]}
    assert pos_by_id[node_ids[0]] == (0.25, 0.35)
    assert pos_by_id[node_ids[1]] == (0.65, 0.72)
    assert updated_stack["map_scale"] == 1.15
    assert len(updated_stack["canvas_boxes"]) == 1


def test_native_ro_connectors_proxmox_docker_unifi_sync(
    client: TestClient,
    admin_headers: Dict[str, str],
    monkeypatch,
) -> None:
    """Verifica sincronización RO de Proxmox VE, Docker Engine y UniFi Controller con HTTP mock."""
    from app.services import infra_connectors_service

    class _FakeResp:
        def __init__(self, payload, status_code=200):
            self._payload = payload
            self.status_code = status_code

        def raise_for_status(self):
            if self.status_code >= 400:
                raise RuntimeError(f"HTTP {self.status_code}")

        def json(self):
            return self._payload

    class _FakeHttpxClient:
        def __init__(self, *args, **kwargs):
            self.cookies = {}

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, **kwargs):
            return _FakeResp({"data": {"ticket": "PVE-TICKET"}})

        def get(self, url, **kwargs):
            if "/api2/json/cluster/resources" in url:
                return _FakeResp(
                    {
                        "data": [
                            {"type": "node", "node": "pve01", "status": "online"},
                            {"type": "qemu", "vmid": 101, "name": "vm-pve-app", "node": "pve01", "status": "running"},
                            {"type": "lxc", "vmid": 102, "name": "ct-pve-db", "node": "pve01", "status": "running"},
                        ]
                    }
                )
            if "/containers/json" in url:
                return _FakeResp(
                    [
                        {
                            "Id": "abcdef1234567890",
                            "Names": ["/rackdoc-prometheus"],
                            "Image": "prom/prometheus:latest",
                            "State": "running",
                            "Ports": [{"PublicPort": 9090, "PrivatePort": 9090, "Type": "tcp"}],
                        }
                    ]
                )
            if "/stat/device" in url:
                return _FakeResp(
                    {
                        "data": [
                            {
                                "name": "USW-Pro-24",
                                "mac": "74:83:c2:01:02:03",
                                "ip": "10.30.1.10",
                                "model": "USW24",
                                "port_table": [{"port_idx": 1, "name": "Port 1", "speed": 10000, "up": True}],
                            }
                        ]
                    }
                )
            if "/stat/sta" in url:
                return _FakeResp(
                    {
                        "data": [
                            {
                                "mac": "aa:bb:cc:44:55:66",
                                "ip": "10.30.1.88",
                                "sw_mac": "74:83:c2:01:02:03",
                                "sw_port": 1,
                            }
                        ]
                    }
                )
            return _FakeResp({}, status_code=404)

    monkeypatch.setattr(infra_connectors_service.httpx, "Client", _FakeHttpxClient)

    for ctype, port, host, expected_min in [
        ("proxmox_ve", 8006, "10.30.1.20", 2),
        ("docker_engine", 2375, "10.30.1.21", 1),
        ("unifi_controller", 8443, "10.30.1.10", 2),
    ]:
        c_resp = client.post(
            "/api/v1/network-hosts/connectors",
            headers=admin_headers,
            json={
                "name": f"Mock {ctype}",
                "connector_type": ctype,
                "endpoint_host": host,
                "endpoint_port": port,
                "auth_username_or_community": "root@pam!ro" if ctype == "proxmox_ve" else "admin",
                "auth_secret": "token-secret",
            },
        )
        assert c_resp.status_code == 200, c_resp.text
        conn_id = next(c["id"] for c in c_resp.json()["connectors"] if c["name"] == f"Mock {ctype}")

        sync_resp = client.post(
            f"/api/v1/network-hosts/connectors/{conn_id}/sync",
            headers=admin_headers,
        )
        assert sync_resp.status_code == 200, sync_resp.text
        synced = next(c for c in sync_resp.json()["connectors"] if c["id"] == conn_id)
        assert synced["last_sync_status"] == "ok"
        assert synced["discovered_items_count"] >= expected_min


