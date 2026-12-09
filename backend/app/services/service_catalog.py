"""
Catálogo declarativo de servicios IT, Virtualización, Red, Almacenamiento y OT/Industrial
inspirado en Scanopy (`service definitions`).

Asocia puertos TCP/UDP bien conocidos a nombre normalizado, categoría, pista de
`device_kind` y bandera `is_ot` para perfiles de planta / OT (Modbus, OPC UA, BACnet,
S7comm, DNP3, EtherNet/IP, MQTT).
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List

# Cada entrada: (name, category, device_kind_hint, is_ot)
SERVICE_PORT_CATALOG: Dict[int, Dict[str, Any]] = {
    # --- OT / Industrial / SCADA / BMS ---
    102: {"name": "Siemens S7comm / ISO-TSAP", "category": "ot_industrial", "device_kind_hint": "workstation", "is_ot": True},
    502: {"name": "Modbus TCP", "category": "ot_industrial", "device_kind_hint": "workstation", "is_ot": True},
    789: {"name": "Red Lion Crimson", "category": "ot_industrial", "device_kind_hint": "workstation", "is_ot": True},
    1883: {"name": "MQTT Broker", "category": "ot_industrial", "device_kind_hint": "server", "is_ot": True},
    1911: {"name": "Tridium Niagara Fox", "category": "ot_industrial", "device_kind_hint": "workstation", "is_ot": True},
    2222: {"name": "SSH Alt / EtherNet-IP I/O", "category": "ot_industrial", "device_kind_hint": "server", "is_ot": False},
    2404: {"name": "IEC 60870-5-104 SCADA", "category": "ot_industrial", "device_kind_hint": "workstation", "is_ot": True},
    4840: {"name": "OPC UA", "category": "ot_industrial", "device_kind_hint": "workstation", "is_ot": True},
    4843: {"name": "OPC UA over TLS", "category": "ot_industrial", "device_kind_hint": "workstation", "is_ot": True},
    4911: {"name": "Tridium Niagara Fox TLS", "category": "ot_industrial", "device_kind_hint": "workstation", "is_ot": True},
    5007: {"name": "Mitsubishi MELSEC", "category": "ot_industrial", "device_kind_hint": "workstation", "is_ot": True},
    8883: {"name": "MQTT over TLS", "category": "ot_industrial", "device_kind_hint": "server", "is_ot": True},
    9600: {"name": "OMRON FINS", "category": "ot_industrial", "device_kind_hint": "workstation", "is_ot": True},
    20000: {"name": "DNP3 SCADA", "category": "ot_industrial", "device_kind_hint": "workstation", "is_ot": True},
    44818: {"name": "EtherNet/IP CIP", "category": "ot_industrial", "device_kind_hint": "workstation", "is_ot": True},
    47808: {"name": "BACnet/IP", "category": "ot_industrial", "device_kind_hint": "workstation", "is_ot": True},
    # --- Bases de datos, Cachés & Mensajería ---
    1433: {"name": "Microsoft SQL Server", "category": "database", "device_kind_hint": "database", "is_ot": False},
    1521: {"name": "Oracle Database Listener", "category": "database", "device_kind_hint": "database", "is_ot": False},
    3050: {"name": "Firebird DB", "category": "database", "device_kind_hint": "database", "is_ot": False},
    3306: {"name": "MySQL / MariaDB", "category": "database", "device_kind_hint": "database", "is_ot": False},
    4222: {"name": "NATS Messaging", "category": "messaging", "device_kind_hint": "server", "is_ot": False},
    5432: {"name": "PostgreSQL", "category": "database", "device_kind_hint": "database", "is_ot": False},
    5671: {"name": "RabbitMQ AMQPS", "category": "messaging", "device_kind_hint": "server", "is_ot": False},
    5672: {"name": "RabbitMQ AMQP", "category": "messaging", "device_kind_hint": "server", "is_ot": False},
    5984: {"name": "Apache CouchDB", "category": "database", "device_kind_hint": "database", "is_ot": False},
    6333: {"name": "Qdrant Vector DB", "category": "database", "device_kind_hint": "database", "is_ot": False},
    6379: {"name": "Redis / Valkey", "category": "database", "device_kind_hint": "database", "is_ot": False},
    7474: {"name": "Neo4j Browser", "category": "database", "device_kind_hint": "database", "is_ot": False},
    7687: {"name": "Neo4j Bolt", "category": "database", "device_kind_hint": "database", "is_ot": False},
    8086: {"name": "InfluxDB", "category": "database", "device_kind_hint": "database", "is_ot": False},
    8123: {"name": "ClickHouse HTTP", "category": "database", "device_kind_hint": "database", "is_ot": False},
    9042: {"name": "Apache Cassandra CQL", "category": "database", "device_kind_hint": "database", "is_ot": False},
    9092: {"name": "Apache Kafka", "category": "messaging", "device_kind_hint": "server", "is_ot": False},
    9200: {"name": "Elasticsearch / OpenSearch", "category": "database", "device_kind_hint": "database", "is_ot": False},
    9300: {"name": "Elasticsearch Transport", "category": "database", "device_kind_hint": "database", "is_ot": False},
    11211: {"name": "Memcached", "category": "database", "device_kind_hint": "database", "is_ot": False},
    27017: {"name": "MongoDB", "category": "database", "device_kind_hint": "database", "is_ot": False},
    28015: {"name": "RethinkDB", "category": "database", "device_kind_hint": "database", "is_ot": False},
    # --- Virtualización, Contenedores & Cloud Native ---
    902: {"name": "VMware ESXi Authd", "category": "virtualization", "device_kind_hint": "hypervisor", "is_ot": False},
    2375: {"name": "Docker Engine API (TCP)", "category": "containers", "device_kind_hint": "hypervisor", "is_ot": False},
    2376: {"name": "Docker Engine TLS", "category": "containers", "device_kind_hint": "hypervisor", "is_ot": False},
    2379: {"name": "etcd Client", "category": "containers", "device_kind_hint": "server", "is_ot": False},
    2380: {"name": "etcd Peer", "category": "containers", "device_kind_hint": "server", "is_ot": False},
    5000: {"name": "Synology DSM / Docker Registry", "category": "storage_web", "device_kind_hint": "server", "is_ot": False},
    5001: {"name": "Synology DSM HTTPS", "category": "storage_web", "device_kind_hint": "server", "is_ot": False},
    6443: {"name": "Kubernetes API Server", "category": "containers", "device_kind_hint": "hypervisor", "is_ot": False},
    8006: {"name": "Proxmox VE Web UI / API", "category": "virtualization", "device_kind_hint": "hypervisor", "is_ot": False},
    8007: {"name": "Proxmox Backup Server", "category": "backup", "device_kind_hint": "server", "is_ot": False},
    9000: {"name": "Portainer / MinIO / PHP-FPM", "category": "containers", "device_kind_hint": "server", "is_ot": False},
    9001: {"name": "MinIO Console / Supervisord", "category": "storage", "device_kind_hint": "server", "is_ot": False},
    9443: {"name": "Portainer HTTPS", "category": "containers", "device_kind_hint": "server", "is_ot": False},
    10250: {"name": "Kubelet API", "category": "containers", "device_kind_hint": "hypervisor", "is_ot": False},
    16509: {"name": "libvirtd / KVM API", "category": "virtualization", "device_kind_hint": "hypervisor", "is_ot": False},
    16514: {"name": "libvirtd TLS", "category": "virtualization", "device_kind_hint": "hypervisor", "is_ot": False},
    # --- Telemetría, Observabilidad & IA ---
    3000: {"name": "Grafana / App Web", "category": "observability", "device_kind_hint": "server", "is_ot": False},
    3100: {"name": "Grafana Loki", "category": "observability", "device_kind_hint": "server", "is_ot": False},
    4317: {"name": "OpenTelemetry OTLP gRPC", "category": "observability", "device_kind_hint": "server", "is_ot": False},
    4318: {"name": "OpenTelemetry OTLP HTTP", "category": "observability", "device_kind_hint": "server", "is_ot": False},
    5601: {"name": "Kibana / OpenSearch Dashboards", "category": "observability", "device_kind_hint": "server", "is_ot": False},
    5666: {"name": "Nagios NRPE", "category": "observability", "device_kind_hint": "server", "is_ot": False},
    8200: {"name": "HashiCorp Vault", "category": "security", "device_kind_hint": "server", "is_ot": False},
    8404: {"name": "HAProxy Prometheus Stats", "category": "proxy", "device_kind_hint": "server", "is_ot": False},
    9090: {"name": "Prometheus Server / Cockpit", "category": "observability", "device_kind_hint": "server", "is_ot": False},
    9093: {"name": "Prometheus Alertmanager", "category": "observability", "device_kind_hint": "server", "is_ot": False},
    9100: {"name": "Node Exporter / JetDirect Printer", "category": "observability_or_printer", "device_kind_hint": "server", "is_ot": False},
    9113: {"name": "Nginx Prometheus Exporter", "category": "observability", "device_kind_hint": "server", "is_ot": False},
    9161: {"name": "ORA-TUI Oracle Exporter", "category": "observability", "device_kind_hint": "database", "is_ot": False},
    9182: {"name": "Windows Exporter", "category": "observability", "device_kind_hint": "server", "is_ot": False},
    9187: {"name": "Postgres Exporter", "category": "observability", "device_kind_hint": "database", "is_ot": False},
    9323: {"name": "Docker Metrics Exporter", "category": "observability", "device_kind_hint": "hypervisor", "is_ot": False},
    10050: {"name": "Zabbix Agent", "category": "observability", "device_kind_hint": "server", "is_ot": False},
    10051: {"name": "Zabbix Server", "category": "observability", "device_kind_hint": "server", "is_ot": False},
    11434: {"name": "Ollama LLM API", "category": "ai", "device_kind_hint": "server", "is_ot": False},
    # --- Red, Cortafuegos, VPN, Identidad & Gestión ---
    21: {"name": "FTP", "category": "file_transfer", "device_kind_hint": "server", "is_ot": False},
    22: {"name": "SSH", "category": "remote_admin", "device_kind_hint": "server", "is_ot": False},
    23: {"name": "Telnet", "category": "network", "device_kind_hint": "access_switch", "is_ot": False},
    25: {"name": "SMTP", "category": "mail", "device_kind_hint": "server", "is_ot": False},
    53: {"name": "DNS", "category": "network", "device_kind_hint": "router", "is_ot": False},
    80: {"name": "HTTP", "category": "web", "device_kind_hint": "server", "is_ot": False},
    88: {"name": "Kerberos KDC", "category": "identity", "device_kind_hint": "server", "is_ot": False},
    111: {"name": "ONC RPC / NFS", "category": "storage", "device_kind_hint": "server", "is_ot": False},
    123: {"name": "NTP", "category": "network", "device_kind_hint": "router", "is_ot": False},
    135: {"name": "MSRPC / WMI", "category": "windows", "device_kind_hint": "server", "is_ot": False},
    139: {"name": "NetBIOS Session", "category": "windows", "device_kind_hint": "server", "is_ot": False},
    161: {"name": "SNMP Agent", "category": "network", "device_kind_hint": "access_switch", "is_ot": False},
    179: {"name": "BGP Routing", "category": "network", "device_kind_hint": "router", "is_ot": False},
    389: {"name": "LDAP / Active Directory", "category": "identity", "device_kind_hint": "server", "is_ot": False},
    443: {"name": "HTTPS / TLS", "category": "web", "device_kind_hint": "server", "is_ot": False},
    445: {"name": "SMB / CIFS", "category": "storage", "device_kind_hint": "server", "is_ot": False},
    514: {"name": "Syslog / RSH", "category": "observability", "device_kind_hint": "server", "is_ot": False},
    515: {"name": "LPD Line Printer", "category": "printer", "device_kind_hint": "printer", "is_ot": False},
    554: {"name": "RTSP IP Camera / Media", "category": "iot_camera", "device_kind_hint": "workstation", "is_ot": False},
    587: {"name": "SMTP Submission", "category": "mail", "device_kind_hint": "server", "is_ot": False},
    623: {"name": "IPMI / BMC OOB", "category": "oob_management", "device_kind_hint": "server", "is_ot": False},
    631: {"name": "IPP / CUPS Printer", "category": "printer", "device_kind_hint": "printer", "is_ot": False},
    636: {"name": "LDAPS", "category": "identity", "device_kind_hint": "server", "is_ot": False},
    993: {"name": "IMAPS", "category": "mail", "device_kind_hint": "server", "is_ot": False},
    995: {"name": "POP3S", "category": "mail", "device_kind_hint": "server", "is_ot": False},
    1194: {"name": "OpenVPN", "category": "vpn", "device_kind_hint": "firewall", "is_ot": False},
    2049: {"name": "NFS Storage", "category": "storage", "device_kind_hint": "server", "is_ot": False},
    3260: {"name": "iSCSI Target", "category": "storage", "device_kind_hint": "server", "is_ot": False},
    3389: {"name": "Microsoft RDP", "category": "remote_admin", "device_kind_hint": "server", "is_ot": False},
    3493: {"name": "NUT UPS Daemon", "category": "power", "device_kind_hint": "ups", "is_ot": False},
    5900: {"name": "VNC Remote Display", "category": "remote_admin", "device_kind_hint": "workstation", "is_ot": False},
    5985: {"name": "WinRM HTTP", "category": "remote_admin", "device_kind_hint": "server", "is_ot": False},
    5986: {"name": "WinRM HTTPS", "category": "remote_admin", "device_kind_hint": "server", "is_ot": False},
    8080: {"name": "HTTP Proxy / Alt Web", "category": "web", "device_kind_hint": "server", "is_ot": False},
    8081: {"name": "Sonatype Nexus / Alt Web", "category": "devops", "device_kind_hint": "server", "is_ot": False},
    8291: {"name": "MikroTik WinBox", "category": "network", "device_kind_hint": "router", "is_ot": False},
    8443: {"name": "HTTPS Alt / UniFi Controller", "category": "network", "device_kind_hint": "server", "is_ot": False},
    8728: {"name": "MikroTik RouterOS API", "category": "network", "device_kind_hint": "router", "is_ot": False},
    8729: {"name": "MikroTik RouterOS API-SSL", "category": "network", "device_kind_hint": "router", "is_ot": False},
    10443: {"name": "FortiGate / SSL VPN", "category": "vpn", "device_kind_hint": "firewall", "is_ot": False},
    51820: {"name": "WireGuard VPN", "category": "vpn", "device_kind_hint": "firewall", "is_ot": False},
}


def identify_services_from_ports(ports: Iterable[Any]) -> List[Dict[str, Any]]:
    """Identifica servicios IT y OT conocidos a partir de una colección de puertos."""
    seen: set = set()
    out: List[Dict[str, Any]] = []
    for raw in ports or ():
        try:
            p = int(raw)
        except (TypeError, ValueError):
            continue
        if p in seen or p <= 0:
            continue
        seen.add(p)
        meta = SERVICE_PORT_CATALOG.get(p)
        if meta:
            out.append(
                {
                    "port": p,
                    "name": meta["name"],
                    "category": meta["category"],
                    "device_kind_hint": meta["device_kind_hint"],
                    "is_ot": bool(meta["is_ot"]),
                }
            )
    out.sort(key=lambda item: (not item["is_ot"], item["port"]))
    return out


def has_ot_protocols(ports: Iterable[Any]) -> bool:
    """Devuelve True si algún puerto pertenece a protocolos OT / SCADA / BMS."""
    return any(bool(item["is_ot"]) for item in identify_services_from_ports(ports))
