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
      appBar: AppBar(
        title: Text(
          _titles[_selectedIndex],
          style: const TextStyle(fontWeight: FontWeight.bold),
        ),
        actions: [
          IconButton(
            tooltip: 'Làm mới',
            icon: const Icon(Icons.refresh),
            onPressed: () => setState(() => _refreshSeed++),
          ),
        ],
      ),
      body: Row(
        children: [
          if (isWide)
            NavigationRail(
              selectedIndex: _selectedIndex,
              onDestinationSelected: (i) => setState(() => _selectedIndex = i),
              labelType: NavigationRailLabelType.all,
              destinations: const [
                NavigationRailDestination(
                  icon: Icon(Icons.dashboard_outlined),
                  selectedIcon: Icon(Icons.dashboard),
                  label: Text('Tổng quan'),
                ),
                NavigationRailDestination(
                  icon: Icon(Icons.edit_square),
                  selectedIcon: Icon(Icons.edit_note),
                  label: Text('Soạn bài'),
                ),
                NavigationRailDestination(
                  icon: Icon(Icons.article_outlined),
                  selectedIcon: Icon(Icons.article),
                  label: Text('Bài viết'),
                ),
                NavigationRailDestination(
                  icon: Icon(Icons.smart_toy_outlined),
                  selectedIcon: Icon(Icons.smart_toy),
                  label: Text('Chatbot'),
                ),
                NavigationRailDestination(
                  icon: Icon(Icons.flag_outlined),
                  selectedIcon: Icon(Icons.flag),
                  label: Text('Trang'),
                ),
              ],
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
        _scheduled = (results[1] as List<Map<String, dynamic>>).take(5).toList();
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
        padding: const EdgeInsets.all(20),
        children: [
          Wrap(
            spacing: 12,
            runSpacing: 12,
            children: [
              _StatCard(
                label: 'Trang đang hoạt động',
                value: '${stats['active_pages'] ?? 0}',
                icon: Icons.flag,
                color: const Color(0xFF1877F2),
                onTap: widget.onManagePages,
              ),
              _StatCard(
                label: 'Đã đăng',
                value: '${stats['published'] ?? 0}',
                icon: Icons.check_circle,
                color: Colors.green.shade700,
                onTap: widget.onViewPosts,
              ),
              _StatCard(
                label: 'Đã hẹn giờ',
                value: '${stats['scheduled'] ?? 0}',
                icon: Icons.schedule,
                color: Colors.orange.shade700,
                onTap: widget.onViewPosts,
              ),
              _StatCard(
                label: 'Bản nháp',
                value: '${stats['draft'] ?? 0}',
                icon: Icons.drafts,
                color: Colors.blueGrey,
                onTap: widget.onViewPosts,
              ),
              if (needAttention > 0)
                _StatCard(
                  label: 'Cần kiểm tra',
                  value: '$needAttention',
                  icon: Icons.warning_amber_rounded,
                  color: Colors.red.shade700,
                  onTap: widget.onViewPosts,
                ),
            ],
          ),
          const SizedBox(height: 20),
          Card(
            child: Padding(
              padding: const EdgeInsets.all(18),
              child: Row(
                children: [
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          'Sẵn sàng đăng bài?',
                          style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.bold),
                        ),
                        const SizedBox(height: 4),
                        Text(
                          'Tạo bài viết văn bản, nhiều ảnh, video hoặc liên kết lên nhiều Trang cùng lúc.',
                          style: TextStyle(color: Colors.grey.shade600, fontSize: 13),
                        ),
                      ],
                    ),
                  ),
                  const SizedBox(width: 12),
                  FilledButton.icon(
                    onPressed: widget.onNewPost,
                    icon: const Icon(Icons.add),
                    label: const Text('Bài viết mới'),
                  ),
                ],
              ),
            ),
          ),
          const SizedBox(height: 20),
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              Text(
                'Bài viết sắp đăng',
                style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.bold),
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
                child: Center(child: Text('Chưa có bài viết nào được hẹn giờ.')),
              ),
            )
          else
            ..._scheduled.map((p) {
              final raw = p['scheduled_at']?.toString() ?? '';
              final dt = DateTime.tryParse(raw.endsWith('Z') ? raw : '${raw}Z')?.toLocal();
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
                  trailing: Text('${(p['targets'] as List?)?.length ?? 0} Trang'),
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
  final VoidCallback onTap;

  const _StatCard({
    required this.label,
    required this.value,
    required this.icon,
    required this.color,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    return SizedBox(
      width: 170,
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
                  style: const TextStyle(fontSize: 24, fontWeight: FontWeight.bold),
                ),
                const SizedBox(height: 2),
                Text(label, style: TextStyle(color: Colors.grey.shade600, fontSize: 13)),
              ],
            ),
          ),
        ),
      ),
    );
  }
}
