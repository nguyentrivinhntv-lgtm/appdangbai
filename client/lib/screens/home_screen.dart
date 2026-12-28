import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import '../main.dart';
import '../services/api_service.dart';
import '../services/pwa_helper.dart';
import 'chatbot_screen.dart';
import 'composer_screen.dart';
import 'facebook_connect_screen.dart';
import 'posts_list_screen.dart';
import 'products_screen.dart';

class HomeScreen extends StatefulWidget {
  const HomeScreen({super.key});

  @override
  State<HomeScreen> createState() => _HomeScreenState();
}

class _HomeScreenState extends State<HomeScreen> {
  int _selectedIndex = 0;
  int _refreshSeed = 0;
  bool _showInstallButton = false;

  @override
  void initState() {
    super.initState();
    _syncInstallState();
    PwaHelper.listenStateChange(_syncInstallState);
  }

  void _syncInstallState() {
    final available = kIsWeb && !PwaHelper.isStandalone;
    if (mounted && available != _showInstallButton) {
      setState(() => _showInstallButton = available);
    } else {
      _showInstallButton = available;
    }
  }

  Future<void> _installPwa() async {
    if (PwaHelper.canInstall) {
      await PwaHelper.promptInstall();
      _syncInstallState();
      return;
    }
    if (!mounted) return;
    await showDialog(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Row(
          children: [
            Icon(Icons.download_rounded, size: 20, color: AppColors.ink),
            SizedBox(width: 8),
            Expanded(
              child: Text(
                'Cài ĐăngBài Studio về máy',
                style: TextStyle(fontSize: 16, fontWeight: FontWeight.w700),
              ),
            ),
          ],
        ),
        content: const Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              '1. Android (Chrome / Edge):',
              style: TextStyle(fontWeight: FontWeight.w700, fontSize: 13.5),
            ),
            SizedBox(height: 2),
            Text(
              'Bấm menu ⋮ ở góc trên bên phải → chọn "Cài đặt ứng dụng" hoặc "Thêm vào màn hình chính".',
              style: TextStyle(fontSize: 13, color: AppColors.inkSecondary),
            ),
            SizedBox(height: 12),
            Text(
              '2. iPhone / iPad (Safari):',
              style: TextStyle(fontWeight: FontWeight.w700, fontSize: 13.5),
            ),
            SizedBox(height: 2),
            Text(
              'Bấm nút Chia sẻ (ô vuông có mũi tên lên ở dưới) → chọn "Thêm vào Màn hình chính".',
              style: TextStyle(fontSize: 13, color: AppColors.inkSecondary),
            ),
            SizedBox(height: 12),
            Text(
              '3. Đang mở bằng Zalo / Messenger / Facebook?',
              style: TextStyle(fontWeight: FontWeight.w700, fontSize: 13.5),
            ),
            SizedBox(height: 2),
            Text(
              'Bấm ⋮ / ⋯ ở góc trên → chọn "Mở bằng trình duyệt" (Chrome hoặc Safari) rồi thực hiện bước 1 hoặc 2.',
              style: TextStyle(fontSize: 13, color: AppColors.inkSecondary),
            ),
          ],
        ),
        actions: [
          FilledButton(
            onPressed: () => Navigator.pop(ctx),
            child: const Text('Đã hiểu'),
          ),
        ],
      ),
    );
  }

  void _goToTab(int index, {bool refresh = false}) {
    setState(() {
      _selectedIndex = index;
      if (refresh) _refreshSeed++;
    });
  }

  static const _navItems = [
    (Icons.grid_view_outlined, Icons.grid_view_rounded, 'Tổng quan'),
    (Icons.edit_outlined, Icons.edit, 'Soạn bài'),
    (Icons.article_outlined, Icons.article, 'Bài viết'),
    (Icons.chat_bubble_outline_rounded, Icons.chat_bubble_rounded, 'Chatbot'),
    (Icons.chair_outlined, Icons.chair_rounded, 'Sản phẩm'),
    (Icons.tune_outlined, Icons.tune, 'Trang & Cài đặt'),
  ];

  static const _titles = [
    'Tổng quan',
    'Soạn bài viết',
    'Bài viết & Lịch đăng',
    'Chatbot tự động',
    'Danh mục sản phẩm',
    'Trang & Cài đặt',
  ];

  @override
  Widget build(BuildContext context) {
    final width = MediaQuery.of(context).size.width;
    final isWide = width >= 860;
    final isCompact = width < 480;

    final pages = [
      _DashboardTab(
        key: ValueKey('dash_$_refreshSeed'),
        onNewPost: () => _goToTab(1),
        onViewPosts: () => _goToTab(2),
        onManagePages: () => _goToTab(5),
      ),
      ComposerScreen(
        key: ValueKey('compose_$_refreshSeed'),
        onPostSaved: () => _goToTab(2, refresh: true),
      ),
      PostsListScreen(key: ValueKey('posts_$_refreshSeed')),
      ChatbotScreen(key: ValueKey('chatbot_$_refreshSeed')),
      ProductsScreen(key: ValueKey('products_$_refreshSeed')),
      FacebookConnectScreen(
        key: ValueKey('pages_$_refreshSeed'),
        onPagesChanged: () => setState(() => _refreshSeed++),
      ),
    ];

    return Scaffold(
      backgroundColor: AppColors.canvas,
      body: Row(
        children: [
          if (isWide)
            _DesktopSidebar(
              selectedIndex: _selectedIndex,
              items: _navItems,
              onSelect: (i) => setState(() => _selectedIndex = i),
              onQuickCompose: () => _goToTab(1),
              canInstallPwa: _showInstallButton,
              onInstallPwa: _installPwa,
            ),
          Expanded(
            child: Column(
              children: [
                // Crisp minimal top header bar
                Container(
                  height: 58,
                  padding: EdgeInsets.symmetric(horizontal: isCompact ? 12 : 24),
                  decoration: const BoxDecoration(
                    color: AppColors.canvas,
                    border: Border(
                      bottom: BorderSide(color: AppColors.border),
                    ),
                  ),
                  child: Row(
                    children: [
                      if (!isWide) ...[
                        const _BrandMark(size: 26),
                        const SizedBox(width: 8),
                      ],
                      Expanded(
                        child: Text(
                          _titles[_selectedIndex],
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: TextStyle(
                            fontSize: isCompact ? 14.5 : 16,
                            fontWeight: FontWeight.w700,
                            color: AppColors.ink,
                            letterSpacing: -0.2,
                          ),
                        ),
                      ),
                      const SizedBox(width: 8),
                      if (!isWide && _showInstallButton) ...[
                        FilledButton.icon(
                          onPressed: _installPwa,
                          style: FilledButton.styleFrom(
                            padding: const EdgeInsets.symmetric(
                              horizontal: 10,
                              vertical: 8,
                            ),
                            backgroundColor: AppColors.ink,
                            foregroundColor: Colors.white,
                          ),
                          icon: const Icon(Icons.download_rounded, size: 15),
                          label: const Text(
                            'Cài app',
                            style: TextStyle(fontSize: 12),
                          ),
                        ),
                        const SizedBox(width: 6),
                      ],
                      if (isCompact)
                        IconButton(
                          tooltip: 'Làm mới',
                          onPressed: () => setState(() => _refreshSeed++),
                          style: IconButton.styleFrom(
                            backgroundColor: AppColors.surface,
                            side: const BorderSide(color: AppColors.border),
                            shape: RoundedRectangleBorder(
                              borderRadius: BorderRadius.circular(8),
                            ),
                          ),
                          icon: const Icon(Icons.refresh_rounded, size: 18),
                        )
                      else
                        OutlinedButton.icon(
                          onPressed: () => setState(() => _refreshSeed++),
                          style: OutlinedButton.styleFrom(
                            padding: const EdgeInsets.symmetric(
                              horizontal: 12,
                              vertical: 8,
                            ),
                            side: const BorderSide(color: AppColors.border),
                            backgroundColor: AppColors.surface,
                          ),
                          icon: const Icon(Icons.refresh_rounded, size: 16),
                          label: const Text(
                            'Làm mới',
                            style: TextStyle(fontSize: 12.5),
                          ),
                        ),
                    ],
                  ),
                ),
                Expanded(
                  child: Center(
                    child: ConstrainedBox(
                      constraints: const BoxConstraints(maxWidth: 980),
                      child: pages[_selectedIndex],
                    ),
                  ),
                ),
              ],
            ),
          ),
        ],
      ),
      bottomNavigationBar: isWide
          ? null
          : Container(
              decoration: const BoxDecoration(
                color: AppColors.surface,
                border: Border(top: BorderSide(color: AppColors.border)),
              ),
              child: NavigationBar(
                backgroundColor: AppColors.surface,
                surfaceTintColor: Colors.transparent,
                indicatorColor: const Color(0xFFEAE8E2),
                height: 64,
                selectedIndex: _selectedIndex,
                onDestinationSelected: (i) =>
                    setState(() => _selectedIndex = i),
                destinations: const [
                  NavigationDestination(
                    icon: Icon(Icons.grid_view_outlined),
                    selectedIcon: Icon(Icons.grid_view_rounded),
                    label: 'Tổng quan',
                  ),
                  NavigationDestination(
                    icon: Icon(Icons.edit_outlined),
                    selectedIcon: Icon(Icons.edit),
                    label: 'Soạn bài',
                  ),
                  NavigationDestination(
                    icon: Icon(Icons.article_outlined),
                    selectedIcon: Icon(Icons.article),
                    label: 'Bài viết',
                  ),
                  NavigationDestination(
                    icon: Icon(Icons.chat_bubble_outline_rounded),
                    selectedIcon: Icon(Icons.chat_bubble_rounded),
                    label: 'Chatbot',
                  ),
                  NavigationDestination(
                    icon: Icon(Icons.chair_outlined),
                    selectedIcon: Icon(Icons.chair_rounded),
                    label: 'Sản phẩm',
                  ),
                  NavigationDestination(
                    icon: Icon(Icons.tune_outlined),
                    selectedIcon: Icon(Icons.tune),
                    label: 'Trang',
                  ),
                ],
              ),
            ),
    );
  }
}

class _BrandMark extends StatelessWidget {
  final double size;
  const _BrandMark({this.size = 28});

  @override
  Widget build(BuildContext context) {
    return Container(
      width: size,
      height: size,
      decoration: BoxDecoration(
        color: AppColors.ink,
        borderRadius: BorderRadius.circular(7),
      ),
      alignment: Alignment.center,
      child: Text(
        'Đ',
        style: TextStyle(
          color: Colors.white,
          fontSize: size * 0.56,
          fontWeight: FontWeight.w800,
          height: 1,
        ),
      ),
    );
  }
}

class _DesktopSidebar extends StatelessWidget {
  final int selectedIndex;
  final List<(IconData, IconData, String)> items;
  final ValueChanged<int> onSelect;
  final VoidCallback onQuickCompose;
  final bool canInstallPwa;
  final VoidCallback onInstallPwa;

  const _DesktopSidebar({
    required this.selectedIndex,
    required this.items,
    required this.onSelect,
    required this.onQuickCompose,
    required this.canInstallPwa,
    required this.onInstallPwa,
  });

  @override
  Widget build(BuildContext context) {
    return Container(
      width: 224,
      decoration: const BoxDecoration(
        color: AppColors.sidebar,
        border: Border(right: BorderSide(color: Color(0xFFE0DDD5))),
      ),
      padding: const EdgeInsets.fromLTRB(14, 16, 14, 16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 4),
            child: Row(
              children: [
                const _BrandMark(size: 28),
                const SizedBox(width: 10),
                const Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        'ĐăngBài',
                        style: TextStyle(
                          fontSize: 15,
                          fontWeight: FontWeight.w800,
                          color: AppColors.ink,
                          letterSpacing: -0.3,
                        ),
                      ),
                      Text(
                        'Facebook & TikTok',
                        style: TextStyle(
                          fontSize: 11,
                          color: AppColors.inkMuted,
                        ),
                      ),
                    ],
                  ),
                ),
              ],
            ),
          ),
          const SizedBox(height: 18),
          FilledButton.icon(
            onPressed: onQuickCompose,
            style: FilledButton.styleFrom(
              padding: const EdgeInsets.symmetric(vertical: 11),
              shape: RoundedRectangleBorder(
                borderRadius: BorderRadius.circular(8),
              ),
            ),
            icon: const Icon(Icons.add, size: 17),
            label: const Text('Tạo bài mới'),
          ),
          const SizedBox(height: 18),
          const Padding(
            padding: EdgeInsets.symmetric(horizontal: 10, vertical: 4),
            child: Text(
              'KHÔNG GIAN LÀM VIỆC',
              style: TextStyle(
                fontSize: 10.5,
                fontWeight: FontWeight.w700,
                letterSpacing: 0.7,
                color: AppColors.inkMuted,
              ),
            ),
          ),
          const SizedBox(height: 4),
          ...List.generate(items.length, (i) {
            final (icon, activeIcon, label) = items[i];
            final active = selectedIndex == i;
            return Padding(
              padding: const EdgeInsets.only(bottom: 2),
              child: InkWell(
                borderRadius: BorderRadius.circular(8),
                onTap: () => onSelect(i),
                child: Container(
                  padding: const EdgeInsets.symmetric(
                    horizontal: 10,
                    vertical: 9,
                  ),
                  decoration: BoxDecoration(
                    color: active ? AppColors.surface : Colors.transparent,
                    borderRadius: BorderRadius.circular(8),
                    border: active
                        ? Border.all(color: AppColors.border)
                        : Border.all(color: Colors.transparent),
                  ),
                  child: Row(
                    children: [
                      Icon(
                        active ? activeIcon : icon,
                        size: 18,
                        color: active
                            ? AppColors.ink
                            : AppColors.inkSecondary,
                      ),
                      const SizedBox(width: 10),
                      Text(
                        label,
                        style: TextStyle(
                          fontSize: 13.5,
                          fontWeight:
                              active ? FontWeight.w600 : FontWeight.w500,
                          color: active
                              ? AppColors.ink
                              : AppColors.inkSecondary,
                        ),
                      ),
                    ],
                  ),
                ),
              ),
            );
          }),
          const Spacer(),
          if (canInstallPwa) ...[
            OutlinedButton.icon(
              onPressed: onInstallPwa,
              style: OutlinedButton.styleFrom(
                backgroundColor: AppColors.surface,
                side: const BorderSide(color: AppColors.borderStrong),
                padding: const EdgeInsets.symmetric(vertical: 10),
                shape: RoundedRectangleBorder(
                  borderRadius: BorderRadius.circular(8),
                ),
              ),
              icon: const Icon(Icons.download_rounded, size: 16),
              label: const Text(
                'Cài ứng dụng',
                style: TextStyle(fontSize: 12.5),
              ),
            ),
            const SizedBox(height: 12),
          ],
          const Divider(),
          const SizedBox(height: 10),
          const Padding(
            padding: EdgeInsets.symmetric(horizontal: 8),
            child: Text(
              'ĐăngBài Studio v2',
              style: TextStyle(fontSize: 11.5, color: AppColors.inkMuted),
            ),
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
            .take(6)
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
      return const Center(
        child: SizedBox(
          width: 24,
          height: 24,
          child: CircularProgressIndicator(strokeWidth: 2),
        ),
      );
    }
    if (_error != null) {
      return Center(
        child: Padding(
          padding: const EdgeInsets.all(24),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              const Icon(Icons.cloud_off_outlined, size: 36, color: AppColors.inkMuted),
              const SizedBox(height: 12),
              Text(
                _error!,
                textAlign: TextAlign.center,
                style: const TextStyle(color: AppColors.inkSecondary),
              ),
              const SizedBox(height: 14),
              FilledButton(onPressed: _load, child: const Text('Thử lại')),
            ],
          ),
        ),
      );
    }

    final stats = _stats ?? {};
    final needAttention = (stats['failed'] ?? 0) + (stats['partial'] ?? 0);

    return RefreshIndicator(
      onRefresh: _load,
      child: ListView(
        padding: const EdgeInsets.fromLTRB(28, 28, 28, 36),
        children: [
          // Clean editorial greeting row (no giant purple gradient box)
          Row(
            crossAxisAlignment: CrossAxisAlignment.end,
            children: [
              const Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      'Tình hình đăng bài hôm nay',
                      style: TextStyle(
                        fontSize: 22,
                        fontWeight: FontWeight.w700,
                        letterSpacing: -0.5,
                        color: AppColors.ink,
                      ),
                    ),
                    SizedBox(height: 4),
                    Text(
                      'Theo dõi lịch đăng, trạng thái các kênh Facebook và TikTok tại một nơi.',
                      style: TextStyle(
                        fontSize: 13.5,
                        color: AppColors.inkSecondary,
                      ),
                    ),
                  ],
                ),
              ),
              const SizedBox(width: 16),
              FilledButton.icon(
                onPressed: widget.onNewPost,
                icon: const Icon(Icons.add, size: 17),
                label: const Text('Soạn bài mới'),
              ),
            ],
          ),
          const SizedBox(height: 24),

          // Unified metric strip with subtle hairline dividers
          Card(
            child: LayoutBuilder(
              builder: (context, constraints) {
                final metrics = [
                  ('Kênh đang bật', '${stats['active_pages'] ?? 0}', AppColors.accent, widget.onManagePages),
                  ('Đã đăng', '${stats['published'] ?? 0}', AppColors.success, widget.onViewPosts),
                  ('Đang hẹn giờ', '${stats['scheduled'] ?? 0}', AppColors.warning, widget.onViewPosts),
                  ('Bản nháp', '${stats['draft'] ?? 0}', AppColors.inkMuted, widget.onViewPosts),
                ];

                if (constraints.maxWidth < 580) {
                  return Wrap(
                    children: metrics.map((m) {
                      return SizedBox(
                        width: constraints.maxWidth / 2,
                        child: _MetricCell(
                          label: m.$1,
                          value: m.$2,
                          dotColor: m.$3,
                          onTap: m.$4,
                        ),
                      );
                    }).toList(),
                  );
                }

                return IntrinsicHeight(
                  child: Row(
                    children: List.generate(metrics.length * 2 - 1, (idx) {
                      if (idx.isOdd) {
                        return const VerticalDivider(width: 1);
                      }
                      final m = metrics[idx ~/ 2];
                      return Expanded(
                        child: _MetricCell(
                          label: m.$1,
                          value: m.$2,
                          dotColor: m.$3,
                          onTap: m.$4,
                        ),
                      );
                    }),
                  ),
                );
              },
            ),
          ),

          if (needAttention > 0) ...[
            const SizedBox(height: 12),
            InkWell(
              borderRadius: BorderRadius.circular(10),
              onTap: widget.onViewPosts,
              child: Container(
                padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
                decoration: BoxDecoration(
                  color: const Color(0xFFFEF2F2),
                  borderRadius: BorderRadius.circular(10),
                  border: Border.all(color: const Color(0xFFFECACA)),
                ),
                child: Row(
                  children: [
                    const Icon(
                      Icons.error_outline,
                      size: 18,
                      color: AppColors.danger,
                    ),
                    const SizedBox(width: 10),
                    Expanded(
                      child: Text(
                        'Có $needAttention bài đăng cần kiểm tra lại (lỗi hoặc đăng một phần).',
                        style: const TextStyle(
                          fontSize: 13,
                          fontWeight: FontWeight.w500,
                          color: AppColors.danger,
                        ),
                      ),
                    ),
                    const Text(
                      'Xem ngay →',
                      style: TextStyle(
                        fontSize: 12.5,
                        fontWeight: FontWeight.w600,
                        color: AppColors.danger,
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ],

          const SizedBox(height: 28),

          // Scheduled posts table card
          Row(
            children: [
              const Text(
                'Lịch đăng sắp tới',
                style: TextStyle(
                  fontSize: 15,
                  fontWeight: FontWeight.w700,
                  color: AppColors.ink,
                ),
              ),
              const SizedBox(width: 8),
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 2),
                decoration: BoxDecoration(
                  color: const Color(0xFFEAE8E2),
                  borderRadius: BorderRadius.circular(5),
                ),
                child: Text(
                  '${_scheduled.length}',
                  style: const TextStyle(
                    fontSize: 11.5,
                    fontWeight: FontWeight.w600,
                    color: AppColors.inkSecondary,
                  ),
                ),
              ),
              const Spacer(),
              TextButton(
                onPressed: widget.onViewPosts,
                child: const Text('Xem tất cả'),
              ),
            ],
          ),
          const SizedBox(height: 10),
          Card(
            child: _scheduled.isEmpty
                ? Padding(
                    padding: const EdgeInsets.symmetric(
                      horizontal: 24,
                      vertical: 38,
                    ),
                    child: Column(
                      children: [
                        const Icon(
                          Icons.event_note_outlined,
                          size: 28,
                          color: AppColors.inkMuted,
                        ),
                        const SizedBox(height: 10),
                        const Text(
                          'Chưa có bài viết nào được hẹn giờ',
                          style: TextStyle(
                            fontSize: 14,
                            fontWeight: FontWeight.w600,
                            color: AppColors.ink,
                          ),
                        ),
                        const SizedBox(height: 4),
                        const Text(
                          'Tạo bài viết mới và chọn thời gian đăng tự động.',
                          style: TextStyle(
                            fontSize: 13,
                            color: AppColors.inkMuted,
                          ),
                        ),
                        const SizedBox(height: 14),
                        OutlinedButton(
                          onPressed: widget.onNewPost,
                          child: const Text('Lên lịch bài đầu tiên'),
                        ),
                      ],
                    ),
                  )
                : Column(
                    children: List.generate(_scheduled.length * 2 - 1, (idx) {
                      if (idx.isOdd) return const Divider(height: 1);
                      final p = _scheduled[idx ~/ 2];
                      final raw = p['scheduled_at']?.toString() ?? '';
                      final dt = DateTime.tryParse(
                        raw.endsWith('Z') ? raw : '${raw}Z',
                      )?.toLocal();
                      final timeLabel = dt != null
                          ? '${dt.day.toString().padLeft(2, '0')}/${dt.month.toString().padLeft(2, '0')} · ${dt.hour.toString().padLeft(2, '0')}:${dt.minute.toString().padLeft(2, '0')}'
                          : '—';
                      final targetCount = (p['targets'] as List?)?.length ?? 0;

                      return InkWell(
                        onTap: widget.onViewPosts,
                        child: Padding(
                          padding: const EdgeInsets.symmetric(
                            horizontal: 18,
                            vertical: 14,
                          ),
                          child: Row(
                            children: [
                              Container(
                                width: 8,
                                height: 8,
                                decoration: const BoxDecoration(
                                  color: AppColors.warning,
                                  shape: BoxShape.circle,
                                ),
                              ),
                              const SizedBox(width: 14),
                              Expanded(
                                child: Text(
                                  p['caption']?.toString().trim().isNotEmpty == true
                                      ? p['caption'].toString().replaceAll('\n', ' ')
                                      : '(Bài viết kèm media)',
                                  maxLines: 1,
                                  overflow: TextOverflow.ellipsis,
                                  style: const TextStyle(
                                    fontSize: 13.5,
                                    fontWeight: FontWeight.w500,
                                    color: AppColors.ink,
                                  ),
                                ),
                              ),
                              const SizedBox(width: 16),
                              Text(
                                timeLabel,
                                style: const TextStyle(
                                  fontSize: 12.5,
                                  color: AppColors.inkSecondary,
                                  fontFeatures: [FontFeature.tabularFigures()],
                                ),
                              ),
                              const SizedBox(width: 14),
                              Container(
                                padding: const EdgeInsets.symmetric(
                                  horizontal: 8,
                                  vertical: 3,
                                ),
                                decoration: BoxDecoration(
                                  color: AppColors.surfaceMuted,
                                  borderRadius: BorderRadius.circular(5),
                                  border: Border.all(color: AppColors.border),
                                ),
                                child: Text(
                                  '$targetCount kênh',
                                  style: const TextStyle(
                                    fontSize: 11.5,
                                    color: AppColors.inkSecondary,
                                    fontWeight: FontWeight.w500,
                                  ),
                                ),
                              ),
                            ],
                          ),
                        ),
                      );
                    }),
                  ),
          ),
        ],
      ),
    );
  }
}

class _MetricCell extends StatelessWidget {
  final String label;
  final String value;
  final Color dotColor;
  final VoidCallback onTap;

  const _MetricCell({
    required this.label,
    required this.value,
    required this.dotColor,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    return InkWell(
      onTap: onTap,
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 18),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Container(
                  width: 7,
                  height: 7,
                  decoration: BoxDecoration(
                    color: dotColor,
                    shape: BoxShape.circle,
                  ),
                ),
                const SizedBox(width: 8),
                Text(
                  label,
                  style: const TextStyle(
                    fontSize: 12.5,
                    color: AppColors.inkSecondary,
                    fontWeight: FontWeight.w500,
                  ),
                ),
              ],
            ),
            const SizedBox(height: 10),
            Text(
              value,
              style: const TextStyle(
                fontSize: 28,
                fontWeight: FontWeight.w700,
                letterSpacing: -0.8,
                color: AppColors.ink,
                fontFeatures: [FontFeature.tabularFigures()],
              ),
            ),
          ],
        ),
      ),
    );
  }
}
