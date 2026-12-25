import 'package:flutter/material.dart';
import '../services/api_service.dart';
import 'chatbot_screen.dart';
import 'composer_screen.dart';
import 'facebook_connect_screen.dart';
import 'posts_list_screen.dart';

class HomeScreen extends StatefulWidget {
  const HomeScreen({super.key});

  @override
  State<HomeScreen> createState() => _HomeScreenState();
}

class _HomeScreenState extends State<HomeScreen> {
  int _selectedIndex = 0;
  int _refreshSeed = 0;

  void _goToTab(int index, {bool refresh = false}) {
    setState(() {
      _selectedIndex = index;
      if (refresh) _refreshSeed++;
    });
  }

  static const _titles = [
    'Tổng quan',
    'Soạn bài viết',
    'Bài viết & Lịch đăng',
    'Chatbot tự động',
    'Trang & Cài đặt',
  ];

  @override
  Widget build(BuildContext context) {
    final isWide = MediaQuery.of(context).size.width >= 860;

    final pages = [
      _DashboardTab(
        key: ValueKey('dash_$_refreshSeed'),
        onNewPost: () => _goToTab(1),
        onViewPosts: () => _goToTab(2),
        onManagePages: () => _goToTab(4),
      ),
      ComposerScreen(
        key: ValueKey('compose_$_refreshSeed'),
        onPostSaved: () => _goToTab(2, refresh: true),
      ),
      PostsListScreen(key: ValueKey('posts_$_refreshSeed')),
      ChatbotScreen(key: ValueKey('chatbot_$_refreshSeed')),
      FacebookConnectScreen(
        key: ValueKey('pages_$_refreshSeed'),
        onPagesChanged: () => setState(() => _refreshSeed++),
      ),
    ];

    return Scaffold(
      backgroundColor: const Color(0xFFF7F8FC),
      appBar: AppBar(
        title: Text(
          _titles[_selectedIndex],
          style: const TextStyle(
            fontWeight: FontWeight.w800,
            letterSpacing: -0.3,
          ),
        ),
        scrolledUnderElevation: 0,
        actions: [
          Padding(
            padding: const EdgeInsets.only(right: 12),
            child: IconButton(
              tooltip: 'Làm mới',
              style: IconButton.styleFrom(
                backgroundColor: Colors.white,
                side: const BorderSide(color: Color(0xFFE8EBF2)),
              ),
              icon: const Icon(Icons.refresh_rounded),
              onPressed: () => setState(() => _refreshSeed++),
            ),
          ),
        ],
      ),
      body: Row(
        children: [
          if (isWide)
            Container(
              width: 112,
              margin: const EdgeInsets.fromLTRB(12, 8, 4, 12),
              decoration: BoxDecoration(
                color: Colors.white,
                borderRadius: BorderRadius.circular(20),
                border: Border.all(color: const Color(0xFFE8EBF2)),
              ),
              child: NavigationRail(
                backgroundColor: Colors.transparent,
                selectedIndex: _selectedIndex,
                onDestinationSelected: (i) =>
                    setState(() => _selectedIndex = i),
                labelType: NavigationRailLabelType.all,
                indicatorColor: const Color(0xFFEDEEFF),
                useIndicator: true,
                selectedLabelTextStyle: const TextStyle(
                  color: Color(0xFF4F46E5),
                  fontWeight: FontWeight.w700,
                  fontSize: 12,
                ),
                unselectedLabelTextStyle: const TextStyle(
                  color: Color(0xFF7A8499),
                  fontWeight: FontWeight.w600,
                  fontSize: 12,
                ),
                destinations: const [
                  NavigationRailDestination(
                    icon: Icon(Icons.dashboard_outlined),
                    selectedIcon: Icon(
                      Icons.dashboard_rounded,
                      color: Color(0xFF4F46E5),
                    ),
                    label: Text('Tổng quan'),
                  ),
                  NavigationRailDestination(
                    icon: Icon(Icons.edit_outlined),
                    selectedIcon: Icon(
                      Icons.edit_square,
                      color: Color(0xFF4F46E5),
                    ),
                    label: Text('Soạn bài'),
                  ),
                  NavigationRailDestination(
                    icon: Icon(Icons.article_outlined),
                    selectedIcon: Icon(Icons.article, color: Color(0xFF4F46E5)),
                    label: Text('Bài viết'),
                  ),
                  NavigationRailDestination(
                    icon: Icon(Icons.smart_toy_outlined),
                    selectedIcon: Icon(
                      Icons.smart_toy,
                      color: Color(0xFF4F46E5),
                    ),
                    label: Text('Chatbot'),
                  ),
                  NavigationRailDestination(
                    icon: Icon(Icons.flag_outlined),
                    selectedIcon: Icon(Icons.flag, color: Color(0xFF4F46E5)),
                    label: Text('Trang'),
                  ),
                ],
              ),
            ),
          Expanded(
            child: Center(
              child: ConstrainedBox(
                constraints: const BoxConstraints(maxWidth: 960),
                child: pages[_selectedIndex],
              ),
            ),
          ),
        ],
      ),
      bottomNavigationBar: isWide
          ? null
          : NavigationBar(
              selectedIndex: _selectedIndex,
              onDestinationSelected: (i) => setState(() => _selectedIndex = i),
              destinations: const [
                NavigationDestination(
                  icon: Icon(Icons.dashboard_outlined),
                  selectedIcon: Icon(Icons.dashboard),
                  label: 'Tổng quan',
                ),
                NavigationDestination(
                  icon: Icon(Icons.edit_square),
                  selectedIcon: Icon(Icons.edit_note),
                  label: 'Soạn bài',
                ),
                NavigationDestination(
                  icon: Icon(Icons.article_outlined),
                  selectedIcon: Icon(Icons.article),
                  label: 'Bài viết',
                ),
                NavigationDestination(
                  icon: Icon(Icons.smart_toy_outlined),
                  selectedIcon: Icon(Icons.smart_toy),
                  label: 'Chatbot',
                ),
                NavigationDestination(
                  icon: Icon(Icons.flag_outlined),
                  selectedIcon: Icon(Icons.flag),
                  label: 'Trang',
                ),
              ],
            ),
    );
  }
}

class _DashboardTab extends StatefulWidget {
  final VoidCallback onNewPost;
  final VoidCallback onViewPosts;
  final VoidCallback onManagePages;

  const _DashboardTab({
    super.key,
    required this.onNewPost,
    required this.onViewPosts,
    required this.onManagePages,
  });

  @override
  State<_DashboardTab> createState() => _DashboardTabState();
}

class _DashboardTabState extends State<_DashboardTab> {
  Map<String, dynamic>? _stats;
  List<Map<String, dynamic>> _scheduled = [];
  bool _isLoading = true;
  String? _error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    setState(() {
      _isLoading = true;
      _error = null;
    });
    try {
      final results = await Future.wait([
        ApiService().getStats(),
        ApiService().getPosts(status: 'scheduled'),
      ]);
      if (!mounted) return;
      setState(() {
        _stats = results[0] as Map<String, dynamic>;
        _scheduled = (results[1] as List<Map<String, dynamic>>)
            .take(5)
            .toList();
      });
    } catch (e) {
      if (mounted) setState(() => _error = ApiService.formatError(e));
    } finally {
      if (mounted) setState(() => _isLoading = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    if (_isLoading) {
      return const Center(child: CircularProgressIndicator());
    }
    if (_error != null) {
      return Center(
        child: Padding(
          padding: const EdgeInsets.all(24),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              const Icon(Icons.cloud_off, size: 48, color: Colors.grey),
              const SizedBox(height: 12),
              Text(_error!, textAlign: TextAlign.center),
              const SizedBox(height: 12),
              FilledButton(onPressed: _load, child: const Text('Thử lại')),
            ],
          ),
        ),
      );
    }

    final stats = _stats ?? {};
    final theme = Theme.of(context);
    final needAttention = (stats['failed'] ?? 0) + (stats['partial'] ?? 0);

    return RefreshIndicator(
      onRefresh: _load,
      child: ListView(
        padding: const EdgeInsets.fromLTRB(24, 16, 24, 32),
        children: [
          Container(
            padding: const EdgeInsets.all(20),
            decoration: BoxDecoration(
              gradient: const LinearGradient(
                colors: [Color(0xFF4F46E5), Color(0xFF6D5DFB)],
                begin: Alignment.topLeft,
                end: Alignment.bottomRight,
              ),
              borderRadius: BorderRadius.circular(22),
              boxShadow: [
                BoxShadow(
                  color: const Color(0xFF4F46E5).withValues(alpha: 0.18),
                  blurRadius: 24,
                  offset: const Offset(0, 10),
                ),
              ],
            ),
            child: Row(
              children: [
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        'Chào mừng trở lại',
                        style: theme.textTheme.titleSmall?.copyWith(
                          color: Colors.white.withValues(alpha: 0.78),
                          fontWeight: FontWeight.w600,
                        ),
                      ),
                      const SizedBox(height: 4),
                      Text(
                        'Sẵn sàng đăng nội dung mới?',
                        style: theme.textTheme.headlineSmall?.copyWith(
                          color: Colors.white,
                          fontWeight: FontWeight.w800,
                          letterSpacing: -0.5,
                        ),
                      ),
                    ],
                  ),
                ),
                const SizedBox(width: 16),
                FilledButton.icon(
                  onPressed: widget.onNewPost,
                  style: FilledButton.styleFrom(
                    backgroundColor: Colors.white,
                    foregroundColor: const Color(0xFF4F46E5),
                    padding: const EdgeInsets.symmetric(
                      horizontal: 18,
                      vertical: 14,
                    ),
                  ),
                  icon: const Icon(Icons.add_rounded),
                  label: const Text('Tạo bài viết'),
                ),
              ],
            ),
          ),
          const SizedBox(height: 18),
          LayoutBuilder(
            builder: (context, constraints) {
              final cardWidth = constraints.maxWidth >= 760
                  ? (constraints.maxWidth - 36) / 4
                  : (constraints.maxWidth - 12) / 2;
              return Wrap(
                spacing: 12,
                runSpacing: 12,
                children: [
                  _StatCard(
                    label: 'Trang đang hoạt động',
                    value: '${stats['active_pages'] ?? 0}',
                    icon: Icons.flag,
                    color: const Color(0xFF4F46E5),
                    width: cardWidth,
                    onTap: widget.onManagePages,
                  ),
                  _StatCard(
                    label: 'Đã đăng',
                    value: '${stats['published'] ?? 0}',
                    icon: Icons.check_circle,
                    color: Colors.green.shade700,
                    width: cardWidth,
                    onTap: widget.onViewPosts,
                  ),
                  _StatCard(
                    label: 'Đã hẹn giờ',
                    value: '${stats['scheduled'] ?? 0}',
                    icon: Icons.schedule,
                    color: Colors.orange.shade700,
                    width: cardWidth,
                    onTap: widget.onViewPosts,
                  ),
                  _StatCard(
                    label: 'Bản nháp',
                    value: '${stats['draft'] ?? 0}',
                    icon: Icons.drafts,
                    color: Colors.blueGrey,
                    width: cardWidth,
                    onTap: widget.onViewPosts,
                  ),
                  if (needAttention > 0)
                    _StatCard(
                      label: 'Cần kiểm tra',
                      value: '$needAttention',
                      icon: Icons.warning_amber_rounded,
                      color: Colors.red.shade700,
                      width: cardWidth,
                      onTap: widget.onViewPosts,
                    ),
                ],
              );
            },
          ),
          const SizedBox(height: 20),
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              Text(
                'Bài viết sắp đăng',
                style: theme.textTheme.titleMedium?.copyWith(
                  fontWeight: FontWeight.bold,
                ),
              ),
              TextButton(
                onPressed: widget.onViewPosts,
                child: const Text('Xem tất cả'),
              ),
            ],
          ),
          const SizedBox(height: 8),
          if (_scheduled.isEmpty)
            const Card(
              child: Padding(
                padding: EdgeInsets.all(24),
                child: Center(
                  child: Text('Chưa có bài viết nào được hẹn giờ.'),
                ),
              ),
            )
          else
            ..._scheduled.map((p) {
              final raw = p['scheduled_at']?.toString() ?? '';
              final dt = DateTime.tryParse(
                raw.endsWith('Z') ? raw : '${raw}Z',
              )?.toLocal();
              return Card(
                margin: const EdgeInsets.only(bottom: 10),
                child: ListTile(
                  leading: const Icon(Icons.schedule, color: Colors.blue),
                  title: Text(
                    p['caption']?.toString().trim().isNotEmpty == true
                        ? p['caption'].toString()
                        : '(Bài viết kèm media)',
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                  ),
                  subtitle: Text(
                    dt != null
                        ? '${dt.day.toString().padLeft(2, '0')}/${dt.month.toString().padLeft(2, '0')} ${dt.hour.toString().padLeft(2, '0')}:${dt.minute.toString().padLeft(2, '0')}'
                        : '',
                  ),
                  trailing: Text(
                    '${(p['targets'] as List?)?.length ?? 0} Trang',
                  ),
                ),
              );
            }),
        ],
      ),
    );
  }
}

class _StatCard extends StatelessWidget {
  final String label;
  final String value;
  final IconData icon;
  final Color color;
  final double width;
  final VoidCallback onTap;

  const _StatCard({
    required this.label,
    required this.value,
    required this.icon,
    required this.color,
    required this.width,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    return SizedBox(
      width: width,
      child: Card(
        child: InkWell(
          borderRadius: BorderRadius.circular(16),
          onTap: onTap,
          child: Padding(
            padding: const EdgeInsets.all(16),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Icon(icon, color: color, size: 24),
                const SizedBox(height: 10),
                Text(
                  value,
                  style: const TextStyle(
                    fontSize: 24,
                    fontWeight: FontWeight.bold,
                  ),
                ),
                const SizedBox(height: 2),
                Text(
                  label,
                  style: TextStyle(color: Colors.grey.shade600, fontSize: 13),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}
