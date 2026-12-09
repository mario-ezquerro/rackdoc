import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:rackdoc_frontend/core/api_client.dart';
import 'package:rackdoc_frontend/features/ai_agent/widgets/mermaid_visual_viewer.dart';
import 'package:rackdoc_frontend/main.dart';
import 'package:rackdoc_frontend/models/datacenter_models.dart';

void main() {
  group('RackDocApp UI & SelectionArea smoke tests', () {
    testWidgets(
      'Renders login gate wrapped in global SelectionArea',
      (WidgetTester tester) async {
        await tester.pumpWidget(const RackDocApp());

        expect(find.byType(SelectionArea), findsOneWidget);
        expect(find.text('RackDoc8 DCIM'), findsOneWidget);
        expect(find.text('v$kRackDocVersion'), findsOneWidget);
        expect(find.text('Usuario (Username)'), findsOneWidget);
        expect(find.text('Contraseña (Password)'), findsOneWidget);
      },
    );

    testWidgets(
      'SidebarExpandableGroup rotates triangle and dispatches subitem selection',
      (WidgetTester tester) async {
        bool expanded = false;
        String activeSub = '0';

        await tester.pumpWidget(
          MaterialApp(
            home: Scaffold(
              body: SizedBox(
                width: 264,
                child: StatefulBuilder(
                  builder: (context, setState) {
                    return SidebarExpandableGroup(
                      icon: Icons.account_tree_rounded,
                      label: 'Red y monitorización',
                      active: true,
                      expanded: expanded,
                      activeSubId: activeSub,
                      children: const [
                        SidebarSubItemData(
                          id: '0',
                          icon: Icons.layers_rounded,
                          label: 'Stacks 2D y negocio',
                        ),
                        SidebarSubItemData(
                          id: '1',
                          icon: Icons.schema_rounded,
                          label: 'Topología de capas',
                        ),
                      ],
                      onToggleExpand: () =>
                          setState(() => expanded = !expanded),
                      onTapHeader: () => setState(() => expanded = !expanded),
                      onSelectSubItem: (id) =>
                          setState(() => activeSub = id),
                    );
                  },
                ),
              ),
            ),
          ),
        );

        AnimatedRotation rotation = tester.widget(find.byType(AnimatedRotation));
        expect(rotation.turns, 0.0);
        expect(find.text('Stacks 2D y negocio'), findsNothing);
        expect(find.text('Topología de capas'), findsNothing);

        await tester.tap(find.byIcon(Icons.play_arrow_rounded));
        await tester.pumpAndSettle();

        rotation = tester.widget(find.byType(AnimatedRotation));
        expect(rotation.turns, 0.25);
        expect(find.text('Stacks 2D y negocio'), findsOneWidget);
        expect(find.text('Topología de capas'), findsOneWidget);

        await tester.tap(find.text('Topología de capas'));
        await tester.pumpAndSettle();
        expect(activeSub, '1');
      },
    );
  });

  group('Domain models & RBAC matrix tests', () {
    test('UserModel enforces 4-tier RBAC permissions accurately', () {
      final admin = UserModel.fromJson({
        'id': 1,
        'username': 'admin',
        'role': 'admin',
        'auth_source': 'local',
      });
      final editor = UserModel.fromJson({
        'id': 2,
        'username': 'editor1',
        'role': 'editor',
        'auth_source': 'ad',
        'ad_dn': 'CN=editor1,OU=IT,DC=corp,DC=local',
      });
      final operatorUser = UserModel.fromJson({
        'id': 3,
        'username': 'noc1',
        'role': 'operator',
      });
      final viewer = UserModel.fromJson({
        'id': 4,
        'username': 'audit1',
        'role': 'viewer',
      });

      expect(admin.isAdmin, isTrue);
      expect(admin.canEdit, isTrue);
      expect(admin.canConnectRemote, isTrue);

      expect(editor.isAdmin, isFalse);
      expect(editor.canEdit, isTrue);
      expect(editor.canConnectRemote, isTrue);
      expect(editor.authSource, 'ad');

      expect(operatorUser.canEdit, isFalse);
      expect(operatorUser.canConnectRemote, isTrue);

      expect(viewer.canEdit, isFalse);
      expect(viewer.canConnectRemote, isFalse);
    });

    test('ADServerModel detects LDAPS port and SSL flag from ldap_url', () {
      final ldapsServer = ADServerModel.fromJson({
        'id': 10,
        'name': 'AD Corporativo',
        'ldap_url': 'ldaps://dc01.corp.local',
        'domain': 'corp.local',
        'base_dn': 'DC=corp,DC=local',
      });
      expect(ldapsServer.useSsl, isTrue);
      expect(ldapsServer.port, 636);
      expect(ldapsServer.isActive, isTrue);
    });

    test('parseAndLayoutMermaid parses nodes, labels and dashed edges cleanly', () {
      const sample = '''
```mermaid
flowchart TD
    ROOT["CPD Completo"]
    R_01["Rack RACK-01 (12/42U)"]
    ROOT --> R_01
    R_01 -.-> A_VM01["VM-WEB-01 10.20.1.10"]
    A_VM01 -->|"PostgreSQL :5432"| A_DB01["DB-PG-01 10.20.1.50"]
```
''';
      final layout = parseAndLayoutMermaid(sample);
      expect(layout.direction, 'TD');
      expect(layout.nodes.length, 4);
      expect(layout.edges.length, 3);
      expect(layout.edges.any((e) => e.dashed), isTrue);
      expect(layout.edges.any((e) => e.label == 'PostgreSQL :5432'), isTrue);
    });
  });
}
