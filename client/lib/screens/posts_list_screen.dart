import 'dart:async';
import 'package:flutter/material.dart';
import '../services/api_service.dart';
import 'composer_screen.dart';

class PostsListScreen extends StatefulWidget {
  const PostsListScreen({super.key});

  @override
  State<PostsListScreen> createState() => _PostsListScreenState();
}

class _PostsListScreenState extends State<PostsListScreen> {
  final _searchController = TextEditingController();
  List<Map<String, dynamic>> _posts = [];
  bool _isLoading = false;
  String _statusFilter = 'all';
  Timer? _pollTimer;

  static const _filters = [
    ('all', 'Tất cả'),
    ('scheduled', 'Đã hẹn giờ'),
    ('published', 'Đã đăng'),
    ('partial', 'Một phần'),
    ('failed', 'Thất bại'),
    ('draft', 'Bản nháp'),
  ];

  @override
  void initState() {
    super.initState();
    _fetchPosts();
  }

  @override
  void dispose() {
    _pollTimer?.cancel();
    _searchController.dispose();
    super.dispose();
  }

  void _syncPolling() {
    final hasPublishing = _posts.any((p) => p['status'] == 'publishing');
    if (hasPublishing) {
      _pollTimer ??= Timer.periodic(const Duration(seconds: 3), (_) {
        _fetchPosts(silent: true);
      });
    } else {
      _pollTimer?.cancel();
      _pollTimer = null;
    }
  }

  Future<void> _fetchPosts({bool silent = false}) async {
    if (!silent) setState(() => _isLoading = true);
    try {
      final posts = await ApiService().getPosts(
        status: _statusFilter,
        search: _searchController.text,
      );
      if (!mounted) return;
      setState(() => _posts = posts);
      _syncPolling();
    } catch (e) {
      if (mounted && !silent) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(
              'Không tải được bài viết: ${ApiService.formatError(e)}',
            ),
          ),
        );
      }
    } finally {
      if (mounted && !silent) setState(() => _isLoading = false);
    }
  }

  DateTime? _parseUtc(dynamic raw) {
    if (raw == null) return null;
    final s = raw.toString();
    final dt = DateTime.tryParse(s.endsWith('Z') ? s : '${s}Z');
    return dt?.toLocal();
  }

  String _formatLocal(DateTime? dt) {
    if (dt == null) return '';
    String two(int n) => n.toString().padLeft(2, '0');
    return '${two(dt.day)}/${two(dt.month)}/${dt.year} ${two(dt.hour)}:${two(dt.minute)}';
  }

  (Color, IconData, String) _statusStyle(String status) {
    switch (status) {
      case 'published':
        return (Colors.green.shade700, Icons.check_circle, 'Đã đăng');
      case 'partial':
        return (Colors.amber.shade800, Icons.warning_amber_rounded, 'Một phần');
      case 'failed':
        return (Colors.red.shade700, Icons.error_outline, 'Thất bại');
      case 'scheduled':
        return (Colors.blue.shade700, Icons.schedule, 'Đã hẹn giờ');
      case 'publishing':
        return (Colors.indigo.shade700, Icons.sync, 'Đang đăng');
      default:
        return (Colors.grey.shade700, Icons.drafts_outlined, 'Bản nháp');
    }
  }

  Future<void> _runAction(
    Future<void> Function() action,
    String successMsg,
  ) async {
    try {
      await action();
      if (!mounted) return;
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(SnackBar(content: Text(successMsg)));
      _fetchPosts();
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text(ApiService.formatError(e))));
      }
    }
  }

  Future<void> _showEngagement(int postId) async {
    try {
      final res = await ApiService().getPostEngagement(postId);
      if (!mounted) return;
      final targets = (res['targets'] as List?) ?? [];
      await showDialog(
        context: context,
        builder: (ctx) => AlertDialog(
          title: const Text('Tương tác bài viết'),
          content: targets.isEmpty
              ? const Text(
                  'Chưa có Trang nào được đăng thành công để xem tương tác.',
                )
              : Column(
                  mainAxisSize: MainAxisSize.min,
                  children: targets.map((t) {
                    if (t['error'] != null) {
                      return ListTile(
                        title: Text(t['page_name']?.toString() ?? 'Trang'),
                        subtitle: Text('Lỗi: ${t['error']}'),
                      );
                    }
                    return ListTile(
                      title: Text(t['page_name']?.toString() ?? 'Trang'),
                      subtitle: Text(
                        'Thích: ${t['likes']}  •  Bình luận: ${t['comments']}  •  Chia sẻ: ${t['shares']}',
                      ),
                    );
                  }).toList(),
                ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(ctx),
              child: const Text('Đóng'),
            ),
          ],
        ),
      );
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text(ApiService.formatError(e))));
      }
    }
  }

  Future<void> _confirmDelete(int postId) async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Xóa bài viết'),
        content: const Text('Xóa bài viết này khỏi lịch sử / lịch đăng?'),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx, false),
            child: const Text('Hủy'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(ctx, true),
            style: FilledButton.styleFrom(backgroundColor: Colors.red),
            child: const Text('Xóa'),
          ),
        ],
      ),
    );
    if (ok == true) {
      await _runAction(
        () => ApiService().deletePost(postId),
        'Đã xóa bài viết.',
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    return Column(
      children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(16, 16, 16, 8),
          child: TextField(
            controller: _searchController,
            decoration: InputDecoration(
              hintText: 'Tìm bài viết theo nội dung...',
              prefixIcon: const Icon(Icons.search),
              suffixIcon: _searchController.text.isNotEmpty
                  ? IconButton(
                      icon: const Icon(Icons.clear),
                      onPressed: () {
                        _searchController.clear();
                        _fetchPosts();
                      },
                    )
                  : null,
            ),
            onSubmitted: (_) => _fetchPosts(),
          ),
        ),
        SizedBox(
          height: 46,
          child: ListView.separated(
            scrollDirection: Axis.horizontal,
            padding: const EdgeInsets.symmetric(horizontal: 16),
            itemCount: _filters.length,
            separatorBuilder: (_, __) => const SizedBox(width: 8),
            itemBuilder: (ctx, i) {
              final (value, label) = _filters[i];
              return ChoiceChip(
                label: Text(label),
                selected: _statusFilter == value,
                onSelected: (_) {
                  setState(() => _statusFilter = value);
                  _fetchPosts();
                },
              );
            },
          ),
        ),
        const SizedBox(height: 8),
        Expanded(
          child: RefreshIndicator(
            onRefresh: _fetchPosts,
            child: _isLoading
                ? const Center(child: CircularProgressIndicator())
                : _posts.isEmpty
                ? ListView(
                    children: const [
                      SizedBox(height: 100),
                      Center(
                        child: Text('Không có bài viết nào phù hợp bộ lọc.'),
                      ),
                    ],
                  )
                : ListView.builder(
                    padding: const EdgeInsets.fromLTRB(16, 4, 16, 20),
                    itemCount: _posts.length,
                    itemBuilder: (ctx, idx) {
                      final post = _posts[idx];
                      final status = post['status']?.toString() ?? 'draft';
                      final (color, icon, label) = _statusStyle(status);
                      final targets = (post['targets'] as List?) ?? [];
                      final scheduledAt = _parseUtc(post['scheduled_at']);
                      final createdAt = _parseUtc(post['created_at']);
                      final mediaUrls =
                          (post['media_paths'] as List?)?.cast<String>() ?? [];
                      final mediaType =
                          post['media_type']?.toString() ?? 'text';
                      final postId = post['id'] as int;

                      return Card(
                        margin: const EdgeInsets.only(bottom: 12),
                        child: Padding(
                          padding: const EdgeInsets.all(16),
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Row(
                                children: [
                                  Container(
                                    padding: const EdgeInsets.symmetric(
                                      horizontal: 10,
                                      vertical: 4,
                                    ),
                                    decoration: BoxDecoration(
                                      color: color.withValues(alpha: 0.12),
                                      borderRadius: BorderRadius.circular(20),
                                    ),
                                    child: Row(
                                      mainAxisSize: MainAxisSize.min,
                                      children: [
                                        Icon(icon, size: 14, color: color),
                                        const SizedBox(width: 4),
                                        Text(
                                          label,
                                          style: TextStyle(
                                            color: color,
                                            fontSize: 12,
                                            fontWeight: FontWeight.w600,
                                          ),
                                        ),
                                      ],
                                    ),
                                  ),
                                  const SizedBox(width: 8),
                                  Chip(
                                    label: Text(
                                      mediaType.toUpperCase(),
                                      style: const TextStyle(fontSize: 11),
                                    ),
                                    visualDensity: VisualDensity.compact,
                                    padding: EdgeInsets.zero,
                                  ),
                                  const Spacer(),
                                  Text(
                                    scheduledAt != null
                                        ? 'Hẹn: ${_formatLocal(scheduledAt)}'
                                        : _formatLocal(createdAt),
                                    style: TextStyle(
                                      fontSize: 12,
                                      color: Colors.grey.shade600,
                                    ),
                                  ),
                                ],
                              ),
                              const SizedBox(height: 10),
                              Text(
                                (post['caption']
                                            ?.toString()
                                            .trim()
                                            .isNotEmpty ??
                                        false)
                                    ? post['caption'].toString()
                                    : '(Không có nội dung)',
                                style: const TextStyle(fontSize: 15),
                              ),
                              if (post['link_url'] != null &&
                                  post['link_url'].toString().isNotEmpty) ...[
                                const SizedBox(height: 6),
                                Text(
                                  post['link_url'].toString(),
                                  style: const TextStyle(
                                    color: Colors.blue,
                                    fontSize: 13,
                                  ),
                                ),
                              ],
                              if (mediaUrls.isNotEmpty &&
                                  mediaType == 'image') ...[
                                const SizedBox(height: 10),
                                SizedBox(
                                  height: 76,
                                  child: ListView.separated(
                                    scrollDirection: Axis.horizontal,
                                    itemCount: mediaUrls.length,
                                    separatorBuilder: (_, __) =>
                                        const SizedBox(width: 8),
                                    itemBuilder: (_, i) => ClipRRect(
                                      borderRadius: BorderRadius.circular(8),
                                      child: Image.network(
                                        mediaUrls[i],
                                        width: 76,
                                        height: 76,
                                        fit: BoxFit.cover,
                                        errorBuilder: (_, __, ___) => Container(
                                          width: 76,
                                          height: 76,
                                          color: Colors.grey.shade200,
                                          child: const Icon(
                                            Icons.broken_image_outlined,
                                          ),
                                        ),
                                      ),
                                    ),
                                  ),
                                ),
                              ],
                              if (targets.isNotEmpty) ...[
                                const SizedBox(height: 12),
                                const Divider(height: 1),
                                const SizedBox(height: 10),
                                ...targets.map((t) {
                                  final tStatus = t['status']?.toString() ?? '';
                                  final tErr = t['error_message']?.toString();
                                  final platform = t['platform'] == 'tiktok'
                                      ? 'TikTok'
                                      : 'Facebook';
                                  final pageName =
                                      t['page_name']?.toString() ??
                                      'Page #${t['social_account_id']}';
                                  final accountLabel = '$platform: $pageName';
                                  return Padding(
                                    padding: const EdgeInsets.only(bottom: 4),
                                    child: Row(
                                      crossAxisAlignment:
                                          CrossAxisAlignment.start,
                                      children: [
                                        Icon(
                                          tStatus == 'published'
                                              ? Icons.check_circle_outline
                                              : tStatus == 'failed'
                                              ? Icons.error_outline
                                              : Icons.schedule,
                                          size: 16,
                                          color: tStatus == 'published'
                                              ? Colors.green
                                              : tStatus == 'failed'
                                              ? Colors.red
                                              : Colors.grey,
                                        ),
                                        const SizedBox(width: 6),
                                        Expanded(
                                          child: Text(
                                            tErr != null && tErr.isNotEmpty
                                                ? '$accountLabel — $tErr'
                                                : t['fb_post_id'] != null
                                                ? '$accountLabel (${platform == 'TikTok' ? 'Publish ID' : 'FB ID'}: ${t['fb_post_id']})'
                                                : '$accountLabel ($tStatus)',
                                            style: TextStyle(
                                              fontSize: 12.5,
                                              color: tStatus == 'failed'
                                                  ? Colors.red.shade700
                                                  : Colors.grey.shade700,
                                            ),
                                          ),
                                        ),
                                      ],
                                    ),
                                  );
                                }),
                              ],
                              const SizedBox(height: 10),
                              Wrap(
                                spacing: 8,
                                runSpacing: 6,
                                children: [
                                  if (status == 'failed' || status == 'partial')
                                    FilledButton.tonalIcon(
                                      onPressed: () => _runAction(
                                        () => ApiService().retryPost(postId),
                                        'Đang đăng lại các Trang bị lỗi...',
                                      ),
                                      icon: const Icon(Icons.refresh, size: 16),
                                      label: const Text('Đăng lại'),
                                    ),
                                  if (status == 'draft' ||
                                      status == 'scheduled')
                                    FilledButton.tonalIcon(
                                      onPressed: () => _runAction(
                                        () => ApiService().publishNow(postId),
                                        'Đã gửi bài để đăng ngay!',
                                      ),
                                      icon: const Icon(Icons.send, size: 16),
                                      label: const Text('Đăng ngay'),
                                    ),
                                  if (status == 'draft' ||
                                      status == 'scheduled' ||
                                      status == 'failed')
                                    OutlinedButton.icon(
                                      onPressed: () async {
                                        final updated =
                                            await Navigator.of(
                                              context,
                                            ).push<bool>(
                                              MaterialPageRoute(
                                                builder: (_) => ComposerScreen(
                                                  existingPost: post,
                                                ),
                                              ),
                                            );
                                        if (updated == true) _fetchPosts();
                                      },
                                      icon: const Icon(
                                        Icons.edit_outlined,
                                        size: 16,
                                      ),
                                      label: const Text('Sửa'),
                                    ),
                                  if (status == 'published' ||
                                      status == 'partial')
                                    OutlinedButton.icon(
                                      onPressed: () => _showEngagement(postId),
                                      icon: const Icon(
                                        Icons.bar_chart,
                                        size: 16,
                                      ),
                                      label: const Text('Tương tác'),
                                    ),
                                  OutlinedButton.icon(
                                    onPressed: () => _runAction(
                                      () => ApiService().duplicatePost(postId),
                                      'Đã nhân bản vào Bản nháp!',
                                    ),
                                    icon: const Icon(Icons.copy, size: 16),
                                    label: const Text('Nhân bản'),
                                  ),
                                  IconButton(
                                    tooltip: 'Xóa bài viết',
                                    icon: const Icon(
                                      Icons.delete_outline,
                                      color: Colors.red,
                                    ),
                                    onPressed: () => _confirmDelete(postId),
                                  ),
                                ],
                              ),
                            ],
                          ),
                        ),
                      );
                    },
                  ),
          ),
        ),
      ],
    );
  }
}
