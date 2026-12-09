import 'package:flutter/widgets.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:rackdoc_frontend/shared/widgets/topology_graph_engine.dart';

void main() {
  group('TopologyGraphEngine layout & geometry tests', () {
    List<TopologyGraphNode> buildSampleNodes() {
      return const [
        TopologyGraphNode(
          id: 'GW_1',
          code: 'FW-01',
          name: 'Firewall Perímetro',
          layerKey: 'wan_perimetro',
          deviceKind: 'firewall',
        ),
        TopologyGraphNode(
          id: 'CORE_1',
          code: 'SW-CORE-1',
          name: 'Switch Core A',
          layerKey: 'core_distribution',
          deviceKind: 'core_switch',
        ),
        TopologyGraphNode(
          id: 'CORE_2',
          code: 'SW-CORE-2',
          name: 'Switch Core B',
          layerKey: 'core_distribution',
          deviceKind: 'core_switch',
        ),
        TopologyGraphNode(
          id: 'ACC_1',
          code: 'SW-ACC-1',
          name: 'Switch Acceso R1',
          layerKey: 'access_switching',
          deviceKind: 'access_switch',
          rackCode: 'RK-01',
        ),
        TopologyGraphNode(
          id: 'ACC_2',
          code: 'SW-ACC-2',
          name: 'Switch Acceso R2',
          layerKey: 'access_switching',
          deviceKind: 'access_switch',
          rackCode: 'RK-02',
        ),
        TopologyGraphNode(
          id: 'SRV_1',
          code: 'DB-01',
          name: 'PostgreSQL Primary',
          layerKey: 'compute_and_services',
          deviceKind: 'database',
          rackCode: 'RK-01',
        ),
        TopologyGraphNode(
          id: 'SRV_2',
          code: 'APP-01',
          name: 'Backend API',
          layerKey: 'compute_and_services',
          deviceKind: 'server',
          rackCode: 'RK-02',
        ),
      ];
    }

    List<TopologyGraphEdge> buildSampleEdges() {
      return const [
        TopologyGraphEdge(id: 'e1', sourceId: 'GW_1', targetId: 'CORE_1'),
        TopologyGraphEdge(id: 'e2', sourceId: 'GW_1', targetId: 'CORE_2'),
        TopologyGraphEdge(id: 'e3', sourceId: 'CORE_1', targetId: 'ACC_1'),
        TopologyGraphEdge(id: 'e4', sourceId: 'CORE_2', targetId: 'ACC_2'),
        TopologyGraphEdge(id: 'e5', sourceId: 'ACC_1', targetId: 'SRV_1'),
        TopologyGraphEdge(id: 'e6', sourceId: 'ACC_2', targetId: 'SRV_2'),
      ];
    }

    void assertNoOverlaps(
      List<TopologyGraphNode> nodes,
      TopologyLayoutResult res,
      TopologyDensityMode density,
    ) {
      final sz = topologyNodeSize(density);
      for (int i = 0; i < nodes.length; i++) {
        final p1 = res.nodePositions[nodes[i].id]!;
        final r1 = Rect.fromLTWH(p1.dx, p1.dy, sz.width, sz.height);
        for (int j = i + 1; j < nodes.length; j++) {
          final p2 = res.nodePositions[nodes[j].id]!;
          final r2 = Rect.fromLTWH(p2.dx, p2.dy, sz.width, sz.height);
          expect(
            r1.overlaps(r2),
            isFalse,
            reason: 'Nodes ${nodes[i].id} and ${nodes[j].id} overlap: $r1 vs $r2',
          );
        }
      }
    }

    test('All automatic layout modes place every node without overlap', () {
      final nodes = buildSampleNodes();
      final edges = buildSampleEdges();

      for (final mode in [
        TopologyLayoutMode.hierarchical,
        TopologyLayoutMode.grouped,
        TopologyLayoutMode.force,
      ]) {
        for (final density in TopologyDensityMode.values) {
          final res = computeTopologyLayout(
            nodes: nodes,
            edges: edges,
            mode: mode,
            density: density,
            spacing: 150.0,
          );
          expect(res.nodePositions.length, nodes.length);
          expect(res.canvasWidth, greaterThan(0));
          expect(res.canvasHeight, greaterThan(0));
          assertNoOverlaps(nodes, res, density);
        }
      }
    });

    test('preserveManual keeps manuallyPositioned coordinates and staticManual returns input', () {
      final nodes = [
        const TopologyGraphNode(
          id: 'N1',
          code: 'N1',
          name: 'Manual Node',
          layerKey: 'wan_perimetro',
          x: 777.0,
          y: 333.0,
          manuallyPositioned: true,
        ),
        const TopologyGraphNode(
          id: 'N2',
          code: 'N2',
          name: 'Auto Node',
          layerKey: 'core_distribution',
          x: 120.0,
          y: 220.0,
        ),
      ];

      final resPreserve = computeTopologyLayout(
        nodes: nodes,
        edges: const [TopologyGraphEdge(id: 'e', sourceId: 'N1', targetId: 'N2')],
        mode: TopologyLayoutMode.hierarchical,
        density: TopologyDensityMode.compactIcons,
        preserveManual: true,
      );
      expect(resPreserve.nodePositions['N1'], const Offset(777.0, 333.0));

      final resStatic = computeTopologyLayout(
        nodes: nodes,
        edges: const [],
        mode: TopologyLayoutMode.staticManual,
        density: TopologyDensityMode.detailedCards,
      );
      expect(resStatic.nodePositions['N1'], const Offset(777.0, 333.0));
      expect(resStatic.nodePositions['N2'], const Offset(120.0, 220.0));
    });

    test('Barycenter heuristic orders connected children to uncross 2-layer graph', () {
      final nodes = [
        const TopologyGraphNode(
          id: 'A_TOP',
          code: 'A',
          name: 'Top A',
          layerKey: 'wan_perimetro',
        ),
        const TopologyGraphNode(
          id: 'B_TOP',
          code: 'B',
          name: 'Top B',
          layerKey: 'wan_perimetro',
        ),
        const TopologyGraphNode(
          id: 'C_BOT',
          code: 'C',
          name: 'Child of B',
          layerKey: 'core_distribution',
        ),
        const TopologyGraphNode(
          id: 'D_BOT',
          code: 'D',
          name: 'Child of A',
          layerKey: 'core_distribution',
        ),
      ];
      // A_TOP connects to D_BOT, B_TOP connects to C_BOT -> D_BOT should end up aligned under A_TOP (left of C_BOT)
      final edges = [
        const TopologyGraphEdge(id: 'e1', sourceId: 'A_TOP', targetId: 'D_BOT'),
        const TopologyGraphEdge(id: 'e2', sourceId: 'B_TOP', targetId: 'C_BOT'),
      ];
      final res = computeTopologyLayout(
        nodes: nodes,
        edges: edges,
        mode: TopologyLayoutMode.hierarchical,
        density: TopologyDensityMode.compactIcons,
        spacing: 150.0,
      );
      final ax = res.nodePositions['A_TOP']!.dx;
      final bx = res.nodePositions['B_TOP']!.dx;
      final cx = res.nodePositions['C_BOT']!.dx;
      final dx = res.nodePositions['D_BOT']!.dx;
      // Either A < B & D < C, or B < A & C < D (no crossing)
      expect((ax < bx) == (dx < cx), isTrue);
    });

    test('computeFitToScreenMatrix produces valid positive scale centering the graph', () {
      final nodes = buildSampleNodes();
      final res = computeTopologyLayout(
        nodes: nodes,
        edges: buildSampleEdges(),
        mode: TopologyLayoutMode.hierarchical,
        density: TopologyDensityMode.compactIcons,
      );
      final m = computeFitToScreenMatrix(
        viewportSize: const Size(1280, 800),
        nodes: nodes,
        positions: res.nodePositions,
        nodeSizeOf: (n) => topologyNodeSize(TopologyDensityMode.compactIcons, node: n),
      );
      final scale = m.getMaxScaleOnAxis();
      expect(scale.isFinite, isTrue);
      expect(scale, greaterThanOrEqualTo(0.15));
      expect(scale, lessThanOrEqualTo(1.6));
    });

    test('pickBestEdgeHandles avoids intermediate obstacle cards using ObstacleGrid + Liang-Barsky', () {
      const srcRect = Rect.fromLTWH(100, 100, 200, 80);
      const blockerRect = Rect.fromLTWH(100, 240, 200, 80); // Directly between bottom of src and top of dst
      const dstRect = Rect.fromLTWH(100, 380, 200, 80);

      final grid = ObstacleGrid({
        'SRC': srcRect,
        'BLK': blockerRect,
        'DST': dstRect,
      });

      final choice = pickBestEdgeHandles(
        sourceId: 'SRC',
        targetId: 'DST',
        sourceRect: srcRect,
        targetRect: dstRect,
        obstacleGrid: grid,
      );
      // Should pick side handles (left/left or right/right) instead of bottom->top which hits BLK
      expect(choice.crossings, 0);
      expect(
        choice.sourceSide == TopologyHandleSide.left ||
            choice.sourceSide == TopologyHandleSide.right,
        isTrue,
      );
    });

    test('detectL2Rings detects >=5 node switch ring and ignores <=4 node pair loops', () {
      final ring5Nodes = [
        for (int i = 1; i <= 5; i++)
          TopologyGraphNode(id: 'R$i', code: 'R$i', name: 'Ring $i'),
      ];
      final ring5Edges = [
        for (int i = 1; i <= 5; i++)
          TopologyGraphEdge(
            id: 're$i',
            sourceId: 'R$i',
            targetId: 'R${(i % 5) + 1}',
          ),
      ];
      final detected5 = detectL2Rings(ring5Nodes, ring5Edges, minNodes: 5);
      expect(detected5.length, 1);
      expect(detected5.first.length, 5);

      final small4Nodes = ring5Nodes.take(4).toList();
      final small4Edges = [
        const TopologyGraphEdge(id: 's1', sourceId: 'R1', targetId: 'R2'),
        const TopologyGraphEdge(id: 's2', sourceId: 'R2', targetId: 'R3'),
        const TopologyGraphEdge(id: 's3', sourceId: 'R3', targetId: 'R4'),
        const TopologyGraphEdge(id: 's4', sourceId: 'R4', targetId: 'R1'),
      ];
      expect(detectL2Rings(small4Nodes, small4Edges, minNodes: 5), isEmpty);

      final layoutRing = computeTopologyLayout(
        nodes: ring5Nodes,
        edges: ring5Edges,
        mode: TopologyLayoutMode.ring,
        density: TopologyDensityMode.compactIcons,
      );
      expect(layoutRing.nodePositions.length, 5);
      expect(layoutRing.zones.any((z) => z.id.startsWith('RING_')), isTrue);
    });

    test('applyContainerCollapse aggregates containers and elevates cross-container bundles', () {
      final nodes = [
        const TopologyGraphNode(
          id: 'A1',
          code: 'A1',
          name: 'Switch A1',
          containerId: 'RACK_1',
          containerLabel: 'Rack 1',
          containerType: 'rack',
          x: 100,
          y: 100,
        ),
        const TopologyGraphNode(
          id: 'A2',
          code: 'A2',
          name: 'Server A2',
          containerId: 'RACK_1',
          containerLabel: 'Rack 1',
          containerType: 'rack',
          x: 100,
          y: 220,
        ),
        const TopologyGraphNode(
          id: 'B1',
          code: 'B1',
          name: 'Switch B1',
          containerId: 'RACK_2',
          containerLabel: 'Rack 2',
          containerType: 'rack',
          x: 420,
          y: 100,
        ),
      ];
      final edges = [
        const TopologyGraphEdge(
          id: 'e_in',
          sourceId: 'A1',
          targetId: 'A2',
          speedMbps: 1000,
        ),
        const TopologyGraphEdge(
          id: 'e_out1',
          sourceId: 'A1',
          targetId: 'B1',
          speedMbps: 1000,
        ),
        const TopologyGraphEdge(
          id: 'e_out2',
          sourceId: 'A2',
          targetId: 'B1',
          speedMbps: 10000,
        ),
      ];

      final collapsed = applyContainerCollapse(
        nodes: nodes,
        edges: edges,
        collapseLevel: 2,
      );
      // RACK_1 collapses to 1 synthetic node + B1 = 2 nodes; internal edge disappears, 2 cross edges bundle with 10G max
      expect(collapsed.nodes.length, 2);
      expect(collapsed.edges.length, 1);
      expect(collapsed.edges.first.bundleCount, 2);
      expect(collapsed.edges.first.speedMbps, 10000);
    });

    test('speedTierOf, hasSpeedMismatch and findShortestPath work accurately', () {
      expect(speedTierOf(100), 0);
      expect(speedTierOf(1000), 1);
      expect(speedTierOf(10000), 2);
      expect(speedTierOf(25000), 3);

      const mismatchEdge = TopologyGraphEdge(
        id: 'em',
        sourceId: 'N1',
        targetId: 'N2',
        sourceSpeedMbps: 10000,
        targetSpeedMbps: 1000,
      );
      expect(hasSpeedMismatch(mismatchEdge), isTrue);

      final path = findShortestPath('N1', 'N3', const [
        TopologyGraphEdge(id: 'e1', sourceId: 'N1', targetId: 'N2'),
        TopologyGraphEdge(id: 'e2', sourceId: 'N2', targetId: 'N3'),
      ]);
      expect(path, isNotNull);
      expect(path!.nodeIds, ['N1', 'N2', 'N3']);
      expect(path.edgeIds, {'e1', 'e2'});
    });

    test('computePlacedContainerLabels places non-overlapping screen labels', () {
      final zones = [
        const TopologyGraphZone(
          id: 'z1',
          title: 'ZONA CORE',
          x: 100,
          y: 100,
          width: 400,
          height: 200,
        ),
        const TopologyGraphZone(
          id: 'z2',
          title: 'ZONA SUPERPUESTA',
          x: 105,
          y: 102,
          width: 400,
          height: 200,
        ),
      ];
      final placed = computePlacedContainerLabels(
        zones: zones,
        nodes: const [],
        positions: const {},
        nodeSizeOf: (_) => const Size(118, 82),
        transform: Matrix4.identity(),
        viewportSize: const Size(1280, 800),
      );
      expect(placed.length, 1);
    });
  });
}
