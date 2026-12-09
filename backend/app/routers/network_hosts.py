"""Red y Host: topología lógica, chequeos Nagios, SNMP, avisos y tech-stacks."""

import re
import time
from fastapi import Depends, HTTPException
from sqlalchemy.orm import Session, joinedload
from typing import Optional

from ..database import get_db
from ..models import (
    AlertContact,
    AlertContactGroup,
    AssetCustomChart,
    AssetTelemetryTarget,
    CmdbAsset,
    HostGroup,
    InfraConnector,
    LogicalTopologyLink,
    MaintenanceWindow,
    MonitoredServiceCheck,
    NotificationRoutingRule,
    SmtpAlertConfig,
    TechStackDiagram,
    TechStackEdge,
    TechStackNode,
    TelemetryProfile,
)
from ..schemas import (
    AlertContactGroupInput,
    AlertContactInput,
    AnsibleHostUpsertWebhook,
    AssetCustomChartInput,
    HostGroupInput,
    HostSshCommandInput,
    InfraConnectorInput,
    LogicalLinkInput,
    MaintenanceWindowInput,
    NotificationRoutingRuleInput,
    PromoteCustomChartInput,
    ServiceCheckInput,
    SmtpAlertConfigInput,
    SnmpWalkDiscoveryRequest,
    TechStackDiagramInput,
    TechStackDiagramUpdateInput,
    TechStackEdgeInput,
    TechStackEdgeUpdateInput,
    TechStackNodeInput,
    TechStackNodeMoveInput,
    TechStackBatchLayoutInput,
    TelemetryPreviewQueryInput,
    TelemetryProfileInput,
    TelemetryTargetInput,
    TelemetryTargetProbeInput,
)
from ..routers._common import api_router
from ..services.infra_connectors_service import (
    sync_docker_engine_connector,
    sync_proxmox_ve_connector,
    sync_unifi_controller_connector,
)
from ..services.network_host_service import TIPOS_PUBLICADOS_A_PROMETHEUS, _dispatch_alert_notification, build_network_hosts_overview, ensure_network_hosts_seeded, evaluate_all_network_service_checks, execute_host_ssh_diagnostic, get_asset_telemetry_timeseries, handle_ansible_host_upsert_webhook, run_single_service_check, run_snmp_switch_discovery, sync_prometheus_targets_file
from ..services.telemetry_profiles_service import (
    EXPORTER_PRESETS,
    ensure_telemetry_profiles_seeded,
    evaluate_panel_definition,
    list_asset_available_metrics,
    probe_telemetry_endpoint,
    serialize_custom_chart,
    serialize_telemetry_profile,
    serialize_telemetry_target,
    upsert_telemetry_target_for_asset,
)
from ..time_utils import utcnow

@api_router.get(
    "/network-hosts/overview",
    tags=["Red & Host (Topología Lógica, Nagios, SNMP & Prometheus)"],
    summary="Estado consolidado de '4. Red & Host' (Topología Lógica en 5 Capas + Nagios + SNMP + Conectores + Avisos)",
    description=(
        "Aviso: aunque sea un GET, este endpoint **escribe en la base de datos** (siembra inicial del módulo "
        "y sincronización de contactos de aviso con la lista de usuarios), así que no es idempotente ni "
        "cacheable."
    ),
)
def get_network_hosts_overview_endpoint(sync_ad: bool = False, db: Session = Depends(get_db)):
    return build_network_hosts_overview(db, sync_access_control=sync_ad)


@api_router.get(
    "/network-hosts/telemetry/{asset_id}",
    tags=["Red & Host (Topología Lógica, Nagios, SNMP & Prometheus)"],
    summary="Obtener series temporales desde Prometheus TSDB para gráficas de un Host/VM/Switch",
)
def get_network_host_telemetry_endpoint(
    asset_id: int,
    range_hours: int = 6,
    db: Session = Depends(get_db),
):
    try:
        return get_asset_telemetry_timeseries(db=db, asset_id=asset_id, range_hours=range_hours)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@api_router.post(
    "/network-hosts/hosts",
    tags=["Red & Host (Topología Lógica, Nagios, SNMP & Prometheus)"],
    summary="Dar de alta desde la Web una nueva Máquina Virtual / Host / Contenedor con sus IPs, Hipervisor Padre y Servicios a Monitorizar",
    description=(
        "Asistente Todo-en-Uno: registra la nueva Máquina Virtual, Contenedor o Servidor en '4. Red & Host' y en '6. CMDB', "
        "asigna su IP primaria de Heartbeat y sus IPs adicionales, la enlaza en el Diagrama Lógico a su Hipervisor/Servidor del Rack, "
        "la añade a los HostGroups indicados, crea todos sus servicios/exporters (HTTPS+SSL, Apache, Nginx, Docker, PostgreSQL, SSH, "
        "Node/Windows Exporter) y actualiza al instante Prometheus SD."
    ),
)
def create_network_host_with_services_endpoint(
    payload: AnsibleHostUpsertWebhook,
    db: Session = Depends(get_db),
):
    try:
        res = handle_ansible_host_upsert_webhook(db=db, payload=payload.model_dump())
        return {
            "created_host": res,
            "overview": build_network_hosts_overview(db),
        }
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@api_router.post(
    "/network-hosts/service-checks",
    tags=["Red & Host (Topología Lógica, Nagios, SNMP & Prometheus)"],
    summary="Añadir un nuevo Heartbeat o Chequeo de Servicio (HTTP, HTTPS+SSL, ICMP, TCP, UDP, SSH, SNMP, Apache, Nginx, Docker, BBDD)",
    description=(
        "Seis transportes están implementados a nivel de protocolo: `icmp`, `tcp`, `udp`, `ssh`, "
        "`http`/`https` (código de estado, palabra clave y días restantes del certificado) y `snmp`.\n\n"
        "Los tipos por servicio (`apache`, `nginx`, `haproxy`, `docker`, `proxmox`, `vmware`, `postgres`, "
        "`mysql`, `redis`, `node_exporter`, `windows_exporter`) son una **comprobación TCP del puerto**, más el "
        "raspado real de métricas cuando el agente las expone (node_exporter :9100/metrics, "
        "windows_exporter :9182/metrics, nginx_status, apache server-status?auto). No hablan el protocolo "
        "nativo del servicio ni autentican contra él. Un `check_type` no reconocido se comprueba por `icmp`."
    ),
)
def create_service_check_endpoint(payload: ServiceCheckInput, db: Session = Depends(get_db)):
    asset = db.query(CmdbAsset).filter(CmdbAsset.id == payload.asset_id).first()
    if not asset:
        raise HTTPException(status_code=404, detail="El Host/VM indicado no existe.")
    chk = MonitoredServiceCheck(
        asset_id=payload.asset_id,
        service_name=payload.service_name.strip(),
        check_type=payload.check_type.strip().lower(),
        target_ip_or_url=payload.target_ip_or_url.strip(),
        port=payload.port,
        expected_status_code=payload.expected_status_code,
        expected_string=payload.expected_string,
        max_check_attempts=max(1, payload.max_check_attempts),
        check_config=payload.check_config or {},
        is_primary_heartbeat=payload.is_primary_heartbeat,
        nagios_state="OK",
        state_type="HARD",
        current_attempt=1,
        enabled=payload.enabled,
        last_checked_at=utcnow(),
        last_state_change_at=utcnow(),
    )
    db.add(chk)
    db.commit()
    db.refresh(chk)
    run_single_service_check(db=db, chk=chk, asset=asset)
    sync_prometheus_targets_file(db)
    return build_network_hosts_overview(db)


@api_router.delete(
    "/network-hosts/service-checks/{check_id}",
    tags=["Red & Host (Topología Lógica, Nagios, SNMP & Prometheus)"],
    summary="Eliminar un Heartbeat o Chequeo de Servicio",
)
def delete_service_check_endpoint(check_id: int, db: Session = Depends(get_db)):
    chk = db.query(MonitoredServiceCheck).filter(MonitoredServiceCheck.id == check_id).first()
    if not chk:
        raise HTTPException(status_code=404, detail="Chequeo no encontrado.")
    db.delete(chk)
    db.commit()
    sync_prometheus_targets_file(db)
    return build_network_hosts_overview(db)


@api_router.post(
    "/network-hosts/service-checks/{check_id}/run",
    tags=["Red & Host (Topología Lógica, Nagios, SNMP & Prometheus)"],
    summary="Ejecutar al instante un chequeo de servicio o Heartbeat concreto",
)
def run_single_service_check_endpoint(check_id: int, db: Session = Depends(get_db)):
    chk = db.query(MonitoredServiceCheck).filter(MonitoredServiceCheck.id == check_id).first()
    if not chk:
        raise HTTPException(status_code=404, detail="Chequeo no encontrado.")
    asset = db.query(CmdbAsset).options(joinedload(CmdbAsset.ip_addresses)).filter(CmdbAsset.id == chk.asset_id).first()
    if not asset:
        raise HTTPException(status_code=404, detail="Host asociado no encontrado.")
    res = run_single_service_check(db=db, chk=chk, asset=asset)
    return {"check_result": res, "overview": build_network_hosts_overview(db)}


@api_router.post(
    "/network-hosts/run-all-checks",
    tags=["Red & Host (Topología Lógica, Nagios, SNMP & Prometheus)"],
    summary="Ejecutar todos los Heartbeats y Chequeos de Servicio activos en lote",
)
def run_all_service_checks_endpoint(db: Session = Depends(get_db)):
    batch = evaluate_all_network_service_checks(db)
    return {"batch": batch, "overview": build_network_hosts_overview(db)}


@api_router.post(
    "/network-hosts/snmp-discover",
    tags=["Red & Host (Topología Lógica, Nagios, SNMP & Prometheus)"],
    summary="Comprobar un Switch por SNMP y darlo de alta en la CMDB (el inventario de bocas NO está implementado)",
    description=(
        "Envía un GetRequest SNMP real (v1/v2c/v3) al puerto 161/UDP sobre un OID configurable "
        "(1.3.6.1.2.1.1.1.0 / sysDescr por defecto). Si el equipo responde, lo da de alta o lo actualiza "
        "como activo de la CMDB con su IP de gestión y devuelve la cadena sysDescr recibida.\n\n"
        "**NO IMPLEMENTADO**: el recorrido de bocas (IF-MIB) y de vecinos (LLDP-MIB). La tabla "
        "`switch_snmp_ports` existe en el esquema pero no se escribe en ningún punto del código, así que "
        "`discovered_ports_count` y `lldp_neighbors_count` valen siempre 0 y no hay bocas que sincronizar "
        "con el Rack Editor. Ver 'Estado de implementación' en el README."
    ),
)
def snmp_switch_discover_endpoint(payload: SnmpWalkDiscoveryRequest, db: Session = Depends(get_db)):
    res = run_snmp_switch_discovery(
        db=db,
        target_ip=payload.target_ip,
        community=payload.community,
        snmp_version=payload.snmp_version,
        port=payload.port,
        asset_id=payload.asset_id,
        rack_device_id=payload.rack_device_id,
        sync_ports_to_rack_device=payload.sync_ports_to_rack_device,
    )
    return {"discovery": res, "overview": build_network_hosts_overview(db)}


@api_router.post(
    "/network-hosts/logical-links",
    tags=["Red & Host (Topología Lógica, Nagios, SNMP & Prometheus)"],
    summary="Añadir un Enlace Lógico de Conexión en el Diagrama Lógico",
)
def create_logical_link_endpoint(payload: LogicalLinkInput, db: Session = Depends(get_db)):
    if payload.source_asset_id == payload.target_asset_id:
        raise HTTPException(status_code=400, detail="El nodo origen y destino deben ser distintos.")
    lnk = LogicalTopologyLink(
        source_asset_id=payload.source_asset_id,
        target_asset_id=payload.target_asset_id,
        link_type=payload.link_type,
        source_interface=payload.source_interface,
        target_interface=payload.target_interface,
        protocol_label=payload.protocol_label,
        vlan_id=payload.vlan_id,
        bandwidth_mbps=payload.bandwidth_mbps,
        status="UP",
        auto_discovered=False,
        notes=payload.notes,
    )
    db.add(lnk)
    db.commit()
    return build_network_hosts_overview(db)


@api_router.delete(
    "/network-hosts/logical-links/{link_id}",
    tags=["Red & Host (Topología Lógica, Nagios, SNMP & Prometheus)"],
    summary="Eliminar un Enlace Lógico del Diagrama",
)
def delete_logical_link_endpoint(link_id: int, db: Session = Depends(get_db)):
    lnk = db.query(LogicalTopologyLink).filter(LogicalTopologyLink.id == link_id).first()
    if not lnk:
        raise HTTPException(status_code=404, detail="Enlace lógico no encontrado.")
    db.delete(lnk)
    db.commit()
    return build_network_hosts_overview(db)


@api_router.post(
    "/network-hosts/connectors",
    tags=["Red & Host (Topología Lógica, Nagios, SNMP & Prometheus)"],
    summary="Registrar un nuevo Conector de Infraestructura (Proxmox, VMware, Docker, Apache, Nginx, PostgreSQL, MySQL, SNMP, Exporters)",
    description=(
        "Da de alta el endpoint, sus credenciales y el activo de la CMDB al que pertenece. Registrar un "
        "conector **no comprueba que exista**: no se abre ninguna conexión contra él.\n\n"
        "Los conectores de tipo `node_exporter`, `windows_exporter` y `haproxy_stats` quedan escritos en los "
        "ficheros de descubrimiento dinámico de Prometheus, que sí los raspa de verdad cada 15 s."
    ),
)
def create_infra_connector_endpoint(payload: InfraConnectorInput, db: Session = Depends(get_db)):
    conn = InfraConnector(
        name=payload.name.strip(),
        connector_type=payload.connector_type.strip(),
        endpoint_host=payload.endpoint_host.strip(),
        endpoint_port=payload.endpoint_port,
        auth_username_or_community=payload.auth_username_or_community,
        auth_secret=payload.auth_secret,
        linked_asset_id=payload.linked_asset_id,
        linked_rack_device_id=payload.linked_rack_device_id,
        extra_settings=payload.extra_settings or {},
        enabled=payload.enabled,
        # "never" es el valor del vocabulario de la columna para "no se ha
        # contactado con el sistema remoto". Dar de alta un conector no comprueba
        # nada, así que no puede nacer en "ok" ni contando un elemento descubierto.
        last_sync_status="never",
        last_sync_at=None,
        last_sync_summary=f"Conector {payload.connector_type} registrado (sin comprobar la conexión).",
        discovered_items_count=0,
    )
    db.add(conn)
    db.commit()
    sync_prometheus_targets_file(db)
    return build_network_hosts_overview(db)


@api_router.post(
    "/network-hosts/connectors/{connector_id}/sync",
    tags=["Red & Host (Topología Lógica, Nagios, SNMP & Prometheus)"],
    summary="Sincronizar un Conector de Infraestructura en modo Solo-Lectura (SNMP, Proxmox VE, Docker, UniFi, Prometheus)",
    description=(
        "Comportamiento según el tipo de conector:\n\n"
        "- `snmp_switch`: lanza la comprobación SNMP real contra el equipo.\n"
        "- `proxmox_ve` / `proxmox`: consulta `/api2/json/cluster/resources` en modo solo-lectura.\n"
        "- `docker_engine`: consulta `/containers/json?all=1` en modo solo-lectura.\n"
        "- `unifi_controller`: consulta `/api/s/{site}/stat/device` + `stat/sta` en modo solo-lectura.\n"
        "- `node_exporter`, `windows_exporter`, `haproxy_stats`, etc.: publicados en `targets_dynamic.json` para Prometheus.\n"
        "- Resto de tipos propietarios (`vmware_vsphere`, `hyperv`, `kvm_libvirt`, `xcpng`, etc.): permanecen en estado `never`.\n"
    ),
)
def sync_infra_connector_endpoint(connector_id: int, db: Session = Depends(get_db)):
    conn = db.query(InfraConnector).filter(InfraConnector.id == connector_id).first()
    if not conn:
        raise HTTPException(status_code=404, detail="Conector no encontrado.")
    if conn.connector_type == "snmp_switch":
        disc = run_snmp_switch_discovery(
            db=db,
            target_ip=conn.endpoint_host,
            community=conn.auth_username_or_community or "public",
            port=conn.endpoint_port or 161,
            asset_id=conn.linked_asset_id,
            rack_device_id=conn.linked_rack_device_id,
        )
        respondio = disc["snmp_status"] == "online"
        conn.last_sync_status = "ok" if respondio else "error"
        conn.last_sync_at = utcnow()
        conn.discovered_items_count = disc["discovered_ports_count"]
        conn.last_sync_summary = (
            (
                f"Respuesta SNMP correcta de {conn.endpoint_host}. "
                f"Para recorrido completo IF-MIB/LLDP/ARP/FDB usa 10. Agente IA -> Descubrimiento Pasivo RO."
            )
            if respondio
            else f"Sin respuesta SNMP de {conn.endpoint_host}: {disc['detail']}"
        )
    elif conn.connector_type in {"proxmox_ve", "proxmox"}:
        try:
            sync_proxmox_ve_connector(db, conn)
        except Exception as exc:
            conn.last_sync_status = "error"
            conn.last_sync_at = utcnow()
            conn.last_sync_summary = f"Error conectando a Proxmox VE ({conn.endpoint_host}:{conn.endpoint_port}): {exc}"
    elif conn.connector_type in {"docker_engine", "docker"}:
        try:
            sync_docker_engine_connector(db, conn)
        except Exception as exc:
            conn.last_sync_status = "error"
            conn.last_sync_at = utcnow()
            conn.last_sync_summary = f"Error conectando a Docker Engine ({conn.endpoint_host}:{conn.endpoint_port}): {exc}"
    elif conn.connector_type == "unifi_controller":
        try:
            sync_unifi_controller_connector(db, conn)
        except Exception as exc:
            conn.last_sync_status = "error"
            conn.last_sync_at = utcnow()
            conn.last_sync_summary = f"Error conectando a UniFi Controller ({conn.endpoint_host}:{conn.endpoint_port}): {exc}"
    elif conn.connector_type in TIPOS_PUBLICADOS_A_PROMETHEUS:
        conn.last_sync_status = "ok"
        conn.last_sync_at = utcnow()
        conn.last_sync_summary = (
            f"Endpoint {conn.endpoint_host}:{conn.endpoint_port} publicado para Prometheus, "
            f"que lo raspa cada 15 s. RackDoc no lo consulta directamente."
        )
    else:
        conn.last_sync_status = "never"
        conn.last_sync_summary = (
            f"Sin comprobar: la sincronización de conectores de tipo "
            f"'{conn.connector_type}' no está implementada. No se ha contactado con "
            f"{conn.endpoint_host}:{conn.endpoint_port}."
        )
    db.commit()
    sync_prometheus_targets_file(db)
    return build_network_hosts_overview(db)


@api_router.delete(
    "/network-hosts/connectors/{connector_id}",
    tags=["Red & Host (Topología Lógica, Nagios, SNMP & Prometheus)"],
    summary="Eliminar un Conector de Infraestructura",
)
def delete_infra_connector_endpoint(connector_id: int, db: Session = Depends(get_db)):
    conn = db.query(InfraConnector).filter(InfraConnector.id == connector_id).first()
    if not conn:
        raise HTTPException(status_code=404, detail="Conector no encontrado.")
    db.delete(conn)
    db.commit()
    sync_prometheus_targets_file(db)
    return build_network_hosts_overview(db)


@api_router.post(
    "/network-hosts/host-groups",
    tags=["Red & Host (Topología Lógica, Nagios, SNMP & Prometheus)"],
    summary="Crear o actualizar un Grupo de Hosts / Equipos (HostGroup)",
)
def create_or_update_host_group_endpoint(payload: HostGroupInput, db: Session = Depends(get_db)):
    code = payload.code.strip().upper()
    hg = db.query(HostGroup).filter(HostGroup.code == code).first()
    if not hg:
        hg = HostGroup(code=code)
        db.add(hg)
    hg.name = payload.name.strip()
    hg.category = payload.category
    hg.environment = payload.environment
    hg.color_hex = payload.color_hex
    hg.member_asset_ids = payload.member_asset_ids
    hg.description = payload.description
    db.commit()
    return build_network_hosts_overview(db)


@api_router.delete(
    "/network-hosts/host-groups/{group_id}",
    tags=["Red & Host (Topología Lógica, Nagios, SNMP & Prometheus)"],
    summary="Eliminar un Grupo de Hosts (HostGroup)",
)
def delete_host_group_endpoint(group_id: int, db: Session = Depends(get_db)):
    hg = db.query(HostGroup).filter(HostGroup.id == group_id).first()
    if not hg:
        raise HTTPException(status_code=404, detail="Grupo de hosts no encontrado.")
    for r in db.query(NotificationRoutingRule).filter(NotificationRoutingRule.host_group_id == group_id).all():
        db.delete(r)
    db.delete(hg)
    db.commit()
    return build_network_hosts_overview(db, sync_access_control=False)


@api_router.post(
    "/network-hosts/alert-contacts",
    tags=["Red & Host (Topología Lógica, Nagios, SNMP & Prometheus)"],
    summary="Crear o actualizar una Persona / Contacto de Alarma (AlertContact)",
)
def create_or_update_alert_contact_endpoint(payload: AlertContactInput, db: Session = Depends(get_db)):
    code = payload.code.strip().upper()
    c = db.query(AlertContact).filter(AlertContact.code == code).first()
    if not c:
        c = AlertContact(code=code)
        db.add(c)
    c.full_name = payload.full_name.strip()
    c.role_title = payload.role_title
    c.email = payload.email.strip()
    c.phone_or_telegram = payload.phone_or_telegram
    c.personal_webhook_url = payload.personal_webhook_url
    c.schedule_period = payload.schedule_period
    c.notify_on_down = payload.notify_on_down
    c.notify_on_critical = payload.notify_on_critical
    c.notify_on_warning = payload.notify_on_warning
    c.notify_on_unreachable = payload.notify_on_unreachable
    c.notify_on_recovery = payload.notify_on_recovery
    c.active = payload.active
    db.commit()
    return build_network_hosts_overview(db, sync_access_control=False)


@api_router.delete(
    "/network-hosts/alert-contacts/{contact_id}",
    tags=["Red & Host (Topología Lógica, Nagios, SNMP & Prometheus)"],
    summary="Eliminar una Persona / Contacto de Alarma",
)
def delete_alert_contact_endpoint(contact_id: int, db: Session = Depends(get_db)):
    c = db.query(AlertContact).filter(AlertContact.id == contact_id).first()
    if not c:
        raise HTTPException(status_code=404, detail="Contacto no encontrado.")
    for cg in db.query(AlertContactGroup).all():
        mids = list(cg.member_contact_ids or [])
        if contact_id in mids:
            cg.member_contact_ids = [x for x in mids if x != contact_id]
    for r in db.query(NotificationRoutingRule).all():
        cids = list(r.contact_ids or [])
        if contact_id in cids:
            r.contact_ids = [x for x in cids if x != contact_id]
    db.delete(c)
    db.commit()
    return build_network_hosts_overview(db, sync_access_control=False)


@api_router.post(
    "/network-hosts/alert-contact-groups",
    tags=["Red & Host (Topología Lógica, Nagios, SNMP & Prometheus)"],
    summary="Crear o actualizar un Grupo de Personas / Equipo de Guardia (AlertContactGroup)",
)
def create_or_update_alert_contact_group_endpoint(payload: AlertContactGroupInput, db: Session = Depends(get_db)):
    code = payload.code.strip().upper()
    cg = db.query(AlertContactGroup).filter(AlertContactGroup.code == code).first()
    if not cg:
        cg = AlertContactGroup(code=code)
        db.add(cg)
    cg.name = payload.name.strip()
    cg.description = payload.description
    cg.group_email = payload.group_email.strip()
    cg.channel_webhook_url = payload.channel_webhook_url.strip()
    cg.member_contact_ids = payload.member_contact_ids
    db.commit()
    return build_network_hosts_overview(db, sync_access_control=False)


@api_router.delete(
    "/network-hosts/alert-contact-groups/{group_id}",
    tags=["Red & Host (Topología Lógica, Nagios, SNMP & Prometheus)"],
    summary="Eliminar un Grupo de Personas (AlertContactGroup)",
)
def delete_alert_contact_group_endpoint(group_id: int, db: Session = Depends(get_db)):
    cg = db.query(AlertContactGroup).filter(AlertContactGroup.id == group_id).first()
    if not cg:
        raise HTTPException(status_code=404, detail="Grupo de personas no encontrado.")
    for r in db.query(NotificationRoutingRule).all():
        gids = list(r.contact_group_ids or [])
        if group_id in gids:
            r.contact_group_ids = [x for x in gids if x != group_id]
    db.delete(cg)
    db.commit()
    return build_network_hosts_overview(db, sync_access_control=False)


@api_router.post(
    "/network-hosts/notification-rules",
    tags=["Red & Host (Topología Lógica, Nagios, SNMP & Prometheus)"],
    summary="Crear o actualizar una Regla de Enrutamiento de Avisos (Host / HostGroup -> Persona / ContactGroup)",
)
def create_notification_rule_endpoint(payload: NotificationRoutingRuleInput, db: Session = Depends(get_db)):
    existing = None
    if payload.scope_type == "host_group" and payload.host_group_id:
        existing = (
            db.query(NotificationRoutingRule)
            .filter(
                NotificationRoutingRule.scope_type == "host_group",
                NotificationRoutingRule.host_group_id == payload.host_group_id,
            )
            .first()
        )
    elif payload.scope_type == "single_host" and payload.asset_id:
        existing = (
            db.query(NotificationRoutingRule)
            .filter(
                NotificationRoutingRule.scope_type == "single_host",
                NotificationRoutingRule.asset_id == payload.asset_id,
            )
            .first()
        )

    is_replace = (payload.description or "").strip() == "__REPLACE__"
    clean_desc = "" if is_replace else (payload.description or "")

    if existing:
        if is_replace:
            new_cg_ids = list(dict.fromkeys(payload.contact_group_ids or []))
            new_c_ids = list(dict.fromkeys(payload.contact_ids or []))
            if not new_cg_ids and not new_c_ids:
                db.delete(existing)
                db.commit()
                return build_network_hosts_overview(db)
            existing.contact_group_ids = new_cg_ids
            existing.contact_ids = new_c_ids
        else:
            merged_cg = list(existing.contact_group_ids or [])
            for gid in (payload.contact_group_ids or []):
                if gid not in merged_cg:
                    merged_cg.append(gid)
            merged_c = list(existing.contact_ids or [])
            for cid in (payload.contact_ids or []):
                if cid not in merged_c:
                    merged_c.append(cid)
            existing.contact_group_ids = merged_cg
            existing.contact_ids = merged_c
        if payload.name and payload.name.strip():
            existing.name = payload.name.strip()
        if clean_desc:
            existing.description = clean_desc
        existing.enabled = payload.enabled
        existing.send_email = payload.send_email
        existing.send_webhook = payload.send_webhook
        existing.only_on_hard_state = payload.only_on_hard_state
        db.commit()
        return build_network_hosts_overview(db)

    if is_replace and not (payload.contact_group_ids or []) and not (payload.contact_ids or []):
        return build_network_hosts_overview(db)

    rule = NotificationRoutingRule(
        name=payload.name.strip(),
        description=clean_desc,
        enabled=payload.enabled,
        scope_type=payload.scope_type,
        host_group_id=payload.host_group_id,
        asset_id=payload.asset_id,
        asset_class_filter=payload.asset_class_filter,
        contact_group_ids=list(dict.fromkeys(payload.contact_group_ids or [])),
        contact_ids=list(dict.fromkeys(payload.contact_ids or [])),
        send_email=payload.send_email,
        send_webhook=payload.send_webhook,
        only_on_hard_state=payload.only_on_hard_state,
    )
    db.add(rule)
    db.commit()
    return build_network_hosts_overview(db)


@api_router.delete(
    "/network-hosts/notification-rules/{rule_id}",
    tags=["Red & Host (Topología Lógica, Nagios, SNMP & Prometheus)"],
    summary="Eliminar una Regla de Enrutamiento de Avisos",
)
def delete_notification_rule_endpoint(rule_id: int, db: Session = Depends(get_db)):
    rule = db.query(NotificationRoutingRule).filter(NotificationRoutingRule.id == rule_id).first()
    if not rule:
        raise HTTPException(status_code=404, detail="Regla no encontrada.")
    db.delete(rule)
    db.commit()
    return build_network_hosts_overview(db)


@api_router.post(
    "/network-hosts/maintenance-windows",
    tags=["Red & Host (Topología Lógica, Nagios, SNMP & Prometheus)"],
    summary="Activar una Ventana de Mantenimiento programada o manual para silenciar alertas",
)
def create_maintenance_window_endpoint(payload: MaintenanceWindowInput, db: Session = Depends(get_db)):
    from datetime import timedelta as _timedelta

    now = utcnow()
    win = MaintenanceWindow(
        title=payload.title.strip(),
        reason=payload.reason,
        created_by=payload.created_by,
        scope_type=payload.scope_type,
        asset_id=payload.asset_id,
        host_group_id=payload.host_group_id,
        target_matches=payload.target_matches,
        starts_at=now,
        ends_at=now + _timedelta(minutes=max(1, payload.duration_minutes)),
        is_active=True,
        suppress_notifications=payload.suppress_notifications,
    )
    db.add(win)
    db.commit()
    return build_network_hosts_overview(db)


@api_router.post(
    "/network-hosts/maintenance-windows/{window_id}/stop",
    tags=["Red & Host (Topología Lógica, Nagios, SNMP & Prometheus)"],
    summary="Finalizar una Ventana de Mantenimiento activa y reactivar avisos",
)
def stop_maintenance_window_endpoint(window_id: int, db: Session = Depends(get_db)):
    win = db.query(MaintenanceWindow).filter(MaintenanceWindow.id == window_id).first()
    if not win:
        raise HTTPException(status_code=404, detail="Ventana de mantenimiento no encontrada.")
    win.is_active = False
    win.ends_at = utcnow()
    db.commit()
    return build_network_hosts_overview(db)


@api_router.put(
    "/network-hosts/smtp-config",
    tags=["Red & Host (Topología Lógica, Nagios, SNMP & Prometheus)"],
    summary="Actualizar configuración del Servidor de Correo SMTP y Webhook global de Avisos",
)
def update_smtp_config_endpoint(payload: SmtpAlertConfigInput, db: Session = Depends(get_db)):
    cfg = db.query(SmtpAlertConfig).first()
    if not cfg:
        cfg = SmtpAlertConfig()
        db.add(cfg)
    cfg.smtp_host = payload.smtp_host.strip()
    cfg.smtp_port = payload.smtp_port
    cfg.use_tls = payload.use_tls
    cfg.smtp_username = payload.smtp_username.strip()
    if payload.smtp_password:
        cfg.smtp_password = payload.smtp_password
    cfg.from_email = payload.from_email.strip()
    cfg.global_webhook_url = payload.global_webhook_url.strip()
    cfg.enabled = payload.enabled
    db.commit()
    return build_network_hosts_overview(db)


@api_router.post(
    "/network-hosts/test-alert",
    tags=["Red & Host (Topología Lógica, Nagios, SNMP & Prometheus)"],
    summary="Disparar un aviso de prueba para verificar el enrutamiento de correos/webhooks por Host o HostGroup",
)
def trigger_test_alert_endpoint(asset_id: Optional[int] = None, db: Session = Depends(get_db)):
    ensure_network_hosts_seeded(db)
    asset = (
        db.query(CmdbAsset).filter(CmdbAsset.id == asset_id).first()
        if asset_id
        else db.query(CmdbAsset).order_by(CmdbAsset.id).first()
    )
    if not asset:
        raise HTTPException(status_code=404, detail="No hay activos disponibles para probar la alerta.")
    _dispatch_alert_notification(
        db=db,
        asset=asset,
        service_name="Prueba Manual de Enrutamiento de Alarma",
        event_state="HARD CRITICAL (TEST)",
        detail=f"Simulación manual de alerta sobre {asset.code} ({asset.name}) para verificar destinatarios.",
    )
    return build_network_hosts_overview(db)


@api_router.post(
    "/network-hosts/tech-stacks",
    tags=["Red & Host (Topología Lógica, Nagios, SNMP & Prometheus)"],
    summary="Crear o actualizar un Esquema de Lógica de Negocio / Stack Tecnológico",
)
def upsert_tech_stack_diagram_endpoint(payload: TechStackDiagramInput, db: Session = Depends(get_db)):
    code = payload.code.strip().upper()
    st = db.query(TechStackDiagram).filter(TechStackDiagram.code == code).first()
    if not st:
        st = TechStackDiagram(code=code, canvas_boxes=payload.canvas_boxes or [])
        db.add(st)
    st.name = payload.name.strip()
    st.description = payload.description.strip()
    st.business_service = payload.business_service.strip()
    st.environment = payload.environment.strip()
    st.owner_team = payload.owner_team.strip()
    st.criticality = payload.criticality.strip()
    st.map_scale = payload.map_scale or 1.0
    if payload.canvas_boxes is not None:
        st.canvas_boxes = payload.canvas_boxes
    db.commit()
    return build_network_hosts_overview(db)


@api_router.put(
    "/network-hosts/tech-stacks/{stack_id}",
    tags=["Red & Host (Topología Lógica, Nagios, SNMP & Prometheus)"],
    summary="Actualizar Cajas/Zonas delimitadoras, escala o metadatos de un Stack Tecnológico",
)
def update_tech_stack_diagram_endpoint(
    stack_id: int,
    payload: TechStackDiagramUpdateInput,
    db: Session = Depends(get_db),
):
    st = db.query(TechStackDiagram).filter(TechStackDiagram.id == stack_id).first()
    if not st:
        raise HTTPException(status_code=404, detail="Stack Tecnológico no encontrado.")
    if payload.name is not None:
        st.name = payload.name.strip()
    if payload.description is not None:
        st.description = payload.description.strip()
    if payload.business_service is not None:
        st.business_service = payload.business_service.strip()
    if payload.environment is not None:
        st.environment = payload.environment.strip()
    if payload.owner_team is not None:
        st.owner_team = payload.owner_team.strip()
    if payload.criticality is not None:
        st.criticality = payload.criticality.strip()
    if payload.map_scale is not None:
        st.map_scale = max(0.4, min(2.5, payload.map_scale))
    if payload.canvas_boxes is not None:
        st.canvas_boxes = list(payload.canvas_boxes)
    db.commit()
    return build_network_hosts_overview(db)


@api_router.delete(
    "/network-hosts/tech-stacks/{stack_id}",
    tags=["Red & Host (Topología Lógica, Nagios, SNMP & Prometheus)"],
    summary="Eliminar un Stack Tecnológico",
)
def delete_tech_stack_diagram_endpoint(stack_id: int, db: Session = Depends(get_db)):
    st = db.query(TechStackDiagram).filter(TechStackDiagram.id == stack_id).first()
    if not st:
        raise HTTPException(status_code=404, detail="Stack Tecnológico no encontrado.")
    db.query(TechStackEdge).filter(TechStackEdge.stack_id == stack_id).delete()
    db.query(TechStackNode).filter(TechStackNode.stack_id == stack_id).delete()
    db.delete(st)
    db.commit()
    return build_network_hosts_overview(db)


@api_router.put(
    "/network-hosts/tech-stacks/{stack_id}/layout",
    tags=["Red & Host (Topología Lógica, Nagios, SNMP & Prometheus)"],
    summary="Actualizar en lote las posiciones X/Y de todos los nodos de un Stack Tecnológico (Auto-Layout)",
)
def batch_update_tech_stack_layout_endpoint(
    stack_id: int,
    payload: TechStackBatchLayoutInput,
    db: Session = Depends(get_db),
):
    st = db.query(TechStackDiagram).filter(TechStackDiagram.id == stack_id).first()
    if not st:
        raise HTTPException(status_code=404, detail="Stack Tecnológico no encontrado.")
    stack_nodes = {
        sn.id: sn
        for sn in db.query(TechStackNode).filter(TechStackNode.stack_id == stack_id).all()
    }
    for item in payload.positions:
        sn = stack_nodes.get(item.node_id)
        if sn is not None:
            sn.pos_x = max(0.005, min(0.98, float(item.pos_x)))
            sn.pos_y = max(0.005, min(0.98, float(item.pos_y)))
    if payload.canvas_boxes is not None:
        st.canvas_boxes = list(payload.canvas_boxes)
    if payload.map_scale is not None:
        st.map_scale = max(0.25, min(2.5, float(payload.map_scale)))
    db.commit()
    return build_network_hosts_overview(db)


@api_router.post(
    "/network-hosts/tech-stacks/nodes",
    tags=["Red & Host (Topología Lógica, Nagios, SNMP & Prometheus)"],
    summary="Añadir un Host / VM / Frontal Web / BBDD al lienzo de un Stack Tecnológico",
)
def create_tech_stack_node_endpoint(payload: TechStackNodeInput, db: Session = Depends(get_db)):
    sn = TechStackNode(
        stack_id=payload.stack_id,
        asset_id=payload.asset_id,
        role_layer=payload.role_layer,
        custom_label=payload.custom_label.strip(),
        pos_x=max(0.01, min(0.95, payload.pos_x)),
        pos_y=max(0.01, min(0.94, payload.pos_y)),
        width_px=max(140.0, min(520.0, payload.width_px or 236.0)),
        height_px=max(82.0, min(360.0, payload.height_px or 134.0)),
        ssh_enabled=payload.ssh_enabled,
        ssh_user=payload.ssh_user.strip() or "root",
        ssh_port=payload.ssh_port or 22,
    )
    db.add(sn)
    db.commit()
    return build_network_hosts_overview(db)


@api_router.put(
    "/network-hosts/tech-stacks/nodes/{node_id}",
    tags=["Red & Host (Topología Lógica, Nagios, SNMP & Prometheus)"],
    summary="Mover (Drag & Drop X/Y), redimensionar o editar un nodo dentro del lienzo del Stack Tecnológico",
)
def move_tech_stack_node_endpoint(
    node_id: int,
    payload: TechStackNodeMoveInput,
    db: Session = Depends(get_db),
):
    sn = db.query(TechStackNode).filter(TechStackNode.id == node_id).first()
    if not sn:
        raise HTTPException(status_code=404, detail="Nodo del stack no encontrado.")
    if payload.pos_x is not None:
        sn.pos_x = max(0.01, min(0.95, payload.pos_x))
    if payload.pos_y is not None:
        sn.pos_y = max(0.01, min(0.94, payload.pos_y))
    if payload.width_px is not None:
        sn.width_px = max(140.0, min(520.0, payload.width_px))
    if payload.height_px is not None:
        sn.height_px = max(82.0, min(360.0, payload.height_px))
    if payload.role_layer is not None:
        sn.role_layer = payload.role_layer
    if payload.custom_label is not None:
        sn.custom_label = payload.custom_label.strip()
    if payload.ssh_enabled is not None:
        sn.ssh_enabled = payload.ssh_enabled
    if payload.ssh_user is not None:
        sn.ssh_user = payload.ssh_user.strip()
    if payload.ssh_port is not None:
        sn.ssh_port = payload.ssh_port
    db.commit()
    return build_network_hosts_overview(db)


@api_router.delete(
    "/network-hosts/tech-stacks/nodes/{node_id}",
    tags=["Red & Host (Topología Lógica, Nagios, SNMP & Prometheus)"],
    summary="Quitar un nodo del lienzo del Stack Tecnológico",
)
def delete_tech_stack_node_endpoint(node_id: int, db: Session = Depends(get_db)):
    sn = db.query(TechStackNode).filter(TechStackNode.id == node_id).first()
    if not sn:
        raise HTTPException(status_code=404, detail="Nodo del stack no encontrado.")
    db.query(TechStackEdge).filter(
        (TechStackEdge.source_node_id == node_id) | (TechStackEdge.target_node_id == node_id)
    ).delete()
    db.delete(sn)
    db.commit()
    return build_network_hosts_overview(db)


@api_router.post(
    "/network-hosts/tech-stacks/edges",
    tags=["Red & Host (Topología Lógica, Nagios, SNMP & Prometheus)"],
    summary="Dibujar una flecha / flujo de lógica de negocio entre dos nodos de un Stack Tecnológico",
)
def create_tech_stack_edge_endpoint(payload: TechStackEdgeInput, db: Session = Depends(get_db)):
    if payload.source_node_id == payload.target_node_id:
        raise HTTPException(status_code=400, detail="El nodo origen y destino deben ser distintos.")
    existing = (
        db.query(TechStackEdge)
        .filter(
            TechStackEdge.stack_id == payload.stack_id,
            TechStackEdge.source_node_id == payload.source_node_id,
            TechStackEdge.target_node_id == payload.target_node_id,
        )
        .first()
    )
    if existing:
        existing.protocol_label = payload.protocol_label.strip()
        existing.port = payload.port
        existing.notes = payload.notes
    else:
        se = TechStackEdge(
            stack_id=payload.stack_id,
            source_node_id=payload.source_node_id,
            target_node_id=payload.target_node_id,
            protocol_label=payload.protocol_label.strip(),
            port=payload.port,
            notes=payload.notes,
        )
        db.add(se)
    db.commit()
    return build_network_hosts_overview(db)


@api_router.put(
    "/network-hosts/tech-stacks/edges/{edge_id}",
    tags=["Red & Host (Topología Lógica, Nagios, SNMP & Prometheus)"],
    summary="Editar protocolo, puerto o notas de una flecha del Stack Tecnológico",
)
def update_tech_stack_edge_endpoint(
    edge_id: int,
    payload: TechStackEdgeUpdateInput,
    db: Session = Depends(get_db),
):
    se = db.query(TechStackEdge).filter(TechStackEdge.id == edge_id).first()
    if not se:
        raise HTTPException(status_code=404, detail="Conexión no encontrada.")
    if payload.protocol_label is not None:
        se.protocol_label = payload.protocol_label.strip()
    if payload.port is not None:
        se.port = payload.port
    if payload.notes is not None:
        se.notes = payload.notes
    db.commit()
    return build_network_hosts_overview(db)


@api_router.delete(
    "/network-hosts/tech-stacks/edges/{edge_id}",
    tags=["Red & Host (Topología Lógica, Nagios, SNMP & Prometheus)"],
    summary="Eliminar una flecha del Stack Tecnológico",
)
def delete_tech_stack_edge_endpoint(edge_id: int, db: Session = Depends(get_db)):
    se = db.query(TechStackEdge).filter(TechStackEdge.id == edge_id).first()
    if not se:
        raise HTTPException(status_code=404, detail="Conexión no encontrada.")
    db.delete(se)
    db.commit()
    return build_network_hosts_overview(db)


@api_router.post(
    "/network-hosts/ssh-console",
    tags=["Red & Host (Topología Lógica, Nagios, SNMP & Prometheus)"],
    summary="Ejecutar comando de diagnóstico remoto / consola SSH sobre un Host o VM del Stack",
)
def execute_host_ssh_console_endpoint(payload: HostSshCommandInput, db: Session = Depends(get_db)):
    try:
        return execute_host_ssh_diagnostic(
            db=db,
            asset_id=payload.asset_id,
            command=payload.command,
            ssh_user=payload.ssh_user,
            ssh_port=payload.ssh_port,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


# ==============================================================================
# TARGETS PROMETHEUS / OPENTELEMETRY MULTIPUERTO Y PERFILES / GRÁFICAS CUSTOM
# ==============================================================================

@api_router.get(
    "/network-hosts/assets/{asset_id}/telemetry-targets",
    tags=["Red & Host (Topología Lógica, Nagios, SNMP & Prometheus)"],
    summary="Listar los endpoints Prometheus / OpenTelemetry configurados en un servidor",
)
def list_asset_telemetry_targets_endpoint(asset_id: int, db: Session = Depends(get_db)):
    asset = (
        db.query(CmdbAsset)
        .options(joinedload(CmdbAsset.ip_addresses))
        .filter(CmdbAsset.id == asset_id)
        .first()
    )
    if not asset:
        raise HTTPException(status_code=404, detail="Activo no encontrado.")
    targets = (
        db.query(AssetTelemetryTarget)
        .filter(AssetTelemetryTarget.asset_id == asset.id)
        .order_by(AssetTelemetryTarget.id)
        .all()
    )
    return {
        "asset_id": asset.id,
        "asset_code": asset.code,
        "presets": EXPORTER_PRESETS,
        "targets": [serialize_telemetry_target(t, asset) for t in targets],
    }


@api_router.post(
    "/network-hosts/assets/{asset_id}/telemetry-targets",
    tags=["Red & Host (Topología Lógica, Nagios, SNMP & Prometheus)"],
    summary="Añadir un endpoint Prometheus / OpenTelemetry (cualquier puerto, path, HTTP/HTTPS o Push OTLP)",
)
def create_asset_telemetry_target_endpoint(
    asset_id: int,
    payload: TelemetryTargetInput,
    db: Session = Depends(get_db),
):
    asset = (
        db.query(CmdbAsset)
        .options(joinedload(CmdbAsset.ip_addresses))
        .filter(CmdbAsset.id == asset_id)
        .first()
    )
    if not asset:
        raise HTTPException(status_code=404, detail="Activo no encontrado.")
    try:
        tgt = upsert_telemetry_target_for_asset(
            db=db,
            asset=asset,
            data=payload.model_dump(),
        )
        probe_res = None
        if payload.auto_probe and tgt.mode == "pull":
            probe_res = probe_telemetry_endpoint(
                db=db,
                target_id=tgt.id,
                asset_id=asset.id,
                bearer_token=payload.bearer_token,
            )
            if probe_res.get("ok") and probe_res.get("detected_exporter_type"):
                det_type = probe_res["detected_exporter_type"]
                if tgt.exporter_type == "custom_prometheus" and det_type != "custom_prometheus":
                    tgt.exporter_type = det_type
                    db.commit()
                    db.refresh(tgt)
        sd_sync = sync_prometheus_targets_file(db)
        return {
            "target": serialize_telemetry_target(tgt, asset),
            "probe": probe_res,
            "prometheus_sd": sd_sync,
            "telemetry": get_asset_telemetry_timeseries(db=db, asset_id=asset.id),
        }
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@api_router.put(
    "/network-hosts/telemetry-targets/{target_id}",
    tags=["Red & Host (Topología Lógica, Nagios, SNMP & Prometheus)"],
    summary="Editar puerto, ruta, esquema o estado de un endpoint Prometheus / OpenTelemetry",
)
def update_asset_telemetry_target_endpoint(
    target_id: int,
    payload: TelemetryTargetInput,
    db: Session = Depends(get_db),
):
    existing = db.query(AssetTelemetryTarget).filter(AssetTelemetryTarget.id == target_id).first()
    if not existing:
        raise HTTPException(status_code=404, detail="Target de telemetría no encontrado.")
    asset = (
        db.query(CmdbAsset)
        .options(joinedload(CmdbAsset.ip_addresses))
        .filter(CmdbAsset.id == existing.asset_id)
        .first()
    )
    if not asset:
        raise HTTPException(status_code=404, detail="Activo asociado no encontrado.")
    try:
        tgt = upsert_telemetry_target_for_asset(
            db=db,
            asset=asset,
            data=payload.model_dump(),
            target_id=target_id,
        )
        probe_res = None
        if payload.auto_probe and tgt.mode == "pull":
            probe_res = probe_telemetry_endpoint(
                db=db,
                target_id=tgt.id,
                asset_id=asset.id,
                bearer_token=payload.bearer_token,
            )
        sd_sync = sync_prometheus_targets_file(db)
        return {
            "target": serialize_telemetry_target(tgt, asset),
            "probe": probe_res,
            "prometheus_sd": sd_sync,
            "telemetry": get_asset_telemetry_timeseries(db=db, asset_id=asset.id),
        }
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@api_router.delete(
    "/network-hosts/telemetry-targets/{target_id}",
    tags=["Red & Host (Topología Lógica, Nagios, SNMP & Prometheus)"],
    summary="Eliminar un endpoint Prometheus / OpenTelemetry y actualizar targets_dynamic.json",
)
def delete_asset_telemetry_target_endpoint(target_id: int, db: Session = Depends(get_db)):
    tgt = db.query(AssetTelemetryTarget).filter(AssetTelemetryTarget.id == target_id).first()
    if not tgt:
        raise HTTPException(status_code=404, detail="Target de telemetría no encontrado.")
    asset_id = tgt.asset_id
    db.delete(tgt)
    db.commit()
    sd_sync = sync_prometheus_targets_file(db)
    return {
        "deleted_id": target_id,
        "prometheus_sd": sd_sync,
        "telemetry": get_asset_telemetry_timeseries(db=db, asset_id=asset_id),
    }


@api_router.post(
    "/network-hosts/telemetry-targets/probe",
    tags=["Red & Host (Topología Lógica, Nagios, SNMP & Prometheus)"],
    summary="Probar en vivo un endpoint Prometheus / OpenTelemetry y autodetectar su firma (ORA-TUI, Node, OTel...)",
)
def probe_telemetry_target_endpoint(
    payload: TelemetryTargetProbeInput,
    db: Session = Depends(get_db),
):
    try:
        return probe_telemetry_endpoint(
            db=db,
            target_host=payload.target_host,
            port=payload.port,
            metrics_path=payload.metrics_path,
            scheme=payload.scheme,
            bearer_token=payload.bearer_token,
            asset_id=payload.asset_id,
            target_id=payload.target_id,
            timeout_sec=payload.timeout_sec,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@api_router.get(
    "/network-hosts/telemetry/{asset_id}/available-metrics",
    tags=["Red & Host (Topología Lógica, Nagios, SNMP & Prometheus)"],
    summary="Listar métricas reales expuestas por el servidor en Prometheus para autocompletado PromQL",
)
def get_asset_available_metrics_endpoint(asset_id: int, db: Session = Depends(get_db)):
    try:
        return list_asset_available_metrics(db=db, asset_id=asset_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@api_router.post(
    "/network-hosts/telemetry/{asset_id}/preview-query/run",
    tags=["Red & Host (Topología Lógica, Nagios, SNMP & Prometheus)"],
    summary="Previsualizar en vivo una consulta PromQL sobre un servidor sin modificar inventario",
)
def preview_asset_telemetry_query_endpoint(
    asset_id: int,
    payload: TelemetryPreviewQueryInput,
    db: Session = Depends(get_db),
):
    asset = (
        db.query(CmdbAsset)
        .options(joinedload(CmdbAsset.ip_addresses))
        .filter(CmdbAsset.id == asset_id)
        .first()
    )
    if not asset:
        raise HTTPException(status_code=404, detail="Activo no encontrado.")
    if not payload.promql_a.strip():
        raise HTTPException(status_code=400, detail="Indica al menos una expresión PromQL principal.")

    now_ts = int(time.time())
    points_count = 36
    range_h = max(1, min(payload.range_hours, 720))
    step_sec = max(60, int((range_h * 3600) / points_count))
    start_ts = now_ts - (points_count * step_sec)

    queries = [
        {
            "label": payload.label_a or "Serie A",
            "promql": payload.promql_a.strip(),
            "color_hex": payload.color_a or "#3B82F6",
        }
    ]
    if payload.promql_b.strip():
        queries.append(
            {
                "label": payload.label_b or "Serie B",
                "promql": payload.promql_b.strip(),
                "color_hex": payload.color_b or "#A855F7",
            }
        )
    prom_ok, panel_eval = evaluate_panel_definition(
        panel={
            "id": "preview",
            "title": "Previsualización PromQL",
            "unit": payload.unit,
            "chart_type": "multi_line" if payload.legend_label else "line",
            "legend_label": payload.legend_label,
            "queries": queries,
        },
        asset=asset,
        start_ts=start_ts,
        end_ts=now_ts,
        step_sec=step_sec,
        points_count=points_count,
    )
    return {"prometheus_ok": prom_ok, "panel": panel_eval}


@api_router.get(
    "/network-hosts/telemetry-profiles",
    tags=["Red & Host (Topología Lógica, Nagios, SNMP & Prometheus)"],
    summary="Listar catálogo de Plantillas Reutilizables de Gráficas y KPIs Prometheus",
)
def list_telemetry_profiles_endpoint(db: Session = Depends(get_db)):
    ensure_telemetry_profiles_seeded(db)
    profiles = db.query(TelemetryProfile).order_by(TelemetryProfile.id).all()
    return {
        "profiles": [serialize_telemetry_profile(p) for p in profiles],
        "exporter_presets": EXPORTER_PRESETS,
    }


@api_router.post(
    "/network-hosts/telemetry-profiles",
    tags=["Red & Host (Topología Lógica, Nagios, SNMP & Prometheus)"],
    summary="Crear una nueva Plantilla Reutilizable de Gráficas asignable a múltiples servidores o HostGroups",
)
def create_telemetry_profile_endpoint(payload: TelemetryProfileInput, db: Session = Depends(get_db)):
    ensure_telemetry_profiles_seeded(db)
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="El nombre de la plantilla es obligatorio.")
    raw_code = (payload.code or "").strip().lower()
    if not raw_code:
        raw_code = re.sub(r"[^a-z0-9_]+", "_", name.lower()).strip("_")[:48] or "custom_profile"
    code = raw_code
    suffix = 1
    while db.query(TelemetryProfile).filter(TelemetryProfile.code == code).first() is not None:
        suffix += 1
        code = f"{raw_code[:42]}_{suffix}"

    prof = TelemetryProfile(
        code=code,
        name=name,
        description=payload.description.strip(),
        icon_key=(payload.icon_key or "analytics").strip(),
        is_builtin=False,
        auto_match_exporter_types=[str(x).strip().lower() for x in payload.auto_match_exporter_types if str(x).strip()],
        assigned_asset_ids=[int(x) for x in payload.assigned_asset_ids],
        assigned_host_group_ids=[int(x) for x in payload.assigned_host_group_ids],
        kpi_badges=list(payload.kpi_badges or []),
        panels=list(payload.panels or []),
    )
    db.add(prof)
    db.commit()
    db.refresh(prof)
    return {"profile": serialize_telemetry_profile(prof)}


@api_router.put(
    "/network-hosts/telemetry-profiles/{profile_id}",
    tags=["Red & Host (Topología Lógica, Nagios, SNMP & Prometheus)"],
    summary="Actualizar paneles, KPIs o servidores/grupos asignados de una Plantilla de Gráficas",
)
def update_telemetry_profile_endpoint(
    profile_id: int,
    payload: TelemetryProfileInput,
    db: Session = Depends(get_db),
):
    prof = db.query(TelemetryProfile).filter(TelemetryProfile.id == profile_id).first()
    if not prof:
        raise HTTPException(status_code=404, detail="Plantilla de telemetría no encontrada.")
    if payload.name.strip():
        prof.name = payload.name.strip()
    prof.description = payload.description.strip()
    prof.icon_key = (payload.icon_key or prof.icon_key or "analytics").strip()
    prof.auto_match_exporter_types = [
        str(x).strip().lower() for x in payload.auto_match_exporter_types if str(x).strip()
    ]
    prof.assigned_asset_ids = sorted({int(x) for x in payload.assigned_asset_ids})
    prof.assigned_host_group_ids = sorted({int(x) for x in payload.assigned_host_group_ids})
    prof.kpi_badges = list(payload.kpi_badges or [])
    prof.panels = list(payload.panels or [])
    prof.updated_at = utcnow()
    db.commit()
    db.refresh(prof)
    return {"profile": serialize_telemetry_profile(prof)}


@api_router.delete(
    "/network-hosts/telemetry-profiles/{profile_id}",
    tags=["Red & Host (Topología Lógica, Nagios, SNMP & Prometheus)"],
    summary="Eliminar una Plantilla de Gráficas personalizada",
)
def delete_telemetry_profile_endpoint(profile_id: int, db: Session = Depends(get_db)):
    prof = db.query(TelemetryProfile).filter(TelemetryProfile.id == profile_id).first()
    if not prof:
        raise HTTPException(status_code=404, detail="Plantilla de telemetría no encontrada.")
    if prof.is_builtin:
        raise HTTPException(
            status_code=400,
            detail="Las plantillas base del sistema no se pueden borrar; puedes editarlas o desasignarlas.",
        )
    db.delete(prof)
    db.commit()
    return {"deleted_id": profile_id}


@api_router.post(
    "/network-hosts/assets/{asset_id}/telemetry-profiles/{profile_id}/toggle",
    tags=["Red & Host (Topología Lógica, Nagios, SNMP & Prometheus)"],
    summary="Asignar o desasignar una Plantilla Reutilizable de Gráficas a un servidor concreto",
)
def toggle_asset_telemetry_profile_endpoint(
    asset_id: int,
    profile_id: int,
    db: Session = Depends(get_db),
):
    asset = db.query(CmdbAsset).filter(CmdbAsset.id == asset_id).first()
    if not asset:
        raise HTTPException(status_code=404, detail="Activo no encontrado.")
    prof = db.query(TelemetryProfile).filter(TelemetryProfile.id == profile_id).first()
    if not prof:
        raise HTTPException(status_code=404, detail="Plantilla de telemetría no encontrada.")

    cur_ids = {int(x) for x in (prof.assigned_asset_ids or [])}
    if asset.id in cur_ids:
        cur_ids.remove(asset.id)
        assigned = False
    else:
        cur_ids.add(asset.id)
        assigned = True
    prof.assigned_asset_ids = sorted(cur_ids)
    prof.updated_at = utcnow()
    db.commit()
    return {
        "assigned": assigned,
        "profile": serialize_telemetry_profile(prof),
        "telemetry": get_asset_telemetry_timeseries(db=db, asset_id=asset.id),
    }


@api_router.post(
    "/network-hosts/assets/{asset_id}/custom-charts",
    tags=["Red & Host (Topología Lógica, Nagios, SNMP & Prometheus)"],
    summary="Crear una gráfica PromQL exclusiva para este servidor individual",
)
def create_asset_custom_chart_endpoint(
    asset_id: int,
    payload: AssetCustomChartInput,
    db: Session = Depends(get_db),
):
    asset = db.query(CmdbAsset).filter(CmdbAsset.id == asset_id).first()
    if not asset:
        raise HTTPException(status_code=404, detail="Activo no encontrado.")
    if not payload.title.strip() or not payload.promql_a.strip():
        raise HTTPException(status_code=400, detail="Título y expresión PromQL principal son obligatorios.")

    chart = AssetCustomChart(
        asset_id=asset.id,
        title=payload.title.strip(),
        unit=payload.unit.strip(),
        chart_type=payload.chart_type if payload.chart_type in ("line", "multi_line") else "line",
        promql_a=payload.promql_a.strip(),
        label_a=(payload.label_a or "Serie A").strip(),
        color_a=(payload.color_a or "#3B82F6").strip(),
        promql_b=payload.promql_b.strip(),
        label_b=payload.label_b.strip(),
        color_b=(payload.color_b or "#A855F7").strip(),
        legend_label=payload.legend_label.strip(),
        warn_threshold=payload.warn_threshold,
        crit_threshold=payload.crit_threshold,
        sort_order=payload.sort_order,
        enabled=payload.enabled,
    )
    db.add(chart)
    db.commit()
    db.refresh(chart)
    return {
        "custom_chart": serialize_custom_chart(chart),
        "telemetry": get_asset_telemetry_timeseries(db=db, asset_id=asset.id),
    }


@api_router.put(
    "/network-hosts/custom-charts/{chart_id}",
    tags=["Red & Host (Topología Lógica, Nagios, SNMP & Prometheus)"],
    summary="Actualizar una gráfica PromQL individual de un servidor",
)
def update_asset_custom_chart_endpoint(
    chart_id: int,
    payload: AssetCustomChartInput,
    db: Session = Depends(get_db),
):
    chart = db.query(AssetCustomChart).filter(AssetCustomChart.id == chart_id).first()
    if not chart:
        raise HTTPException(status_code=404, detail="Gráfica personalizada no encontrada.")
    if not payload.title.strip() or not payload.promql_a.strip():
        raise HTTPException(status_code=400, detail="Título y expresión PromQL principal son obligatorios.")

    chart.title = payload.title.strip()
    chart.unit = payload.unit.strip()
    chart.chart_type = payload.chart_type if payload.chart_type in ("line", "multi_line") else "line"
    chart.promql_a = payload.promql_a.strip()
    chart.label_a = (payload.label_a or "Serie A").strip()
    chart.color_a = (payload.color_a or "#3B82F6").strip()
    chart.promql_b = payload.promql_b.strip()
    chart.label_b = payload.label_b.strip()
    chart.color_b = (payload.color_b or "#A855F7").strip()
    chart.legend_label = payload.legend_label.strip()
    chart.warn_threshold = payload.warn_threshold
    chart.crit_threshold = payload.crit_threshold
    chart.sort_order = payload.sort_order
    chart.enabled = payload.enabled
    db.commit()
    db.refresh(chart)
    return {
        "custom_chart": serialize_custom_chart(chart),
        "telemetry": get_asset_telemetry_timeseries(db=db, asset_id=chart.asset_id),
    }


@api_router.delete(
    "/network-hosts/custom-charts/{chart_id}",
    tags=["Red & Host (Topología Lógica, Nagios, SNMP & Prometheus)"],
    summary="Eliminar una gráfica PromQL individual de un servidor",
)
def delete_asset_custom_chart_endpoint(chart_id: int, db: Session = Depends(get_db)):
    chart = db.query(AssetCustomChart).filter(AssetCustomChart.id == chart_id).first()
    if not chart:
        raise HTTPException(status_code=404, detail="Gráfica personalizada no encontrada.")
    asset_id = chart.asset_id
    db.delete(chart)
    db.commit()
    return {
        "deleted_id": chart_id,
        "telemetry": get_asset_telemetry_timeseries(db=db, asset_id=asset_id),
    }


@api_router.post(
    "/network-hosts/custom-charts/{chart_id}/promote-to-profile",
    tags=["Red & Host (Topología Lógica, Nagios, SNMP & Prometheus)"],
    summary="Promover una gráfica individual de un servidor a una Plantilla Reutilizable (existente o nueva)",
)
def promote_custom_chart_to_profile_endpoint(
    chart_id: int,
    payload: PromoteCustomChartInput,
    db: Session = Depends(get_db),
):
    chart = db.query(AssetCustomChart).filter(AssetCustomChart.id == chart_id).first()
    if not chart:
        raise HTTPException(status_code=404, detail="Gráfica personalizada no encontrada.")
    asset = db.query(CmdbAsset).filter(CmdbAsset.id == chart.asset_id).first()

    # Generalizar literal del código del activo a {{asset_code}} al promover a plantilla reutilizable
    def _generalize(expr: str) -> str:
        if asset and asset.code and asset.code in expr:
            return expr.replace(f'"{asset.code}"', '"{{asset_code}}"')
        return expr

    queries = [
        {
            "label": chart.label_a or "Serie A",
            "promql": _generalize(chart.promql_a),
            "color_hex": chart.color_a or "#3B82F6",
        }
    ]
    if (chart.promql_b or "").strip():
        queries.append(
            {
                "label": chart.label_b or "Serie B",
                "promql": _generalize(chart.promql_b),
                "color_hex": chart.color_b or "#A855F7",
            }
        )
    panel_item = {
        "id": f"promoted_{chart.id}_{int(time.time())}",
        "title": chart.title,
        "unit": chart.unit or "",
        "chart_type": chart.chart_type or "line",
        "warn_threshold": chart.warn_threshold,
        "crit_threshold": chart.crit_threshold,
        "legend_label": chart.legend_label or "",
        "queries": queries,
    }

    if payload.target_profile_id:
        prof = db.query(TelemetryProfile).filter(TelemetryProfile.id == payload.target_profile_id).first()
        if not prof:
            raise HTTPException(status_code=404, detail="Plantilla destino no encontrada.")
        panels_copy = list(prof.panels or [])
        panels_copy.append(panel_item)
        prof.panels = panels_copy
    else:
        pname = payload.new_profile_name.strip() or f"Plantilla {asset.code if asset else 'Custom'}"
        raw_code = (
            payload.new_profile_code.strip().lower()
            or re.sub(r"[^a-z0-9_]+", "_", pname.lower()).strip("_")[:42]
            or "custom_profile"
        )
        code = raw_code
        idx = 1
        while db.query(TelemetryProfile).filter(TelemetryProfile.code == code).first() is not None:
            idx += 1
            code = f"{raw_code}_{idx}"
        prof = TelemetryProfile(
            code=code,
            name=pname,
            description=f"Plantilla creada a partir de gráfica personalizada de {asset.code if asset else 'servidor'}.",
            icon_key="analytics",
            is_builtin=False,
            auto_match_exporter_types=[],
            assigned_asset_ids=[chart.asset_id] if payload.assign_to_current_asset else [],
            assigned_host_group_ids=[],
            kpi_badges=[],
            panels=[panel_item],
        )
        db.add(prof)

    if payload.assign_to_current_asset:
        cur_assigned = {int(x) for x in (prof.assigned_asset_ids or [])}
        cur_assigned.add(chart.asset_id)
        prof.assigned_asset_ids = sorted(cur_assigned)

    prof.updated_at = utcnow()
    db.commit()
    db.refresh(prof)
    return {
        "profile": serialize_telemetry_profile(prof),
        "telemetry": get_asset_telemetry_timeseries(db=db, asset_id=chart.asset_id),
    }
