# 🗄️ RackDoc8 — Visual Datacenter, 42U Rack Editor, CMDB Multi-IP, CertScope & SRE Telemetry (DCIM)

**RackDoc8 (`v1.5.2`)** es una plataforma integral de gestión visual de centros de datos (**DCIM**), **CMDB Multi-IP con control anti-colisiones**, **Auditoría de Certificados X.509 (`CertScope`)**, **Motor Topológico v4 Multi-Perspectiva (L2 Física, L3 Subredes, Workloads y Servicios/SRE)**, **Centro de Operaciones y Alarmas SRE**, **Agente IA Analista y Autodocumentador Solo-Lectura (`Ollama Local` + `MCP`)** y **Telemetría Real (Heartbeat + Nagios + SNMP + Prometheus + OpenTelemetry)** desarrollada con **Flutter Web** (WasmGC `dart2wasm` + Canvas 2D interactivo estilo CAD + selección global de texto), **FastAPI (Python 3.12)**, **SQLAlchemy 2.0 + Alembic**, **SQLite WAL**, **Active Directory / LDAP (`ldap3`)**, **Prometheus TSDB**, **Ollama** y **Docker Compose**.

Diseñada para operar sobre **infraestructura real**: las sondas de red, los chequeos de servicio, el descubrimiento pasivo solo-lectura (`SSH`/`WinRM` + `SNMP IF-MIB/LLDP-MIB/IP-MIB/BRIDGE-MIB/TCP-MIB`), los conectores RO (`Proxmox VE`, `Docker Engine`, `UniFi Controller`), la negociación TLS, la autenticación LDAP/AD, la exposición Prometheus y el inventario parten siempre de una medida o de un dato introducido, nunca de valores inventados.

> **Consulta [⚠️ Estado de implementación](#️-estado-de-implementación) y la [Guía del Motor Topológico v4 (`docs/TOPOLOGY_V4_ENGINE.md`)](docs/TOPOLOGY_V4_ENGINE.md)** para ver el alcance exacto de cada conector y las capacidades solo-lectura.

---

## 🧭 Los 10 Módulos Principales de RackDoc8

La barra lateral izquierda estructura el flujo completo de extremo a extremo en **10 módulos** más el conmutador unificado de **`Modo Kiosco (Monitor)`** e incluye **indicador visible de versión (`v1.5.2`, o `UI vX • API vY` ante desajuste)** tanto en el panel de autenticación inicial como en la cabecera de la barra lateral y en `Informes` (contrastado en vivo contra `GET /api/v1/health`), mediante **navegación jerárquica unificada** (`SidebarExpandableGroup`): los **5 módulos con subsecciones** (*Red y monitorización*, *Informes*, *CMDB e IPAM*, *Alarmas* y *Agente IA (RO)*) muestran un **triángulo desplegable que gira 90° (`▶` → `▼`)** directamente en el menú lateral con scroll compartido junto al árbol `INFRAESTRUCTURA` (eliminando barras redundantes de subpestañas dentro de cada dashboard en modo normal y conservándolas únicamente en Modo Kiosco), manteniendo **todos los textos e inspectores seleccionables y copiables (`Ctrl+C` / `Cmd+C`)** sin interferir con el arrastre en los lienzos 2D:

### 1. 📍 `1. Locations (Mapa)` — Mapa Geográfico OpenStreetMap y Planos Personalizados
- Visualización interactiva sobre **OpenStreetMap** sin necesidad de API Keys (*OSM Estándar*, *OSM Claro* y *Topográfico*) con buscador mundial de direcciones y coordenadas (**Nominatim**).
- **Arrastre directo con el ratón (Drag & Drop)** de las Sedes / Datacenters sobre el mapa o sobre planos propios (`JPG`, `PNG`, `GIF`, `WEBP`) con control de zoom y escala.
- Resumen en vivo de plantas, salas, racks y estado Heartbeat (`⚪ Sin monitorizar`, `🟢 Online`, `🟠 Warning`, `🔴 Offline`) por cada sede.

![1. Locations - OpenStreetMap y Planos](docs/screenshots/01_locations_osm.png)

---

### 2. 🏢 `2. Datacenter (Plantas)` — Editor 2D Multi-Planta, Pasillos y Equipos de Planta
- Gestión de edificios con **múltiples plantas** (`Planta 1`, `Planta 2`, etc.) y subida resiliente de planos arquitectónicos en `/app/data/uploads`.
- Posicionamiento y redimensionado 2D de **Pasillos Frío / Caliente**, **Racks** y **Equipos de Planta (`FloorDevice`)** (Cámaras IP, Puntos de Acceso Wi-Fi, Impresoras, SAI/UPS, Sensores IoT y Rosetas de pared).
- **Sincronización bidireccional con CMDB**: permite vincular activos existentes de la CMDB o dar de alta equipos nuevos que se sincronizan automáticamente con su sede correspondiente.

![2. Datacenter - Vista de Planta 2D](docs/screenshots/02_datacenter_floors.png)

---

### 3. 🗄️ `3. Rack Editor (42U)` — Bastidor CAD Front & Back, Cableado y Alineación con CMDB
- **Vista Dual Simultánea (`Front + Back`) o Individual**:
  - Validación automática de **unidades `U` libres consecutivas** al arrastrar equipos con el ratón, historial de deshacer (`Ctrl+Z` / `⌘Z`) y modo mano con barra espaciadora.
  - **Bandejas de Rack 19" (`BDJ`)**: permite alojar hasta 4 mini-equipos (*Routers MikroTik/UniFi, ONTs, Mini-Switches, Mini-PCs/NUCs*) sobre una misma bandeja 1U.
- **Vinculación Directa con Activos Existentes de la CMDB**:
  - Al montar un equipo en una unidad `U`, en una bandeja `BDJ` o como equipo de planta asociado al rack, puedes **seleccionar un activo ya registrado en la CMDB** (mediante el explorador interactivo de activos) para autorrellenar código, hostname, FQDN, IP, modelo y nº de serie sin duplicar registros.
- **Librerías Hardware por Fabricante (`Devices & Librerías`)**:
  - **`Host - HP`**, **`Host - Dell`**, **`Host - Supermicro`**, **`Storage - SAN / NAS`**, **`Network`**, **`Power`**, **`Patching & Passive` (`PATCHBOX` / Patch Panels 24p y 48p)** y **`Bandeja - Equipos Mini`**.
- **Tomas Exteriores Eléctricas (`Schuko 230V`) y de Fibra Óptica (`FIBRA-EXT-1`)** situadas a la derecha del bastidor.
- **Detección Proactiva de Colisiones de IP con la CMDB**: asistente interactivo para **unificar ambos registros en un único activo** o **reasignar la IP**.

![3. Rack Editor 42U - Vista Dual Front & Back, Cableado Punto a Punto y Equipos de Planta](docs/screenshots/03_rack_editor_dual_front_back.png)

![3. Rack Editor 42U - Librerías y Tomas Exteriores](docs/screenshots/03_rack_editor_schuko.png)

---

### 4. 🕸️ `4. Red & Host` — Stack Tecnológico 2D, Topología Lógica, Nagios, SNMP, Prometheus y Ansible
Cabecera limpia y adaptativa a todo el ancho de ventana, organizada en **6 subsecciones desplegables desde el menú lateral**:
1. **`1. Stacks 2D y negocio` (`Stack Tecnológico`)**:
   - Lienzo 2D estilo CAD para diseñar múltiples esquemas de servicio (ej. *Portal Ecommerce, ERP, Clúster K8s*), dibujar **zonas delimitadoras**, arrastrar **nodos vinculados a activos CMDB**, trazar **flechas de flujo** y abrir la **ventana técnica flotante** con gráficas Prometheus y acceso SSH.
2. **`2. Topología de capas`**:
   - Mapa automático en 5 capas (`Core/Firewall`, `Switches`, `Hipervisores`, `VMs/Contenedores`, `BBDD/Middleware`) y gestión de enlaces lógicos.
3. **`3. Nagios y Heartbeats`**:
   - Máquina de estados estilo **Nagios Core (`OK`, `WARNING`, `CRITICAL`, `UNKNOWN` en modo `SOFT`/`HARD`)** sobre 6 transportes reales (`ICMP`, `TCP`, `UDP`, `SSH`, `HTTP/HTTPS` con validación SSL y `SNMP` ASN.1/BER v1/v2c/v3).
4. **`4. Switches SNMP y conectores`**:
   - Comprobación SNMP real al puerto `161/UDP` (`sysDescr`) y conectores RO (`Proxmox VE`, `Docker Engine`, `UniFi Controller`, exporters Prometheus).
5. **`5. Gráficas Prometheus`**:
   - Integración directa con **`rackdoc-prometheus` (`:9090`)**, descubrimiento dinámico `File SD` (`targets_dynamic.json`), receptor HTTP **OpenTelemetry (`POST /api/v1/otel/v1/metrics`)** y guías descargables en Markdown para instalar agentes en Linux/Windows.
6. **`6. Aprovisionamiento Ansible`**:
   - Generación y ejecución de playbooks Ansible, credenciales de aprovisionamiento y alta asistida de hosts/agentes (`Linux` / `Windows` / `OTel`).

---

### 5. 📊 `5. Dashboard & Excel` — Auditoría Hierro Línea a Línea, Patch Panels Boca a Boca y Excel
- **Hierro Línea a Línea (`U42 -> U1`)**, **Patch Panels Boca a Boca (`1..24` / `1..48`)** y **Sistemas Monitorizados (Heartbeat)**.
- **Importación y Exportación Excel (`.xlsx`)**: plantilla descargable, importación masiva y exportación multicapa completa.

---

### 6. 🗂️ `6. CMDB & Control IPs` — Inventario Estilo Excel, Multi-IP, Locations y Anti-Colisiones
1. **`1. Inventario CMDB & Multi-IP`**: tabla ordenable estilo hoja de cálculo con saltos directos al Rack (`U`) y al Stack Tecnológico, activación de Heartbeat en 1 clic y resolución guiada de colisiones IP.
2. **`2. Verificador Manual de IPs Libres` (*Deep IP Probe* & Escáner CIDR)**: combina *ICMP + TCP Multi-Puerto + ARP/MAC + DNS PTR*.
3. **`3. Subredes, VLANs & Mapa de Red (`.1` a `.254`)**: matriz IPAM interactiva vinculada a Sedes (`1. Locations`).
4. **`4. Árbol Servidor Físico -> VMs`**: jerarquía de virtualización y contenedores sobre cada hipervisor físico.

![6. CMDB & Control IPs - Tabla Inventario Estilo Excel, Multi-IP y Detección de Colisiones](docs/screenshots/06_cmdb_inventario_excel_multi_ip.png)

---

### 7. 🔐 `7. CertScope (SSL/TLS)` — Auditoría, Verificación Automática y Alertas de Caducidad
- **Modo Automático (`https_live` + `STARTTLS`)** y **Modo Manual / PEM (`manual`)** con extracción de `CN`, `CA`, `SANs`, `Serial`, `SHA-256`, versión TLS y días restantes.
- Enlaces directos de salto a Rack, Planta, CMDB y Stack Tecnológico, más avisos por correo y webhook a equipos de guardia.

---

### 8. 🚨 `8. Alarmas SRE` — Estado en Vivo, Navegador de 5 Columnas, SLOs y Automatización
Cabecera adaptativa de ancho completo y **4 pestañas especializadas**:
1. **`1. Estado de Dispositivos & Alarmas en Vivo` (Pestaña Principal)**:
   - Muestra todos los dispositivos priorizados por severidad (`DOWN / CRITICAL` primero), buscador instantáneo y filtros combinables.
   - Indica **desde cuándo está en alarma (`Fecha/Hora` y tiempo transcurrido)**, chequeos fallidos y grupos de guardia asignados.
   - Al final de cada fila incorpora **enlaces directos en 1 clic a todos los dashboards donde participa el activo** (`1. Mapa`, `2. Planta`, `3. Rack`, `4. Red & Host`, `5. Dashboard`, `6. CMDB` y `7. CertScope`).
2. **`2. Avisos de Alarmas, Contactos AD/Local & Matriz de 5 Columnas`**:
   - Navegador interactivo con Drag & Drop y botones de **edición (lápiz) y borrado (papelera)**:
     `1. GRUPOS DE HOSTS` $\rightarrow$ `2. HOSTS DEL GRUPO` $\rightarrow$ `3. GRUPOS DE USUARIOS` $\rightarrow$ `4. MIEMBROS DEL GRUPO` $\leftarrow$ **`5. USUARIOS CONOCIDOS (AD / Locales / Contactos)`**.
   - Configuración directa del **servidor SMTP** para envío real de correos de alarma, ventanas de mantenimiento programadas e historial de entregas.
3. **`3. Objetivos SLO / Error Budgets & Políticas SRE`**.
4. **`4. Automatización Ansible, API REST (`cURL` / `Puppet`) & Manifiesto IA`**.

---

### 9. ⚙️ `9. Administración` — Usuarios Locales, Active Directory / LDAP Real y 4 Roles RBAC
- **Autenticación Local (`bcrypt` + `JWT`)** y **4 roles RBAC** (`admin`, `editor`, `operator`, `viewer`) aplicados globalmente en `/api/v1`.
- **Integración Real con Active Directory / LDAP (`ldap3`)**:
  - Gestión de múltiples controladores de dominio (`ldap://` y `ldaps://`), botón **«Probar Conexión LDAP»** en vivo y explorador real de usuarios del directorio.
  - **Inicio de sesión contra AD/LDAP** (`DOMINIO\usuario`, `usuario@dominio` o `sAMAccountName`) con **Auto-Provisioning Just-In-Time (JIT)**, mapeo automático de grupos `memberOf` a roles RBAC y sincronización automática con los contactos de `8. Alarmas SRE`.

![4. Administración - 4 Roles RBAC y fichas de servidor AD](docs/screenshots/04_admin_rbac_ad.png)

---

### 10. ✨ `10. Agente IA (Solo-Lectura)` — Autodocumentación, Motor Topológico v4, SPOFs, FinOps, Descubrimiento Pasivo RO y MCP
Opera bajo un **Triple Candado Solo-Lectura** (`Zero-Touch` hacia la red + sanitizador de secretos + `Human-in-the-Loop` sobre la CMDB), apoyado por defecto en **`rackdoc-ollama` (`qwen2.5:7b` local On-Premise)** o conmutable desde `9. Administración` a proveedores externos cifrados con Fernet (`OpenAI-compatible`, `Gemini`, `Anthropic`):
1. **`1. Autodocumentación & Runbooks`**: genera dossiers técnicos en Markdown (`.md` descargable) + diagramas `Mermaid` por CPD, Sede, Rack, Stack o Host.
2. **`2. Esquemas de Red 2D (Motor v4)`**: lienzo interactivo multi-perspectiva (**`Global`** | **`L2 Física`** | **`L3 Subredes`** | **`Workloads`** | **`Servicios/SRE`**) con layouts **Jerárquico/Baricéntrico**, **Force-Directed**, **Agrupado**, **Anillo L2 (Tarjan)** y **Manual**; modos `Iconos Compactos` / `Tarjetas`, colapso C4 por contenedor (`N1..N4`), Handle Picking anti-obstáculos (`ObstacleGrid` + Liang-Barsky), coloreado por **velocidad L2 / *mismatch***, trazado salto-a-salto, zoom semántico **LOD**, overrides persistentes, **Snapshots con auditoría de Drift**, **enlaces públicos RO (`?share_topo=...`)**, exportación **`.DRAWIO`**, **`.DIA`**, **`.PNG` (2x)**, **`.PDF` (A4)**, **`.SVG`**, **`.CSV`** y publicación con 1 clic en **`4. Red & Host`**.
3. **`3. SPOFs, SRE & FinOps`**: detección determinista de puntos únicos de fallo (hipervisor, bastidor, energía), activos críticos sin guardia SRE, certificados por caducar y análisis de capacidad/sobredimensionamiento contra **Prometheus TSDB**.
4. **`4. Copiloto Solo-Lectura`** y **`5. Borradores CMDB`** aplicables con 1 clic.
5. **`6. Descubrimiento Pasivo RO`**: auditoría en memoria sin escritura remota por **SSH Linux / WinRM Windows**, **Walk SNMP extendido (`IF-MIB`, `LLDP-MIB`, `IP-MIB`, `BRIDGE-MIB` `closest_ports` y `TCP-MIB`)**, catálogo de servicios **IT + OT/Industrial** y **Servidor MCP Oficial (`backend/mcp_server/rackdoc_mcp.py`)**.

---

## ⚠️ Estado de implementación

RackDoc no inventa medidas: las sondas, los chequeos de servicio, la autenticación LDAP/AD y las métricas que publica salen siempre de una comprobación real o de un dato introducido a mano. Detalle de alcance actual:

### 1. Inventario SNMP y Resolución FDB (`IF-MIB` / `LLDP-MIB` / `IP-MIB` / `BRIDGE-MIB` / `TCP-MIB`)
- **En `10. Agente IA (RO) -> 6. Descubrimiento Pasivo RO` (`POST /api/v1/ai-agent/passive-discovery/snmp-walk`)**: recorre `IF-MIB`, `LLDP-MIB`, tablas ARP (`IP-MIB`), tablas MAC FDB (`BRIDGE-MIB`) y sockets en escucha (`TCP-MIB`) en modo lectura, aplica resolución global `closest_ports` multi-switch y vuelca bocas/enlaces tras aprobación humana (`editor`/`admin`).
- **En `4. Red & Host` (`POST /api/v1/network-hosts/snmp-discover`)**: realiza la comprobación rápida de `sysDescr` para dar de alta y validar switches.

### 2. Conectores de Infraestructura y Webhooks
- **Operativos en modo Solo-Lectura / Prometheus**: **`snmp_switch`**, **`proxmox_ve`** (`/api2/json/cluster/resources`), **`docker_engine`** (`/containers/json?all=1`), **`unifi_controller`** (`/api/s/{site}/stat/device` + `stat/sta`) y exporters de **Prometheus (`node_exporter`, `windows_exporter`, `haproxy_stats`, etc.)**.
- **Pendientes de integración remota directa (`last_sync_status = "never"`)**: conectores propietarios `vmware_vsphere`, `hyperv`, `kvm_libvirt`, `xcpng`, `kubernetes` y consultas directas a motores BBDD.
- **Transporte de avisos**: el envío por **correo SMTP es 100% real** tanto en `8. Alarmas SRE` como en `7. CertScope`; los webhooks HTTP están implementados en `7. CertScope` y pendientes de conectar en la ruta de `8. Alarmas SRE`.

---

## 🤖 Guías de Automatización y Topología (`v1.5.0`)
- 👉 **[Guía del Motor Topológico v4: 4 Perspectivas, C4 Zoom, LOD, FDB `closest_ports`, Snapshots/Drift y Compartición RO — `docs/TOPOLOGY_V4_ENGINE.md`](docs/TOPOLOGY_V4_ENGINE.md)**
- 👉 **[Guía del Agente IA Solo-Lectura, Esquemas 2D, Descubrimiento Pasivo y Servidor MCP — `docs/AI_READONLY_AGENT_OLLAMA_MCP.md`](docs/AI_READONLY_AGENT_OLLAMA_MCP.md)**
- 👉 **[Guía de Alta Automática vía API REST (`cURL`, `Ansible` y `Puppet`) — `docs/API_ONBOARDING_CURL_ANSIBLE_PUPPET.md`](docs/API_ONBOARDING_CURL_ANSIBLE_PUPPET.md)**
- 👉 **[Guía Maestra de Monitorización Prometheus, Webhooks Ansible y Agentes IA — `docs/AUTOMATION_ANSIBLE_PROMETHEUS_AGENTS.md`](docs/AUTOMATION_ANSIBLE_PROMETHEUS_AGENTS.md)**
- 👉 **[Arquitectura Técnica y Estructura Modular — `ARCHITECTURE.md`](ARCHITECTURE.md)**

---

## 🚀 Despliegue Rápido con Docker Compose

```bash
cp .env.example .env
docker compose up -d --build
# Opcional: descargar el modelo LLM local por defecto (también disponible con 1 clic en 9. Administración)
docker exec rackdoc-ollama ollama pull qwen2.5:7b
```

| Servicio / Contenedor | URL Local | Descripción |
| :--- | :--- | :--- |
| **`rackdoc-frontend`** | [http://localhost:8181](http://localhost:8181) | Interfaz gráfica interactiva **RackDoc8** (Flutter Web + Nginx). |
| **`rackdoc-backend`** | [http://localhost:8180/docs](http://localhost:8180/docs) | API REST **FastAPI (`/api/v1`)**, Swagger UI, ReDoc (`/redoc`) y receptor OTLP. |
| **`rackdoc-prometheus`** | [http://localhost:9090](http://localhost:9090) | Servidor **Prometheus TSDB** integrado con scrape automático cada 15 s. |
| **`rackdoc-ollama`** | [http://localhost:11434](http://localhost:11434) | Motor **Ollama Local LLM** On-Premise (`qwen2.5:7b` persistido en `./data/ollama`). |

---

## 🧪 Calidad de Código y Tests Automatizados

```bash
# 1. Backend: escáner estático de atributos ORM SQLAlchemy + batería pytest aislada
cd backend
.venv/bin/python tools/escaneo_atributos_orm.py
.venv/bin/pytest

# 2. Frontend: análisis estático estricto (0 issues) + tests de widgets y modelos RBAC
cd ../frontend
flutter analyze
flutter test
```

---

## 🏗️ Estructura Modular del Proyecto

```text
rackdoc/
├── .env.example                        # Variables de entorno por defecto
├── VERSION                             # Versión canónica del sistema (1.5.0)
├── docker-compose.yml                  # Orquestación de 4 contenedores (backend :8180, frontend :8181, prometheus :9090, ollama :11434)
├── ARCHITECTURE.md                     # Arquitectura técnica detallada, flujo de datos y modelo SQL
├── docs/                               # Guías operativas (TOPOLOGY_V4_ENGINE, AI_READONLY_AGENT_OLLAMA_MCP, Ansible/Puppet/Prometheus)
├── backend/                            # API REST en Python 3.12 + FastAPI + SQLAlchemy 2.0 + Alembic + ldap3
│   ├── alembic/                        # Migraciones versionadas del esquema SQL (head c4d82e5f1a23)
│   ├── tools/escaneo_atributos_orm.py  # Verificador AST estático de columnas y relaciones SQLAlchemy
│   ├── tests/                          # Suite pytest sobre base de datos temporal aislada
│   └── app/
│       ├── main.py                     # Ensamblaje FastAPI, ciclo de vida, CORS y OpenAPI 3.1.0 (/api/v1)
│       ├── database.py                 # Motor SQLite WAL / SQLAlchemy y gestión de sesiones
│       ├── security.py                 # Hashing bcrypt+SHA256, tokens JWT y matriz RBAC de 4 roles
│       ├── models.py                   # Modelos ORM SQLAlchemy (incl. TopologyOverride, TopologySnapshot, TopologyShareLink)
│       ├── schemas.py                  # Esquemas de validación Pydantic v2
│       ├── routers/                    # Routers por dominio (auth/AD, locations, racks, cmdb, network_hosts, ai_agent, certscope...)
│       └── services/                   # Lógica de negocio y Motor Topológico v4 (ai_network_schema_service, topology_snapshot_service, infra_connectors_service, service_catalog...)
└── frontend/                           # Aplicación interactiva modular en Flutter Web (WasmGC)
    ├── test/                           # Tests de motor topológico (topology_graph_engine_test.dart) e interfaz/RBAC (widget_test.dart)
    └── lib/
        ├── main.dart                   # Shell principal, puerta pública ?share_topo=, Login Gate y Modo Kiosco
        ├── core/                       # Cliente HTTP REST (/api/v1), paleta visual y utilidades Web/IO
        ├── models/                     # Modelos tipados de dominio (datacenter_models.dart)
        ├── shared/widgets/             # Motor topológico v4 (topology_graph_engine.dart, topology_graph_canvas.dart), explorador CMDB y exportador de diagramas
        └── features/
            ├── locations/              # 1. Mapa OpenStreetMap y planos personalizados
            ├── datacenter/             # 2. Planta 2D (dividido en sections/ y widgets/)
            ├── rack_editor/            # 3. Rack Editor 42U Front/Back (dividido en sections/ y widgets/)
            ├── network_hosts/          # 4. Red & Host (Stacks 2D con InteractiveViewer, Topología Lógica Grafo/5 Capas, Nagios, SNMP, Prometheus)
            ├── dashboard/              # 5. Dashboard Hierro, Patch Panels y Excel
            ├── cmdb/                   # 6. CMDB Multi-IP, Deep IP Probe e IPAM (dividido en tabs/)
            ├── certscope/              # 7. CertScope auditoría X.509 SSL/TLS
            ├── sre_alarms/             # 8. Alarmas SRE (vista dedicada SreAlarmsView + 5 columnas)
            ├── admin/                  # 9. Administración (Usuarios locales, AD/LDAP real y RBAC)
            └── ai_agent/               # 10. Agente IA RO, Motor Topológico v4, Descubrimiento Pasivo RO y PublicTopologyShareView
```
