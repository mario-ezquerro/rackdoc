# Motor Topológico v4 (`v1.5.0`) — Vistas Multi-Perspectiva, C4 Context Zoom, LOD, FDB `closest_ports`, Snapshots/Drift y Compartición RO

> **Módulos implicados:** `10. Agente IA (RO) -> 2. Esquemas de Red 2D` · `4. Red & Host -> Stacks 2D & Topología Lógica` · `6. Descubrimiento Pasivo RO` · `Visor Público ?share_topo=<token>`

Este documento detalla las capacidades de ingeniería topológica incorporadas en **RackDoc v1.5.0**, combinando el flujo operativo ágil inspirado en `twNetMap` (Fases 1–3) con los 7 pilares arquitectónicos inspirados en `Scanopy` (Fase 4).

---

## 1. Un Inventario → 4+1 Perspectivas Topológicas Especializadas (`view_mode`)

En lugar de mezclar toda la información en un único plano plano, el endpoint `GET /api/v1/ai-agent/network-schema?view_mode=...` (y su espejo MCP `/api/v1/ai-readonly/network-schema`) proyecta el mismo inventario unificado sobre **5 vistas**:

| `view_mode` | Enfoque | Aristas incluidas | Contenedores (`container_type`) |
| :--- | :--- | :--- | :--- |
| **`overview`** | Plano completo en 5 niveles Norte-Sur (`Perímetro L3` ➔ `Core` ➔ `Acceso` ➔ `Servidores` ➔ `Endpoints`). | Todas (`physical_cabling`, `hosting_parent`, `logical_confirmed`, `subnet_l3`, `passive_ro_discovered`, `manual_override`). | Rack / Subred / Nivel |
| **`l2_physical`** | Electrónica de red, switches, puertos y cableado físico/LLDP/FDB puerto a puerto. | `physical_cabling`, `lldp_trunk`, `fdb_access_port`, `fdb_closest_port`, `manual_override`. | Bastidores `RACK_*` + anillos Tarjan (`detected_rings`) |
| **`l3_logical`** | Segmentación IPAM por subred/VLAN y gateways L3. | `subnet_l3`, `logical_confirmed`, `manual_override`. | Subredes `SUB_*` |
| **`workloads`** | Hipervisores físicos, máquinas virtuales huésped y contenedores Docker/Proxmox. | `hosting_parent`, `logical_confirmed`, dependencias de runtime. | Hipervisores `HV_*` |
| **`applications`** | Servicios de negocio, Stacks 2D y postura SRE/FinOps/OT. | `logical_confirmed`, dependencias TCP descubiertas, `manual_override`. | Stacks 2D `STACK_*` / Niveles |

---

## 2. Algoritmos de Layout, Detección de Anillos y Anclaje Anti-Obstáculos

### 2.1. Modos de Layout (`TopologyLayoutMode`)
- **`Jerárquico` (`hierarchical`)**: ordenamiento en 4 pasadas baricéntricas + centrado de nodos padres sobre sus hijos para minimizar cruces entre capas Norte-Sur.
- **`Agrupado` (`grouped`)**: agrupa automáticamente por Bastidor Rack, Subred L3, Hipervisor o Stack Tecnológico.
- **`Force-Directed` (`force`)**: simulación determinista de fuerzas de repulsión y resortes según conectividad.
- **`Anillo L2` (`ring`)**: detecta bloques biconectados de `>= 5` nodos mediante **algoritmo iterativo de Tarjan** (`detectL2Rings`) —excluyendo pares redundantes de ≤4 nodos— y los distribuye en elipses limpias con los nodos de borde colgando por debajo sin solapamientos.
- **`Manual` (`staticManual`)**: respeta íntegramente las coordenadas arrastradas por el operador (`TopologyOverride` `node_pos`).

### 2.2. Colapso Progresivo por Contenedor ("C4 Context Zoom" `N1..N4`)
- Selector rápido `N1..N4` y clic sobre contenedores colapsados (`applyContainerCollapse`):
  - Reemplaza todos los miembros del contenedor por un nodo resumen `COLLAPSED::<containerId>` indicando nodos totales, nodos caídos y alertas.
  - Eleva y agrega automáticamente todas las aristas entre contenedores (`Nx Enlaces`), preservando la velocidad máxima del bundle.

### 2.3. Handle Picking con `ObstacleGrid` + Recorte Liang-Barsky
- Para cada arista entre tarjetas detalladas, `pickBestEdgeHandles` evalúa los 16 pares posibles de lados (`top`/`bottom`/`left`/`right`) puntuando:
  $$\text{score} = \max(16, \text{dist}^2) \times (1 + 3 \times \text{tarjetasAtravesadas}) \times \text{penalizaciónDirección}$$
- El conteo de colisiones usa `ObstacleGrid` espacial y recorte exacto segmento-rectángulo **Liang-Barsky** (`segmentIntersectsRect`).

---

## 3. Semántica de Enlaces L2, Mismatch de Velocidad y Path Tracing

- **Modos de coloreado (`TopologyEdgeColoring`)**:
  - `Tipo`: cableado UTP/Fibra, Hipervisor➔VM, lógico confirmado, descubierto RO (discontinuo) y manual/override.
  - `Velocidad`: grosor y color por banda (`<=100M` ámbar, `1G` verde, `2.5G..10G` azul cian, `>=25G` morado). Cuando ambos extremos declaran distinta banda (`hasSpeedMismatch`), se dibuja un **gradiente bicolor** de origen a destino.
  - `Riesgo`: resalta en rojo/ámbar los enlaces que tocan equipos caídos o con alertas SPOF/SRE.
- **Trazado Interactivo (`Trazador de Ruta & Saltos L2/L3`)**:
  - En el inspector derecho, muestra los saltos adyacentes puerto a puerto (`getAdjacentHops`) para navegar en 1 clic y calcula la ruta más corta (`findShortestPath`) hacia cualquier otro nodo del grafo.

---

## 4. Zoom Semántico (LOD), Etiquetas sin Colisión y Viewport Culling

- Al hacer zoom out por debajo de `kDetailZoomThreshold = 0.45` en grafos medianos/grandes (`>= 40` nodos), las tarjetas conmutan a **bloques de estado minimalistas** y una capa superior `IgnorePointer` pinta las etiquetas de zonas y nodos principales a **tamaño fijo legible en pantalla** con rechazo espacial de solapamientos (`computePlacedContainerLabels`, rejilla de `64 px`).
- A partir de `kCullingThresholdNodes = 150` nodos, se aplica *viewport culling* automático descartando del árbol de widgets las tarjetas fuera del área visible + margen de `240 px`.

---

## 5. Descubrimiento Pasivo RO, FDB Multi-Switch `closest_ports`, Catálogo IT+OT y Conectores Nativos

1. **Walk SNMP Extendido (`POST /api/v1/ai-agent/passive-discovery/snmp-walk`)**:
   - Recorre `IF-MIB`, `LLDP-MIB`, `IP-MIB` (ARP), `BRIDGE-MIB` (`dot1dBasePortIfIndex` + `dot1dTpFdbPort`) y `TCP-MIB` (`tcpConnState == 2`).
2. **Resolución FDB Multi-Switch (`resolve_closest_fdb_ports` / `reconcile_global_fdb_topology`)**:
   - Cruza las tablas MAC aprendidas en todos los switches: si una MAC aparece en un *trunk* Core con 40 MACs y en una boca de acceso con 1 MAC, vincula el endpoint exclusivamente al **puerto de acceso más cercano**.
3. **Catálogo IT + OT/Industrial (`service_catalog.py`)**:
   - Identifica automáticamente más de 100 servicios IT y OT/SCADA/BMS (`Modbus TCP :502`, `OPC UA :4840`, `BACnet/IP :47808`, `Siemens S7comm :102`, `DNP3 :20000`, `EtherNet/IP :44818`, `MQTT :1883/8883`, `PostgreSQL :5432`, `Proxmox :8006`, `Docker :2375`, `Ollama :11434`, etc.) etiquetando equipos OT con insignia **`OT`**.
4. **Conectores Nativos Solo-Lectura (`4. Red & Host -> Conectores`)**:
   - **`proxmox_ve`** (`GET /api2/json/cluster/resources` vía Token API o Ticket).
   - **`docker_engine`** (`GET /containers/json?all=1`).
   - **`unifi_controller`** (`GET /api/s/{site}/stat/device` + `stat/sta` o Integration API Key).
   - Todos archivados en `ai_passive_discovery_snapshots` respetando el flujo `Human-in-the-Loop`.

---

## 6. Feedback Loop (`TopologyOverride`), Snapshots/Drift y Compartición Solo-Lectura

| Funcionalidad | Endpoints | Roles / Acceso |
| :--- | :--- | :--- |
| **Overrides persistentes** | `PUT /network-schema/positions`, `POST /network-schema/rearrange`, `PUT /network-schema/node-override`, `POST /network-schema/link-override`, `POST /network-schema/ai-infer` | `editor` / `admin` |
| **Snapshots históricos** | `GET/POST /network-schema/snapshots`, `GET/DELETE /network-schema/snapshots/{id}` | Lectura `viewer+`, escritura `editor+` |
| **Auditoría de Drift** | `GET /network-schema/snapshots/{id}/diff?compare_to_snapshot_id=...` | `viewer+` (JSON + `markdown_digest` + resaltado en canvas) |
| **Enlaces públicos RO** | `GET/POST /network-schema/shares`, `DELETE /network-schema/shares/{id}` · Acceso sin login: `GET /api/v1/public/topology-shares/{token}` y `POST .../access` | Gestión `editor+`; visor público `?share_topo=<token>` (contraseña bcrypt y caducidad opcionales; admite `<iframe>`) |

---

## 7. Suites CI de Calidad Topológica y Tests

- **Backend**:
  - `backend/tests/test_topology_layout_quality.py`: verifica **0 solapes** de cajas en `l2_physical`, `l3_logical`, `workloads` y `applications`, detección Tarjan de anillos de 5 switches, algoritmo `closest_ports` y catálogo IT+OT.
  - `backend/tests/test_ai_agent_readonly.py` y `backend/tests/test_network_hosts_sre_and_webhooks.py`: cubren layout v3, overrides, `ai-infer` (LLM mock + determinista), walk SNMP ARP/FDB/TCP, snapshots/drift, compartición pública con contraseña/revocación y conectores Proxmox/Docker/UniFi.
- **Frontend**:
  - `frontend/test/topology_graph_engine_test.dart`: verifica cero solapes de nodos, heurística baricéntrica, colapso C4, `ObstacleGrid` + Liang-Barsky, detección de anillos `>=5` nodos, mismatch de velocidad L2, `findShortestPath` y colocación LOD de etiquetas sin colisión.
