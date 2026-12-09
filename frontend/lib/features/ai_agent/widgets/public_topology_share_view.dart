import 'package:flutter/material.dart';
import '../../../core/api_client.dart';
import '../../../core/theme.dart';
import '../../../shared/widgets/diagram_exporter.dart';
import '../../../shared/widgets/topology_graph_canvas.dart';
import '../../../shared/widgets/topology_graph_engine.dart';

/// Visor público 100% solo-lectura de topología compartida (`?share_topo=<token>`).
/// Permite auditoría sin login o protegida por contraseña, zoom/pan, coloreado por
/// velocidad L2 y exportación PNG / SVG / DrawIO / PDF sin exponer edición ni CMDB.
class PublicTopologyShareView extends StatefulWidget {
  final String token;

  const PublicTopologyShareView({super.key, required this.token});

  @override
  State<PublicTopologyShareView> createState() => _PublicTopologyShareViewState();
}

class _PublicTopologyShareViewState extends State<PublicTopologyShareView> {
  final RackDocApiClient _api = RackDocApiClient();
  final GlobalKey _repaintKey = GlobalKey();
  final GlobalKey<TopologyGraphCanvasState> _canvasKey =
      GlobalKey<TopologyGraphCanvasState>();
  final TextEditingController _pwCtrl = TextEditingController();

  bool _loading = true;
  bool _requiresPassword = false;
  String? _error;
  Map<String, dynamic> _shareMeta = const {};
  Map<String, dynamic> _schema = const {};

  TopologyLayoutMode _layoutMode = TopologyLayoutMode.hierarchical;
  TopologyDensityMode _densityMode = TopologyDensityMode.compactIcons;
  TopologyEdgeColoring _edgeColoring = TopologyEdgeColoring.byType;
  double _spacing = 150.0;
  String? _selectedNodeId;
  String? _selectedEdgeId;
  TopologyLayoutResult? _latestLayout;

  @override
  void initState() {
    super.initState();
    _loadShare();
  }

  @override
  void dispose() {
    _pwCtrl.dispose();
    super.dispose();
  }

  TopologyLayoutMode _parseLayoutMode(String raw) {
    switch (raw) {
      case 'force':
        return TopologyLayoutMode.force;
      case 'grouped':
        return TopologyLayoutMode.grouped;
      case 'ring':
        return TopologyLayoutMode.ring;
      case 'static':
        return TopologyLayoutMode.staticManual;
      default:
        return TopologyLayoutMode.hierarchical;
    }
  }

  TopologyEdgeColoring _parseEdgeColoring(String raw) {
    switch (raw) {
      case 'speed':
        return TopologyEdgeColoring.bySpeed;
      case 'risk':
        return TopologyEdgeColoring.byRisk;
      default:
        return TopologyEdgeColoring.byType;
    }
  }

  Future<void> _loadShare() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final res = await _api.getPublicTopologyShare(widget.token);
      if (!mounted) return;
      _applySharePayload(res);
    } catch (e) {
      if (mounted) {
        setState(() {
          _error = '$e';
          _loading = false;
        });
      }
    }
  }

  Future<void> _unlockWithPassword() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final res = await _api.accessPublicTopologyShare(
        widget.token,
        _pwCtrl.text,
      );
      if (!mounted) return;
      _applySharePayload(res);
    } catch (e) {
      if (mounted) {
        setState(() {
          _error = '$e';
          _loading = false;
        });
      }
    }
  }

  void _applySharePayload(Map<String, dynamic> res) {
    final reqPw = res['requires_password'] == true;
    final rawSchema = res['schema'];
    setState(() {
      _shareMeta = res;
      _requiresPassword = reqPw;
      _schema = rawSchema is Map
          ? Map<String, dynamic>.from(rawSchema)
          : const <String, dynamic>{};
      _layoutMode = _parseLayoutMode((res['layout_mode'] ?? 'hierarchical').toString());
      _edgeColoring = _parseEdgeColoring((res['edge_coloring'] ?? 'type').toString());
      _loading = false;
    });
  }

  List<TopologyGraphZone> _zones() {
    final active = _latestLayout?.zones;
    if (active != null && active.isNotEmpty) return active;
    return ((_schema['zones'] ?? const []) as List)
        .map((e) => Map<String, dynamic>.from(e as Map))
        .map(
          (z) => TopologyGraphZone(
            id: (z['id'] ?? '').toString(),
            title: (z['title'] ?? '').toString(),
            subtitle: (z['subtitle'] ?? '').toString(),
            x: ((z['x'] ?? 0) as num).toDouble(),
            y: ((z['y'] ?? 0) as num).toDouble(),
            width: ((z['width'] ?? 1400) as num).toDouble(),
            height: ((z['height'] ?? 180) as num).toDouble(),
            colorHex: (z['color_hex'] ?? '#2563EB').toString(),
          ),
        )
        .toList();
  }

  List<TopologyGraphNode> _nodes() {
    return ((_schema['nodes'] ?? const []) as List)
        .map((e) => Map<String, dynamic>.from(e as Map))
        .map(
          (n) => TopologyGraphNode(
            id: (n['id'] ?? '').toString(),
            code: (n['code'] ?? '').toString(),
            name: (n['name'] ?? '').toString(),
            ip: (n['ip'] ?? '').toString(),
            subtitle: (n['subtitle'] ?? '').toString(),
            layerKey: (n['layer_key'] ?? 'compute_and_services').toString(),
            deviceKind: (n['device_kind'] ?? 'unknown').toString(),
            rackCode: (n['rack_code'] ?? '').toString(),
            subnetLabel: (n['subnet_label'] ?? '').toString(),
            status: (n['status'] ?? 'online').toString(),
            colorHex: (n['color_hex'] ?? '#2563EB').toString(),
            x: ((n['x'] ?? 0) as num).toDouble(),
            y: ((n['y'] ?? 0) as num).toDouble(),
            width: ((n['width'] ?? 232) as num).toDouble(),
            height: ((n['height'] ?? 84) as num).toDouble(),
            isClusterGroup: n['is_cluster_group'] == true,
            riskCount: ((n['risk_badges'] ?? const []) as List).length,
            containerId: (n['container_id'] ?? '').toString(),
            containerLabel: (n['container_label'] ?? '').toString(),
            containerType: (n['container_type'] ?? 'layer').toString(),
            isOtDevice: n['is_ot_device'] == true,
            raw: n,
          ),
        )
        .toList();
  }

  List<TopologyGraphEdge> _edges() {
    return ((_schema['edges'] ?? const []) as List)
        .map((e) => Map<String, dynamic>.from(e as Map))
        .map(
          (e) => TopologyGraphEdge(
            id: (e['id'] ?? '').toString(),
            sourceId: (e['source_id'] ?? '').toString(),
            targetId: (e['target_id'] ?? '').toString(),
            label: (e['label'] ?? '').toString(),
            detail: (e['detail'] ?? '').toString(),
            edgeKind: (e['edge_kind'] ?? 'logical_confirmed').toString(),
            colorHex: (e['color_hex'] ?? '#2563EB').toString(),
            dashed: e['dashed'] == true,
            bundleCount: ((e['bundle_count'] ?? 1) as num).toInt(),
            style: (e['style'] ?? 'medium').toString(),
            speedMbps: (e['speed_mbps'] as num?)?.toInt(),
            sourceSpeedMbps: (e['source_speed_mbps'] as num?)?.toInt(),
            targetSpeedMbps: (e['target_speed_mbps'] as num?)?.toInt(),
            sourcePort: (e['source_port'] ?? '').toString(),
            targetPort: (e['target_port'] ?? '').toString(),
            protocol: (e['protocol'] ?? '').toString(),
            raw: e,
          ),
        )
        .toList();
  }

  DiagramExportDocument _buildExportDocument() {
    final gNodes = _nodes();
    final posMap = _latestLayout?.nodePositions ?? const {};
    return DiagramExportDocument(
      moduleName: 'Topología Compartida RO',
      fileBaseName: 'rackdoc_shared_${widget.token.substring(0, widget.token.length.clamp(0, 8))}',
      title: (_shareMeta['title'] ?? 'Topología Compartida RackDoc').toString(),
      subtitle: 'Vista pública solo-lectura (${_shareMeta['view_mode'] ?? 'overview'})',
      canvasWidth: _latestLayout?.canvasWidth ?? 1600,
      canvasHeight: _latestLayout?.canvasHeight ?? 960,
      repaintBoundaryKey: _repaintKey,
      zones: _zones()
          .map(
            (z) => DiagramExportZone(
              id: z.id,
              title: z.title,
              subtitle: z.subtitle,
              x: z.x,
              y: z.y,
              width: z.width,
              height: z.height,
              colorHex: z.colorHex,
            ),
          )
          .toList(),
      nodes: gNodes
          .map(
            (n) => DiagramExportNode(
              id: n.id,
              code: n.code,
              name: n.name,
              subtitle: n.subtitle,
              ip: n.ip,
              status: n.status,
              x: posMap[n.id]?.dx ?? n.x,
              y: posMap[n.id]?.dy ?? n.y,
              width: n.width,
              height: n.height,
              colorHex: n.colorHex,
            ),
          )
          .toList(),
      edges: _edges()
          .map(
            (e) => DiagramExportEdge(
              id: e.id,
              sourceId: e.sourceId,
              targetId: e.targetId,
              label: e.label,
              detail: e.detail,
              colorHex: e.colorHex,
              dashed: e.dashed,
            ),
          )
          .toList(),
    );
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: AppPalette.slate50,
      appBar: AppBar(
        backgroundColor: Colors.white,
        foregroundColor: AppPalette.slate900,
        elevation: 0.5,
        title: Row(
          children: [
            const Icon(Icons.hub_rounded, color: AppPalette.blue600, size: 22),
            const SizedBox(width: 8),
            Expanded(
              child: Text(
                (_shareMeta['title'] ?? 'RackDoc · Topología Compartida (Solo-Lectura)')
                    .toString(),
                overflow: TextOverflow.ellipsis,
                style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w800),
              ),
            ),
            if ((_shareMeta['snapshot_code'] ?? '').toString().isNotEmpty)
              Chip(
                visualDensity: VisualDensity.compact,
                label: Text(
                  'Snapshot ${_shareMeta['snapshot_code']}',
                  style: const TextStyle(fontSize: 11),
                ),
              ),
          ],
        ),
        actions: [
          if (!_requiresPassword && _schema.isNotEmpty) ...[
            IconButton(
              tooltip: 'Encajar en pantalla (Fit)',
              onPressed: () => _canvasKey.currentState?.fitToScreen(),
              icon: const Icon(Icons.fit_screen_rounded),
            ),
            Padding(
              padding: const EdgeInsets.only(right: 12),
              child: DiagramExportMenuButton(
                compact: true,
                buttonLabel: 'Exportar',
                documentBuilder: _buildExportDocument,
              ),
            ),
          ],
        ],
      ),
      body: _loading
          ? const Center(child: CircularProgressIndicator())
          : _requiresPassword
              ? Center(
                  child: Card(
                    elevation: 2,
                    child: Container(
                      width: 380,
                      padding: const EdgeInsets.all(24),
                      child: Column(
                        mainAxisSize: MainAxisSize.min,
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                          const Text(
                            'Mapa Protegido por Contraseña',
                            style: TextStyle(
                              fontSize: 16,
                              fontWeight: FontWeight.w800,
                            ),
                          ),
                          const SizedBox(height: 8),
                          if (_error != null)
                            Padding(
                              padding: const EdgeInsets.only(bottom: 8),
                              child: Text(
                                _error!,
                                style: const TextStyle(
                                  fontSize: 12,
                                  color: AppPalette.red600,
                                ),
                              ),
                            ),
                          TextField(
                            controller: _pwCtrl,
                            obscureText: true,
                            onSubmitted: (_) => _unlockWithPassword(),
                            decoration: const InputDecoration(
                              labelText: 'Contraseña de acceso solo-lectura',
                              border: OutlineInputBorder(),
                            ),
                          ),
                          const SizedBox(height: 14),
                          FilledButton.icon(
                            onPressed: _unlockWithPassword,
                            icon: const Icon(Icons.lock_open_rounded),
                            label: const Text('Desbloquear Topología'),
                          ),
                        ],
                      ),
                    ),
                  ),
                )
              : _error != null
                  ? Center(
                      child: Text(
                        'No se pudo cargar el enlace compartido: $_error',
                        style: const TextStyle(color: AppPalette.red700),
                      ),
                    )
                  : TopologyGraphCanvas(
                      key: _canvasKey,
                      nodes: _nodes(),
                      edges: _edges(),
                      zones: _zones(),
                      layoutMode: _layoutMode,
                      densityMode: _densityMode,
                      edgeColoring: _edgeColoring,
                      spacing: _spacing,
                      selectedNodeId: _selectedNodeId,
                      selectedEdgeId: _selectedEdgeId,
                      canDragNodes: false,
                      canEditLinks: false,
                      repaintBoundaryKey: _repaintKey,
                      onNodeSelected: (nid) => setState(() => _selectedNodeId = nid),
                      onEdgeSelected: (eid) => setState(() => _selectedEdgeId = eid),
                      onLayoutModeChanged: (m) => setState(() => _layoutMode = m),
                      onDensityModeChanged: (d) => setState(() => _densityMode = d),
                      onEdgeColoringChanged: (c) => setState(() => _edgeColoring = c),
                      onSpacingChanged: (sp) => setState(() => _spacing = sp),
                      onLayoutComputed: (res) => _latestLayout = res,
                    ),
    );
  }
}
