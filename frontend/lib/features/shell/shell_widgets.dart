part of '../../main.dart';

/// Widgets reutilizables del marco principal (`RackDocShell`): elementos
/// de navegación de la barra lateral izquierda y tarjetas KPI del Dashboard.
class _SidebarItem extends StatelessWidget {
  final IconData icon;
  final String label;
  final bool active;
  final VoidCallback onTap;

  const _SidebarItem({
    required this.icon,
    required this.label,
    required this.active,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 2),
      child: InkWell(
        onTap: onTap,
        borderRadius: BorderRadius.circular(6),
        child: Container(
          padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8),
          decoration: BoxDecoration(
            color: active ? AppPalette.blue50 : Colors.transparent,
            borderRadius: BorderRadius.circular(6),
          ),
          child: Row(
            children: [
              // Alinea el icono verticalmente con los grupos desplegables (slot del triángulo).
              const SizedBox(width: 18),
              Icon(
                icon,
                size: 17,
                color: active ? AppPalette.blue600 : AppPalette.slate600,
              ),
              const SizedBox(width: 9),
              Expanded(
                child: Text(
                  label,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(
                    fontSize: 12.5,
                    fontWeight: active ? FontWeight.w700 : FontWeight.w500,
                    color: active ? AppPalette.blue700 : AppPalette.slate700,
                  ),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

/// Elemento hijo dentro de un grupo desplegable del menú lateral izquierdo.
class SidebarSubItemData {
  final String id;
  final IconData icon;
  final String label;

  const SidebarSubItemData({
    required this.id,
    required this.icon,
    required this.label,
  });
}

/// Grupo de navegación del menú lateral izquierdo con triángulo animado (90°)
/// que despliega las subsecciones de un dashboard directamente en la barra lateral.
class SidebarExpandableGroup extends StatelessWidget {
  final IconData icon;
  final String label;
  final bool active;
  final bool expanded;
  final String? activeSubId;
  final List<SidebarSubItemData> children;
  final VoidCallback onToggleExpand;
  final VoidCallback onTapHeader;
  final ValueChanged<String> onSelectSubItem;

  const SidebarExpandableGroup({
    super.key,
    required this.icon,
    required this.label,
    required this.active,
    required this.expanded,
    required this.activeSubId,
    required this.children,
    required this.onToggleExpand,
    required this.onTapHeader,
    required this.onSelectSubItem,
  });

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 2),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Container(
            decoration: BoxDecoration(
              color: active ? AppPalette.blue50 : Colors.transparent,
              borderRadius: BorderRadius.circular(6),
            ),
            child: Row(
              children: [
                InkWell(
                  borderRadius: BorderRadius.circular(6),
                  onTap: onToggleExpand,
                  child: Padding(
                    padding: const EdgeInsets.fromLTRB(6, 8, 2, 8),
                    child: AnimatedRotation(
                      turns: expanded ? 0.25 : 0.0,
                      duration: const Duration(milliseconds: 180),
                      child: Icon(
                        Icons.play_arrow_rounded,
                        size: 16,
                        color: (expanded || active)
                            ? AppPalette.blue700
                            : AppPalette.slate500,
                      ),
                    ),
                  ),
                ),
                Expanded(
                  child: InkWell(
                    borderRadius: BorderRadius.circular(6),
                    onTap: onTapHeader,
                    child: Padding(
                      padding: const EdgeInsets.fromLTRB(4, 8, 10, 8),
                      child: Row(
                        children: [
                          Icon(
                            icon,
                            size: 17,
                            color: active
                                ? AppPalette.blue600
                                : AppPalette.slate600,
                          ),
                          const SizedBox(width: 9),
                          Expanded(
                            child: Text(
                              label,
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                              style: TextStyle(
                                fontSize: 12.5,
                                fontWeight:
                                    active ? FontWeight.w700 : FontWeight.w500,
                                color: active
                                    ? AppPalette.blue700
                                    : AppPalette.slate700,
                              ),
                            ),
                          ),
                        ],
                      ),
                    ),
                  ),
                ),
              ],
            ),
          ),
          if (expanded)
            Container(
              margin: const EdgeInsets.only(left: 14, right: 2, top: 2, bottom: 4),
              padding: const EdgeInsets.only(left: 8),
              decoration: const BoxDecoration(
                border: Border(
                  left: BorderSide(color: AppPalette.slate200, width: 1.5),
                ),
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  for (final sub in children)
                    Tooltip(
                      message: sub.label,
                      waitDuration: const Duration(milliseconds: 500),
                      child: InkWell(
                        borderRadius: BorderRadius.circular(6),
                        onTap: () => onSelectSubItem(sub.id),
                        child: Container(
                          margin: const EdgeInsets.symmetric(vertical: 1),
                          padding: const EdgeInsets.symmetric(
                            horizontal: 8,
                            vertical: 6.5,
                          ),
                          decoration: BoxDecoration(
                            color: (active && activeSubId == sub.id)
                                ? AppPalette.blue50
                                : Colors.transparent,
                            borderRadius: BorderRadius.circular(6),
                          ),
                          child: Row(
                            children: [
                              Icon(
                                sub.icon,
                                size: 14.5,
                                color: (active && activeSubId == sub.id)
                                    ? AppPalette.blue600
                                    : AppPalette.slate500,
                              ),
                              const SizedBox(width: 8),
                              Expanded(
                                child: Text(
                                  sub.label,
                                  maxLines: 1,
                                  overflow: TextOverflow.ellipsis,
                                  style: TextStyle(
                                    fontSize: 11.5,
                                    fontWeight: (active && activeSubId == sub.id)
                                        ? FontWeight.w700
                                        : FontWeight.w500,
                                    color: (active && activeSubId == sub.id)
                                        ? AppPalette.blue700
                                        : AppPalette.slate600,
                                  ),
                                ),
                              ),
                            ],
                          ),
                        ),
                      ),
                    ),
                ],
              ),
            ),
        ],
      ),
    );
  }
}

class _DashboardCard extends StatelessWidget {
  final String title;
  final String value;
  final IconData icon;
  final Color color;

  const _DashboardCard({
    required this.title,
    required this.value,
    required this.icon,
    required this.color,
  });

  @override
  Widget build(BuildContext context) {
    return Container(
      width: 240,
      padding: const EdgeInsets.all(18),
      decoration: BoxDecoration(
        color: Colors.white,
        borderRadius: BorderRadius.circular(10),
        border: Border.all(color: AppPalette.slate200),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(icon, color: color, size: 24),
          const SizedBox(height: 12),
          Text(
            title,
            style: const TextStyle(fontSize: 12, color: AppPalette.slate500),
          ),
          const SizedBox(height: 4),
          Text(
            value,
            style: const TextStyle(
              fontSize: 18,
              fontWeight: FontWeight.w800,
              color: AppPalette.slate900,
            ),
          ),
        ],
      ),
    );
  }
}
