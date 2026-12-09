import 'dart:math' as math;
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import '../../core/theme.dart';
import 'topology_graph_engine.dart';

/// Lienzo interactivo de topología 2D reutilizable (inspirado en `twNetMap`,
/// 100% nativo en Flutter con soporte de `RepaintBoundary` para export PNG/PDF).
class TopologyGraphCanvas extends StatefulWidget {
  final List<TopologyGraphNode> nodes;
  final List<TopologyGraphEdge> edges;
  final List<TopologyGraphZone> zones;
  final TopologyLayoutMode layoutMode;
  final TopologyDensityMode densityMode;
  final double spacing;
  final String? selectedNodeId;
  final String? selectedEdgeId;
  final bool showAllEdgeLabels;
  final bool darkTheme;
  final bool canDragNodes;
  final bool canEditLinks;
  final int layoutRevision;
  final TopologyEdgeColoring edgeColoring;
  final ValueChanged<TopologyEdgeColoring>? onEdgeColoringChanged;
  final int collapseLevel;
  final ValueChanged<int>? onCollapseLevelChanged;
  final Set<String> collapsedContainers;
  final ValueChanged<String>? onToggleContainerCollapse;
  final Set<String> highlightedNodeIds;
  final Set<String> highlightedEdgeIds;
  final Map<String, String> driftNodeStatus;
  final bool enableLod;
  final GlobalKey? repaintBoundaryKey;
  final ValueChanged<String?>? onNodeSelected;
  final ValueChanged<String?>? onEdgeSelected;
  final void Function(String nodeId, Offset newPosition)? onNodeDragged;
  final ValueChanged<TopologyLayoutMode>? onLayoutModeChanged;
  final ValueChanged<TopologyDensityMode>? onDensityModeChanged;
  final ValueChanged<double>? onSpacingChanged;
  final ValueChanged<bool>? onRearrangeRequested;
  final void Function(String sourceId, String targetId)? onQuickLinkNodes;
  final ValueChanged<String>? onToggleExpandGroup;
  final ValueChanged<TopologyLayoutResult>? onLayoutComputed;

  const TopologyGraphCanvas({
    super.key,
    required this.nodes,
    required this.edges,
    this.zones = const [],
    this.layoutMode = TopologyLayoutMode.hierarchical,
    this.densityMode = TopologyDensityMode.compactIcons,
    this.spacing = 150.0,
    this.selectedNodeId,
    this.selectedEdgeId,
    this.showAllEdgeLabels = false,
    this.darkTheme = false,
    this.canDragNodes = true,
    this.canEditLinks = true,
    this.layoutRevision = 0,
    this.edgeColoring = TopologyEdgeColoring.byType,
    this.onEdgeColoringChanged,
    this.collapseLevel = 3,
    this.onCollapseLevelChanged,
    this.collapsedContainers = const {},
    this.onToggleContainerCollapse,
    this.highlightedNodeIds = const {},
    this.highlightedEdgeIds = const {},
    this.driftNodeStatus = const {},
    this.enableLod = true,
    this.repaintBoundaryKey,
    this.onNodeSelected,
    this.onEdgeSelected,
    this.onNodeDragged,
    this.onLayoutModeChanged,
    this.onDensityModeChanged,
    this.onSpacingChanged,
    this.onRearrangeRequested,
    this.onQuickLinkNodes,
    this.onToggleExpandGroup,
    this.onLayoutComputed,
  });

  @override
  State<TopologyGraphCanvas> createState() => TopologyGraphCanvasState();
}

class TopologyGraphCanvasState extends State<TopologyGraphCanvas> {
  final TransformationController _transformCtrl = TransformationController();

  late TopologyLayoutResult _layout;
  List<TopologyGraphNode> _effectiveNodes = const [];
  List<TopologyGraphEdge> _effectiveEdges = const [];
  Map<String, Offset> _livePositions = {};
  Size _lastViewportSize = Size.zero;
  double _currentScale = 1.0;
  bool _lastLodActive = false;
  Offset _lastPanBucket = Offset.zero;
  bool _hasAutoFitted = false;
  bool _legendExpanded = false;
  String? _pendingLinkSourceId;

  // Drag 1:1 compensado por escala del InteractiveViewer
  String? _draggingNodeId;
  Offset? _dragStartGlobal;
  Offset? _dragStartNodePos;

  @override
  void initState() {
    super.initState();
    _transformCtrl.addListener(_onTransformChanged);
    _recomputeLayout(triggerFit: true);
  }

  void _onTransformChanged() {
    if (!mounted) return;
    final m = _transformCtrl.value;
    final scale = m.getMaxScaleOnAxis();
    final lodActive = widget.enableLod &&
        _effectiveNodes.length >= 40 &&
        scale < kDetailZoomThreshold;
    final panBucket = Offset(
      (m.getTranslation().x / 80.0).floorToDouble(),
      (m.getTranslation().y / 80.0).floorToDouble(),
    );
    final cullingActive = _effectiveNodes.length >= kCullingThresholdNodes;
    final scaleCrossedStep = (scale - _currentScale).abs() > 0.08;
    if (lodActive != _lastLodActive ||
        (lodActive && scaleCrossedStep) ||
        (cullingActive && (panBucket != _lastPanBucket || scaleCrossedStep))) {
      setState(() {
        _currentScale = scale;
        _lastLodActive = lodActive;
        _lastPanBucket = panBucket;
      });
    } else {
      _currentScale = scale;
    }
  }

  bool _sameNodeIds(List<TopologyGraphNode> a, List<TopologyGraphNode> b) {
    if (a.length != b.length) return false;
    for (int i = 0; i < a.length; i++) {
      if (a[i].id != b[i].id || a[i].layerKey != b[i].layerKey) return false;
    }
    return true;
  }

  bool _sameEdgeIds(List<TopologyGraphEdge> a, List<TopologyGraphEdge> b) {
    if (a.length != b.length) return false;
    for (int i = 0; i < a.length; i++) {
      if (a[i].id != b[i].id ||
          a[i].sourceId != b[i].sourceId ||
          a[i].targetId != b[i].targetId) {
        return false;
      }
    }
    return true;
  }

  @override
  void didUpdateWidget(covariant TopologyGraphCanvas oldWidget) {
    super.didUpdateWidget(oldWidget);
    final structureChanged = !_sameNodeIds(oldWidget.nodes, widget.nodes) ||
        !_sameEdgeIds(oldWidget.edges, widget.edges);
    final layoutParamsChanged = oldWidget.layoutMode != widget.layoutMode ||
        oldWidget.densityMode != widget.densityMode ||
        oldWidget.spacing != widget.spacing ||
        oldWidget.layoutRevision != widget.layoutRevision ||
        oldWidget.collapseLevel != widget.collapseLevel ||
        oldWidget.collapsedContainers.length !=
            widget.collapsedContainers.length ||
        !oldWidget.collapsedContainers.containsAll(widget.collapsedContainers);

    if (structureChanged || layoutParamsChanged) {
      _recomputeLayout(triggerFit: layoutParamsChanged || !_hasAutoFitted);
    } else if (oldWidget.nodes != widget.nodes) {
      // Sincronizar posiciones manuales actualizadas sin relayout completo
      for (final n in widget.nodes) {
        if (n.manuallyPositioned && _draggingNodeId != n.id) {
          _livePositions[n.id] = Offset(n.x, n.y);
        }
      }
    }
  }

  @override
  void dispose() {
    _transformCtrl.removeListener(_onTransformChanged);
    _transformCtrl.dispose();
    super.dispose();
  }

  void _recomputeLayout({bool triggerFit = false}) {
    final collapsedView = applyContainerCollapse(
      nodes: widget.nodes,
      edges: widget.edges,
      collapsedContainerIds: widget.collapsedContainers,
      collapseLevel: widget.collapseLevel,
    );
    _effectiveNodes = collapsedView.nodes;
    _effectiveEdges = collapsedView.edges;

    final preserveManual = widget.layoutMode == TopologyLayoutMode.staticManual ||
        _effectiveNodes.any((n) => n.manuallyPositioned);
    _layout = computeTopologyLayout(
      nodes: _effectiveNodes,
      edges: _effectiveEdges,
      baseZones: widget.zones,
      mode: widget.layoutMode,
      density: widget.densityMode,
      spacing: widget.spacing,
      preserveManual: preserveManual,
    );
    _livePositions = Map<String, Offset>.from(_layout.nodePositions);
    if (widget.onLayoutComputed != null) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) widget.onLayoutComputed!(_layout);
      });
    }
    if (triggerFit) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) fitToScreen();
      });
    }
  }

  /// Ajusta el zoom y traslación para encajar y centrar todo el grafo en pantalla.
  void fitToScreen() {
    if (_lastViewportSize.width <= 0 || _lastViewportSize.height <= 0) return;
    final m = computeFitToScreenMatrix(
      viewportSize: _lastViewportSize,
      nodes: _effectiveNodes,
      positions: _livePositions,
      nodeSizeOf: (n) => topologyNodeSize(widget.densityMode, node: n),
    );
    _transformCtrl.value = m;
    _hasAutoFitted = true;
  }

  void _zoomBy(double factor) {
    final cur = _transformCtrl.value;
    final curScale = cur.getMaxScaleOnAxis().clamp(0.15, 3.0);
    final nextScale = (curScale * factor).clamp(0.15, 3.0);
    final ratio = nextScale / curScale;
    final tx = cur.storage[12];
    final ty = cur.storage[13];
    final cx = _lastViewportSize.width > 0 ? _lastViewportSize.width / 2.0 : 400.0;
    final cy = _lastViewportSize.height > 0 ? _lastViewportSize.height / 2.0 : 300.0;
    final newTx = cx - (cx - tx) * ratio;
    final newTy = cy - (cy - ty) * ratio;
    final m = Matrix4.diagonal3Values(nextScale, nextScale, 1.0);
    m.setTranslationRaw(newTx, newTy, 0.0);
    _transformCtrl.value = m;
  }

  Future<void> _openRearrangeDialog() async {
    final choice = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text(
          'Reorganizar Mapa de Red',
          style: TextStyle(fontSize: 16, fontWeight: FontWeight.w800),
        ),
        content: const Text(
          'Elige cómo reorganizar los nodos del esquema. '
          'Puedes conservar las posiciones que hayas arrastrado a mano o resetear todo el plano.',
          style: TextStyle(fontSize: 13),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(),
            child: const Text('Cancelar'),
          ),
          OutlinedButton.icon(
            onPressed: () => Navigator.of(ctx).pop(true),
            icon: const Icon(Icons.push_pin_outlined, size: 16),
            label: const Text('Mantener posiciones manuales'),
          ),
          FilledButton.icon(
            onPressed: () => Navigator.of(ctx).pop(false),
            icon: const Icon(Icons.auto_fix_high_rounded, size: 16),
            label: const Text('Resetear todas las posiciones'),
          ),
        ],
      ),
    );
    if (choice != null && mounted) {
      widget.onRearrangeRequested?.call(choice);
    }
  }

  static Color parseHexColor(String hex, {Color fallback = AppPalette.blue600}) {
    final clean = hex.replaceAll('#', '').trim();
    if (clean.length == 6) {
      final v = int.tryParse('FF$clean', radix: 16);
      if (v != null) return Color(v);
    } else if (clean.length == 8) {
      final v = int.tryParse(clean, radix: 16);
      if (v != null) return Color(v);
    }
    return fallback;
  }

  static (IconData icon, Color color, String label) styleForDeviceKind(
    String kind,
  ) {
    switch (kind) {
      case 'router':
        return (Icons.router_rounded, const Color(0xFFF59E0B), 'Router / GW');
      case 'firewall':
        return (Icons.security_rounded, const Color(0xFFEF4444), 'Firewall / WAF');
      case 'switch_core':
        return (Icons.hub_rounded, const Color(0xFF0284C7), 'Switch Core');
      case 'switch_access':
        return (Icons.settings_ethernet_rounded, const Color(0xFF3B82F6), 'Switch Acceso');
      case 'server':
        return (Icons.dns_rounded, const Color(0xFF8B5CF6), 'Servidor Físico');
      case 'vm':
        return (Icons.computer_rounded, const Color(0xFF6366F1), 'VM / Contenedor');
      case 'database':
        return (Icons.storage_rounded, const Color(0xFF14B8A6), 'Base de Datos');
      case 'wifi':
        return (Icons.wifi_rounded, const Color(0xFF06B6D4), 'Wi-Fi / AP');
      case 'printer':
        return (Icons.print_rounded, const Color(0xFFEC4899), 'Impresora');
      case 'mobile':
        return (Icons.smartphone_rounded, const Color(0xFFF43F5E), 'Móvil / Tablet');
      case 'pc':
        return (Icons.desktop_windows_rounded, const Color(0xFF10B981), 'PC / Equipo');
      case 'ups':
        return (Icons.battery_charging_full_rounded, const Color(0xFFEAB308), 'SAI / UPS');
      case 'subnet':
        return (Icons.lan_rounded, const Color(0xFFDC2626), 'Subred L3');
      case 'endpoint_group':
        return (Icons.workspaces_rounded, const Color(0xFF0D9488), 'Grupo Endpoints');
      default:
        return (Icons.device_hub_rounded, const Color(0xFF64748B), 'Otro / Nodo');
    }
  }

  void _handleCanvasTapUp(TapUpDetails details) {
    final localPos = details.localPosition;
    // Hit-test contra las aristas visibles
    final nodeMap = {for (final n in _effectiveNodes) n.id: n};
    String? hitEdgeId;
    double bestDist = 14.0;

    for (final e in _effectiveEdges) {
      final s = nodeMap[e.sourceId];
      final t = nodeMap[e.targetId];
      if (s == null || t == null) continue;
      final sPos = _livePositions[s.id] ?? Offset(s.x, s.y);
      final tPos = _livePositions[t.id] ?? Offset(t.x, t.y);
      final sSize = topologyNodeSize(widget.densityMode, node: s);
      final tSize = topologyNodeSize(widget.densityMode, node: t);
      final p1 = Offset(sPos.dx + sSize.width / 2, sPos.dy + sSize.height / 2);
      final p2 = Offset(tPos.dx + tSize.width / 2, tPos.dy + tSize.height / 2);
      final dist = _distanceToSegment(localPos, p1, p2);
      if (dist < bestDist) {
        bestDist = dist;
        hitEdgeId = e.id;
      }
    }

    if (hitEdgeId != null) {
      widget.onEdgeSelected?.call(hitEdgeId);
      widget.onNodeSelected?.call(null);
    } else {
      if (_pendingLinkSourceId != null) {
        setState(() => _pendingLinkSourceId = null);
      }
      widget.onEdgeSelected?.call(null);
      widget.onNodeSelected?.call(null);
    }
  }

  double _distanceToSegment(Offset p, Offset a, Offset b) {
    final dx = b.dx - a.dx;
    final dy = b.dy - a.dy;
    final len2 = dx * dx + dy * dy;
    if (len2 <= 0.001) return (p - a).distance;
    final t = (((p.dx - a.dx) * dx + (p.dy - a.dy) * dy) / len2).clamp(0.0, 1.0);
    final proj = Offset(a.dx + t * dx, a.dy + t * dy);
    return (p - proj).distance;
  }

  @override
  Widget build(BuildContext context) {
    final bgColor = widget.darkTheme ? AppTheme.bgPrimary : AppPalette.slate50;
    final panelBg = widget.darkTheme
        ? AppTheme.bgSecondary.withValues(alpha: 0.94)
        : Colors.white.withValues(alpha: 0.95);
    final panelBorder = widget.darkTheme ? AppTheme.border : AppPalette.slate200;
    final textPrimary = widget.darkTheme ? AppTheme.textPrimary : AppPalette.slate900;
    final textSecondary =
        widget.darkTheme ? AppTheme.textSecondary : AppPalette.slate600;

    return SelectionContainer.disabled(
      child: LayoutBuilder(
        builder: (context, constraints) {
          final vp = Size(constraints.maxWidth, constraints.maxHeight);
          if (vp.width > 0 && vp.height > 0 && vp != _lastViewportSize) {
            final firstRun = _lastViewportSize == Size.zero;
            _lastViewportSize = vp;
            if (firstRun && !_hasAutoFitted) {
              WidgetsBinding.instance.addPostFrameCallback((_) {
                if (mounted) fitToScreen();
              });
            }
          }

          final lodActive = widget.enableLod &&
              _effectiveNodes.length >= 40 &&
              _currentScale < kDetailZoomThreshold;

          List<TopologyGraphNode> nodesToRender = _effectiveNodes;
          if (_effectiveNodes.length >= kCullingThresholdNodes &&
              vp.width > 0 &&
              vp.height > 0) {
            final scale = math.max(0.15, _transformCtrl.value.getMaxScaleOnAxis());
            final tx = _transformCtrl.value.getTranslation().x;
            final ty = _transformCtrl.value.getTranslation().y;
            final visRect = Rect.fromLTWH(
              -tx / scale - 240.0,
              -ty / scale - 240.0,
              vp.width / scale + 480.0,
              vp.height / scale + 480.0,
            );
            nodesToRender = _effectiveNodes.where((n) {
              final p = _livePositions[n.id] ?? Offset(n.x, n.y);
              final sz = topologyNodeSize(widget.densityMode, node: n);
              return visRect.overlaps(Rect.fromLTWH(p.dx, p.dy, sz.width, sz.height));
            }).toList();
          }

          final screenLabels = lodActive
              ? computePlacedContainerLabels(
                  zones: _layout.zones,
                  nodes: _effectiveNodes,
                  positions: _livePositions,
                  nodeSizeOf: (n) => topologyNodeSize(widget.densityMode, node: n),
                  transform: _transformCtrl.value,
                  viewportSize: vp,
                )
              : const <PlacedScreenLabel>[];

          return Container(
            color: bgColor,
            child: Stack(
              children: [
                // 1. Lienzo principal zoom/pan
                Positioned.fill(
                  child: InteractiveViewer(
                    transformationController: _transformCtrl,
                    constrained: false,
                    boundaryMargin: const EdgeInsets.all(420),
                    minScale: 0.15,
                    maxScale: 3.0,
                    child: RepaintBoundary(
                      key: widget.repaintBoundaryKey,
                      child: SizedBox(
                        width: _layout.canvasWidth,
                        height: _layout.canvasHeight,
                        child: Stack(
                          clipBehavior: Clip.none,
                          children: [
                            Positioned.fill(
                              child: GestureDetector(
                                behavior: HitTestBehavior.translucent,
                                onTapUp: _handleCanvasTapUp,
                                child: CustomPaint(
                                  painter: _TopologyCanvasPainter(
                                    zones: _layout.zones,
                                    nodes: _effectiveNodes,
                                    edges: _effectiveEdges,
                                    positions: _livePositions,
                                    density: widget.densityMode,
                                    edgeColoring: widget.edgeColoring,
                                    selectedNodeId: widget.selectedNodeId,
                                    selectedEdgeId: widget.selectedEdgeId,
                                    highlightedNodeIds: widget.highlightedNodeIds,
                                    highlightedEdgeIds: widget.highlightedEdgeIds,
                                    showAllEdgeLabels: widget.showAllEdgeLabels,
                                    darkTheme: widget.darkTheme,
                                  ),
                                ),
                              ),
                            ),
                            for (final n in nodesToRender)
                              lodActive
                                  ? _buildLodNodeBlock(n)
                                  : _buildNodeWidget(n),
                          ],
                        ),
                      ),
                    ),
                  ),
                ),

                // 1b. Capa superior de etiquetas en espacio de pantalla para Zoom Semántico (LOD)
                if (lodActive && screenLabels.isNotEmpty)
                  Positioned.fill(
                    child: IgnorePointer(
                      child: Stack(
                        children: [
                          for (final lbl in screenLabels)
                            Positioned(
                              left: lbl.screenOffset.dx,
                              top: lbl.screenOffset.dy,
                              child: Container(
                                constraints: BoxConstraints(maxWidth: lbl.maxWidth),
                                padding: const EdgeInsets.symmetric(
                                  horizontal: 6,
                                  vertical: 2,
                                ),
                                decoration: BoxDecoration(
                                  color: panelBg,
                                  borderRadius: BorderRadius.circular(5),
                                  border: Border.all(
                                    color: lbl.color.withValues(alpha: 0.65),
                                  ),
                                ),
                                child: Text(
                                  lbl.text,
                                  maxLines: 1,
                                  overflow: TextOverflow.ellipsis,
                                  style: TextStyle(
                                    fontSize: 10.5,
                                    fontWeight: FontWeight.w800,
                                    color: textPrimary,
                                  ),
                                ),
                              ),
                            ),
                        ],
                      ),
                    ),
                  ),

                if (lodActive)
                  Positioned(
                    top: 12,
                    right: 16,
                    child: IgnorePointer(
                      child: Container(
                        padding: const EdgeInsets.symmetric(
                          horizontal: 10,
                          vertical: 5,
                        ),
                        decoration: BoxDecoration(
                          color: panelBg,
                          borderRadius: BorderRadius.circular(20),
                          border: Border.all(color: panelBorder),
                        ),
                        child: Text(
                          'Vista panorámica LOD (${(_currentScale * 100).round()}%) · Acerca para detalle',
                          style: TextStyle(
                            fontSize: 10.5,
                            fontWeight: FontWeight.w700,
                            color: textSecondary,
                          ),
                        ),
                      ),
                    ),
                  ),

                // 2. Panel flotante superior izquierdo: Modo de Layout (estilo twNetMap)
                Positioned(
                  top: 12,
                  left: 12,
                  child: Container(
                    width: 274,
                    padding: const EdgeInsets.all(10),
                    decoration: BoxDecoration(
                      color: panelBg,
                      borderRadius: BorderRadius.circular(10),
                      border: Border.all(color: panelBorder),
                      boxShadow: [
                        BoxShadow(
                          color: Colors.black.withValues(alpha: 0.14),
                          blurRadius: 12,
                          offset: const Offset(0, 4),
                        ),
                      ],
                    ),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Row(
                          children: [
                            Icon(
                              Icons.tune_rounded,
                              size: 14,
                              color: widget.darkTheme
                                  ? AppTheme.accentCyan
                                  : AppPalette.blue600,
                            ),
                            const SizedBox(width: 6),
                            Text(
                              'MODO DE LAYOUT',
                              style: TextStyle(
                                fontSize: 10.5,
                                fontWeight: FontWeight.w900,
                                letterSpacing: 0.5,
                                color: textPrimary,
                              ),
                            ),
                            const Spacer(),
                            if (widget.onRearrangeRequested != null)
                              InkWell(
                                onTap: _openRearrangeDialog,
                                borderRadius: BorderRadius.circular(5),
                                child: Padding(
                                  padding: const EdgeInsets.symmetric(
                                    horizontal: 5,
                                    vertical: 2,
                                  ),
                                  child: Row(
                                    children: [
                                      Icon(
                                        Icons.auto_fix_high_rounded,
                                        size: 12,
                                        color: widget.darkTheme
                                            ? AppTheme.accentTeal
                                            : AppPalette.indigo600,
                                      ),
                                      const SizedBox(width: 3),
                                      Text(
                                        'Ordenar',
                                        style: TextStyle(
                                          fontSize: 10,
                                          fontWeight: FontWeight.w800,
                                          color: widget.darkTheme
                                              ? AppTheme.accentTeal
                                              : AppPalette.indigo600,
                                        ),
                                      ),
                                    ],
                                  ),
                                ),
                              ),
                          ],
                        ),
                        const SizedBox(height: 8),
                        Row(
                          children: [
                            _layoutModeChip(
                              mode: TopologyLayoutMode.hierarchical,
                              icon: Icons.account_tree_rounded,
                              label: 'Jerárq.',
                            ),
                            const SizedBox(width: 4),
                            _layoutModeChip(
                              mode: TopologyLayoutMode.force,
                              icon: Icons.bubble_chart_rounded,
                              label: 'Force',
                            ),
                            const SizedBox(width: 4),
                            _layoutModeChip(
                              mode: TopologyLayoutMode.grouped,
                              icon: Icons.grid_view_rounded,
                              label: 'Grupos',
                            ),
                            const SizedBox(width: 4),
                            _layoutModeChip(
                              mode: TopologyLayoutMode.ring,
                              icon: Icons.donut_large_rounded,
                              label: 'Anillo',
                            ),
                            const SizedBox(width: 4),
                            _layoutModeChip(
                              mode: TopologyLayoutMode.staticManual,
                              icon: Icons.push_pin_rounded,
                              label: 'Manual',
                            ),
                          ],
                        ),
                        if (widget.onCollapseLevelChanged != null) ...[
                          const SizedBox(height: 8),
                          Row(
                            children: [
                              Text(
                                'Detalle C4',
                                style: TextStyle(
                                  fontSize: 9.5,
                                  fontWeight: FontWeight.w700,
                                  color: textSecondary,
                                ),
                              ),
                              const SizedBox(width: 6),
                              for (final lvl in const [1, 2, 3, 4])
                                Expanded(
                                  child: Padding(
                                    padding: EdgeInsets.only(left: lvl == 1 ? 0 : 3),
                                    child: InkWell(
                                      onTap: () => widget.onCollapseLevelChanged!(lvl),
                                      borderRadius: BorderRadius.circular(5),
                                      child: Container(
                                        padding: const EdgeInsets.symmetric(vertical: 3),
                                        alignment: Alignment.center,
                                        decoration: BoxDecoration(
                                          color: widget.collapseLevel == lvl
                                              ? AppPalette.blue600
                                              : (widget.darkTheme ? AppTheme.bgCard : AppPalette.slate100),
                                          borderRadius: BorderRadius.circular(5),
                                        ),
                                        child: Text(
                                          'N$lvl',
                                          style: TextStyle(
                                            fontSize: 9.5,
                                            fontWeight: FontWeight.w800,
                                            color: widget.collapseLevel == lvl ? Colors.white : textSecondary,
                                          ),
                                        ),
                                      ),
                                    ),
                                  ),
                                ),
                            ],
                          ),
                        ],
                        if (widget.onEdgeColoringChanged != null) ...[
                          const SizedBox(height: 6),
                          Row(
                            children: [
                              for (final opt in const [
                                (TopologyEdgeColoring.byType, 'Tipo'),
                                (TopologyEdgeColoring.bySpeed, 'Velocidad'),
                                (TopologyEdgeColoring.byRisk, 'Riesgo'),
                              ])
                                Expanded(
                                  child: Padding(
                                    padding: EdgeInsets.only(
                                      left: opt.$1 == TopologyEdgeColoring.byType ? 0 : 3,
                                    ),
                                    child: InkWell(
                                      onTap: () => widget.onEdgeColoringChanged!(opt.$1),
                                      borderRadius: BorderRadius.circular(5),
                                      child: Container(
                                        padding: const EdgeInsets.symmetric(vertical: 3),
                                        alignment: Alignment.center,
                                        decoration: BoxDecoration(
                                          color: widget.edgeColoring == opt.$1
                                              ? AppPalette.indigo600
                                              : (widget.darkTheme ? AppTheme.bgCard : AppPalette.slate100),
                                          borderRadius: BorderRadius.circular(5),
                                        ),
                                        child: Text(
                                          opt.$2,
                                          style: TextStyle(
                                            fontSize: 9.5,
                                            fontWeight: FontWeight.w800,
                                            color: widget.edgeColoring == opt.$1 ? Colors.white : textSecondary,
                                          ),
                                        ),
                                      ),
                                    ),
                                  ),
                                ),
                            ],
                          ),
                        ],
                        const SizedBox(height: 8),
                        Row(
                          children: [
                            Expanded(
                              child: _densityBtn(
                                mode: TopologyDensityMode.compactIcons,
                                icon: Icons.apps_rounded,
                                label: 'Iconos',
                              ),
                            ),
                            const SizedBox(width: 6),
                            Expanded(
                              child: _densityBtn(
                                mode: TopologyDensityMode.detailedCards,
                                icon: Icons.view_agenda_outlined,
                                label: 'Tarjetas',
                              ),
                            ),
                          ],
                        ),
                        if (widget.layoutMode != TopologyLayoutMode.staticManual) ...[
                          const SizedBox(height: 8),
                          Row(
                            mainAxisAlignment: MainAxisAlignment.spaceBetween,
                            children: [
                              Text(
                                'Espaciado',
                                style: TextStyle(
                                  fontSize: 10,
                                  fontWeight: FontWeight.w700,
                                  color: textSecondary,
                                ),
                              ),
                              Text(
                                '${widget.spacing.round()} px',
                                style: TextStyle(
                                  fontSize: 10,
                                  fontFamily: 'monospace',
                                  fontWeight: FontWeight.w800,
                                  color: widget.darkTheme
                                      ? AppTheme.accentCyan
                                      : AppPalette.blue600,
                                ),
                              ),
                            ],
                          ),
                          SliderTheme(
                            data: SliderTheme.of(context).copyWith(
                              trackHeight: 2.5,
                              thumbShape: const RoundSliderThumbShape(
                                enabledThumbRadius: 6,
                              ),
                              overlayShape: const RoundSliderOverlayShape(
                                overlayRadius: 12,
                              ),
                            ),
                            child: Slider(
                              min: 70,
                              max: 270,
                              divisions: 20,
                              value: widget.spacing.clamp(70.0, 270.0),
                              onChanged: (v) => widget.onSpacingChanged?.call(v),
                            ),
                          ),
                        ],
                      ],
                    ),
                  ),
                ),

                // 3. Banner activo cuando Shift + Clic está seleccionando destino
                if (_pendingLinkSourceId != null)
                  Positioned(
                    top: 12,
                    right: 16,
                    child: Container(
                      padding: const EdgeInsets.symmetric(
                        horizontal: 12,
                        vertical: 8,
                      ),
                      decoration: BoxDecoration(
                        color: AppPalette.amber500,
                        borderRadius: BorderRadius.circular(8),
                        boxShadow: const [
                          BoxShadow(color: Colors.black26, blurRadius: 8),
                        ],
                      ),
                      child: Row(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          const Icon(Icons.link_rounded, size: 16, color: Colors.black),
                          const SizedBox(width: 6),
                          Text(
                            'Shift+Clic: origen $_pendingLinkSourceId — pulsa en el nodo destino',
                            style: const TextStyle(
                              fontSize: 11.5,
                              fontWeight: FontWeight.w800,
                              color: Colors.black,
                            ),
                          ),
                          const SizedBox(width: 8),
                          InkWell(
                            onTap: () => setState(() => _pendingLinkSourceId = null),
                            child: const Icon(Icons.close, size: 15, color: Colors.black87),
                          ),
                        ],
                      ),
                    ),
                  ),

                // 4. Leyenda compacta plegable en esquina inferior izquierda
                Positioned(
                  bottom: 12,
                  left: 12,
                  child: Container(
                    padding: const EdgeInsets.symmetric(
                      horizontal: 10,
                      vertical: 7,
                    ),
                    decoration: BoxDecoration(
                      color: panelBg,
                      borderRadius: BorderRadius.circular(10),
                      border: Border.all(color: panelBorder),
                    ),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        InkWell(
                          onTap: () =>
                              setState(() => _legendExpanded = !_legendExpanded),
                          child: Row(
                            mainAxisSize: MainAxisSize.min,
                            children: [
                              Icon(
                                Icons.info_outline_rounded,
                                size: 13,
                                color: textSecondary,
                              ),
                              const SizedBox(width: 5),
                              Text(
                                _legendExpanded ? 'Ocultar Leyenda' : 'Leyenda & Atajos',
                                style: TextStyle(
                                  fontSize: 10.5,
                                  fontWeight: FontWeight.w800,
                                  color: textPrimary,
                                ),
                              ),
                              const SizedBox(width: 4),
                              Icon(
                                _legendExpanded
                                    ? Icons.expand_more_rounded
                                    : Icons.expand_less_rounded,
                                size: 15,
                                color: textSecondary,
                              ),
                            ],
                          ),
                        ),
                        if (_legendExpanded) ...[
                          const SizedBox(height: 6),
                          SizedBox(
                            width: 245,
                            child: Wrap(
                              spacing: 10,
                              runSpacing: 4,
                              children: [
                                for (final kind in const [
                                  'router',
                                  'firewall',
                                  'switch_core',
                                  'switch_access',
                                  'server',
                                  'vm',
                                  'database',
                                  'wifi',
                                  'pc',
                                  'endpoint_group',
                                ])
                                  _legendItem(kind, textSecondary),
                              ],
                            ),
                          ),
                          const SizedBox(height: 6),
                          Text(
                            widget.canEditLinks
                                ? 'Arrastra nodos para mover · Shift+Clic en 2 nodos para enlazar'
                                : 'Arrastra fondo o usa la rueda para zoom',
                            style: TextStyle(fontSize: 9.5, color: textSecondary),
                          ),
                        ],
                      ],
                    ),
                  ),
                ),

                // 5. Controles de navegación flotantes esquina inferior derecha (+, -, Fit)
                Positioned(
                  bottom: 12,
                  right: 12,
                  child: Container(
                    padding: const EdgeInsets.all(4),
                    decoration: BoxDecoration(
                      color: panelBg,
                      borderRadius: BorderRadius.circular(10),
                      border: Border.all(color: panelBorder),
                      boxShadow: [
                        BoxShadow(
                          color: Colors.black.withValues(alpha: 0.12),
                          blurRadius: 10,
                        ),
                      ],
                    ),
                    child: Column(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        IconButton(
                          visualDensity: VisualDensity.compact,
                          tooltip: 'Encajar todo en pantalla (Fit)',
                          onPressed: fitToScreen,
                          icon: Icon(
                            Icons.fit_screen_rounded,
                            size: 18,
                            color: widget.darkTheme
                                ? AppTheme.accentCyan
                                : AppPalette.blue600,
                          ),
                        ),
                        IconButton(
                          visualDensity: VisualDensity.compact,
                          tooltip: 'Acercar (+)',
                          onPressed: () => _zoomBy(1.22),
                          icon: Icon(Icons.add_rounded, size: 18, color: textPrimary),
                        ),
                        IconButton(
                          visualDensity: VisualDensity.compact,
                          tooltip: 'Alejar (-)',
                          onPressed: () => _zoomBy(0.82),
                          icon: Icon(Icons.remove_rounded, size: 18, color: textPrimary),
                        ),
                      ],
                    ),
                  ),
                ),
              ],
            ),
          );
        },
      ),
    );
  }

  Widget _layoutModeChip({
    required TopologyLayoutMode mode,
    required IconData icon,
    required String label,
  }) {
    final active = widget.layoutMode == mode;
    final activeBg = widget.darkTheme ? AppTheme.accentBlue : AppPalette.blue600;
    final idleBg = widget.darkTheme ? AppTheme.bgCard : AppPalette.slate100;
    final idleFg = widget.darkTheme ? AppTheme.textSecondary : AppPalette.slate700;

    return Expanded(
      child: InkWell(
        onTap: () => widget.onLayoutModeChanged?.call(mode),
        borderRadius: BorderRadius.circular(6),
        child: Container(
          padding: const EdgeInsets.symmetric(vertical: 5),
          decoration: BoxDecoration(
            color: active ? activeBg : idleBg,
            borderRadius: BorderRadius.circular(6),
          ),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Icon(icon, size: 13, color: active ? Colors.white : idleFg),
              const SizedBox(height: 2),
              Text(
                label,
                style: TextStyle(
                  fontSize: 9,
                  fontWeight: FontWeight.w800,
                  color: active ? Colors.white : idleFg,
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  Widget _densityBtn({
    required TopologyDensityMode mode,
    required IconData icon,
    required String label,
  }) {
    final active = widget.densityMode == mode;
    final activeBg = widget.darkTheme
        ? AppTheme.accentTeal.withValues(alpha: 0.24)
        : AppPalette.indigo600.withValues(alpha: 0.10);
    final activeBorder =
        widget.darkTheme ? AppTheme.accentTeal : AppPalette.indigo600;
    final idleBg = widget.darkTheme ? AppTheme.bgCard : AppPalette.slate100;
    final textCol = active
        ? activeBorder
        : (widget.darkTheme ? AppTheme.textSecondary : AppPalette.slate700);

    return InkWell(
      onTap: () => widget.onDensityModeChanged?.call(mode),
      borderRadius: BorderRadius.circular(6),
      child: Container(
        padding: const EdgeInsets.symmetric(vertical: 4, horizontal: 6),
        decoration: BoxDecoration(
          color: active ? activeBg : idleBg,
          borderRadius: BorderRadius.circular(6),
          border: Border.all(
            color: active ? activeBorder : Colors.transparent,
          ),
        ),
        child: Row(
          mainAxisAlignment: MainAxisAlignment.center,
          children: [
            Icon(icon, size: 12, color: textCol),
            const SizedBox(width: 4),
            Text(
              label,
              style: TextStyle(
                fontSize: 10,
                fontWeight: FontWeight.w800,
                color: textCol,
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _legendItem(String kind, Color textCol) {
    final (icon, col, lbl) = styleForDeviceKind(kind);
    return Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        Icon(icon, size: 12, color: col),
        const SizedBox(width: 3),
        Text(lbl, style: TextStyle(fontSize: 9.5, color: textCol)),
      ],
    );
  }

  Widget _buildLodNodeBlock(TopologyGraphNode n) {
    final pos = _livePositions[n.id] ?? Offset(n.x, n.y);
    final sz = topologyNodeSize(widget.densityMode, node: n);
    final isSelected = n.id == widget.selectedNodeId ||
        widget.highlightedNodeIds.contains(n.id);
    final isOffline = n.status == 'offline' || n.status == 'DOWN';
    final fillCol = isOffline
        ? AppPalette.red600.withValues(alpha: 0.25)
        : (n.riskCount > 0
            ? AppPalette.amber500.withValues(alpha: 0.22)
            : parseHexColor(n.colorHex).withValues(alpha: 0.16));
    final borderCol = isSelected
        ? AppPalette.blue700
        : (isOffline ? AppPalette.red600 : parseHexColor(n.colorHex));
    return Positioned(
      left: pos.dx,
      top: pos.dy,
      width: sz.width,
      height: sz.height,
      child: GestureDetector(
        onTap: () => widget.onNodeSelected?.call(n.id),
        child: Container(
          decoration: BoxDecoration(
            color: fillCol,
            borderRadius: BorderRadius.circular(8),
            border: Border.all(
              color: borderCol,
              width: isSelected ? 3.2 : 1.8,
            ),
          ),
        ),
      ),
    );
  }

  Widget _buildNodeWidget(TopologyGraphNode n) {
    final pos = _livePositions[n.id] ?? Offset(n.x, n.y);
    final sz = topologyNodeSize(widget.densityMode, node: n);
    final isSelected = n.id == widget.selectedNodeId ||
        widget.highlightedNodeIds.contains(n.id);
    final isPendingLink = n.id == _pendingLinkSourceId;

    void handleTap() {
      if (n.id.startsWith('COLLAPSED::') &&
          widget.onToggleContainerCollapse != null) {
        widget.onToggleContainerCollapse!(n.containerId);
        return;
      }
      final shiftHeld = HardwareKeyboard.instance.isShiftPressed;
      if (shiftHeld && widget.canEditLinks && widget.onQuickLinkNodes != null) {
        if (_pendingLinkSourceId == null) {
          setState(() => _pendingLinkSourceId = n.id);
        } else if (_pendingLinkSourceId == n.id) {
          setState(() => _pendingLinkSourceId = null);
        } else {
          final src = _pendingLinkSourceId!;
          setState(() => _pendingLinkSourceId = null);
          widget.onQuickLinkNodes!(src, n.id);
        }
        return;
      }
      widget.onEdgeSelected?.call(null);
      widget.onNodeSelected?.call(n.id);
    }

    return Positioned(
      left: pos.dx,
      top: pos.dy,
      width: sz.width,
      height: sz.height,
      child: GestureDetector(
        behavior: HitTestBehavior.opaque,
        onTap: handleTap,
        onDoubleTap: n.isClusterGroup
            ? () => widget.onToggleExpandGroup?.call(n.id)
            : null,
        onPanStart: widget.canDragNodes
            ? (details) {
                setState(() {
                  _draggingNodeId = n.id;
                  _dragStartGlobal = details.globalPosition;
                  _dragStartNodePos = pos;
                });
                widget.onNodeSelected?.call(n.id);
              }
            : null,
        onPanUpdate: widget.canDragNodes
            ? (details) {
                if (_draggingNodeId != n.id ||
                    _dragStartGlobal == null ||
                    _dragStartNodePos == null) {
                  return;
                }
                final scale = _transformCtrl.value.getMaxScaleOnAxis().clamp(0.15, 3.0);
                final delta = (details.globalPosition - _dragStartGlobal!) / scale;
                final nextPos = Offset(
                  (_dragStartNodePos!.dx + delta.dx).clamp(8.0, _layout.canvasWidth + 240.0),
                  (_dragStartNodePos!.dy + delta.dy).clamp(8.0, _layout.canvasHeight + 240.0),
                );
                setState(() {
                  _livePositions[n.id] = nextPos;
                });
              }
            : null,
        onPanEnd: widget.canDragNodes
            ? (_) {
                final finalPos = _livePositions[n.id];
                setState(() {
                  _draggingNodeId = null;
                  _dragStartGlobal = null;
                  _dragStartNodePos = null;
                });
                if (finalPos != null) {
                  widget.onNodeDragged?.call(n.id, finalPos);
                }
              }
            : null,
        child: widget.densityMode == TopologyDensityMode.compactIcons
            ? _buildCompactIconNode(n, isSelected: isSelected, isPendingLink: isPendingLink)
            : _buildDetailedCardNode(n, isSelected: isSelected, isPendingLink: isPendingLink),
      ),
    );
  }

  Widget _buildCompactIconNode(
    TopologyGraphNode n, {
    required bool isSelected,
    required bool isPendingLink,
  }) {
    final (iconData, typeCol, _) = styleForDeviceKind(n.deviceKind);
    final isOffline = n.status == 'offline' || n.status == 'DOWN';
    final statusCol = isOffline
        ? AppPalette.red600
        : (n.status == 'online' || n.status == 'UP'
            ? AppPalette.green600
            : AppPalette.slate400);
    final ringCol = isPendingLink
        ? AppPalette.amber500
        : (isSelected
            ? (widget.darkTheme ? AppTheme.accentCyan : AppPalette.blue700)
            : (n.riskCount > 0 ? AppPalette.red600 : typeCol));
    final badgeBg = widget.darkTheme ? AppTheme.bgSecondary : Colors.white;
    final labelCol = widget.darkTheme ? AppTheme.textPrimary : AppPalette.slate900;
    final subCol = widget.darkTheme ? AppTheme.textSecondary : AppPalette.slate600;

    return Column(
      mainAxisAlignment: MainAxisAlignment.center,
      children: [
        Stack(
          clipBehavior: Clip.none,
          children: [
            AnimatedContainer(
              duration: const Duration(milliseconds: 120),
              width: 46,
              height: 46,
              decoration: BoxDecoration(
                color: badgeBg,
                borderRadius: BorderRadius.circular(13),
                border: Border.all(
                  color: ringCol,
                  width: (isSelected || isPendingLink) ? 2.6 : 1.8,
                ),
                boxShadow: [
                  BoxShadow(
                    color: ringCol.withValues(alpha: isSelected ? 0.28 : 0.12),
                    blurRadius: isSelected ? 10 : 5,
                    offset: const Offset(0, 2),
                  ),
                ],
              ),
              child: Icon(iconData, size: 23, color: typeCol),
            ),
            // Punto de estado (esquina superior derecha)
            Positioned(
              right: -2,
              top: -2,
              child: Container(
                width: 11,
                height: 11,
                decoration: BoxDecoration(
                  color: statusCol,
                  shape: BoxShape.circle,
                  border: Border.all(color: badgeBg, width: 1.8),
                ),
              ),
            ),
            // Insignia de riesgo SPOF o grupo colapsado
            if (n.isClusterGroup)
              Positioned(
                left: -6,
                top: -5,
                child: Container(
                  padding: const EdgeInsets.symmetric(horizontal: 5, vertical: 1),
                  decoration: BoxDecoration(
                    color: const Color(0xFF0D9488),
                    borderRadius: BorderRadius.circular(8),
                  ),
                  child: Text(
                    '+${n.groupMembers.length}',
                    style: const TextStyle(
                      fontSize: 8.5,
                      fontWeight: FontWeight.w900,
                      color: Colors.white,
                    ),
                  ),
                ),
              )
            else if (n.riskCount > 0)
              Positioned(
                left: -5,
                top: -5,
                child: Container(
                  padding: const EdgeInsets.symmetric(horizontal: 4, vertical: 1),
                  decoration: BoxDecoration(
                    color: AppPalette.red600,
                    borderRadius: BorderRadius.circular(7),
                  ),
                  child: Text(
                    '${n.riskCount}',
                    style: const TextStyle(
                      fontSize: 8.5,
                      fontWeight: FontWeight.w900,
                      color: Colors.white,
                    ),
                  ),
                ),
              ),
            if (n.manuallyPositioned)
              Positioned(
                right: -5,
                bottom: -3,
                child: Icon(
                  Icons.push_pin_rounded,
                  size: 11,
                  color: widget.darkTheme ? AppTheme.warning : AppPalette.amber600,
                ),
              ),
          ],
        ),
        const SizedBox(height: 4),
        Text(
          n.code,
          maxLines: 1,
          overflow: TextOverflow.ellipsis,
          textAlign: TextAlign.center,
          style: TextStyle(
            fontSize: 10.5,
            fontWeight: FontWeight.w800,
            color: labelCol,
          ),
        ),
        Text(
          n.ip.isNotEmpty ? n.ip : n.name,
          maxLines: 1,
          overflow: TextOverflow.ellipsis,
          textAlign: TextAlign.center,
          style: TextStyle(
            fontSize: 9,
            fontFamily: n.ip.isNotEmpty ? 'monospace' : null,
            color: subCol,
          ),
        ),
      ],
    );
  }

  Widget _buildDetailedCardNode(
    TopologyGraphNode n, {
    required bool isSelected,
    required bool isPendingLink,
  }) {
    final (iconData, typeCol, _) = styleForDeviceKind(n.deviceKind);
    final strokeCol = isPendingLink
        ? AppPalette.amber500
        : (isSelected
            ? (widget.darkTheme ? AppTheme.accentCyan : AppPalette.blue700)
            : parseHexColor(n.colorHex, fallback: typeCol));
    final isOffline = n.status == 'offline' || n.status == 'DOWN';
    final dotCol = isOffline
        ? AppPalette.red600
        : (n.status == 'online' || n.status == 'UP'
            ? AppPalette.green600
            : AppPalette.slate400);
    final cardBg = isSelected
        ? (widget.darkTheme ? AppTheme.bgElevated : AppPalette.blue50)
        : (widget.darkTheme ? AppTheme.bgCard : Colors.white);
    final titleCol = widget.darkTheme ? AppTheme.textPrimary : AppPalette.slate900;
    final subCol = widget.darkTheme ? AppTheme.textSecondary : AppPalette.slate600;
    final ipCol = widget.darkTheme ? AppTheme.accentCyan : AppPalette.blue700;

    return AnimatedContainer(
      duration: const Duration(milliseconds: 120),
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 7),
      decoration: BoxDecoration(
        color: cardBg,
        borderRadius: BorderRadius.circular(9),
        border: Border.all(
          color: strokeCol,
          width: (isSelected || isPendingLink) ? 2.5 : 1.7,
        ),
        boxShadow: [
          BoxShadow(
            color: Colors.black.withValues(alpha: isSelected ? 0.14 : 0.05),
            blurRadius: isSelected ? 10 : 5,
            offset: const Offset(0, 2),
          ),
        ],
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        mainAxisAlignment: MainAxisAlignment.spaceBetween,
        children: [
          Row(
            children: [
              Icon(iconData, size: 14, color: typeCol),
              const SizedBox(width: 5),
              Container(
                width: 7.5,
                height: 7.5,
                decoration: BoxDecoration(color: dotCol, shape: BoxShape.circle),
              ),
              const SizedBox(width: 5),
              Expanded(
                child: Text(
                  '[${n.code}] ${n.name}',
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(
                    fontSize: 11,
                    fontWeight: FontWeight.w800,
                    color: titleCol,
                  ),
                ),
              ),
              if (n.manuallyPositioned)
                Padding(
                  padding: const EdgeInsets.only(left: 3),
                  child: Icon(
                    Icons.push_pin_rounded,
                    size: 11,
                    color: widget.darkTheme ? AppTheme.warning : AppPalette.amber600,
                  ),
                ),
              if (n.isOtDevice)
                Container(
                  margin: const EdgeInsets.only(left: 4),
                  padding: const EdgeInsets.symmetric(horizontal: 4, vertical: 1),
                  decoration: BoxDecoration(
                    color: AppPalette.amber50,
                    borderRadius: BorderRadius.circular(4),
                    border: Border.all(color: AppPalette.amber500),
                  ),
                  child: const Text(
                    'OT',
                    style: TextStyle(
                      fontSize: 8.5,
                      fontWeight: FontWeight.w900,
                      color: AppPalette.amber700,
                    ),
                  ),
                ),
              if (widget.driftNodeStatus.containsKey(n.id))
                Container(
                  margin: const EdgeInsets.only(left: 4),
                  padding: const EdgeInsets.symmetric(horizontal: 4, vertical: 1),
                  decoration: BoxDecoration(
                    color: widget.driftNodeStatus[n.id] == 'added'
                        ? AppPalette.green100
                        : AppPalette.amber100,
                    borderRadius: BorderRadius.circular(4),
                  ),
                  child: Text(
                    widget.driftNodeStatus[n.id] == 'added' ? '+NEW' : '~CHG',
                    style: TextStyle(
                      fontSize: 8.5,
                      fontWeight: FontWeight.w900,
                      color: widget.driftNodeStatus[n.id] == 'added'
                          ? AppPalette.green700
                          : AppPalette.amber700,
                    ),
                  ),
                ),
              if (n.riskCount > 0)
                Container(
                  margin: const EdgeInsets.only(left: 4),
                  padding: const EdgeInsets.symmetric(horizontal: 4, vertical: 1),
                  decoration: BoxDecoration(
                    color: AppPalette.red50,
                    borderRadius: BorderRadius.circular(4),
                    border: Border.all(color: AppPalette.red300),
                  ),
                  child: Text(
                    '⚠ ${n.riskCount}',
                    style: const TextStyle(
                      fontSize: 9,
                      fontWeight: FontWeight.w800,
                      color: AppPalette.red700,
                    ),
                  ),
                ),
            ],
          ),
          if (n.ip.isNotEmpty)
            Text(
              n.ip,
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: TextStyle(
                fontFamily: 'monospace',
                fontSize: 10.2,
                fontWeight: FontWeight.w700,
                color: ipCol,
              ),
            ),
          Text(
            n.subtitle,
            maxLines: 1,
            overflow: TextOverflow.ellipsis,
            style: TextStyle(fontSize: 9.8, color: subCol),
          ),
        ],
      ),
    );
  }
}

class _TopologyCanvasPainter extends CustomPainter {
  final List<TopologyGraphZone> zones;
  final List<TopologyGraphNode> nodes;
  final List<TopologyGraphEdge> edges;
  final Map<String, Offset> positions;
  final TopologyDensityMode density;
  final TopologyEdgeColoring edgeColoring;
  final String? selectedNodeId;
  final String? selectedEdgeId;
  final Set<String> highlightedNodeIds;
  final Set<String> highlightedEdgeIds;
  final bool showAllEdgeLabels;
  final bool darkTheme;

  _TopologyCanvasPainter({
    required this.zones,
    required this.nodes,
    required this.edges,
    required this.positions,
    required this.density,
    required this.edgeColoring,
    required this.selectedNodeId,
    required this.selectedEdgeId,
    required this.highlightedNodeIds,
    required this.highlightedEdgeIds,
    required this.showAllEdgeLabels,
    required this.darkTheme,
  });

  @override
  void paint(Canvas canvas, Size size) {
    // 1. Bandas de Zonas
    for (final z in zones) {
      final col = TopologyGraphCanvasState.parseHexColor(z.colorHex);
      final rect = Rect.fromLTWH(z.x, z.y, z.width, z.height);
      final rrect = RRect.fromRectAndRadius(rect, const Radius.circular(10));
      canvas.drawRRect(
        rrect,
        Paint()..color = col.withValues(alpha: darkTheme ? 0.08 : 0.045),
      );
      canvas.drawRRect(
        rrect,
        Paint()
          ..color = col.withValues(alpha: 0.36)
          ..style = PaintingStyle.stroke
          ..strokeWidth = 1.3,
      );

      final tp = TextPainter(
        text: TextSpan(
          text: z.subtitle.isNotEmpty ? '${z.title}  —  ${z.subtitle}' : z.title,
          style: TextStyle(
            fontSize: 11.2,
            fontWeight: FontWeight.w800,
            color: col,
          ),
        ),
        textDirection: TextDirection.ltr,
      )..layout(maxWidth: math.max(100.0, rect.width - 28));
      tp.paint(canvas, Offset(rect.left + 14, rect.top + 11));
    }

    // 2. Aristas con anclaje real y evitación básica de nodos intermedios
    final nodeMap = {for (final n in nodes) n.id: n};
    final rectMap = <String, Rect>{};
    for (final n in nodes) {
      final p = positions[n.id] ?? Offset(n.x, n.y);
      final sz = topologyNodeSize(density, node: n);
      rectMap[n.id] = Rect.fromLTWH(p.dx, p.dy, sz.width, sz.height);
    }
    final obstacleGrid = ObstacleGrid(rectMap);

    final hasNodeSelection = selectedNodeId != null;
    final hasPathTrace = highlightedEdgeIds.isNotEmpty;
    final sortedEdges = List<TopologyGraphEdge>.from(edges)
      ..sort((a, b) {
        final aSel = a.id == selectedEdgeId ||
            highlightedEdgeIds.contains(a.id) ||
            (hasNodeSelection &&
                (a.sourceId == selectedNodeId || a.targetId == selectedNodeId));
        final bSel = b.id == selectedEdgeId ||
            highlightedEdgeIds.contains(b.id) ||
            (hasNodeSelection &&
                (b.sourceId == selectedNodeId || b.targetId == selectedNodeId));
        if (aSel == bSel) return 0;
        return aSel ? 1 : -1;
      });

    for (int eIdx = 0; eIdx < sortedEdges.length; eIdx++) {
      final e = sortedEdges[eIdx];
      final s = nodeMap[e.sourceId];
      final t = nodeMap[e.targetId];
      if (s == null || t == null) continue;
      final sRect = rectMap[s.id]!;
      final dRect = rectMap[t.id]!;

      final sCenter = sRect.center;
      final dCenter = dRect.center;
      final dx = dCenter.dx - sCenter.dx;
      final dy = dCenter.dy - sCenter.dy;

      late Offset p1;
      late Offset p2;
      late Offset c1;
      late Offset c2;

      if (density == TopologyDensityMode.compactIcons) {
        final sIconCenter = Offset(sRect.center.dx, sRect.top + 27.0);
        final dIconCenter = Offset(dRect.center.dx, dRect.top + 27.0);
        final angle = math.atan2(
          dIconCenter.dy - sIconCenter.dy,
          dIconCenter.dx - sIconCenter.dx,
        );
        const r = 24.0;
        p1 = Offset(
          sIconCenter.dx + r * math.cos(angle),
          sIconCenter.dy + r * math.sin(angle),
        );
        p2 = Offset(
          dIconCenter.dx - r * math.cos(angle),
          dIconCenter.dy - r * math.sin(angle),
        );
        final midX = (p1.dx + p2.dx) / 2;
        final midY = (p1.dy + p2.dy) / 2;
        if (dy.abs() >= dx.abs()) {
          c1 = Offset(p1.dx, midY);
          c2 = Offset(p2.dx, midY);
        } else {
          c1 = Offset(midX, p1.dy);
          c2 = Offset(midX, p2.dy);
        }
      } else if (dy.abs() <= 24.0 && dx.abs() > sRect.width + 52) {
        p1 = Offset(sCenter.dx, sRect.top);
        p2 = Offset(dCenter.dx, dRect.top);
        final archY = math.min(sRect.top, dRect.top) - 28.0;
        c1 = Offset(sCenter.dx, archY);
        c2 = Offset(dCenter.dx, archY);
      } else {
        // Selección óptima de lado anti-obstáculos con `ObstacleGrid` + Liang-Barsky (Scanopy)
        final choice = pickBestEdgeHandles(
          sourceId: s.id,
          targetId: t.id,
          sourceRect: sRect,
          targetRect: dRect,
          obstacleGrid: obstacleGrid,
        );
        p1 = choice.sourcePoint;
        p2 = choice.targetPoint;
        final midX = (p1.dx + p2.dx) / 2;
        final midY = (p1.dy + p2.dy) / 2;
        final srcHoriz = choice.sourceSide == TopologyHandleSide.left ||
            choice.sourceSide == TopologyHandleSide.right;
        final dstHoriz = choice.targetSide == TopologyHandleSide.left ||
            choice.targetSide == TopologyHandleSide.right;
        c1 = srcHoriz ? Offset(midX, p1.dy) : Offset(p1.dx, midY);
        c2 = dstHoriz ? Offset(midX, p2.dy) : Offset(p2.dx, midY);
      }

      // Si la curva sigue rozando una tarjeta intermedia, aplicar desvío perpendicular suave
      bool hitsObstacle = false;
      for (final otherId in rectMap.keys) {
        if (otherId == s.id || otherId == t.id) continue;
        final obs = rectMap[otherId]!.deflate(4.0);
        for (int step = 1; step <= 5; step++) {
          final u = step / 6.0;
          final bx = math.pow(1 - u, 3) * p1.dx +
              3 * math.pow(1 - u, 2) * u * c1.dx +
              3 * (1 - u) * u * u * c2.dx +
              math.pow(u, 3) * p2.dx;
          final by = math.pow(1 - u, 3) * p1.dy +
              3 * math.pow(1 - u, 2) * u * c1.dy +
              3 * (1 - u) * u * u * c2.dy +
              math.pow(u, 3) * p2.dy;
          if (obs.contains(Offset(bx, by))) {
            hitsObstacle = true;
            break;
          }
        }
        if (hitsObstacle) break;
      }

      if (hitsObstacle) {
        final segLen = math.max(1.0, (p2 - p1).distance);
        final nx = -(p2.dy - p1.dy) / segLen;
        final ny = (p2.dx - p1.dx) / segLen;
        final sign = (eIdx % 2 == 0) ? 1.0 : -1.0;
        final offsetDist = sign * math.min(110.0, math.max(46.0, segLen * 0.16));
        c1 = Offset(c1.dx + nx * offsetDist, c1.dy + ny * offsetDist);
        c2 = Offset(c2.dx + nx * offsetDist, c2.dy + ny * offsetDist);
      }

      final isEdgeSelected = e.id == selectedEdgeId;
      final isTraced = highlightedEdgeIds.contains(e.id);
      final isNodeRelated = hasNodeSelection &&
          (e.sourceId == selectedNodeId || e.targetId == selectedNodeId);
      final isHighlighted = isEdgeSelected || isNodeRelated || isTraced;

      Color baseCol;
      double strokeW;
      Shader? gradientShader;

      if (edgeColoring == TopologyEdgeColoring.bySpeed) {
        final tier = speedTierOf(e.speedMbps);
        baseCol = speedTierColor(tier, darkTheme: darkTheme);
        strokeW = speedTierStrokeWidth(tier);
        if (hasSpeedMismatch(e)) {
          final cStart = speedTierColor(speedTierOf(e.sourceSpeedMbps), darkTheme: darkTheme);
          final cEnd = speedTierColor(speedTierOf(e.targetSpeedMbps), darkTheme: darkTheme);
          if ((p2 - p1).distance > 2.0) {
            gradientShader = LinearGradient(
              colors: [cStart, cEnd],
            ).createShader(Rect.fromPoints(p1, p2));
          }
        }
      } else if (edgeColoring == TopologyEdgeColoring.byRisk) {
        final hasOffline = (s.status == 'offline' || s.status == 'DOWN') ||
            (t.status == 'offline' || t.status == 'DOWN');
        final hasRisk = s.riskCount > 0 || t.riskCount > 0;
        baseCol = hasOffline
            ? AppPalette.red600
            : (hasRisk ? AppPalette.amber500 : AppPalette.slate400);
        strokeW = (hasOffline || hasRisk) ? 2.6 : 1.3;
      } else {
        baseCol = TopologyGraphCanvasState.parseHexColor(e.colorHex);
        switch (e.style) {
          case 'thin':
            strokeW = 1.25;
            break;
          case 'thick':
            strokeW = 3.1;
            break;
          default:
            strokeW = e.bundleCount >= 2 ? 2.5 : 1.85;
        }
      }

      if (isEdgeSelected) {
        baseCol = AppPalette.amber500;
        gradientShader = null;
      } else if (isTraced) {
        baseCol = darkTheme ? AppTheme.accentCyan : AppPalette.blue700;
        gradientShader = null;
      }

      final alpha = isEdgeSelected || isTraced
          ? 1.0
          : (hasPathTrace
              ? 0.14
              : (hasNodeSelection ? (isNodeRelated ? 0.96 : 0.14) : 0.76));
      final drawCol = baseCol.withValues(alpha: alpha);
      if (isHighlighted) strokeW = math.max(strokeW + 1.0, 3.0);

      final paint = Paint()
        ..color = drawCol
        ..style = PaintingStyle.stroke
        ..strokeWidth = strokeW;
      if (gradientShader != null && alpha > 0.3) {
        paint.shader = gradientShader;
      }

      final path = Path()
        ..moveTo(p1.dx, p1.dy)
        ..cubicTo(c1.dx, c1.dy, c2.dx, c2.dy, p2.dx, p2.dy);

      final isDashed = e.dashed || e.style == 'dotted';
      if (isDashed) {
        for (final metric in path.computeMetrics()) {
          double dist = 0.0;
          while (dist < metric.length) {
            final next = math.min(dist + 6.5, metric.length);
            canvas.drawPath(metric.extractPath(dist, next), paint);
            dist += 11.5;
          }
        }
      } else {
        canvas.drawPath(path, paint);
      }

      // Flecha direccional en p2
      final angle = math.atan2(p2.dy - c2.dy, p2.dx - c2.dx);
      const arrowLen = 7.5;
      final a1 = Offset(
        p2.dx - arrowLen * math.cos(angle - 0.45),
        p2.dy - arrowLen * math.sin(angle - 0.45),
      );
      final a2 = Offset(
        p2.dx - arrowLen * math.cos(angle + 0.45),
        p2.dy - arrowLen * math.sin(angle + 0.45),
      );
      final arrowPath = Path()
        ..moveTo(p2.dx, p2.dy)
        ..lineTo(a1.dx, a1.dy)
        ..lineTo(a2.dx, a2.dy)
        ..close();
      canvas.drawPath(arrowPath, Paint()..color = drawCol);

      final shouldDrawLabel = e.label.isNotEmpty &&
          (showAllEdgeLabels ||
              edges.length <= 16 ||
              isHighlighted ||
              (!hasNodeSelection &&
                  (e.bundleCount >= 2 && e.label.contains('LACP') ||
                      e.label.startsWith('GW '))));

      if (shouldDrawLabel) {
        final mx = 0.125 * p1.dx + 0.375 * c1.dx + 0.375 * c2.dx + 0.125 * p2.dx;
        final my = 0.125 * p1.dy + 0.375 * c1.dy + 0.375 * c2.dy + 0.125 * p2.dy;
        final tp = TextPainter(
          text: TextSpan(
            text: e.label,
            style: TextStyle(
              fontSize: 9.2,
              fontWeight: FontWeight.w700,
              color: darkTheme ? AppTheme.textPrimary : AppPalette.slate800,
            ),
          ),
          textDirection: TextDirection.ltr,
        )..layout();
        final pill = RRect.fromRectAndRadius(
          Rect.fromCenter(
            center: Offset(mx, my),
            width: tp.width + 10,
            height: tp.height + 5,
          ),
          const Radius.circular(4),
        );
        canvas.drawRRect(
          pill,
          Paint()..color = darkTheme ? AppTheme.bgSecondary : Colors.white,
        );
        canvas.drawRRect(
          pill,
          Paint()
            ..color = baseCol.withValues(alpha: 0.78)
            ..style = PaintingStyle.stroke
            ..strokeWidth = isHighlighted ? 1.4 : 1.0,
        );
        tp.paint(canvas, Offset(mx - tp.width / 2, my - tp.height / 2));
      }
    }
  }

  @override
  bool shouldRepaint(covariant _TopologyCanvasPainter oldDelegate) => true;
}
