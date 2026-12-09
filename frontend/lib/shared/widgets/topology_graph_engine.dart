import 'dart:math' as math;
import 'package:flutter/material.dart';

/// Modos de organización automática del grafo de topología (inspirado en twNetMap y Scanopy).
enum TopologyLayoutMode {
  hierarchical,
  force,
  grouped,
  ring,
  staticManual,
}

/// Densidad visual de los nodos en el lienzo.
enum TopologyDensityMode {
  compactIcons,
  detailedCards,
}

/// Modo de coloreado de enlaces (inspirado en Scanopy `edge-speed.ts`).
enum TopologyEdgeColoring {
  byType,
  bySpeed,
  byRisk,
}

/// Lado de anclaje de una arista sobre una tarjeta de nodo.
enum TopologyHandleSide {
  top,
  bottom,
  left,
  right,
}

/// Nodo genérico para el motor de grafos 2D reutilizable entre módulos.
class TopologyGraphNode {
  final String id;
  final String code;
  final String name;
  final String ip;
  final String subtitle;
  final String layerKey;
  final String deviceKind;
  final String rackCode;
  final String subnetLabel;
  final String status;
  final String colorHex;
  final double x;
  final double y;
  final double width;
  final double height;
  final bool manuallyPositioned;
  final bool isClusterGroup;
  final List<Map<String, dynamic>> groupMembers;
  final int riskCount;
  final String containerId;
  final String containerLabel;
  final String containerType;
  final bool isOtDevice;
  final List<Map<String, dynamic>> detectedServices;
  final Map<String, dynamic> raw;

  const TopologyGraphNode({
    required this.id,
    required this.code,
    required this.name,
    this.ip = '',
    this.subtitle = '',
    this.layerKey = 'compute_and_services',
    this.deviceKind = 'unknown',
    this.rackCode = '',
    this.subnetLabel = '',
    this.status = 'online',
    this.colorHex = '#2563EB',
    this.x = 0.0,
    this.y = 0.0,
    this.width = 232.0,
    this.height = 84.0,
    this.manuallyPositioned = false,
    this.isClusterGroup = false,
    this.groupMembers = const [],
    this.riskCount = 0,
    this.containerId = '',
    this.containerLabel = '',
    this.containerType = 'layer',
    this.isOtDevice = false,
    this.detectedServices = const [],
    this.raw = const {},
  });

  TopologyGraphNode copyWith({
    String? layerKey,
    String? deviceKind,
    String? name,
    double? x,
    double? y,
    double? width,
    double? height,
    bool? manuallyPositioned,
    String? containerId,
    String? containerLabel,
    String? containerType,
  }) {
    return TopologyGraphNode(
      id: id,
      code: code,
      name: name ?? this.name,
      ip: ip,
      subtitle: subtitle,
      layerKey: layerKey ?? this.layerKey,
      deviceKind: deviceKind ?? this.deviceKind,
      rackCode: rackCode,
      subnetLabel: subnetLabel,
      status: status,
      colorHex: colorHex,
      x: x ?? this.x,
      y: y ?? this.y,
      width: width ?? this.width,
      height: height ?? this.height,
      manuallyPositioned: manuallyPositioned ?? this.manuallyPositioned,
      isClusterGroup: isClusterGroup,
      groupMembers: groupMembers,
      riskCount: riskCount,
      containerId: containerId ?? this.containerId,
      containerLabel: containerLabel ?? this.containerLabel,
      containerType: containerType ?? this.containerType,
      isOtDevice: isOtDevice,
      detectedServices: detectedServices,
      raw: raw,
    );
  }
}

/// Arista genérica entre dos nodos del grafo.
class TopologyGraphEdge {
  final String id;
  final String sourceId;
  final String targetId;
  final String label;
  final String detail;
  final String edgeKind;
  final String colorHex;
  final bool dashed;
  final int bundleCount;
  final String style; // 'thin' | 'medium' | 'thick' | 'dotted'
  final int? speedMbps;
  final int? sourceSpeedMbps;
  final int? targetSpeedMbps;
  final String sourcePort;
  final String targetPort;
  final String protocol;
  final Map<String, dynamic> raw;

  const TopologyGraphEdge({
    required this.id,
    required this.sourceId,
    required this.targetId,
    this.label = '',
    this.detail = '',
    this.edgeKind = 'logical_confirmed',
    this.colorHex = '#2563EB',
    this.dashed = false,
    this.bundleCount = 1,
    this.style = 'medium',
    this.speedMbps,
    this.sourceSpeedMbps,
    this.targetSpeedMbps,
    this.sourcePort = '',
    this.targetPort = '',
    this.protocol = '',
    this.raw = const {},
  });
}

/// Banda o caja delimitadora de zona en el lienzo 2D.
class TopologyGraphZone {
  final String id;
  final String title;
  final String subtitle;
  final double x;
  final double y;
  final double width;
  final double height;
  final String colorHex;

  const TopologyGraphZone({
    required this.id,
    required this.title,
    this.subtitle = '',
    required this.x,
    required this.y,
    required this.width,
    required this.height,
    this.colorHex = '#2563EB',
  });
}

/// Resultado calculado del algoritmo de layout.
class TopologyLayoutResult {
  final List<TopologyGraphZone> zones;
  final Map<String, Offset> nodePositions;
  final double canvasWidth;
  final double canvasHeight;

  const TopologyLayoutResult({
    required this.zones,
    required this.nodePositions,
    required this.canvasWidth,
    required this.canvasHeight,
  });
}

/// Orden canónico de capas para algoritmos jerárquicos (soporta tanto 5 capas IA como 5 capas Red & Host).
const List<String> kCanonicalLayerOrder = [
  'wan_perimetro',
  'edge_security',
  'core_distribution',
  'network_switching',
  'access_switching',
  'hypervisors_phys',
  'compute_and_services',
  'vms_containers',
  'services_apps',
  'endpoints_and_iot',
  'general',
];

const Map<String, (String title, String subtitle, String hex)> _kLayerMeta = {
  'wan_perimetro': (
    'NIVEL 1 • PERÍMETRO, ROUTERS / GATEWAYS Y SEGMENTOS L3',
    'Enrutamiento principal, cortafuegos y pasarelas VLAN',
    '#DC2626',
  ),
  'edge_security': (
    'CAPA 1 • WAN / FIREWALLS / PERÍMETRO',
    'Pasarelas y seguridad perimetral',
    '#EF4444',
  ),
  'core_distribution': (
    'NIVEL 2 • CONMUTACIÓN CORE / AGREGACIÓN HA',
    'Switches troncales de distribución',
    '#0284C7',
  ),
  'network_switching': (
    'CAPA 2 • SWITCHING CORE / ACCESO & VLANS',
    'Electrónica de conmutación L2',
    '#06B6D4',
  ),
  'access_switching': (
    'NIVEL 3 • CONMUTACIÓN DE ACCESO POR RACK',
    'Switches de acceso y ToR',
    '#2563EB',
  ),
  'hypervisors_phys': (
    'CAPA 3 • SERVIDORES FÍSICOS / HIPERVISORES',
    'Hosts físicos y barebones',
    '#3B82F6',
  ),
  'compute_and_services': (
    'NIVEL 4 • SERVIDORES, VMs, APPS Y DATOS',
    'Cómputo físico/virtual, contenedores y BBDD',
    '#7C3AED',
  ),
  'vms_containers': (
    'CAPA 4 • MÁQUINAS VIRTUALES, DOCKER & VIPS',
    'Cargas virtuales y contenedores',
    '#8B5CF6',
  ),
  'services_apps': (
    'CAPA 5 • SERVICIOS DE APLICACIÓN Y BBDD',
    'Proxies, aplicaciones y motores de datos',
    '#14B8A6',
  ),
  'endpoints_and_iot': (
    'NIVEL 5 • DISPOSITIVOS DE PLANTA Y ENDPOINTS',
    'Equipos finales e IPs activas',
    '#0D9488',
  ),
  'general': (
    'NODOS DE TOPOLOGÍA',
    'Elementos del diagrama',
    '#475569',
  ),
};

int _layerRankOf(String layerKey) {
  final idx = kCanonicalLayerOrder.indexOf(layerKey);
  return idx >= 0 ? idx : kCanonicalLayerOrder.length;
}

/// Devuelve el tamaño lógico en píxeles de un nodo según el modo de densidad activo.
Size topologyNodeSize(
  TopologyDensityMode density, {
  TopologyGraphNode? node,
}) {
  if (density == TopologyDensityMode.compactIcons) {
    return const Size(118.0, 82.0);
  }
  return Size(
    (node?.width ?? 232.0).clamp(160.0, 420.0),
    (node?.height ?? 84.0).clamp(72.0, 260.0),
  );
}

/// Calcula el layout del grafo según [mode] y [density] en Dart puro (sin widgets).
TopologyLayoutResult computeTopologyLayout({
  required List<TopologyGraphNode> nodes,
  required List<TopologyGraphEdge> edges,
  List<TopologyGraphZone> baseZones = const [],
  required TopologyLayoutMode mode,
  required TopologyDensityMode density,
  double spacing = 150.0,
  bool preserveManual = false,
}) {
  if (nodes.isEmpty) {
    return const TopologyLayoutResult(
      zones: [],
      nodePositions: {},
      canvasWidth: 1200.0,
      canvasHeight: 720.0,
    );
  }

  final effSpacing = spacing.clamp(60.0, 300.0);
  final baseSize = topologyNodeSize(density);

  if (mode == TopologyLayoutMode.staticManual) {
    return _computeStaticResult(
      nodes: nodes,
      baseZones: baseZones,
      density: density,
    );
  }

  if (mode == TopologyLayoutMode.force) {
    return _computeForceLayout(
      nodes: nodes,
      edges: edges,
      density: density,
      nodeSize: baseSize,
      spacing: effSpacing,
      preserveManual: preserveManual,
    );
  }

  if (mode == TopologyLayoutMode.grouped) {
    return _computeGroupedLayout(
      nodes: nodes,
      density: density,
      nodeSize: baseSize,
      spacing: effSpacing,
      preserveManual: preserveManual,
    );
  }

  if (mode == TopologyLayoutMode.ring) {
    return _computeRingLayout(
      nodes: nodes,
      edges: edges,
      density: density,
      nodeSize: baseSize,
      spacing: effSpacing,
      preserveManual: preserveManual,
    );
  }

  return _computeHierarchicalLayout(
    nodes: nodes,
    edges: edges,
    baseZones: baseZones,
    density: density,
    nodeSize: baseSize,
    spacing: effSpacing,
    preserveManual: preserveManual,
  );
}

TopologyLayoutResult _computeStaticResult({
  required List<TopologyGraphNode> nodes,
  required List<TopologyGraphZone> baseZones,
  required TopologyDensityMode density,
}) {
  final positions = <String, Offset>{};
  double maxX = 1280.0;
  double maxY = 760.0;
  for (final n in nodes) {
    final sz = topologyNodeSize(density, node: n);
    positions[n.id] = Offset(n.x, n.y);
    if (n.x + sz.width + 64.0 > maxX) maxX = n.x + sz.width + 64.0;
    if (n.y + sz.height + 64.0 > maxY) maxY = n.y + sz.height + 64.0;
  }
  for (final z in baseZones) {
    if (z.x + z.width + 48.0 > maxX) maxX = z.x + z.width + 48.0;
    if (z.y + z.height + 48.0 > maxY) maxY = z.y + z.height + 48.0;
  }
  return TopologyLayoutResult(
    zones: baseZones,
    nodePositions: positions,
    canvasWidth: maxX,
    canvasHeight: maxY,
  );
}

TopologyLayoutResult _computeHierarchicalLayout({
  required List<TopologyGraphNode> nodes,
  required List<TopologyGraphEdge> edges,
  required List<TopologyGraphZone> baseZones,
  required TopologyDensityMode density,
  required Size nodeSize,
  required double spacing,
  required bool preserveManual,
}) {
  final gapX = (spacing * (density == TopologyDensityMode.compactIcons ? 0.28 : 0.22))
      .clamp(16.0, 78.0);
  final gapY = (spacing * 0.24).clamp(22.0, 74.0);
  final layerGap = (spacing * 0.42).clamp(44.0, 108.0);
  const marginX = 36.0;
  final maxCols = density == TopologyDensityMode.compactIcons ? 12 : 9;

  // Adyacencia no dirigida
  final adj = <String, List<String>>{};
  for (final e in edges) {
    if (e.sourceId == e.targetId) continue;
    adj.putIfAbsent(e.sourceId, () => []).add(e.targetId);
    adj.putIfAbsent(e.targetId, () => []).add(e.sourceId);
  }

  // Agrupar nodos por capa en orden canónico
  final byLayer = <String, List<TopologyGraphNode>>{};
  for (final n in nodes) {
    byLayer.putIfAbsent(n.layerKey, () => []).add(n);
  }
  final activeLayers = byLayer.keys.toList()
    ..sort((a, b) => _layerRankOf(a).compareTo(_layerRankOf(b)));

  final layerIndexMap = <String, int>{};
  final orderedLayers = <List<TopologyGraphNode>>[];
  for (int i = 0; i < activeLayers.length; i++) {
    final lkey = activeLayers[i];
    final items = List<TopologyGraphNode>.from(byLayer[lkey]!)
      ..sort((a, b) => '${a.rackCode}_${a.code}'.compareTo('${b.rackCode}_${b.code}'));
    orderedLayers.add(items);
    for (final it in items) {
      layerIndexMap[it.id] = i;
    }
  }

  final posNorm = <String, double>{};
  void refreshNorms() {
    for (final row in orderedLayers) {
      final cnt = math.max(1, row.length);
      for (int i = 0; i < row.length; i++) {
        posNorm[row[i].id] = (i + 0.5) / cnt;
      }
    }
  }

  refreshNorms();

  // 4 pasadas de ordenación por baricentro (top-down y bottom-up)
  for (int pass = 0; pass < 2; pass++) {
    for (int lIdx = 1; lIdx < orderedLayers.length; lIdx++) {
      orderedLayers[lIdx].sort((a, b) {
        final aNbrs = (adj[a.id] ?? const <String>[])
            .where((nb) => (layerIndexMap[nb] ?? -1) < lIdx && posNorm.containsKey(nb))
            .map((nb) => posNorm[nb]!)
            .toList();
        final bNbrs = (adj[b.id] ?? const <String>[])
            .where((nb) => (layerIndexMap[nb] ?? -1) < lIdx && posNorm.containsKey(nb))
            .map((nb) => posNorm[nb]!)
            .toList();
        final aVal = aNbrs.isEmpty
            ? (posNorm[a.id] ?? 0.5)
            : aNbrs.reduce((x, y) => x + y) / aNbrs.length;
        final bVal = bNbrs.isEmpty
            ? (posNorm[b.id] ?? 0.5)
            : bNbrs.reduce((x, y) => x + y) / bNbrs.length;
        final cmp = aVal.compareTo(bVal);
        if (cmp != 0) return cmp;
        return '${a.rackCode}_${a.code}'.compareTo('${b.rackCode}_${b.code}');
      });
      refreshNorms();
    }

    for (int lIdx = orderedLayers.length - 2; lIdx >= 0; lIdx--) {
      orderedLayers[lIdx].sort((a, b) {
        final aNbrs = (adj[a.id] ?? const <String>[])
            .where((nb) => (layerIndexMap[nb] ?? -1) > lIdx && posNorm.containsKey(nb))
            .map((nb) => posNorm[nb]!)
            .toList();
        final bNbrs = (adj[b.id] ?? const <String>[])
            .where((nb) => (layerIndexMap[nb] ?? -1) > lIdx && posNorm.containsKey(nb))
            .map((nb) => posNorm[nb]!)
            .toList();
        final aVal = aNbrs.isEmpty
            ? (posNorm[a.id] ?? 0.5)
            : aNbrs.reduce((x, y) => x + y) / aNbrs.length;
        final bVal = bNbrs.isEmpty
            ? (posNorm[b.id] ?? 0.5)
            : bNbrs.reduce((x, y) => x + y) / bNbrs.length;
        final cmp = aVal.compareTo(bVal);
        if (cmp != 0) return cmp;
        return '${a.rackCode}_${a.code}'.compareTo('${b.rackCode}_${b.code}');
      });
      refreshNorms();
    }
  }

  int maxRowCount = 1;
  for (final l in orderedLayers) {
    final c = math.min(l.length, maxCols);
    if (c > maxRowCount) maxRowCount = c;
  }

  final canvasW = math.max(
    1400.0,
    marginX * 2 + maxRowCount * nodeSize.width + math.max(0, maxRowCount - 1) * gapX + 56.0,
  );
  final zoneW = canvasW - marginX * 2;

  final positions = <String, Offset>{};
  final zonesOut = <TopologyGraphZone>[];
  final rowBuckets = <List<List<TopologyGraphNode>>>[];
  double cursorY = 28.0;

  final baseZoneMap = {for (final z in baseZones) z.id: z};

  for (int lIdx = 0; lIdx < activeLayers.length; lIdx++) {
    final lkey = activeLayers[lIdx];
    final items = orderedLayers[lIdx];
    final rowsCount = math.max(1, (items.length + maxCols - 1) ~/ maxCols);
    final zoneH = 54.0 + rowsCount * nodeSize.height + math.max(0, rowsCount - 1) * gapY + 24.0;

    final bz = baseZoneMap[lkey];
    final meta = _kLayerMeta[lkey];
    zonesOut.add(
      TopologyGraphZone(
        id: lkey,
        title: bz?.title ?? meta?.$1 ?? lkey.toUpperCase(),
        subtitle: bz?.subtitle ?? '${meta?.$2 ?? 'Capa'} (${items.length} nodos)',
        x: marginX,
        y: cursorY,
        width: zoneW,
        height: zoneH,
        colorHex: bz?.colorHex ?? meta?.$3 ?? '#2563EB',
      ),
    );

    final lRows = <List<TopologyGraphNode>>[];
    for (int rIdx = 0; rIdx < rowsCount; rIdx++) {
      final end = math.min(items.length, (rIdx + 1) * maxCols);
      final rowItems = items.sublist(rIdx * maxCols, end);
      lRows.add(rowItems);
      final rowW = rowItems.length * nodeSize.width + math.max(0, rowItems.length - 1) * gapX;
      final startX = marginX + (zoneW - rowW) / 2.0;
      final ny = cursorY + 48.0 + rIdx * (nodeSize.height + gapY);
      for (int cIdx = 0; cIdx < rowItems.length; cIdx++) {
        final item = rowItems[cIdx];
        if (preserveManual && item.manuallyPositioned) {
          positions[item.id] = Offset(item.x, item.y);
        } else {
          final nx = startX + cIdx * (nodeSize.width + gapX);
          positions[item.id] = Offset(nx, ny);
        }
      }
    }
    rowBuckets.add(lRows);
    cursorY += zoneH + layerGap;
  }

  // Centrado de padres sobre hijos conectados (parent_centralization)
  final minXBound = marginX + 12.0;
  final maxXBound = marginX + zoneW - nodeSize.width - 12.0;
  final step = nodeSize.width + gapX;

  for (int ref = 0; ref < 2; ref++) {
    for (int lIdx = activeLayers.length - 2; lIdx >= 0; lIdx--) {
      for (final rowItems in rowBuckets[lIdx]) {
        if (rowItems.isEmpty) continue;
        final desiredX = <double>[];
        for (final item in rowItems) {
          if (preserveManual && item.manuallyPositioned) {
            desiredX.add(positions[item.id]!.dx);
            continue;
          }
          final childXs = (adj[item.id] ?? const <String>[])
              .where((nb) => (layerIndexMap[nb] ?? -1) > lIdx && positions.containsKey(nb))
              .map((nb) => positions[nb]!.dx)
              .toList();
          final tx = childXs.isEmpty
              ? positions[item.id]!.dx
              : (childXs.reduce((a, b) => a + b) / childXs.length);
          desiredX.add(tx.clamp(minXBound, maxXBound).toDouble());
        }

        // Barrido anti-colisión izquierda -> derecha y luego derecha -> izquierda
        for (int i = 1; i < desiredX.length; i++) {
          if (preserveManual && rowItems[i].manuallyPositioned) continue;
          if (desiredX[i] < desiredX[i - 1] + step) {
            desiredX[i] = desiredX[i - 1] + step;
          }
        }
        if (desiredX.last > maxXBound &&
            !(preserveManual && rowItems.last.manuallyPositioned)) {
          desiredX[desiredX.length - 1] = maxXBound;
          for (int i = desiredX.length - 2; i >= 0; i--) {
            if (preserveManual && rowItems[i].manuallyPositioned) continue;
            if (desiredX[i] > desiredX[i + 1] - step) {
              desiredX[i] = desiredX[i + 1] - step;
            }
          }
        }
        for (int i = 0; i < rowItems.length; i++) {
          if (preserveManual && rowItems[i].manuallyPositioned) continue;
          final cur = positions[rowItems[i].id]!;
          positions[rowItems[i].id] = Offset(
            desiredX[i].clamp(minXBound, maxXBound).toDouble(),
            cur.dy,
          );
        }
      }
    }
  }

  double maxCanvasX = canvasW;
  double maxCanvasY = math.max(760.0, cursorY + 24.0);
  for (final n in nodes) {
    final p = positions[n.id];
    if (p == null) continue;
    if (p.dx + nodeSize.width + 48.0 > maxCanvasX) {
      maxCanvasX = p.dx + nodeSize.width + 48.0;
    }
    if (p.dy + nodeSize.height + 48.0 > maxCanvasY) {
      maxCanvasY = p.dy + nodeSize.height + 48.0;
    }
  }

  return TopologyLayoutResult(
    zones: zonesOut,
    nodePositions: positions,
    canvasWidth: maxCanvasX,
    canvasHeight: maxCanvasY,
  );
}

TopologyLayoutResult _computeGroupedLayout({
  required List<TopologyGraphNode> nodes,
  required TopologyDensityMode density,
  required Size nodeSize,
  required double spacing,
  required bool preserveManual,
}) {
  final gapX = (spacing * 0.22).clamp(16.0, 62.0);
  final gapY = (spacing * 0.22).clamp(20.0, 62.0);
  const marginX = 32.0;

  final topNodes = <TopologyGraphNode>[];
  final groups = <String, List<TopologyGraphNode>>{};
  final groupMeta = <String, (String title, String sub, String hex)>{};

  for (final n in nodes) {
    if (n.layerKey == 'wan_perimetro' ||
        n.layerKey == 'core_distribution' ||
        n.layerKey == 'edge_security') {
      topNodes.add(n);
      continue;
    }
    if (n.rackCode.trim().isNotEmpty) {
      final gk = 'RACK_${n.rackCode.trim()}';
      groupMeta[gk] = ('BASTIDOR RACK ${n.rackCode.trim()}', 'Equipos físicos y cargas', '#2563EB');
      groups.putIfAbsent(gk, () => []).add(n);
    } else if (n.subnetLabel.trim().isNotEmpty) {
      final gk = 'NET_${n.subnetLabel.trim()}';
      groupMeta[gk] = ('SUBRED ${n.subnetLabel.trim()}', 'Segmento IPAM', '#0D9488');
      groups.putIfAbsent(gk, () => []).add(n);
    } else {
      const gk = 'LOGICAL_OTHER';
      groupMeta[gk] = ('SERVICIOS Y NODOS LÓGICOS', 'Activos sin bastidor asignado', '#7C3AED');
      groups.putIfAbsent(gk, () => []).add(n);
    }
  }

  final groupKeys = groups.keys.toList()..sort();
  final colsPerGroup = density == TopologyDensityMode.compactIcons ? 3 : 2;
  final groupColCount = math.min(3, math.max(1, groupKeys.length));
  final groupW = 24.0 + colsPerGroup * nodeSize.width + (colsPerGroup - 1) * gapX + 24.0;
  final groupGapX = (spacing * 0.26).clamp(26.0, 74.0);
  final totalGroupsW =
      groupColCount * groupW + math.max(0, groupColCount - 1) * groupGapX;

  final topCols = math.max(1, math.min(8, topNodes.length));
  final topNeededW = topCols * nodeSize.width + math.max(0, topCols - 1) * gapX + 48.0;
  final canvasW = math.max(1400.0, marginX * 2 + math.max(totalGroupsW, topNeededW));
  final zoneW = canvasW - marginX * 2;

  final zonesOut = <TopologyGraphZone>[];
  final positions = <String, Offset>{};
  double cursorY = 26.0;

  if (topNodes.isNotEmpty) {
    final topRows = math.max(1, (topNodes.length + topCols - 1) ~/ topCols);
    final topH = 54.0 + topRows * nodeSize.height + math.max(0, topRows - 1) * gapY + 24.0;
    zonesOut.add(
      TopologyGraphZone(
        id: 'top_backbone',
        title: 'TRONCAL PERÍMETRO, GATEWAYS Y CORE SWITCHING',
        subtitle: 'Infraestructura central (${topNodes.length} nodos)',
        x: marginX,
        y: cursorY,
        width: zoneW,
        height: topH,
        colorHex: '#DC2626',
      ),
    );
    for (int i = 0; i < topNodes.length; i++) {
      final n = topNodes[i];
      if (preserveManual && n.manuallyPositioned) {
        positions[n.id] = Offset(n.x, n.y);
        continue;
      }
      final r = i ~/ topCols;
      final c = i % topCols;
      final cnt = math.min(topCols, topNodes.length - r * topCols);
      final rowW = cnt * nodeSize.width + math.max(0, cnt - 1) * gapX;
      final sx = marginX + (zoneW - rowW) / 2.0;
      positions[n.id] = Offset(
        sx + c * (nodeSize.width + gapX),
        cursorY + 48.0 + r * (nodeSize.height + gapY),
      );
    }
    cursorY += topH + 42.0;
  }

  for (int rowStart = 0; rowStart < groupKeys.length; rowStart += groupColCount) {
    final rowKeys = groupKeys.sublist(
      rowStart,
      math.min(groupKeys.length, rowStart + groupColCount),
    );
    int maxGroupRows = 1;
    for (final gk in rowKeys) {
      final rc = math.max(1, (groups[gk]!.length + colsPerGroup - 1) ~/ colsPerGroup);
      if (rc > maxGroupRows) maxGroupRows = rc;
    }
    final bandH =
        54.0 + maxGroupRows * nodeSize.height + math.max(0, maxGroupRows - 1) * gapY + 24.0;
    final bandTotalW =
        rowKeys.length * groupW + math.max(0, rowKeys.length - 1) * groupGapX;
    final bandStartX = marginX + (zoneW - bandTotalW) / 2.0;

    for (int gCol = 0; gCol < rowKeys.length; gCol++) {
      final gk = rowKeys[gCol];
      final gx = bandStartX + gCol * (groupW + groupGapX);
      final meta = groupMeta[gk]!;
      final gItems = groups[gk]!;
      zonesOut.add(
        TopologyGraphZone(
          id: gk,
          title: meta.$1,
          subtitle: '${meta.$2} (${gItems.length} nodos)',
          x: gx,
          y: cursorY,
          width: groupW,
          height: bandH,
          colorHex: meta.$3,
        ),
      );
      for (int i = 0; i < gItems.length; i++) {
        final n = gItems[i];
        if (preserveManual && n.manuallyPositioned) {
          positions[n.id] = Offset(n.x, n.y);
          continue;
        }
        final r = i ~/ colsPerGroup;
        final c = i % colsPerGroup;
        positions[n.id] = Offset(
          gx + 20.0 + c * (nodeSize.width + gapX),
          cursorY + 48.0 + r * (nodeSize.height + gapY),
        );
      }
    }
    cursorY += bandH + 34.0;
  }

  return TopologyLayoutResult(
    zones: zonesOut,
    nodePositions: positions,
    canvasWidth: canvasW,
    canvasHeight: math.max(780.0, cursorY + 24.0),
  );
}

TopologyLayoutResult _computeForceLayout({
  required List<TopologyGraphNode> nodes,
  required List<TopologyGraphEdge> edges,
  required TopologyDensityMode density,
  required Size nodeSize,
  required double spacing,
  required bool preserveManual,
}) {
  final nCnt = nodes.length;
  final canvasW = math.max(
    1440.0,
    math.sqrt(nCnt) * (nodeSize.width + math.max(60.0, spacing * 0.72)),
  );
  final canvasH = math.max(
    900.0,
    math.sqrt(nCnt) * (nodeSize.height + math.max(76.0, spacing * 0.80)),
  );
  final rng = math.Random(42);

  final px = <String, double>{};
  final py = <String, double>{};
  final locked = <String, bool>{};

  for (final n in nodes) {
    final isLocked = preserveManual && n.manuallyPositioned;
    locked[n.id] = isLocked;
    if (isLocked) {
      px[n.id] = n.x + nodeSize.width / 2.0;
      py[n.id] = n.y + nodeSize.height / 2.0;
    } else {
      final rankFrac = (_layerRankOf(n.layerKey) + 0.8) / (kCanonicalLayerOrder.length + 0.6);
      px[n.id] = canvasW * (0.15 + 0.70 * rng.nextDouble());
      py[n.id] = canvasH * (rankFrac.clamp(0.10, 0.90) + (rng.nextDouble() - 0.5) * 0.12);
    }
  }

  final kIdeal = math.max(
    density == TopologyDensityMode.compactIcons ? 135.0 : 175.0,
    math.sqrt((canvasW * canvasH) / math.max(1, nCnt)) * (spacing / 150.0),
  );

  for (int iter = 0; iter < 150; iter++) {
    final dxMap = <String, double>{for (final n in nodes) n.id: 0.0};
    final dyMap = <String, double>{for (final n in nodes) n.id: 0.0};
    final temp = canvasW * 0.085 * (1.0 - iter / 155.0);

    // Repulsión entre pares
    for (int i = 0; i < nCnt; i++) {
      final u = nodes[i].id;
      for (int j = i + 1; j < nCnt; j++) {
        final v = nodes[j].id;
        final dx = px[u]! - px[v]!;
        final dy = py[u]! - py[v]!;
        final dist = math.max(0.01, math.sqrt(dx * dx + dy * dy));
        final force = (kIdeal * kIdeal) / dist;
        final rx = (dx / dist) * force;
        final ry = (dy / dist) * force;
        dxMap[u] = dxMap[u]! + rx;
        dyMap[u] = dyMap[u]! + ry;
        dxMap[v] = dxMap[v]! - rx;
        dyMap[v] = dyMap[v]! - ry;
      }
    }

    // Atracción sobre aristas
    for (final e in edges) {
      final u = e.sourceId;
      final v = e.targetId;
      if (!px.containsKey(u) || !px.containsKey(v) || u == v) continue;
      final dx = px[u]! - px[v]!;
      final dy = py[u]! - py[v]!;
      final dist = math.max(0.01, math.sqrt(dx * dx + dy * dy));
      final force = (dist * dist) / kIdeal;
      final ax = (dx / dist) * force;
      final ay = (dy / dist) * force;
      dxMap[u] = dxMap[u]! - ax;
      dyMap[u] = dyMap[u]! - ay;
      dxMap[v] = dxMap[v]! + ax;
      dyMap[v] = dyMap[v]! + ay;
    }

    // Gravedad suave hacia centro X y banda natural Y
    for (final n in nodes) {
      if (locked[n.id] == true) continue;
      final rankFrac = (_layerRankOf(n.layerKey) + 0.8) / (kCanonicalLayerOrder.length + 0.6);
      dxMap[n.id] = dxMap[n.id]! + (canvasW * 0.5 - px[n.id]!) * 0.03;
      dyMap[n.id] = dyMap[n.id]! + (canvasH * rankFrac - py[n.id]!) * 0.045;

      final dlen = math.max(0.01, math.sqrt(dxMap[n.id]! * dxMap[n.id]! + dyMap[n.id]! * dyMap[n.id]!));
      final step = math.min(dlen, temp);
      px[n.id] = (px[n.id]! + (dxMap[n.id]! / dlen) * step)
          .clamp(nodeSize.width * 0.6, canvasW - nodeSize.width * 0.6)
          .toDouble();
      py[n.id] = (py[n.id]! + (dyMap[n.id]! / dlen) * step)
          .clamp(nodeSize.height * 0.8, canvasH - nodeSize.height * 0.8)
          .toDouble();
    }
  }

  // Resolución final de solapamiento de cajas (avoidOverlap)
  final minDx = nodeSize.width + (spacing * 0.14).clamp(16.0, 48.0);
  final minDy = nodeSize.height + (spacing * 0.14).clamp(16.0, 48.0);
  for (int sep = 0; sep < 28; sep++) {
    bool moved = false;
    for (int i = 0; i < nCnt; i++) {
      final u = nodes[i].id;
      for (int j = i + 1; j < nCnt; j++) {
        final v = nodes[j].id;
        final dx = px[v]! - px[u]!;
        final dy = py[v]! - py[u]!;
        final ox = minDx - dx.abs();
        final oy = minDy - dy.abs();
        if (ox > 0 && oy > 0) {
          moved = true;
          final uLocked = locked[u] == true;
          final vLocked = locked[v] == true;
          if (uLocked && vLocked) continue;
          if (ox < oy) {
            final dir = dx >= 0 ? 1.0 : -1.0;
            if (uLocked) {
              px[v] = px[v]! + ox * dir;
            } else if (vLocked) {
              px[u] = px[u]! - ox * dir;
            } else {
              px[u] = px[u]! - (ox / 2.0) * dir;
              px[v] = px[v]! + (ox / 2.0) * dir;
            }
          } else {
            final dir = dy >= 0 ? 1.0 : -1.0;
            if (uLocked) {
              py[v] = py[v]! + oy * dir;
            } else if (vLocked) {
              py[u] = py[u]! - oy * dir;
            } else {
              py[u] = py[u]! - (oy / 2.0) * dir;
              py[v] = py[v]! + (oy / 2.0) * dir;
            }
          }
        }
      }
    }
    if (!moved) break;
  }

  double minLeft = double.infinity;
  double minTop = double.infinity;
  for (final n in nodes) {
    final l = px[n.id]! - nodeSize.width / 2.0;
    final t = py[n.id]! - nodeSize.height / 2.0;
    if (l < minLeft) minLeft = l;
    if (t < minTop) minTop = t;
  }
  final shiftX = minLeft < 44.0 ? (44.0 - minLeft) : 0.0;
  final shiftY = minTop < 64.0 ? (64.0 - minTop) : 0.0;

  final positions = <String, Offset>{};
  double maxRight = 1400.0;
  double maxBottom = 780.0;
  for (final n in nodes) {
    final left = px[n.id]! - nodeSize.width / 2.0 + shiftX;
    final top = py[n.id]! - nodeSize.height / 2.0 + shiftY;
    positions[n.id] = Offset(left, top);
    if (left + nodeSize.width + 48.0 > maxRight) {
      maxRight = left + nodeSize.width + 48.0;
    }
    if (top + nodeSize.height + 48.0 > maxBottom) {
      maxBottom = top + nodeSize.height + 48.0;
    }
  }

  return TopologyLayoutResult(
    zones: [
      TopologyGraphZone(
        id: 'force_cluster_zone',
        title: 'TOPOLOGÍA FORCE-DIRECTED (AGRUPACIÓN POR ENLACES)',
        subtitle: '${nodes.length} nodos organizados por conectividad',
        x: 24.0,
        y: 20.0,
        width: maxRight - 48.0,
        height: maxBottom - 40.0,
        colorHex: '#6366F1',
      ),
    ],
    nodePositions: positions,
    canvasWidth: maxRight,
    canvasHeight: maxBottom,
  );
}

/// Calcula la matriz `InteractiveViewer` para encajar y centrar todo el grafo en [viewportSize].
Matrix4 computeFitToScreenMatrix({
  required Size viewportSize,
  required List<TopologyGraphNode> nodes,
  required Map<String, Offset> positions,
  required Size Function(TopologyGraphNode) nodeSizeOf,
  double padding = 56.0,
  double minScale = 0.15,
  double maxScale = 1.6,
}) {
  if (nodes.isEmpty ||
      viewportSize.width <= 0 ||
      viewportSize.height <= 0) {
    return Matrix4.identity();
  }

  double minX = double.infinity;
  double minY = double.infinity;
  double maxX = double.negativeInfinity;
  double maxY = double.negativeInfinity;

  for (final n in nodes) {
    final pos = positions[n.id] ?? Offset(n.x, n.y);
    final sz = nodeSizeOf(n);
    if (pos.dx < minX) minX = pos.dx;
    if (pos.dy < minY) minY = pos.dy;
    if (pos.dx + sz.width > maxX) maxX = pos.dx + sz.width;
    if (pos.dy + sz.height > maxY) maxY = pos.dy + sz.height;
  }

  if (!minX.isFinite || !minY.isFinite || !maxX.isFinite || !maxY.isFinite) {
    return Matrix4.identity();
  }

  final contentW = math.max(120.0, maxX - minX);
  final contentH = math.max(120.0, maxY - minY);
  final availW = math.max(80.0, viewportSize.width - padding * 2);
  final availH = math.max(80.0, viewportSize.height - padding * 2);

  final scale = math.min(availW / contentW, availH / contentH).clamp(minScale, maxScale);
  final cx = (minX + maxX) / 2.0;
  final cy = (minY + maxY) / 2.0;
  final tx = viewportSize.width / 2.0 - cx * scale;
  final ty = viewportSize.height / 2.0 - cy * scale;

  final m = Matrix4.diagonal3Values(scale, scale, 1.0);
  m.setTranslationRaw(tx, ty, 0.0);
  return m;
}

// ==============================================================================
// MOTOR v4 INSPIRADO EN SCANOPY:
//   - Colapso C4 por Contenedor y Elevación de Aristas
//   - Selección de Lados anti-obstáculos (`ObstacleGrid` + Liang-Barsky)
//   - Detección y Layout de Anillos L2 (Tarjan)
//   - Bandas de Velocidad L2, Mismatch y Path Tracing
//   - Etiquetas en Espacio de Pantalla para Zoom Semántico (LOD)
// ==============================================================================

const double kDetailZoomThreshold = 0.45;
const int kCullingThresholdNodes = 150;

/// Resultado del colapso progresivo por contenedor (C4 Context Zoom).
class CollapsedGraphView {
  final List<TopologyGraphNode> nodes;
  final List<TopologyGraphEdge> edges;
  final Set<String> activeCollapsedContainerIds;

  const CollapsedGraphView({
    required this.nodes,
    required this.edges,
    required this.activeCollapsedContainerIds,
  });
}

/// Aplica colapso por niveles (`collapseLevel` 1..4) y/o por `collapsedContainerIds` explícitos,
/// elevando y agregando aristas entre contenedores colapsados.
CollapsedGraphView applyContainerCollapse({
  required List<TopologyGraphNode> nodes,
  required List<TopologyGraphEdge> edges,
  Set<String> collapsedContainerIds = const {},
  int collapseLevel = 3,
}) {
  if (nodes.isEmpty) {
    return const CollapsedGraphView(
      nodes: [],
      edges: [],
      activeCollapsedContainerIds: {},
    );
  }

  final byContainer = <String, List<TopologyGraphNode>>{};
  for (final n in nodes) {
    final cid = n.containerId.trim();
    if (cid.isNotEmpty) {
      byContainer.putIfAbsent(cid, () => []).add(n);
    }
  }

  final activeCollapsed = Set<String>.from(collapsedContainerIds);
  if (collapseLevel <= 1) {
    for (final entry in byContainer.entries) {
      if (entry.value.length >= 2) activeCollapsed.add(entry.key);
    }
  } else if (collapseLevel == 2) {
    for (final entry in byContainer.entries) {
      final ctype = entry.value.first.containerType;
      if (entry.value.length >= 2 &&
          (ctype == 'rack' || ctype == 'subnet' || ctype == 'hypervisor' || ctype == 'stack')) {
        activeCollapsed.add(entry.key);
      }
    }
  }

  final nodeRemap = <String, String>{};
  final outNodes = <TopologyGraphNode>[];
  final builtContainers = <String>{};

  for (final n in nodes) {
    final cid = n.containerId.trim();
    if (cid.isNotEmpty && activeCollapsed.contains(cid) && (byContainer[cid]?.length ?? 0) >= 2) {
      final synId = 'COLLAPSED::$cid';
      nodeRemap[n.id] = synId;
      if (builtContainers.add(cid)) {
        final members = byContainer[cid]!;
        final offlineCount = members.where((m) => m.status == 'offline' || m.status == 'DOWN').length;
        final totalRisks = members.fold<int>(0, (acc, m) => acc + m.riskCount);
        final avgX = members.fold<double>(0.0, (acc, m) => acc + m.x) / members.length;
        final avgY = members.fold<double>(0.0, (acc, m) => acc + m.y) / members.length;
        outNodes.add(
          TopologyGraphNode(
            id: synId,
            code: cid.replaceFirst(RegExp(r'^(RACK_|SUB_|HV_|STACK_)'), ''),
            name: n.containerLabel.isNotEmpty ? n.containerLabel : cid,
            subtitle: '${members.length} nodos colapsados · ${offlineCount > 0 ? "$offlineCount caídos" : "operativo"}',
            layerKey: members.first.layerKey,
            deviceKind: 'endpoint_group',
            rackCode: members.first.rackCode,
            subnetLabel: members.first.subnetLabel,
            status: offlineCount > 0 ? 'warning' : 'online',
            colorHex: members.first.colorHex,
            x: avgX,
            y: avgY,
            width: 232.0,
            height: 84.0,
            isClusterGroup: true,
            groupMembers: members
                .map((m) => {'code': m.code, 'name': m.name, 'ip': m.ip, 'status': m.status})
                .toList(),
            riskCount: totalRisks,
            containerId: cid,
            containerLabel: n.containerLabel,
            containerType: n.containerType,
          ),
        );
      }
    } else {
      nodeRemap[n.id] = n.id;
      outNodes.add(n);
    }
  }

  final validIds = outNodes.map((n) => n.id).toSet();
  final bundled = <String, List<TopologyGraphEdge>>{};
  for (final e in edges) {
    final s = nodeRemap[e.sourceId] ?? e.sourceId;
    final t = nodeRemap[e.targetId] ?? e.targetId;
    if (s == t || !validIds.contains(s) || !validIds.contains(t)) continue;
    final p = (s.compareTo(t) <= 0) ? '$s::$t::${e.edgeKind}' : '$t::$s::${e.edgeKind}';
    bundled.putIfAbsent(p, () => []).add(e);
  }

  final outEdges = <TopologyGraphEdge>[];
  int bIdx = 0;
  for (final entry in bundled.entries) {
    final list = entry.value;
    final first = list.first;
    final s = nodeRemap[first.sourceId] ?? first.sourceId;
    final t = nodeRemap[first.targetId] ?? first.targetId;
    if (list.length == 1) {
      outEdges.add(
        TopologyGraphEdge(
          id: first.id,
          sourceId: s,
          targetId: t,
          label: first.label,
          detail: first.detail,
          edgeKind: first.edgeKind,
          colorHex: first.colorHex,
          dashed: first.dashed,
          bundleCount: first.bundleCount,
          style: first.style,
          speedMbps: first.speedMbps,
          sourceSpeedMbps: first.sourceSpeedMbps,
          targetSpeedMbps: first.targetSpeedMbps,
          sourcePort: first.sourcePort,
          targetPort: first.targetPort,
          protocol: first.protocol,
          raw: first.raw,
        ),
      );
    } else {
      bIdx++;
      int totalCount = 0;
      int? maxSpeed;
      for (final item in list) {
        totalCount += item.bundleCount;
        if (item.speedMbps != null) {
          maxSpeed = maxSpeed == null ? item.speedMbps : math.max(maxSpeed, item.speedMbps!);
        }
      }
      outEdges.add(
        TopologyGraphEdge(
          id: 'BND_$bIdx',
          sourceId: s,
          targetId: t,
          label: '$totalCount× Enlaces',
          detail: list.map((x) => x.label).where((l) => l.isNotEmpty).take(3).join(' | '),
          edgeKind: first.edgeKind,
          colorHex: first.colorHex,
          dashed: list.every((x) => x.dashed),
          bundleCount: totalCount,
          style: 'thick',
          speedMbps: maxSpeed,
          protocol: first.protocol,
        ),
      );
    }
  }

  return CollapsedGraphView(
    nodes: outNodes,
    edges: outEdges,
    activeCollapsedContainerIds: activeCollapsed,
  );
}

/// Intersección exacta segmento vs AABB mediante recorte Liang-Barsky.
bool segmentIntersectsRect(Offset p1, Offset p2, Rect rect) {
  final dx = p2.dx - p1.dx;
  final dy = p2.dy - p1.dy;
  double tMin = 0.0;
  double tMax = 1.0;

  bool clip(double p, double q) {
    if (p == 0.0) return q >= 0.0;
    final t = q / p;
    if (p < 0.0) {
      if (t > tMax) return false;
      if (t > tMin) tMin = t;
    } else {
      if (t < tMin) return false;
      if (t < tMax) tMax = t;
    }
    return true;
  }

  if (!clip(-dx, p1.dx - rect.left)) return false;
  if (!clip(dx, rect.right - p1.dx)) return false;
  if (!clip(-dy, p1.dy - rect.top)) return false;
  if (!clip(dy, rect.bottom - p1.dy)) return false;
  return tMin <= tMax;
}

/// Rejilla espacial uniforme para contar colisiones de aristas contra tarjetas O(cercanas).
class ObstacleGrid {
  final Map<String, Rect> rectById;
  final double cellSize;
  final Map<int, List<String>> _cells = {};

  ObstacleGrid(this.rectById, {double? cellSize})
      : cellSize = cellSize ?? _inferCellSize(rectById.values) {
    for (final entry in rectById.entries) {
      final r = entry.value.deflate(2.0);
      final cx0 = (r.left / this.cellSize).floor();
      final cx1 = (r.right / this.cellSize).floor();
      final cy0 = (r.top / this.cellSize).floor();
      final cy1 = (r.bottom / this.cellSize).floor();
      for (int cx = cx0; cx <= cx1; cx++) {
        for (int cy = cy0; cy <= cy1; cy++) {
          _cells.putIfAbsent(_key(cx, cy), () => []).add(entry.key);
        }
      }
    }
  }

  static double _inferCellSize(Iterable<Rect> rects) {
    if (rects.isEmpty) return 220.0;
    double sum = 0.0;
    for (final r in rects) {
      sum += math.max(r.width, r.height);
    }
    return math.max(96.0, sum / rects.length);
  }

  static int _key(int cx, int cy) => cx * 131071 + cy;

  int countSegmentCrossings(
    Offset p1,
    Offset p2, {
    Set<String> excludeIds = const {},
  }) {
    final minX = math.min(p1.dx, p2.dx);
    final maxX = math.max(p1.dx, p2.dx);
    final minY = math.min(p1.dy, p2.dy);
    final maxY = math.max(p1.dy, p2.dy);
    final cx0 = (minX / cellSize).floor();
    final cx1 = (maxX / cellSize).floor();
    final cy0 = (minY / cellSize).floor();
    final cy1 = (maxY / cellSize).floor();
    final visited = <String>{};
    int hits = 0;

    for (int cx = cx0; cx <= cx1; cx++) {
      for (int cy = cy0; cy <= cy1; cy++) {
        final bucket = _cells[_key(cx, cy)];
        if (bucket == null) continue;
        for (final nid in bucket) {
          if (excludeIds.contains(nid) || !visited.add(nid)) continue;
          final rect = rectById[nid];
          if (rect != null && segmentIntersectsRect(p1, p2, rect.deflate(2.0))) {
            hits++;
          }
        }
      }
    }
    return hits;
  }
}

/// Par óptimo de lados y puntos de anclaje seleccionado por `pickBestEdgeHandles`.
class EdgeHandleChoice {
  final TopologyHandleSide sourceSide;
  final TopologyHandleSide targetSide;
  final Offset sourcePoint;
  final Offset targetPoint;
  final int crossings;

  const EdgeHandleChoice({
    required this.sourceSide,
    required this.targetSide,
    required this.sourcePoint,
    required this.targetPoint,
    required this.crossings,
  });
}

Offset _handlePoint(Rect r, TopologyHandleSide side) {
  switch (side) {
    case TopologyHandleSide.top:
      return Offset(r.center.dx, r.top);
    case TopologyHandleSide.bottom:
      return Offset(r.center.dx, r.bottom);
    case TopologyHandleSide.left:
      return Offset(r.left, r.center.dy);
    case TopologyHandleSide.right:
      return Offset(r.right, r.center.dy);
  }
}

/// Elige el par de lados (`N/S/E/O`) que minimiza `dist² * (1 + 3 * tarjetasCruzadas)`
/// (inspirado en Scanopy `handle-picking.ts`).
EdgeHandleChoice pickBestEdgeHandles({
  required String sourceId,
  required String targetId,
  required Rect sourceRect,
  required Rect targetRect,
  required ObstacleGrid obstacleGrid,
}) {
  EdgeHandleChoice? best;
  double bestScore = double.infinity;
  final exclude = {sourceId, targetId};

  for (final ss in TopologyHandleSide.values) {
    final p1 = _handlePoint(sourceRect, ss);
    for (final ts in TopologyHandleSide.values) {
      final p2 = _handlePoint(targetRect, ts);
      final dx = p2.dx - p1.dx;
      final dy = p2.dy - p1.dy;
      final distSq = dx * dx + dy * dy;
      final crossings = obstacleGrid.countSegmentCrossings(p1, p2, excludeIds: exclude);
      // Ligera penalización si apunta hacia dentro del propio nodo
      double inwardPenalty = 1.0;
      if (ss == TopologyHandleSide.bottom && dy < -20) inwardPenalty += 0.35;
      if (ss == TopologyHandleSide.top && dy > 20) inwardPenalty += 0.35;
      if (ss == TopologyHandleSide.right && dx < -20) inwardPenalty += 0.35;
      if (ss == TopologyHandleSide.left && dx > 20) inwardPenalty += 0.35;

      final score = math.max(16.0, distSq) * (1.0 + 3.0 * crossings) * inwardPenalty;
      if (score < bestScore) {
        bestScore = score;
        best = EdgeHandleChoice(
          sourceSide: ss,
          targetSide: ts,
          sourcePoint: p1,
          targetPoint: p2,
          crossings: crossings,
        );
      }
    }
  }
  return best!;
}

/// Detecta ciclos biconectados de al menos [minNodes] nodos (Tarjan iterativo)
/// para trazar anillos físicos L2 en elipse limpia sin confundir pares redundantes de <=4 nodos.
List<List<String>> detectL2Rings(
  List<TopologyGraphNode> nodes,
  List<TopologyGraphEdge> edges, {
  int minNodes = 5,
}) {
  final adj = <String, List<String>>{
    for (final n in nodes) n.id: <String>[],
  };
  for (final e in edges) {
    if (!adj.containsKey(e.sourceId) || !adj.containsKey(e.targetId)) continue;
    if (e.sourceId == e.targetId) continue;
    if (!adj[e.sourceId]!.contains(e.targetId)) adj[e.sourceId]!.add(e.targetId);
    if (!adj[e.targetId]!.contains(e.sourceId)) adj[e.targetId]!.add(e.sourceId);
  }

  final indexMap = <String, int>{};
  final lowMap = <String, int>{};
  int counter = 0;
  final rings = <List<String>>[];

  for (final root in adj.keys) {
    if (indexMap.containsKey(root)) continue;
    indexMap[root] = counter;
    lowMap[root] = counter;
    counter++;
    final edgeStack = <(String, String)>[];
    final stack = <({String u, String? parent, List<String> nbrs, int next})>[
      (u: root, parent: null, nbrs: List.of(adj[root]!)..sort(), next: 0),
    ];

    while (stack.isNotEmpty) {
      final last = stack.removeLast();
      if (last.next < last.nbrs.length) {
        final w = last.nbrs[last.next];
        stack.add((u: last.u, parent: last.parent, nbrs: last.nbrs, next: last.next + 1));
        if (w == last.parent) continue;
        if (!indexMap.containsKey(w)) {
          edgeStack.add((last.u, w));
          indexMap[w] = counter;
          lowMap[w] = counter;
          counter++;
          stack.add((u: w, parent: last.u, nbrs: List.of(adj[w]!)..sort(), next: 0));
        } else if (indexMap[w]! < indexMap[last.u]!) {
          edgeStack.add((last.u, w));
          lowMap[last.u] = math.min(lowMap[last.u]!, indexMap[w]!);
        }
      } else if (last.parent != null) {
        final p = last.parent!;
        lowMap[p] = math.min(lowMap[p]!, lowMap[last.u]!);
        if (lowMap[last.u]! >= indexMap[p]!) {
          final block = <String>{};
          while (edgeStack.isNotEmpty) {
            final pair = edgeStack.removeLast();
            block.add(pair.$1);
            block.add(pair.$2);
            if ((pair.$1 == p && pair.$2 == last.u) || (pair.$1 == last.u && pair.$2 == p)) {
              break;
            }
          }
          if (block.length >= minNodes) {
            // Ordenar recorriendo el ciclo alrededor del bloque cuando sea posible
            final ordered = <String>[];
            final visited = <String>{};
            var curr = block.first;
            while (ordered.length < block.length) {
              ordered.add(curr);
              visited.add(curr);
              final nxt = (adj[curr] ?? const <String>[])
                  .where((x) => block.contains(x) && !visited.contains(x))
                  .toList();
              if (nxt.isNotEmpty) {
                curr = nxt.first;
              } else {
                final rem = block.difference(visited);
                if (rem.isEmpty) break;
                curr = rem.first;
              }
            }
            rings.add(ordered);
          }
        }
      }
    }
  }
  return rings;
}

TopologyLayoutResult _computeRingLayout({
  required List<TopologyGraphNode> nodes,
  required List<TopologyGraphEdge> edges,
  required TopologyDensityMode density,
  required Size nodeSize,
  required double spacing,
  required bool preserveManual,
}) {
  final rings = detectL2Rings(nodes, edges, minNodes: 5);
  if (rings.isEmpty) {
    return _computeForceLayout(
      nodes: nodes,
      edges: edges,
      density: density,
      nodeSize: nodeSize,
      spacing: spacing,
      preserveManual: preserveManual,
    );
  }

  final positions = <String, Offset>{};
  final ringNodeSet = <String>{};
  final zones = <TopologyGraphZone>[];
  double cursorY = 36.0;
  double maxCanvasW = 1400.0;

  for (int rIdx = 0; rIdx < rings.length; rIdx++) {
    final ring = rings[rIdx];
    final k = ring.length;
    final rx = math.max(260.0, (k * (nodeSize.width + spacing * 0.35)) / (2 * math.pi));
    final ry = math.max(170.0, rx * 0.56);
    final cx = math.max(maxCanvasW / 2.0, rx + nodeSize.width + 64.0);
    final cy = cursorY + ry + 76.0;

    for (int i = 0; i < k; i++) {
      final nid = ring[i];
      ringNodeSet.add(nid);
      final n = nodes.firstWhere((x) => x.id == nid);
      if (preserveManual && n.manuallyPositioned) {
        positions[nid] = Offset(n.x, n.y);
      } else {
        final theta = -math.pi / 2.0 + (2.0 * math.pi * i) / k;
        final x = cx + rx * math.cos(theta) - nodeSize.width / 2.0;
        final y = cy + ry * math.sin(theta) - nodeSize.height / 2.0;
        positions[nid] = Offset(math.max(24.0, x), math.max(24.0, y));
      }
    }

    final boxW = math.max(820.0, (rx + nodeSize.width + 48.0) * 2.0);
    final boxH = (ry + nodeSize.height + 54.0) * 2.0;
    zones.add(
      TopologyGraphZone(
        id: 'RING_${rIdx + 1}',
        title: 'ANILLO FÍSICO L2 DETECTADO #${rIdx + 1}',
        subtitle: '$k nodos en bucle cerrado',
        x: 32.0,
        y: cursorY,
        width: boxW,
        height: boxH,
        colorHex: '#0284C7',
      ),
    );
    maxCanvasW = math.max(maxCanvasW, boxW + 64.0);
    cursorY += boxH + 36.0;
  }

  // Colocar los nodos fuera de anillo ("spurs" y endpoints) debajo en filas ordenadas
  final outerNodes = nodes.where((n) => !ringNodeSet.contains(n.id)).toList();
  if (outerNodes.isNotEmpty) {
    final gapX = math.max(20.0, spacing * 0.22);
    final gapY = math.max(20.0, spacing * 0.22);
    final cols = math.max(2, math.min(8, ((maxCanvasW - 96.0) / (nodeSize.width + gapX)).floor()));
    final rows = (outerNodes.length + cols - 1) ~/ cols;
    final boxH = 54.0 + rows * nodeSize.height + math.max(0, rows - 1) * gapY + 24.0;
    zones.add(
      TopologyGraphZone(
        id: 'RING_SPURS',
        title: 'NODOS DE BORDE / ADJUNTOS AL ANILLO',
        subtitle: '${outerNodes.length} equipos conectados',
        x: 32.0,
        y: cursorY,
        width: maxCanvasW - 64.0,
        height: boxH,
        colorHex: '#2563EB',
      ),
    );
    for (int i = 0; i < outerNodes.length; i++) {
      final n = outerNodes[i];
      if (preserveManual && n.manuallyPositioned) {
        positions[n.id] = Offset(n.x, n.y);
      } else {
        final col = i % cols;
        final row = i ~/ cols;
        positions[n.id] = Offset(
          54.0 + col * (nodeSize.width + gapX),
          cursorY + 46.0 + row * (nodeSize.height + gapY),
        );
      }
    }
    cursorY += boxH + 36.0;
  }

  return TopologyLayoutResult(
    zones: zones,
    nodePositions: positions,
    canvasWidth: maxCanvasW,
    canvasHeight: math.max(720.0, cursorY),
  );
}

/// Clasifica una velocidad L2 (Mbps) en banda 0..3 (`<=100M`, `1G`, `2.5G..10G`, `>=25G`).
int? speedTierOf(int? mbps) {
  if (mbps == null || mbps <= 0) return null;
  if (mbps >= 25000) return 3;
  if (mbps >= 2500) return 2;
  if (mbps >= 1000) return 1;
  return 0;
}

/// True cuando ambos extremos declaran velocidad y negocian en bandas distintas (mismatch).
bool hasSpeedMismatch(TopologyGraphEdge edge) {
  final ts = speedTierOf(edge.sourceSpeedMbps);
  final tt = speedTierOf(edge.targetSpeedMbps);
  return ts != null && tt != null && ts != tt;
}

Color speedTierColor(int? tier, {bool darkTheme = false}) {
  switch (tier) {
    case 3:
      return const Color(0xFF9333EA); // 25G/40G+ Morado
    case 2:
      return const Color(0xFF0284C7); // 10G Cian/Azul Troncal
    case 1:
      return const Color(0xFF16A34A); // 1G Verde estándar
    case 0:
      return const Color(0xFFF59E0B); // 100M Ámbar (cuello potencial)
    default:
      return darkTheme ? const Color(0xFF64748B) : const Color(0xFF94A3B8);
  }
}

double speedTierStrokeWidth(int? tier) {
  switch (tier) {
    case 3:
      return 3.8;
    case 2:
      return 3.0;
    case 1:
      return 2.0;
    case 0:
      return 1.5;
    default:
      return 1.5;
  }
}

/// Salto adyacente para trazado interactivo desde el inspector (`edge-tracing.ts`).
class TopologyHop {
  final String edgeId;
  final String farNodeId;
  final String farCode;
  final String localPort;
  final String farPort;
  final int? speedMbps;
  final String label;

  const TopologyHop({
    required this.edgeId,
    required this.farNodeId,
    required this.farCode,
    required this.localPort,
    required this.farPort,
    required this.speedMbps,
    required this.label,
  });
}

List<TopologyHop> getAdjacentHops(
  String nodeId,
  List<TopologyGraphNode> nodes,
  List<TopologyGraphEdge> edges,
) {
  final nodeById = {for (final n in nodes) n.id: n};
  final hops = <TopologyHop>[];
  for (final e in edges) {
    if (e.sourceId == nodeId) {
      final far = nodeById[e.targetId];
      hops.add(
        TopologyHop(
          edgeId: e.id,
          farNodeId: e.targetId,
          farCode: far?.code ?? e.targetId,
          localPort: e.sourcePort,
          farPort: e.targetPort,
          speedMbps: e.speedMbps,
          label: e.label,
        ),
      );
    } else if (e.targetId == nodeId) {
      final far = nodeById[e.sourceId];
      hops.add(
        TopologyHop(
          edgeId: e.id,
          farNodeId: e.sourceId,
          farCode: far?.code ?? e.sourceId,
          localPort: e.targetPort,
          farPort: e.sourcePort,
          speedMbps: e.speedMbps,
          label: e.label,
        ),
      );
    }
  }
  hops.sort((a, b) => a.farCode.compareTo(b.farCode));
  return hops;
}

class TopologyPathResult {
  final List<String> nodeIds;
  final Set<String> edgeIds;

  const TopologyPathResult({
    required this.nodeIds,
    required this.edgeIds,
  });
}

/// Búsqueda BFS de ruta más corta entre [startNodeId] y [endNodeId] para Path Tracing L2/L3.
TopologyPathResult? findShortestPath(
  String startNodeId,
  String endNodeId,
  List<TopologyGraphEdge> edges,
) {
  if (startNodeId == endNodeId) {
    return TopologyPathResult(nodeIds: [startNodeId], edgeIds: const {});
  }
  final adj = <String, List<(String neighbor, String edgeId)>>{};
  for (final e in edges) {
    adj.putIfAbsent(e.sourceId, () => []).add((e.targetId, e.id));
    adj.putIfAbsent(e.targetId, () => []).add((e.sourceId, e.id));
  }

  final queue = <String>[startNodeId];
  final prevNode = <String, String>{};
  final prevEdge = <String, String>{};
  final visited = <String>{startNodeId};

  while (queue.isNotEmpty) {
    final cur = queue.removeAt(0);
    for (final (nxt, eid) in adj[cur] ?? const <(String, String)>[]) {
      if (visited.contains(nxt)) continue;
      visited.add(nxt);
      prevNode[nxt] = cur;
      prevEdge[nxt] = eid;
      if (nxt == endNodeId) {
        final pathNodes = <String>[];
        final pathEdges = <String>{};
        var trace = endNodeId;
        while (true) {
          pathNodes.add(trace);
          if (trace == startNodeId) break;
          pathEdges.add(prevEdge[trace]!);
          trace = prevNode[trace]!;
        }
        return TopologyPathResult(
          nodeIds: pathNodes.reversed.toList(),
          edgeIds: pathEdges,
        );
      }
      queue.add(nxt);
    }
  }
  return null;
}

/// Etiqueta proyectada a espacio de pantalla (px fijos) sin solapamientos en modo LOD.
class PlacedScreenLabel {
  final String id;
  final String text;
  final Offset screenOffset;
  final double maxWidth;
  final Color color;

  const PlacedScreenLabel({
    required this.id,
    required this.text,
    required this.screenOffset,
    required this.maxWidth,
    required this.color,
  });
}

/// Calcula etiquetas de zonas / contenedores en coordenadas de pantalla sin colisiones
/// (inspirado en Scanopy `label-placement.ts`, celda espacial de 64px).
List<PlacedScreenLabel> computePlacedContainerLabels({
  required List<TopologyGraphZone> zones,
  required List<TopologyGraphNode> nodes,
  required Map<String, Offset> positions,
  required Size Function(TopologyGraphNode) nodeSizeOf,
  required Matrix4 transform,
  required Size viewportSize,
  int maxLabels = 40,
}) {
  if (viewportSize.width <= 0 || viewportSize.height <= 0) return const [];
  final scale = transform.getMaxScaleOnAxis();
  final tx = transform.getTranslation().x;
  final ty = transform.getTranslation().y;

  const cellSize = 64.0;
  final occupied = <int, List<Rect>>{};

  bool overlaps(Rect cand) {
    final cx0 = (cand.left / cellSize).floor();
    final cx1 = (cand.right / cellSize).floor();
    final cy0 = (cand.top / cellSize).floor();
    final cy1 = (cand.bottom / cellSize).floor();
    for (int cx = cx0; cx <= cx1; cx++) {
      for (int cy = cy0; cy <= cy1; cy++) {
        final list = occupied[cx * 131071 + cy];
        if (list != null && list.any((r) => r.overlaps(cand))) {
          return true;
        }
      }
    }
    return false;
  }

  void reserve(Rect rect) {
    final cx0 = (rect.left / cellSize).floor();
    final cx1 = (rect.right / cellSize).floor();
    final cy0 = (rect.top / cellSize).floor();
    final cy1 = (rect.bottom / cellSize).floor();
    for (int cx = cx0; cx <= cx1; cx++) {
      for (int cy = cy0; cy <= cy1; cy++) {
        occupied.putIfAbsent(cx * 131071 + cy, () => []).add(rect);
      }
    }
  }

  Color parseHex(String hex) {
    final clean = hex.replaceAll('#', '').trim();
    if (clean.length == 6) {
      final v = int.tryParse('FF$clean', radix: 16);
      if (v != null) return Color(v);
    }
    return const Color(0xFF2563EB);
  }

  final candidates = <({String id, String text, double x, double y, Color color, int prio})>[];
  for (final z in zones) {
    candidates.add((id: 'Z_${z.id}', text: z.title, x: z.x + 8, y: z.y + 4, color: parseHex(z.colorHex), prio: 100));
  }
  for (final n in nodes) {
    if (n.layerKey == 'wan_perimetro' || n.layerKey == 'core_distribution' || n.isClusterGroup) {
      final p = positions[n.id] ?? Offset(n.x, n.y);
      candidates.add((id: n.id, text: n.code, x: p.dx, y: p.dy - 14, color: parseHex(n.colorHex), prio: 50));
    }
  }
  candidates.sort((a, b) => b.prio.compareTo(a.prio));

  final placed = <PlacedScreenLabel>[];
  for (final c in candidates) {
    if (placed.length >= maxLabels) break;
    final sx = c.x * scale + tx;
    final sy = c.y * scale + ty;
    if (sx < -60 || sy < -30 || sx > viewportSize.width || sy > viewportSize.height) continue;
    final estW = math.min(260.0, math.max(52.0, c.text.length * 6.8 + 14.0));
    final rect = Rect.fromLTWH(sx, sy, estW, 18.0);
    if (overlaps(rect)) continue;
    reserve(rect);
    placed.add(
      PlacedScreenLabel(
        id: c.id,
        text: c.text,
        screenOffset: Offset(math.max(8.0, sx), math.max(8.0, sy)),
        maxWidth: estW,
        color: c.color,
      ),
    );
  }
  return placed;
}
