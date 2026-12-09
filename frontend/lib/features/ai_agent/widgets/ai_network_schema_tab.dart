import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import '../../../core/api_client.dart';
import '../../../core/theme.dart';
import '../../../core/widgets/avisos.dart';
import '../../../shared/widgets/diagram_exporter.dart';
import '../../../shared/widgets/topology_graph_canvas.dart';
import '../../../shared/widgets/topology_graph_engine.dart';

/// Pestaña **`Esquemas de Red 2D (Según Análisis IA)`**:
/// Renderiza en un lienzo interactivo multi-layout (`Jerárquico`, `Force-Directed`,
/// `Agrupado por Rack/Subred`, `Manual`) con modo `Iconos Compactos` / `Tarjetas`,
/// clústeres colapsables de endpoints, Fit-to-Screen real, inspector lateral y
/// exportación a `.DRAWIO`, `.DIA`, `.PNG`, `.PDF`, `.SVG`, `.CSV`, `.JSON`.
class AiNetworkSchemaTab extends StatefulWidget {
  final RackDocApiClient api;
  final Map<String, dynamic> scopeTargets;
  final bool canEdit;
  final void Function(int rackId, int? deviceId)? onNavigateToRack;
  final void Function(int stackId)? onNavigateToTechStack;

  const AiNetworkSchemaTab({
    super.key,
    required this.api,
    required this.scopeTargets,
    required this.canEdit,
    this.onNavigateToRack,
    this.onNavigateToTechStack,
  });

  @override
  State<AiNetworkSchemaTab> createState() => _AiNetworkSchemaTabState();
}

class _AiNetworkSchemaTabState extends State<AiNetworkSchemaTab> {
  final GlobalKey _repaintKey = GlobalKey();
  final GlobalKey<TopologyGraphCanvasState> _canvasKey =
      GlobalKey<TopologyGraphCanvasState>();

  bool _loading = true;
  bool _publishing = false;
  bool _inferringAi = false;
  int _layoutRevision = 0;
  String? _error;

  static const Map<String, String> _layerOptions = {
    'wan_perimetro': 'N1 · Perímetro / Gateways',
    'core_distribution': 'N2 · Core / Agregación',
    'access_switching': 'N3 · Acceso / ToR',
    'compute_and_services': 'N4 · Servidores / BBDD / SAI',
    'endpoints_and_iot': 'N5 · Endpoints / Wi-Fi / IoT',
  };

  static const Map<String, String> _deviceKindOptions = {
    'subnet_gateway': 'Subred / Gateway L3',
    'firewall': 'Firewall / UTM',
    'router': 'Router / Enrutador',
    'core_switch': 'Switch Core / Agregación',
    'access_switch': 'Switch Acceso',
    'ups': 'SAI / UPS',
    'database': 'Base de Datos',
    'hypervisor': 'Hipervisor / Clúster',
    'server': 'Servidor / VM / App',
    'ap_wifi': 'Punto de Acceso Wi-Fi',
    'printer': 'Impresora de Red',
    'laptop': 'Portátil / MacBook',
    'workstation': 'Estación / Endpoint IP',
  };

  String _scopeType = 'global_cpd';
  int? _scopeTargetId;
  String _viewMode = 'overview';
  String _edgeFilter = 'all';
  bool _onlyRisks = false;
  bool _showAllEdgeLabels = false;
  bool _collapseEndpoints = true;
  final Set<String> _expandedGroups = {};
  final Set<String> _collapsedContainers = {};
  int _collapseLevel = 3;

  TopologyLayoutMode _layoutMode = TopologyLayoutMode.hierarchical;
  TopologyDensityMode _densityMode = TopologyDensityMode.compactIcons;
  TopologyEdgeColoring _edgeColoring = TopologyEdgeColoring.byType;
  double _spacing = 150.0;

  Map<String, dynamic> _schema = const {};
  String? _selectedNodeId;
  String? _selectedEdgeId;
  String? _pathTargetNodeId;
  Set<String> _tracedNodeIds = {};
  Set<String> _tracedEdgeIds = {};
  Map<String, String> _driftNodeStatus = {};
  String? _activeDriftLabel;
  TopologyLayoutResult? _latestLayout;
  final Map<String, Offset> _manualNodeOffsets = {};

  @override
  void initState() {
    super.initState();
    _loadSchema();
  }

  String _backendLayoutName(TopologyLayoutMode m) {
    switch (m) {
      case TopologyLayoutMode.force:
        return 'force';
      case TopologyLayoutMode.grouped:
        return 'grouped';
      case TopologyLayoutMode.ring:
        return 'ring';
      case TopologyLayoutMode.staticManual:
        return 'static';
      case TopologyLayoutMode.hierarchical:
        return 'hierarchical';
    }
  }

  List<Map<String, dynamic>> _targetsForScope() {
    String? key;
    if (_scopeType == 'location') key = 'locations';
    if (_scopeType == 'rack') key = 'racks';
    if (_scopeType == 'logical_stack') key = 'logical_stacks';
    if (_scopeType == 'host') key = 'hosts';
    if (key == null) return const [];
    return ((widget.scopeTargets[key] ?? const []) as List)
        .map((e) => Map<String, dynamic>.from(e as Map))
        .toList();
  }

  Future<void> _loadSchema({bool clearManualOffsets = false}) async {
    setState(() {
      _loading = true;
      _error = null;
      if (clearManualOffsets) {
        _manualNodeOffsets.clear();
      }
    });
    try {
      final data = await widget.api.getAiAnalyzedNetworkSchema(
        scopeType: _scopeType,
        scopeTargetId: _scopeTargetId,
        viewMode: _viewMode,
        layoutMode: _backendLayoutName(_layoutMode),
        collapseEndpoints: _collapseEndpoints,
        expandedGroups: _expandedGroups.toList(),
        spacing: _spacing,
      );
      if (!mounted) return;
      setState(() {
        _schema = data;
        _selectedNodeId = null;
        _selectedEdgeId = null;
        _pathTargetNodeId = null;
        _tracedNodeIds = {};
        _tracedEdgeIds = {};
        _loading = false;
      });
    } catch (e) {
      if (mounted) {
        setState(() {
          _error = '$e';
          _loading = false;
        });
      }
    }
  }

  Future<void> _publishToRedAndHost() async {
    final messenger = ScaffoldMessenger.of(context);
    setState(() => _publishing = true);
    try {
      final res = await widget.api.publishAiNetworkSchemaToStack({
        'scope_type': _scopeType,
        'scope_target_id': _scopeTargetId,
        'stack_name': '',
        'include_passive_ro_edges': true,
      });
      if (!mounted) return;
      final stackId = res['stack_id'] as int?;
      messenger.avisoExito(
        'Publicado en Red & Host: "${res['stack_name']}" (${res['nodes_created']} nodos, ${res['edges_created']} enlaces).',
      );
      if (stackId != null && widget.onNavigateToTechStack != null) {
        widget.onNavigateToTechStack!(stackId);
      }
    } catch (e) {
      messenger.avisoError(e);
    } finally {
      if (mounted) {
        setState(() => _publishing = false);
      }
    }
  }

  Future<void> _persistNodePosition(String nodeId, Offset offset) async {
    if (!widget.canEdit) return;
    try {
      await widget.api.saveTopologyNodePositions({
        'scope_type': _scopeType,
        'scope_target_id': _scopeTargetId,
        'positions': [
          {'node_id': nodeId, 'x': offset.dx, 'y': offset.dy},
        ],
      });
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).avisoError(e);
      }
    }
  }

  Future<void> _runRearrange(bool preserveManual) async {
    if (!widget.canEdit) {
      setState(() {
        if (!preserveManual) _manualNodeOffsets.clear();
        _layoutRevision++;
      });
      return;
    }
    setState(() => _loading = true);
    try {
      final data = await widget.api.rearrangeTopologyLayout({
        'scope_type': _scopeType,
        'scope_target_id': _scopeTargetId,
        'preserve_manual': preserveManual,
        'layout_mode': _backendLayoutName(_layoutMode),
        'collapse_endpoints': _collapseEndpoints,
        'spacing': _spacing,
      });
      if (!mounted) return;
      setState(() {
        if (!preserveManual) _manualNodeOffsets.clear();
        _schema = data;
        _layoutRevision++;
        _loading = false;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() => _loading = false);
      ScaffoldMessenger.of(context).avisoError(e);
    }
  }

  Future<void> _openQuickLinkDialog(String srcId, String dstId) async {
    if (!widget.canEdit) return;
    final labelCtrl = TextEditingController(text: 'Enlace manual');
    String style = 'medium';
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setDlg) => AlertDialog(
          title: const Text('Crear Enlace Persistente'),
          content: SizedBox(
            width: 380,
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  '$srcId  ➔  $dstId',
                  style: const TextStyle(
                    fontSize: 12,
                    fontWeight: FontWeight.w700,
                    color: AppPalette.blue700,
                  ),
                ),
                const SizedBox(height: 12),
                TextField(
                  controller: labelCtrl,
                  decoration: const InputDecoration(
                    labelText: 'Etiqueta / Puerto / VLAN',
                    border: OutlineInputBorder(),
                    isDense: true,
                  ),
                ),
                const SizedBox(height: 12),
                DropdownButtonFormField<String>(
                  initialValue: style,
                  decoration: const InputDecoration(
                    labelText: 'Estilo visual',
                    border: OutlineInputBorder(),
                    isDense: true,
                  ),
                  items: const [
                    DropdownMenuItem(value: 'thin', child: Text('Fino (1.3px)')),
                    DropdownMenuItem(
                      value: 'medium',
                      child: Text('Medio (2.0px)'),
                    ),
                    DropdownMenuItem(
                      value: 'thick',
                      child: Text('Troncal / Fibra (3.0px)'),
                    ),
                    DropdownMenuItem(
                      value: 'dotted',
                      child: Text('Discontinuo'),
                    ),
                  ],
                  onChanged: (v) {
                    if (v != null) setDlg(() => style = v);
                  },
                ),
              ],
            ),
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(ctx, false),
              child: const Text('Cancelar'),
            ),
            FilledButton(
              onPressed: () => Navigator.pop(ctx, true),
              child: const Text('Guardar enlace'),
            ),
          ],
        ),
      ),
    );
    if (ok != true) return;
    try {
      await widget.api.upsertTopologyLinkOverride({
        'source_id': srcId,
        'target_id': dstId,
        'action': 'add',
        'label': labelCtrl.text.trim(),
        'style': style,
      });
      if (!mounted) return;
      ScaffoldMessenger.of(context).avisoExito('Enlace guardado en overrides.');
      await _loadSchema();
    } catch (e) {
      if (mounted) ScaffoldMessenger.of(context).avisoError(e);
    }
  }

  Future<void> _updateLinkOverride({
    required String srcId,
    required String dstId,
    required String action,
  }) async {
    try {
      await widget.api.upsertTopologyLinkOverride({
        'source_id': srcId,
        'target_id': dstId,
        'action': action,
      });
      if (!mounted) return;
      ScaffoldMessenger.of(context).avisoExito(
        action == 'suppress'
            ? 'Enlace suprimido (la IA respetará esta decisión).'
            : 'Enlace manual eliminado.',
      );
      await _loadSchema();
    } catch (e) {
      if (mounted) ScaffoldMessenger.of(context).avisoError(e);
    }
  }

  Future<void> _runAiInfer() async {
    final messenger = ScaffoldMessenger.of(context);
    setState(() => _inferringAi = true);
    try {
      final res = await widget.api.inferTopologyWithAi({
        'scope_type': _scopeType,
        'scope_target_id': _scopeTargetId,
        'apply_directly': false,
      });
      if (!mounted) return;
      final nodeSuggestions = ((res['node_suggestions'] ?? const []) as List)
          .map((e) => Map<String, dynamic>.from(e as Map))
          .toList();
      final linkSuggestions = ((res['link_suggestions'] ?? const []) as List)
          .map((e) => Map<String, dynamic>.from(e as Map))
          .toList();

      if (nodeSuggestions.isEmpty && linkSuggestions.isEmpty) {
        messenger.aviso(
          'Inferencia IA (${res['mode']}): sin cambios pendientes respecto al historial actual.',
        );
        return;
      }

      final checkedNodes = {for (int i = 0; i < nodeSuggestions.length; i++) i};
      final checkedLinks = {for (int i = 0; i < linkSuggestions.length; i++) i};

      final apply = await showDialog<bool>(
        context: context,
        builder: (ctx) => StatefulBuilder(
          builder: (ctx, setDlg) => AlertDialog(
            title: Text(
              'Propuestas de Topología IA (${res['mode'] ?? 'auto'})',
            ),
            content: SizedBox(
              width: 560,
              child: SingleChildScrollView(
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    if (nodeSuggestions.isNotEmpty) ...[
                      const Text(
                        'Reclasificación de Nodos / Roles',
                        style: TextStyle(fontWeight: FontWeight.w800),
                      ),
                      const SizedBox(height: 6),
                      for (int i = 0; i < nodeSuggestions.length; i++)
                        CheckboxListTile(
                          dense: true,
                          value: checkedNodes.contains(i),
                          onChanged: (v) => setDlg(() {
                            if (v == true) {
                              checkedNodes.add(i);
                            } else {
                              checkedNodes.remove(i);
                            }
                          }),
                          title: Text(
                            '${nodeSuggestions[i]['label']} ➔ ${nodeSuggestions[i]['device_kind']} (${nodeSuggestions[i]['layer_key']})',
                            style: const TextStyle(
                              fontSize: 12,
                              fontWeight: FontWeight.w700,
                            ),
                          ),
                          subtitle: Text(
                            (nodeSuggestions[i]['reason'] ?? '').toString(),
                            style: const TextStyle(fontSize: 11),
                          ),
                        ),
                      const SizedBox(height: 10),
                    ],
                    if (linkSuggestions.isNotEmpty) ...[
                      const Text(
                        'Enlaces Sugeridos (SNMP FDB / Uplink)',
                        style: TextStyle(fontWeight: FontWeight.w800),
                      ),
                      const SizedBox(height: 6),
                      for (int i = 0; i < linkSuggestions.length; i++)
                        CheckboxListTile(
                          dense: true,
                          value: checkedLinks.contains(i),
                          onChanged: (v) => setDlg(() {
                            if (v == true) {
                              checkedLinks.add(i);
                            } else {
                              checkedLinks.remove(i);
                            }
                          }),
                          title: Text(
                            '${linkSuggestions[i]['source_id']} ➔ ${linkSuggestions[i]['target_id']} (${linkSuggestions[i]['label']})',
                            style: const TextStyle(
                              fontSize: 12,
                              fontWeight: FontWeight.w700,
                            ),
                          ),
                          subtitle: Text(
                            (linkSuggestions[i]['reason'] ?? '').toString(),
                            style: const TextStyle(fontSize: 11),
                          ),
                        ),
                    ],
                  ],
                ),
              ),
            ),
            actions: [
              TextButton(
                onPressed: () => Navigator.pop(ctx, false),
                child: const Text('Descartar'),
              ),
              FilledButton.icon(
                onPressed: () => Navigator.pop(ctx, true),
                icon: const Icon(Icons.check_rounded, size: 16),
                label: const Text('Aplicar seleccionadas'),
              ),
            ],
          ),
        ),
      );
      if (apply != true) return;

      for (final idx in checkedNodes) {
        final s = nodeSuggestions[idx];
        await widget.api.upsertTopologyNodeOverride({
          'node_id': s['node_id'],
          'layer_key': s['layer_key'] ?? '',
          'device_kind': s['device_kind'] ?? '',
        });
      }
      for (final idx in checkedLinks) {
        final l = linkSuggestions[idx];
        await widget.api.upsertTopologyLinkOverride({
          'source_id': l['source_id'],
          'target_id': l['target_id'],
          'action': 'add',
          'label': l['label'] ?? 'Enlace inferido',
          'style': l['style'] ?? 'medium',
        });
      }
      if (!mounted) return;
      messenger.avisoExito(
        'Aplicadas ${checkedNodes.length} reclasificaciones y ${checkedLinks.length} enlaces.',
      );
      await _loadSchema();
    } catch (e) {
      if (mounted) messenger.avisoError(e);
    } finally {
      if (mounted) setState(() => _inferringAi = false);
    }
  }

  List<Map<String, dynamic>> _visibleNodes() {
    final raw = ((_schema['nodes'] ?? const []) as List)
        .map((e) => Map<String, dynamic>.from(e as Map))
        .toList();
    if (!_onlyRisks) return raw;
    return raw
        .where((n) => ((n['risk_badges'] ?? const []) as List).isNotEmpty)
        .toList();
  }

  List<Map<String, dynamic>> _visibleEdges(Set<String> visibleNodeIds) {
    final raw = ((_schema['edges'] ?? const []) as List)
        .map((e) => Map<String, dynamic>.from(e as Map))
        .toList();
    return raw.where((e) {
      if (_edgeFilter != 'all' && e['edge_kind'] != _edgeFilter) {
        return false;
      }
      return visibleNodeIds.contains(e['source_id']) &&
          visibleNodeIds.contains(e['target_id']);
    }).toList();
  }

  List<TopologyGraphZone> _toGraphZones() {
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

  List<TopologyGraphNode> _toGraphNodes(List<Map<String, dynamic>> rawNodes) {
    return rawNodes.map((n) {
      final nid = (n['id'] ?? '').toString();
      final manualPos = _manualNodeOffsets[nid];
      final isManuallyPos =
          manualPos != null || n['manually_positioned'] == true;
      return TopologyGraphNode(
        id: nid,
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
        x: manualPos?.dx ?? ((n['x'] ?? 0) as num).toDouble(),
        y: manualPos?.dy ?? ((n['y'] ?? 0) as num).toDouble(),
        width: ((n['width'] ?? 232) as num).toDouble(),
        height: ((n['height'] ?? 84) as num).toDouble(),
        manuallyPositioned: isManuallyPos,
        isClusterGroup: n['is_cluster_group'] == true,
        groupMembers: ((n['group_members'] ?? const []) as List)
            .map((e) => Map<String, dynamic>.from(e as Map))
            .toList(),
        riskCount: ((n['risk_badges'] ?? const []) as List).length,
        containerId: (n['container_id'] ?? '').toString(),
        containerLabel: (n['container_label'] ?? '').toString(),
        containerType: (n['container_type'] ?? 'layer').toString(),
        isOtDevice: n['is_ot_device'] == true,
        detectedServices: ((n['detected_services'] ?? const []) as List)
            .map((e) => Map<String, dynamic>.from(e as Map))
            .toList(),
        raw: n,
      );
    }).toList();
  }

  List<TopologyGraphEdge> _toGraphEdges(List<Map<String, dynamic>> rawEdges) {
    return rawEdges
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
            style: (e['style'] ?? (e['dashed'] == true ? 'dotted' : 'medium'))
                .toString(),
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

  Future<void> _openCreateSnapshotDialog() async {
    final nameCtrl = TextEditingController(
      text: 'Snapshot $_viewMode (${DateTime.now().toIso8601String().substring(0, 16)})',
    );
    final notesCtrl = TextEditingController();
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Guardar Snapshot Histórico de Topología'),
        content: SizedBox(
          width: 420,
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              TextField(
                controller: nameCtrl,
                decoration: const InputDecoration(
                  labelText: 'Nombre del Snapshot',
                  border: OutlineInputBorder(),
                ),
              ),
              const SizedBox(height: 10),
              TextField(
                controller: notesCtrl,
                maxLines: 2,
                decoration: const InputDecoration(
                  labelText: 'Notas / Ventana de Cambio (opcional)',
                  border: OutlineInputBorder(),
                ),
              ),
            ],
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx, false),
            child: const Text('Cancelar'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(ctx, true),
            child: const Text('Congelar Snapshot'),
          ),
        ],
      ),
    );
    if (ok != true) return;
    try {
      final res = await widget.api.createTopologySnapshot({
        'name': nameCtrl.text.trim(),
        'scope_type': _scopeType,
        'scope_target_id': _scopeTargetId,
        'view_mode': _viewMode,
        'notes': notesCtrl.text.trim(),
      });
      if (!mounted) return;
      final snap = res['snapshot'] as Map? ?? const {};
      ScaffoldMessenger.of(context).avisoExito(
        'Snapshot ${snap['code'] ?? ''} guardado (${snap['node_count'] ?? 0} nodos).',
      );
    } catch (e) {
      if (mounted) ScaffoldMessenger.of(context).avisoError(e);
    }
  }

  Future<void> _openSnapshotsAndDriftDialog() async {
    List<Map<String, dynamic>> snaps = const [];
    try {
      final res = await widget.api.listTopologySnapshots();
      snaps = ((res['snapshots'] ?? const []) as List)
          .map((e) => Map<String, dynamic>.from(e as Map))
          .toList();
    } catch (e) {
      if (mounted) ScaffoldMessenger.of(context).avisoError(e);
      return;
    }
    if (!mounted) return;
    Map<String, dynamic>? diffResult;
    bool diffLoading = false;

    await showDialog<void>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setDlg) => AlertDialog(
          title: const Text('Snapshots Históricos & Auditoría de Drift'),
          content: SizedBox(
            width: 680,
            height: 460,
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                if (snaps.isEmpty)
                  const Text(
                    'Aún no hay snapshots guardados. Usa el botón "Snapshot" para congelar una línea base.',
                    style: TextStyle(color: AppPalette.slate600),
                  )
                else
                  Expanded(
                    flex: 2,
                    child: ListView.separated(
                      itemCount: snaps.length,
                      separatorBuilder: (_, _) => const Divider(height: 1),
                      itemBuilder: (_, i) {
                        final s = snaps[i];
                        return ListTile(
                          dense: true,
                          title: Text(
                            '${s['name']} (${s['code']})',
                            style: const TextStyle(
                              fontWeight: FontWeight.w700,
                              fontSize: 12.5,
                            ),
                          ),
                          subtitle: Text(
                            'Vista: ${s['view_mode']} · ${s['node_count']} nodos · ${s['edge_count']} enlaces · ${s['created_at']}',
                            style: const TextStyle(fontSize: 11),
                          ),
                          trailing: Wrap(
                            spacing: 6,
                            children: [
                              OutlinedButton(
                                onPressed: diffLoading
                                    ? null
                                    : () async {
                                        setDlg(() => diffLoading = true);
                                        try {
                                          final d = await widget.api
                                              .diffTopologySnapshot(s['id'] as int);
                                          setDlg(() {
                                            diffResult = d;
                                            diffLoading = false;
                                          });
                                        } catch (e) {
                                          setDlg(() => diffLoading = false);
                                          if (mounted) {
                                            ScaffoldMessenger.of(context)
                                                .avisoError(e);
                                          }
                                        }
                                      },
                                child: const Text(
                                  'Comparar vs Vivo',
                                  style: TextStyle(fontSize: 11),
                                ),
                              ),
                              if (widget.canEdit)
                                IconButton(
                                  icon: const Icon(
                                    Icons.delete_outline,
                                    size: 17,
                                    color: AppPalette.red600,
                                  ),
                                  onPressed: () async {
                                    await widget.api
                                        .deleteTopologySnapshot(s['id'] as int);
                                    setDlg(() => snaps.removeAt(i));
                                  },
                                ),
                            ],
                          ),
                        );
                      },
                    ),
                  ),
                if (diffLoading) const LinearProgressIndicator(),
                if (diffResult != null) ...[
                  const Divider(),
                  Builder(
                    builder: (_) {
                      final sum = Map<String, dynamic>.from(
                        diffResult!['summary'] as Map? ?? const {},
                      );
                      return Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Row(
                            children: [
                              Expanded(
                                child: Text(
                                  'Drift vs Vivo: +${sum['added_nodes']} nuevos · -${sum['removed_nodes']} bajas · ~${sum['changed_nodes']} cambios · +${sum['added_edges']}/-${sum['removed_edges']} enlaces',
                                  style: const TextStyle(
                                    fontWeight: FontWeight.w800,
                                    fontSize: 12,
                                  ),
                                ),
                              ),
                              FilledButton.tonalIcon(
                                onPressed: () {
                                  final next = <String, String>{};
                                  for (final n in (diffResult!['added_nodes'] ?? const []) as List) {
                                    next[(n as Map)['id'].toString()] = 'added';
                                  }
                                  for (final n in (diffResult!['changed_nodes'] ?? const []) as List) {
                                    next[(n as Map)['id'].toString()] = 'changed';
                                  }
                                  setState(() {
                                    _driftNodeStatus = next;
                                    _activeDriftLabel =
                                        'Drift vs ${(diffResult!['base_snapshot'] as Map?)?['code'] ?? 'snapshot'}';
                                  });
                                  Navigator.pop(ctx);
                                },
                                icon: const Icon(Icons.layers_rounded, size: 15),
                                label: const Text('Resaltar en Mapa'),
                              ),
                            ],
                          ),
                          const SizedBox(height: 6),
                          Container(
                            height: 110,
                            width: double.infinity,
                            padding: const EdgeInsets.all(8),
                            decoration: BoxDecoration(
                              color: AppPalette.slate50,
                              borderRadius: BorderRadius.circular(6),
                              border: Border.all(color: AppPalette.slate200),
                            ),
                            child: SingleChildScrollView(
                              child: Text(
                                (diffResult!['markdown_digest'] ?? '').toString(),
                                style: const TextStyle(
                                  fontFamily: 'monospace',
                                  fontSize: 11,
                                ),
                              ),
                            ),
                          ),
                        ],
                      );
                    },
                  ),
                ],
              ],
            ),
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(ctx),
              child: const Text('Cerrar'),
            ),
          ],
        ),
      ),
    );
  }

  Future<void> _openShareManagerDialog() async {
    final titleCtrl = TextEditingController(
      text: 'Topología $_viewMode (${_scopeType.toUpperCase()})',
    );
    final pwCtrl = TextEditingController();
    int expiresHours = 168;
    List<Map<String, dynamic>> shares = const [];
    try {
      final res = await widget.api.listTopologyShares();
      shares = ((res['shares'] ?? const []) as List)
          .map((e) => Map<String, dynamic>.from(e as Map))
          .toList();
    } catch (e) {
      if (mounted) ScaffoldMessenger.of(context).avisoError(e);
      return;
    }
    if (!mounted) return;

    await showDialog<void>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setDlg) => AlertDialog(
          title: const Text('Compartir Mapa Solo-Lectura / Embed Wiki'),
          content: SizedBox(
            width: 620,
            child: SingleChildScrollView(
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  TextField(
                    controller: titleCtrl,
                    decoration: const InputDecoration(
                      labelText: 'Título visible para invitados/auditores',
                      border: OutlineInputBorder(),
                      isDense: true,
                    ),
                  ),
                  const SizedBox(height: 8),
                  Row(
                    children: [
                      Expanded(
                        child: TextField(
                          controller: pwCtrl,
                          obscureText: true,
                          decoration: const InputDecoration(
                            labelText: 'Contraseña opcional',
                            border: OutlineInputBorder(),
                            isDense: true,
                          ),
                        ),
                      ),
                      const SizedBox(width: 10),
                      SizedBox(
                        width: 170,
                        child: DropdownButtonFormField<int>(
                          initialValue: expiresHours,
                          isDense: true,
                          decoration: const InputDecoration(
                            labelText: 'Caducidad',
                            border: OutlineInputBorder(),
                          ),
                          items: const [
                            DropdownMenuItem(value: 24, child: Text('24 horas')),
                            DropdownMenuItem(value: 168, child: Text('7 días')),
                            DropdownMenuItem(value: 720, child: Text('30 días')),
                            DropdownMenuItem(value: 0, child: Text('Sin caducidad')),
                          ],
                          onChanged: (v) {
                            if (v != null) setDlg(() => expiresHours = v);
                          },
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 10),
                  FilledButton.icon(
                    onPressed: () async {
                      try {
                        final res = await widget.api.createTopologyShare({
                          'title': titleCtrl.text.trim(),
                          'scope_type': _scopeType,
                          'scope_target_id': _scopeTargetId,
                          'view_mode': _viewMode,
                          'layout_mode': _backendLayoutName(_layoutMode),
                          'edge_coloring': _edgeColoring == TopologyEdgeColoring.bySpeed
                              ? 'speed'
                              : (_edgeColoring == TopologyEdgeColoring.byRisk ? 'risk' : 'type'),
                          'password': pwCtrl.text,
                          'expires_in_hours': expiresHours == 0 ? null : expiresHours,
                        });
                        final created = Map<String, dynamic>.from(res['share'] as Map);
                        setDlg(() {
                          shares.insert(0, created);
                          pwCtrl.clear();
                        });
                      } catch (e) {
                        if (mounted) ScaffoldMessenger.of(context).avisoError(e);
                      }
                    },
                    icon: const Icon(Icons.add_link_rounded, size: 16),
                    label: const Text('Generar Enlace Solo-Lectura'),
                  ),
                  const Divider(height: 22),
                  const Text(
                    'Enlaces Activos',
                    style: TextStyle(fontWeight: FontWeight.w800, fontSize: 12.5),
                  ),
                  const SizedBox(height: 6),
                  for (final sh in shares)
                    Builder(
                      builder: (_) {
                        final token = (sh['token'] ?? '').toString();
                        final shareUrl = '${Uri.base.origin}/?share_topo=$token';
                        final active = sh['is_active'] == true && sh['expired'] != true;
                        return ListTile(
                          dense: true,
                          contentPadding: EdgeInsets.zero,
                          title: Text(
                            '${sh['title']} ${sh['has_password'] == true ? "🔒" : ""}',
                            style: TextStyle(
                              fontWeight: FontWeight.w700,
                              fontSize: 12,
                              color: active ? AppPalette.slate900 : AppPalette.slate400,
                            ),
                          ),
                          subtitle: Text(
                            'Vista: ${sh['view_mode']} · Visitas: ${sh['view_count']} · ${active ? "Activo" : "Revocado/Caducado"}',
                            style: const TextStyle(fontSize: 11),
                          ),
                          trailing: Wrap(
                            spacing: 4,
                            children: [
                              IconButton(
                                tooltip: 'Copiar URL pública solo-lectura',
                                icon: const Icon(Icons.copy_rounded, size: 16),
                                onPressed: () async {
                                  await Clipboard.setData(ClipboardData(text: shareUrl));
                                  if (mounted) {
                                    ScaffoldMessenger.of(context).avisoExito(
                                      'URL copiada: $shareUrl',
                                    );
                                  }
                                },
                              ),
                              IconButton(
                                tooltip: 'Copiar <iframe> para Wiki / Confluence',
                                icon: const Icon(Icons.code_rounded, size: 16),
                                onPressed: () async {
                                  final iframe =
                                      '<iframe src="$shareUrl" width="100%" height="720" style="border:0;"></iframe>';
                                  await Clipboard.setData(ClipboardData(text: iframe));
                                  if (mounted) {
                                    ScaffoldMessenger.of(context).avisoExito(
                                      'Código <iframe> copiado al portapapeles.',
                                    );
                                  }
                                },
                              ),
                              if (active)
                                IconButton(
                                  tooltip: 'Revocar enlace',
                                  icon: const Icon(
                                    Icons.link_off_rounded,
                                    size: 16,
                                    color: AppPalette.red600,
                                  ),
                                  onPressed: () async {
                                    await widget.api
                                        .revokeTopologyShare(sh['id'] as int);
                                    setDlg(() => sh['is_active'] = false);
                                  },
                                ),
                            ],
                          ),
                        );
                      },
                    ),
                ],
              ),
            ),
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(ctx),
              child: const Text('Cerrar'),
            ),
          ],
        ),
      ),
    );
  }

  DiagramExportDocument _buildExportDocument() {
    final activeZones = _latestLayout?.zones ?? _toGraphZones();
    final zones = activeZones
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
        .toList();

    final vNodes = _visibleNodes();
    final vNodeIds = vNodes.map((n) => (n['id'] ?? '').toString()).toSet();
    final vEdges = _visibleEdges(vNodeIds);
    final layoutPositions = _latestLayout?.nodePositions ?? const {};

    return DiagramExportDocument(
      moduleName: 'RackDoc AI (Análisis Solo-Lectura)',
      title: (_schema['title'] ?? 'Esquema de Red IA').toString(),
      subtitle: (_schema['subtitle'] ?? '').toString(),
      fileBaseName: 'rackdoc_esquema_red_ia_$_scopeType',
      canvasWidth: _latestLayout?.canvasWidth ??
          ((_schema['canvas_width'] ?? 1480) as num).toDouble(),
      canvasHeight: _latestLayout?.canvasHeight ??
          ((_schema['canvas_height'] ?? 860) as num).toDouble(),
      zones: zones,
      nodes: vNodes.map((n) {
        final nid = (n['id'] ?? '').toString();
        final pos = _manualNodeOffsets[nid] ?? layoutPositions[nid];
        return DiagramExportNode(
          id: nid,
          code: (n['code'] ?? '').toString(),
          name: (n['name'] ?? '').toString(),
          ip: (n['ip'] ?? '').toString(),
          subtitle: (n['subtitle'] ?? '').toString(),
          modelName: (n['model_name'] ?? '').toString(),
          serialNumber: (n['serial_number'] ?? '').toString(),
          status: (n['status'] ?? 'online').toString(),
          x: pos?.dx ?? ((n['x'] ?? 0) as num).toDouble(),
          y: pos?.dy ?? ((n['y'] ?? 0) as num).toDouble(),
          width: ((n['width'] ?? 232) as num).toDouble(),
          height: ((n['height'] ?? 84) as num).toDouble(),
          colorHex: (n['color_hex'] ?? '#1E293B').toString(),
        );
      }).toList(),
      edges: vEdges
          .map(
            (e) => DiagramExportEdge(
              id: (e['id'] ?? '').toString(),
              sourceId: (e['source_id'] ?? '').toString(),
              targetId: (e['target_id'] ?? '').toString(),
              label: (e['label'] ?? '').toString(),
              detail: (e['detail'] ?? '').toString(),
              colorHex: (e['color_hex'] ?? '#2563EB').toString(),
              dashed: e['dashed'] == true,
            ),
          )
          .toList(),
      repaintBoundaryKey: _repaintKey,
    );
  }

  @override
  Widget build(BuildContext context) {
    final scopeTargetsList = _targetsForScope();

    return Column(
      children: [
        // BARRA DE CONTROLES, FILTROS DE CAPA/ARISTA Y EXPORTACIÓN CAD/VISIO/PNG/PDF
        Container(
          padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 10),
          decoration: const BoxDecoration(
            color: Colors.white,
            border: Border(bottom: BorderSide(color: AppPalette.slate200)),
          ),
          child: Wrap(
            spacing: 10,
            runSpacing: 8,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              SegmentedButton<String>(
                showSelectedIcon: false,
                style: ButtonStyle(
                  visualDensity: VisualDensity.compact,
                  textStyle: WidgetStateProperty.all(
                    const TextStyle(fontSize: 11, fontWeight: FontWeight.w700),
                  ),
                ),
                segments: const [
                  ButtonSegment(value: 'overview', label: Text('Global')),
                  ButtonSegment(value: 'l2_physical', label: Text('L2 Física')),
                  ButtonSegment(value: 'l3_logical', label: Text('L3 Subredes')),
                  ButtonSegment(value: 'workloads', label: Text('Workloads')),
                  ButtonSegment(value: 'applications', label: Text('Servicios/SRE')),
                ],
                selected: {_viewMode},
                onSelectionChanged: (sel) {
                  if (sel.isEmpty) return;
                  setState(() {
                    _viewMode = sel.first;
                    _collapsedContainers.clear();
                    _tracedNodeIds = {};
                    _tracedEdgeIds = {};
                  });
                  _loadSchema(clearManualOffsets: true);
                },
              ),
              SizedBox(
                width: 215,
                child: DropdownButtonFormField<String>(
                  initialValue: _scopeType,
                  isDense: true,
                  decoration: const InputDecoration(
                    labelText: 'Esquema según Análisis',
                    border: OutlineInputBorder(),
                    contentPadding:
                        EdgeInsets.symmetric(horizontal: 10, vertical: 8),
                  ),
                  items: const [
                    DropdownMenuItem(
                      value: 'global_cpd',
                      child: Text('CPD Completo (5 Capas)'),
                    ),
                    DropdownMenuItem(
                      value: 'location',
                      child: Text('Por Sede / Ubicación'),
                    ),
                    DropdownMenuItem(
                      value: 'rack',
                      child: Text('Por Bastidor Rack'),
                    ),
                    DropdownMenuItem(
                      value: 'logical_stack',
                      child: Text('Por Servicio / Stack'),
                    ),
                    DropdownMenuItem(
                      value: 'host',
                      child: Text('Vecindario de un Host'),
                    ),
                  ],
                  onChanged: (v) {
                    if (v == null) return;
                    setState(() {
                      _scopeType = v;
                      final nextList = _targetsForScope();
                      _scopeTargetId = nextList.isNotEmpty
                          ? nextList.first['id'] as int
                          : null;
                    });
                    _loadSchema(clearManualOffsets: true);
                  },
                ),
              ),
              if (scopeTargetsList.isNotEmpty)
                SizedBox(
                  width: 210,
                  child: DropdownButtonFormField<int>(
                    initialValue: scopeTargetsList
                            .any((t) => t['id'] == _scopeTargetId)
                        ? _scopeTargetId
                        : (scopeTargetsList.first['id'] as int),
                    isDense: true,
                    isExpanded: true,
                    decoration: const InputDecoration(
                      labelText: 'Objetivo',
                      border: OutlineInputBorder(),
                      contentPadding:
                          EdgeInsets.symmetric(horizontal: 10, vertical: 8),
                    ),
                    items: scopeTargetsList
                        .map(
                          (t) => DropdownMenuItem<int>(
                            value: t['id'] as int,
                            child: Text(
                              (t['label'] ?? '').toString(),
                              overflow: TextOverflow.ellipsis,
                            ),
                          ),
                        )
                        .toList(),
                    onChanged: (id) {
                      setState(() => _scopeTargetId = id);
                      _loadSchema(clearManualOffsets: true);
                    },
                  ),
                ),
              SizedBox(
                width: 195,
                child: DropdownButtonFormField<String>(
                  initialValue: _edgeFilter,
                  isDense: true,
                  decoration: const InputDecoration(
                    labelText: 'Capa de Enlaces',
                    border: OutlineInputBorder(),
                    contentPadding:
                        EdgeInsets.symmetric(horizontal: 10, vertical: 8),
                  ),
                  items: const [
                    DropdownMenuItem(
                      value: 'all',
                      child: Text('Todos los Enlaces'),
                    ),
                    DropdownMenuItem(
                      value: 'physical_cabling',
                      child: Text('Cableado Físico Rack'),
                    ),
                    DropdownMenuItem(
                      value: 'hosting_parent',
                      child: Text('Hipervisor ➔ VM'),
                    ),
                    DropdownMenuItem(
                      value: 'logical_confirmed',
                      child: Text('Lógicos Confirmados'),
                    ),
                    DropdownMenuItem(
                      value: 'subnet_l3',
                      child: Text('Enrutamiento Subredes L3'),
                    ),
                    DropdownMenuItem(
                      value: 'passive_ro_discovered',
                      child: Text('Descubiertos RO (TCP/LLDP)'),
                    ),
                    DropdownMenuItem(
                      value: 'manual_override',
                      child: Text('Manuales / Overrides'),
                    ),
                  ],
                  onChanged: (v) {
                    if (v != null) setState(() => _edgeFilter = v);
                  },
                ),
              ),
              FilterChip(
                label: const Text(
                  'Agrupar Endpoints',
                  style: TextStyle(fontSize: 11.5),
                ),
                selected: _collapseEndpoints,
                onSelected: (v) {
                  setState(() {
                    _collapseEndpoints = v;
                    if (!v) _expandedGroups.clear();
                  });
                  _loadSchema();
                },
              ),
              FilterChip(
                label: const Text(
                  'Solo Riesgo / SPOF',
                  style: TextStyle(fontSize: 11.5),
                ),
                selected: _onlyRisks,
                onSelected: (v) => setState(() => _onlyRisks = v),
              ),
              FilterChip(
                label: const Text(
                  'Todas las Etiquetas',
                  style: TextStyle(fontSize: 11.5),
                ),
                selected: _showAllEdgeLabels,
                onSelected: (v) => setState(() => _showAllEdgeLabels = v),
              ),
              IconButton(
                tooltip: 'Encajar todo el grafo en pantalla (Fit)',
                onPressed: () => _canvasKey.currentState?.fitToScreen(),
                icon: const Icon(Icons.fit_screen_rounded, size: 19),
              ),
              DiagramExportMenuButton(
                compact: true,
                buttonLabel: 'Exportar (.drawio / .png / .pdf / .svg)',
                documentBuilder: _buildExportDocument,
              ),
              if (widget.canEdit)
                OutlinedButton.icon(
                  onPressed: _openCreateSnapshotDialog,
                  icon: const Icon(Icons.photo_camera_outlined, size: 15),
                  label: const Text('Snapshot'),
                ),
              OutlinedButton.icon(
                onPressed: _openSnapshotsAndDriftDialog,
                icon: const Icon(Icons.difference_outlined, size: 15),
                label: const Text('Drift'),
              ),
              if (widget.canEdit)
                OutlinedButton.icon(
                  onPressed: _openShareManagerDialog,
                  icon: const Icon(Icons.share_outlined, size: 15),
                  label: const Text('Compartir (RO)'),
                ),
              if (widget.canEdit)
                OutlinedButton.icon(
                  onPressed: _inferringAi ? null : _runAiInfer,
                  icon: _inferringAi
                      ? const SizedBox(
                          width: 14,
                          height: 14,
                          child: CircularProgressIndicator(strokeWidth: 2),
                        )
                      : const Icon(Icons.auto_fix_high_rounded, size: 16),
                  label: const Text('Inferir con IA'),
                ),
              if (widget.canEdit)
                FilledButton.tonalIcon(
                  onPressed: _publishing ? null : _publishToRedAndHost,
                  icon: _publishing
                      ? const SizedBox(
                          width: 14,
                          height: 14,
                          child: CircularProgressIndicator(strokeWidth: 2),
                        )
                      : const Icon(Icons.publish_rounded, size: 16),
                  label: const Text('Publicar en 4. Red & Host'),
                ),
            ],
          ),
        ),

        // LEYENDA RÁPIDA DE ARISTAS
        Container(
          width: double.infinity,
          padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 6),
          color: AppPalette.slate100,
          child: const Wrap(
            spacing: 16,
            runSpacing: 4,
            children: [
              _LegendDot(
                color: AppPalette.blue600,
                label: 'Cableado Físico (UTP/Fibra)',
              ),
              _LegendDot(
                color: AppPalette.indigo600,
                label: 'Alojamiento Hipervisor ➔ VM',
              ),
              _LegendDot(
                color: AppPalette.green600,
                label: 'Enlace Lógico Confirmado',
              ),
              _LegendDot(
                color: AppPalette.cyan500,
                label: 'Descubierto Pasivamente RO (Línea Discontinua)',
                dashed: true,
              ),
              _LegendDot(
                color: AppPalette.red600,
                label: 'Borde Rojo = Alerta SPOF / SRE / TLS',
              ),
            ],
          ),
        ),

        // BANNER DE DRIFT ACTIVO O RUTA TRAZADA
        if (_activeDriftLabel != null || _tracedEdgeIds.isNotEmpty)
          Container(
            width: double.infinity,
            padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 5),
            color: AppPalette.amber50,
            child: Row(
              children: [
                const Icon(Icons.timeline_rounded, size: 15, color: AppPalette.amber700),
                const SizedBox(width: 6),
                Expanded(
                  child: Text(
                    [
                      if (_activeDriftLabel != null)
                        '$_activeDriftLabel (${_driftNodeStatus.length} nodos marcados)',
                      if (_tracedEdgeIds.isNotEmpty)
                        'Ruta activa: ${_tracedNodeIds.length} nodos · ${_tracedEdgeIds.length} saltos',
                    ].join('   |   '),
                    style: const TextStyle(
                      fontSize: 11.5,
                      fontWeight: FontWeight.w700,
                      color: AppPalette.amber700,
                    ),
                  ),
                ),
                TextButton(
                  onPressed: () => setState(() {
                    _driftNodeStatus = {};
                    _activeDriftLabel = null;
                    _tracedNodeIds = {};
                    _tracedEdgeIds = {};
                    _pathTargetNodeId = null;
                  }),
                  child: const Text('Limpiar resaltado', style: TextStyle(fontSize: 11)),
                ),
              ],
            ),
          ),

        // CUERPO PRINCIPAL: LIENZO 2D INTERACTIVO + INSPECTOR LATERAL
        Expanded(
          child: _loading
              ? const Center(child: CircularProgressIndicator())
              : _error != null
                  ? Center(child: Text('Error generando esquema: $_error'))
                  : _buildCanvasAndInspector(),
        ),
      ],
    );
  }

  Widget _buildCanvasAndInspector() {
    final nodes = _visibleNodes();
    final nodeIds = nodes.map((n) => (n['id'] ?? '').toString()).toSet();
    final edges = _visibleEdges(nodeIds);

    final graphZones = _toGraphZones();
    final graphNodes = _toGraphNodes(nodes);
    final graphEdges = _toGraphEdges(edges);

    final selectedNode = nodes.firstWhere(
      (n) => n['id'] == _selectedNodeId,
      orElse: () => nodes.isNotEmpty ? nodes.first : <String, dynamic>{},
    );

    return Row(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Expanded(
          child: TopologyGraphCanvas(
            key: _canvasKey,
            nodes: graphNodes,
            edges: graphEdges,
            zones: graphZones,
            layoutMode: _layoutMode,
            densityMode: _densityMode,
            edgeColoring: _edgeColoring,
            collapseLevel: _collapseLevel,
            collapsedContainers: _collapsedContainers,
            highlightedNodeIds: _tracedNodeIds,
            highlightedEdgeIds: _tracedEdgeIds,
            driftNodeStatus: _driftNodeStatus,
            spacing: _spacing,
            selectedNodeId: _selectedNodeId,
            selectedEdgeId: _selectedEdgeId,
            showAllEdgeLabels: _showAllEdgeLabels,
            darkTheme: false,
            canDragNodes: true,
            canEditLinks: widget.canEdit,
            layoutRevision: _layoutRevision,
            repaintBoundaryKey: _repaintKey,
            onNodeSelected: (nid) => setState(() => _selectedNodeId = nid),
            onEdgeSelected: (eid) => setState(() => _selectedEdgeId = eid),
            onNodeDragged: (nid, offset) {
              setState(() {
                _manualNodeOffsets[nid] = offset;
              });
              _persistNodePosition(nid, offset);
            },
            onLayoutModeChanged: (mode) {
              setState(() => _layoutMode = mode);
            },
            onDensityModeChanged: (density) {
              setState(() => _densityMode = density);
            },
            onEdgeColoringChanged: (c) {
              setState(() => _edgeColoring = c);
            },
            onCollapseLevelChanged: (lvl) {
              setState(() {
                _collapseLevel = lvl;
                if (lvl >= 3) _collapsedContainers.clear();
              });
            },
            onToggleContainerCollapse: (cid) {
              setState(() {
                if (_collapsedContainers.contains(cid)) {
                  _collapsedContainers.remove(cid);
                } else {
                  _collapsedContainers.add(cid);
                }
              });
            },
            onSpacingChanged: (sp) {
              setState(() => _spacing = sp);
            },
            onRearrangeRequested: (preserveManual) {
              _runRearrange(preserveManual);
            },
            onQuickLinkNodes: widget.canEdit ? _openQuickLinkDialog : null,
            onToggleExpandGroup: (grpId) {
              setState(() => _expandedGroups.add(grpId));
              _loadSchema();
            },
            onLayoutComputed: (res) {
              _latestLayout = res;
            },
          ),
        ),

        // PANEL INSPECTOR DERECHO DEL NODO SELECCIONADO
        Container(
          width: 330,
          padding: const EdgeInsets.all(16),
          decoration: const BoxDecoration(
            color: Colors.white,
            border: Border(left: BorderSide(color: AppPalette.slate200)),
          ),
          child: selectedNode.isEmpty
              ? const Center(
                  child: Text(
                    'No hay nodos en este filtro.',
                    style: TextStyle(color: AppPalette.slate500),
                  ),
                )
              : SingleChildScrollView(
                  child: _buildSelectedNodeInspector(selectedNode, edges, nodes),
                ),
        ),
      ],
    );
  }

  Widget _buildSelectedNodeInspector(
    Map<String, dynamic> node,
    List<Map<String, dynamic>> edges,
    List<Map<String, dynamic>> allNodes,
  ) {
    final nid = (node['id'] ?? '').toString();
    final nodeMap = {for (final x in allNodes) (x['id'] ?? '').toString(): x};
    final relatedEdges = edges
        .where((e) => e['source_id'] == nid || e['target_id'] == nid)
        .toList();
    final risks = ((node['risk_badges'] ?? const []) as List)
        .map((e) => Map<String, dynamic>.from(e as Map))
        .toList();
    final listenPorts = (node['listening_ports'] ?? const []) as List;
    final containers = (node['containers'] ?? const []) as List;
    final groupMembers = ((node['group_members'] ?? const []) as List)
        .map((e) => Map<String, dynamic>.from(e as Map))
        .toList();
    final isClusterGroup = node['is_cluster_group'] == true;
    final rackId = node['rack_id'] as int?;
    final rackDevId = node['rack_device_id'] as int?;

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          '${node['code']} — ${node['name']}',
          style: const TextStyle(
            fontSize: 14.5,
            fontWeight: FontWeight.w800,
            color: AppPalette.slate900,
          ),
        ),
        const SizedBox(height: 4),
        Text(
          'IP: ${(node['ip'] ?? '').toString().isEmpty ? "—" : node['ip']}  ·  Estado: ${node['status']}',
          style: const TextStyle(fontSize: 12, color: AppPalette.slate600),
        ),
        if ((node['model_name'] ?? '').toString().isNotEmpty) ...[
          const SizedBox(height: 2),
          Text(
            'SO / Modelo: ${node['model_name']}',
            style: const TextStyle(fontSize: 11.5, color: AppPalette.slate500),
          ),
        ],
        if (isClusterGroup) ...[
          const SizedBox(height: 10),
          SizedBox(
            width: double.infinity,
            child: FilledButton.icon(
              onPressed: () {
                setState(() => _expandedGroups.add(nid));
                _loadSchema();
              },
              icon: const Icon(Icons.unfold_more_rounded, size: 16),
              label: Text('Expandir ${groupMembers.length} equipos en el mapa'),
            ),
          ),
          const Divider(height: 20),
          Text(
            'Miembros del Grupo (${groupMembers.length})',
            style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w800),
          ),
          const SizedBox(height: 6),
          for (final gm in groupMembers)
            Padding(
              padding: const EdgeInsets.only(bottom: 4),
              child: Row(
                children: [
                  Container(
                    width: 7,
                    height: 7,
                    decoration: BoxDecoration(
                      color: gm['status'] == 'offline'
                          ? AppPalette.red600
                          : AppPalette.green600,
                      shape: BoxShape.circle,
                    ),
                  ),
                  const SizedBox(width: 6),
                  Expanded(
                    child: Text(
                      '${gm['code']} · ${gm['ip']} (${gm['name']})',
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: const TextStyle(fontSize: 11),
                    ),
                  ),
                ],
              ),
            ),
        ],
        if (_expandedGroups.isNotEmpty && !isClusterGroup) ...[
          const SizedBox(height: 8),
          OutlinedButton.icon(
            onPressed: () {
              setState(() => _expandedGroups.clear());
              _loadSchema();
            },
            icon: const Icon(Icons.unfold_less_rounded, size: 15),
            label: const Text('Reagrupar endpoints expandidos'),
          ),
        ],
        if (rackId != null && widget.onNavigateToRack != null) ...[
          const SizedBox(height: 10),
          SizedBox(
            width: double.infinity,
            child: OutlinedButton.icon(
              onPressed: () => widget.onNavigateToRack!(rackId, rackDevId),
              icon: const Icon(Icons.developer_board_outlined, size: 16),
              label: const Text('Abrir Ubicación en Rack 42U'),
            ),
          ),
        ],
        if (node['cpu_pct'] != null ||
            node['ram_pct'] != null ||
            node['disk_pct'] != null) ...[
          const Divider(height: 22),
          const Text(
            'Telemetría Prometheus / Capacidad',
            style: TextStyle(fontSize: 12, fontWeight: FontWeight.w800),
          ),
          const SizedBox(height: 6),
          Text(
            'CPU: ${node['cpu_pct'] ?? "—"}%   ·   RAM: ${node['ram_pct'] ?? "—"}%   ·   Disco: ${node['disk_pct'] ?? "—"}%',
            style: const TextStyle(
              fontSize: 12,
              fontWeight: FontWeight.w700,
              color: AppPalette.blue700,
            ),
          ),
        ],
        if (listenPorts.isNotEmpty || containers.isNotEmpty) ...[
          const Divider(height: 22),
          const Text(
            'Descubrimiento Pasivo RO',
            style: TextStyle(fontSize: 12, fontWeight: FontWeight.w800),
          ),
          if (listenPorts.isNotEmpty) ...[
            const SizedBox(height: 4),
            Text(
              'Puertos en escucha: ${listenPorts.map((p) => ":$p").join(", ")}',
              style: const TextStyle(fontSize: 11.5),
            ),
          ],
          if (containers.isNotEmpty) ...[
            const SizedBox(height: 4),
            Text(
              'Contenedores: ${containers.join(", ")}',
              style: const TextStyle(
                fontSize: 11.5,
                color: AppPalette.indigo600,
              ),
            ),
          ],
        ],
        if (risks.isNotEmpty) ...[
          const Divider(height: 22),
          Text(
            'Riesgos / SPOFs Detectados (${risks.length})',
            style: const TextStyle(
              fontSize: 12,
              fontWeight: FontWeight.w800,
              color: AppPalette.red700,
            ),
          ),
          const SizedBox(height: 6),
          for (final r in risks)
            Padding(
              padding: const EdgeInsets.only(bottom: 6),
              child: Text(
                '• [${(r['severity'] ?? '').toString().toUpperCase()}] ${r['title']}',
                style: const TextStyle(
                  fontSize: 11.5,
                  color: AppPalette.red800,
                ),
              ),
            ),
        ],
        if (((node['detected_services'] ?? const []) as List).isNotEmpty) ...[
          const Divider(height: 22),
          const Text(
            'Servicios IT / OT Identificados',
            style: TextStyle(fontSize: 12, fontWeight: FontWeight.w800),
          ),
          const SizedBox(height: 6),
          Wrap(
            spacing: 5,
            runSpacing: 5,
            children: [
              for (final svc in (node['detected_services'] as List).take(10))
                Container(
                  padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                  decoration: BoxDecoration(
                    color: (svc as Map)['is_ot'] == true
                        ? AppPalette.amber50
                        : AppPalette.sky50,
                    borderRadius: BorderRadius.circular(5),
                    border: Border.all(
                      color: svc['is_ot'] == true
                          ? AppPalette.amber500
                          : AppPalette.sky200,
                    ),
                  ),
                  child: Text(
                    ':${svc['port']} ${svc['name']}',
                    style: TextStyle(
                      fontSize: 10.5,
                      fontWeight: FontWeight.w700,
                      color: svc['is_ot'] == true
                          ? AppPalette.amber700
                          : AppPalette.sky700,
                    ),
                  ),
                ),
            ],
          ),
        ],
        if (!isClusterGroup && allNodes.length >= 2) ...[
          const Divider(height: 22),
          const Text(
            'Trazador de Ruta & Saltos L2/L3',
            style: TextStyle(fontSize: 12, fontWeight: FontWeight.w800),
          ),
          const SizedBox(height: 6),
          Builder(
            builder: (_) {
              final gNodes = _toGraphNodes(allNodes);
              final gEdges = _toGraphEdges(edges);
              final hops = getAdjacentHops(nid, gNodes, gEdges);
              final otherNodes = allNodes
                  .where((x) => x['id'] != nid && x['is_cluster_group'] != true)
                  .toList();
              return Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  if (otherNodes.isNotEmpty)
                    Row(
                      children: [
                        Expanded(
                          child: DropdownButtonFormField<String>(
                            initialValue: otherNodes.any((x) => x['id'] == _pathTargetNodeId)
                                ? _pathTargetNodeId
                                : null,
                            isDense: true,
                            isExpanded: true,
                            decoration: const InputDecoration(
                              labelText: 'Trazar ruta hasta...',
                              border: OutlineInputBorder(),
                              contentPadding: EdgeInsets.symmetric(
                                horizontal: 8,
                                vertical: 6,
                              ),
                            ),
                            items: otherNodes
                                .map(
                                  (x) => DropdownMenuItem<String>(
                                    value: x['id'].toString(),
                                    child: Text(
                                      '${x['code']} (${x['name']})',
                                      overflow: TextOverflow.ellipsis,
                                      style: const TextStyle(fontSize: 11),
                                    ),
                                  ),
                                )
                                .toList(),
                            onChanged: (dstId) {
                              if (dstId == null) return;
                              final path = findShortestPath(nid, dstId, gEdges);
                              setState(() {
                                _pathTargetNodeId = dstId;
                                if (path != null) {
                                  _tracedNodeIds = path.nodeIds.toSet();
                                  _tracedEdgeIds = path.edgeIds;
                                } else {
                                  _tracedNodeIds = {};
                                  _tracedEdgeIds = {};
                                  ScaffoldMessenger.of(context).aviso(
                                    'No existe camino conectado entre $nid y $dstId en esta vista.',
                                  );
                                }
                              });
                            },
                          ),
                        ),
                        if (_tracedEdgeIds.isNotEmpty)
                          IconButton(
                            tooltip: 'Limpiar ruta trazada',
                            icon: const Icon(Icons.clear_rounded, size: 17),
                            onPressed: () => setState(() {
                              _pathTargetNodeId = null;
                              _tracedNodeIds = {};
                              _tracedEdgeIds = {};
                            }),
                          ),
                      ],
                    ),
                  if (hops.isNotEmpty) ...[
                    const SizedBox(height: 6),
                    for (final hop in hops.take(8))
                      InkWell(
                        onTap: () => setState(() {
                          _selectedNodeId = hop.farNodeId;
                          _selectedEdgeId = hop.edgeId;
                        }),
                        child: Padding(
                          padding: const EdgeInsets.symmetric(vertical: 2),
                          child: Text(
                            '↳ ${hop.localPort.isNotEmpty ? hop.localPort : 'puerto'} ↔ ${hop.farCode}${hop.farPort.isNotEmpty ? ' (${hop.farPort})' : ''}${hop.speedMbps != null ? ' · ${hop.speedMbps! >= 1000 ? '${hop.speedMbps! ~/ 1000}G' : '${hop.speedMbps}M'}' : ''}',
                            style: const TextStyle(
                              fontSize: 11,
                              color: AppPalette.blue700,
                              fontWeight: FontWeight.w600,
                            ),
                          ),
                        ),
                      ),
                  ],
                ],
              );
            },
          ),
        ],
        if (widget.canEdit && !isClusterGroup) ...[
          const Divider(height: 22),
          _NodeOverrideEditor(
            key: ValueKey('override_$nid'),
            nodeId: nid,
            initialLayerKey: _layerOptions.containsKey(node['layer_key'])
                ? (node['layer_key'] as String)
                : 'compute_and_services',
            initialDeviceKind:
                _deviceKindOptions.containsKey(node['device_kind'])
                    ? (node['device_kind'] as String)
                    : 'server',
            layerOptions: _layerOptions,
            deviceKindOptions: _deviceKindOptions,
            onSave: (layerKey, deviceKind) async {
              try {
                await widget.api.upsertTopologyNodeOverride({
                  'node_id': nid,
                  'layer_key': layerKey,
                  'device_kind': deviceKind,
                });
                if (!mounted) return;
                ScaffoldMessenger.of(context).avisoExito(
                  'Corrección guardada; se respetará en futuros análisis.',
                );
                await _loadSchema();
              } catch (e) {
                if (mounted) ScaffoldMessenger.of(context).avisoError(e);
              }
            },
            onReset: () async {
              try {
                await widget.api.upsertTopologyNodeOverride({
                  'node_id': nid,
                  'reset': true,
                });
                if (!mounted) return;
                ScaffoldMessenger.of(context).avisoExito(
                  'Clasificación automática restaurada.',
                );
                await _loadSchema();
              } catch (e) {
                if (mounted) ScaffoldMessenger.of(context).avisoError(e);
              }
            },
          ),
        ],
        const Divider(height: 22),
        Text(
          'Conexiones en el Esquema (${relatedEdges.length})',
          style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w800),
        ),
        const SizedBox(height: 6),
        if (relatedEdges.isEmpty)
          const Text(
            'Sin enlaces visibles en este filtro.',
            style: TextStyle(fontSize: 11.5, color: AppPalette.slate500),
          )
        else
          for (final e in relatedEdges)
            Padding(
              padding: const EdgeInsets.only(bottom: 4),
              child: Row(
                children: [
                  Expanded(
                    child: Text(
                      e['source_id'] == nid
                          ? '➔ ${(nodeMap[e['target_id']]?['code']) ?? e['target_id']} (${e['label']})'
                          : '⬅ ${(nodeMap[e['source_id']]?['code']) ?? e['source_id']} (${e['label']})',
                      style: TextStyle(
                        fontSize: 11.5,
                        fontWeight: FontWeight.w600,
                        color: e['dashed'] == true
                            ? AppPalette.sky700
                            : AppPalette.slate800,
                      ),
                    ),
                  ),
                  if (widget.canEdit &&
                      !isClusterGroup &&
                      !e['source_id'].toString().startsWith('GRP_SUB_') &&
                      !e['target_id'].toString().startsWith('GRP_SUB_'))
                    IconButton(
                      visualDensity: VisualDensity.compact,
                      padding: EdgeInsets.zero,
                      constraints: const BoxConstraints(
                        minWidth: 26,
                        minHeight: 26,
                      ),
                      tooltip: e['edge_kind'] == 'manual_override'
                          ? 'Eliminar enlace manual'
                          : 'Suprimir enlace (no reabrir con IA)',
                      icon: Icon(
                        e['edge_kind'] == 'manual_override'
                            ? Icons.delete_outline_rounded
                            : Icons.link_off_rounded,
                        size: 15,
                        color: AppPalette.red600,
                      ),
                      onPressed: () => _updateLinkOverride(
                        srcId: e['source_id'].toString(),
                        dstId: e['target_id'].toString(),
                        action: e['edge_kind'] == 'manual_override'
                            ? 'restore'
                            : 'suppress',
                      ),
                    ),
                ],
              ),
            ),
      ],
    );
  }
}

class _LegendDot extends StatelessWidget {
  final Color color;
  final String label;
  final bool dashed;

  const _LegendDot({
    required this.color,
    required this.label,
    this.dashed = false,
  });

  @override
  Widget build(BuildContext context) {
    return Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        Container(
          width: 16,
          height: 3.5,
          decoration: BoxDecoration(
            color: color,
            borderRadius: BorderRadius.circular(2),
          ),
        ),
        if (dashed) ...[
          const SizedBox(width: 2),
          Container(width: 5, height: 3.5, color: color),
        ],
        const SizedBox(width: 6),
        Text(
          label,
          style: const TextStyle(
            fontSize: 11,
            fontWeight: FontWeight.w600,
            color: AppPalette.slate700,
          ),
        ),
      ],
    );
  }
}

class _NodeOverrideEditor extends StatefulWidget {
  final String nodeId;
  final String initialLayerKey;
  final String initialDeviceKind;
  final Map<String, String> layerOptions;
  final Map<String, String> deviceKindOptions;
  final Future<void> Function(String layerKey, String deviceKind) onSave;
  final Future<void> Function() onReset;

  const _NodeOverrideEditor({
    super.key,
    required this.nodeId,
    required this.initialLayerKey,
    required this.initialDeviceKind,
    required this.layerOptions,
    required this.deviceKindOptions,
    required this.onSave,
    required this.onReset,
  });

  @override
  State<_NodeOverrideEditor> createState() => _NodeOverrideEditorState();
}

class _NodeOverrideEditorState extends State<_NodeOverrideEditor> {
  late String _layerKey;
  late String _deviceKind;
  bool _saving = false;

  @override
  void initState() {
    super.initState();
    _layerKey = widget.initialLayerKey;
    _deviceKind = widget.initialDeviceKind;
  }

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.all(10),
      decoration: BoxDecoration(
        color: AppPalette.slate50,
        borderRadius: BorderRadius.circular(10),
        border: Border.all(color: AppPalette.slate200),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Row(
            children: [
              Icon(Icons.tune_rounded, size: 15, color: AppPalette.blue700),
              SizedBox(width: 6),
              Text(
                'Corrección / Aprendizaje del Mapa',
                style: TextStyle(fontSize: 12, fontWeight: FontWeight.w800),
              ),
            ],
          ),
          const SizedBox(height: 8),
          DropdownButtonFormField<String>(
            initialValue: _deviceKind,
            isDense: true,
            isExpanded: true,
            decoration: const InputDecoration(
              labelText: 'Tipo / Icono de Dispositivo',
              border: OutlineInputBorder(),
              contentPadding: EdgeInsets.symmetric(horizontal: 10, vertical: 8),
            ),
            items: widget.deviceKindOptions.entries
                .map(
                  (e) => DropdownMenuItem(
                    value: e.key,
                    child: Text(e.value, style: const TextStyle(fontSize: 12)),
                  ),
                )
                .toList(),
            onChanged: (v) {
              if (v != null) setState(() => _deviceKind = v);
            },
          ),
          const SizedBox(height: 8),
          DropdownButtonFormField<String>(
            initialValue: _layerKey,
            isDense: true,
            isExpanded: true,
            decoration: const InputDecoration(
              labelText: 'Nivel / Capa Jerárquica',
              border: OutlineInputBorder(),
              contentPadding: EdgeInsets.symmetric(horizontal: 10, vertical: 8),
            ),
            items: widget.layerOptions.entries
                .map(
                  (e) => DropdownMenuItem(
                    value: e.key,
                    child: Text(e.value, style: const TextStyle(fontSize: 12)),
                  ),
                )
                .toList(),
            onChanged: (v) {
              if (v != null) setState(() => _layerKey = v);
            },
          ),
          const SizedBox(height: 8),
          Row(
            children: [
              Expanded(
                child: FilledButton.tonal(
                  onPressed: _saving
                      ? null
                      : () async {
                          setState(() => _saving = true);
                          try {
                            await widget.onSave(_layerKey, _deviceKind);
                          } finally {
                            if (mounted) setState(() => _saving = false);
                          }
                        },
                  child: const Text('Guardar', style: TextStyle(fontSize: 12)),
                ),
              ),
              const SizedBox(width: 6),
              TextButton(
                onPressed: _saving
                    ? null
                    : () async {
                        setState(() => _saving = true);
                        try {
                          await widget.onReset();
                        } finally {
                          if (mounted) setState(() => _saving = false);
                        }
                      },
                child: const Text(
                  'Restaurar',
                  style: TextStyle(fontSize: 11.5),
                ),
              ),
            ],
          ),
        ],
      ),
    );
  }
}
