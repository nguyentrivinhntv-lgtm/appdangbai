import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter_web_auth_2/flutter_web_auth_2.dart';
import '../services/api_service.dart';
import 'login_register_screen.dart';

class FacebookConnectScreen extends StatefulWidget {
  final VoidCallback? onPagesChanged;

  const FacebookConnectScreen({super.key, this.onPagesChanged});

  @override
  State<FacebookConnectScreen> createState() => _FacebookConnectScreenState();
}

class _FacebookConnectScreenState extends State<FacebookConnectScreen> {
  List<Map<String, dynamic>> _pages = [];
  List<Map<String, dynamic>> _tiktokAccounts = [];
  Map<String, dynamic>? _user;
  String _currentBaseUrl = '';
  bool _isLoading = false;
  bool _isConnecting = false;

  @override
  void initState() {
    super.initState();
    _loadAll();
  }

  Future<void> _loadAll() async {
    setState(() => _isLoading = true);
    try {
      final results = await Future.wait([
        ApiService().getPages(includeInactive: true),
        ApiService().getAccounts(includeInactive: true),
        ApiService().getMe(),
        ApiService().getBaseUrl(),
      ]);
      if (!mounted) return;
      setState(() {
        _pages = results[0] as List<Map<String, dynamic>>;
        _tiktokAccounts = (results[1] as List<Map<String, dynamic>>)
            .where((account) => account['platform'] == 'tiktok')
            .toList();
        _user = results[2] as Map<String, dynamic>;
        _currentBaseUrl = results[3] as String;
      });
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(
              'Không tải được cài đặt: ${ApiService.formatError(e)}',
            ),
          ),
        );
      }
    } finally {
      if (mounted) setState(() => _isLoading = false);
    }
  }

  String _effectiveRedirectUri() {
    if (kIsWeb) {
      return '${Uri.base.origin}/auth.html';
    }
    return 'fbautopost://auth';
  }

  Future<void> _connectTikTok() async {
    if (!kIsWeb) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text(
            'Kết nối TikTok hiện cần Flutter Web và redirect URI HTTPS đã đăng ký.',
          ),
        ),
      );
      return;
    }

    setState(() => _isConnecting = true);
    try {
      final redirectUri = '${Uri.base.origin}/auth.html';
      final login = await ApiService().getTikTokLoginUrl(
        redirectUri: redirectUri,
      );
      final result = await FlutterWebAuth2.authenticate(
        url: login['url'] as String,
        callbackUrlScheme: Uri.base.scheme,
      );
      final uri = Uri.parse(result);
      final code = uri.queryParameters['code'];
      final state = uri.queryParameters['state'];
      if (code == null || code.isEmpty || state == null || state.isEmpty) {
        throw Exception('Không nhận được mã hoặc state xác thực từ TikTok.');
      }

      final resultData = await ApiService().completeTikTokCallback(
        code,
        state: state,
        redirectUri: login['redirect_uri'] as String,
      );
      if (!mounted) return;
      final account = Map<String, dynamic>.from(resultData['account'] as Map);
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            'Đã kết nối TikTok: ${account['page_name'] ?? 'tài khoản'}',
          ),
        ),
      );
      await _loadAll();
      widget.onPagesChanged?.call();
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(
              'Kết nối TikTok thất bại: ${ApiService.formatError(e)}',
            ),
          ),
        );
      }
    } finally {
      if (mounted) setState(() => _isConnecting = false);
    }
  }

  Future<void> _toggleTikTokAccount(
    Map<String, dynamic> account,
    bool active,
  ) async {
    try {
      await ApiService().toggleAccountActive(account['id'] as int, active);
      await _loadAll();
      widget.onPagesChanged?.call();
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text(ApiService.formatError(e))));
      }
    }
  }

  Future<void> _disconnectTikTokAccount(Map<String, dynamic> account) async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Ngắt kết nối TikTok'),
        content: Text('Xóa "${account['page_name']}" khỏi tài khoản này?'),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx, false),
            child: const Text('Hủy'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(ctx, true),
            style: FilledButton.styleFrom(backgroundColor: Colors.red),
            child: const Text('Ngắt kết nối'),
          ),
        ],
      ),
    );
    if (confirmed != true) return;
    try {
      await ApiService().disconnectAccount(account['id'] as int);
      await _loadAll();
      widget.onPagesChanged?.call();
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text(ApiService.formatError(e))));
      }
    }
  }

  Future<void> _connectFacebook() async {
    setState(() => _isConnecting = true);
    try {
      final res = await ApiService().getFacebookLoginUrl();
      final authUrl = res['url'] as String;
      final redirectUri =
          res['redirect_uri']?.toString() ?? _effectiveRedirectUri();

      final result = await FlutterWebAuth2.authenticate(
        url: authUrl,
        callbackUrlScheme: kIsWeb ? Uri.base.scheme : 'fbautopost',
      );

      final uri = Uri.parse(result);
      final code = uri.queryParameters['code'];
      final state = uri.queryParameters['state'];
      if (code == null || code.isEmpty) {
        throw Exception('Không nhận được mã xác thực (code) từ Facebook.');
      }

      final cbRes = await ApiService().completeFacebookCallback(
        code,
        state: state,
        redirectUri: redirectUri,
      );
      if (!mounted) return;
      final count = cbRes['count'] ?? 0;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Đã kết nối thành công $count Trang Facebook!')),
      );
      await _loadAll();
      widget.onPagesChanged?.call();
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(
              'Kết nối Facebook thất bại: ${ApiService.formatError(e)}',
            ),
          ),
        );
      }
    } finally {
      if (mounted) setState(() => _isConnecting = false);
    }
  }

  Future<void> _manualCodeConnect() async {
    final controller = TextEditingController();
    final redirectUri = _effectiveRedirectUri();
    Map<String, dynamic>? loginInfo;
    try {
      loginInfo = await ApiService().getFacebookLoginUrl(
        redirectUri: redirectUri,
      );
    } catch (_) {}

    if (!mounted) return;
    await showDialog(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Nhập callback OAuth thủ công'),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            if (loginInfo != null) ...[
              const Text(
                '1. Mở đường dẫn OAuth này trên trình duyệt:',
                style: TextStyle(fontSize: 12),
              ),
              const SizedBox(height: 4),
              SelectableText(
                loginInfo['url'] as String,
                style: const TextStyle(fontSize: 11, color: Colors.blue),
              ),
              const SizedBox(height: 12),
            ],
            const Text(
              '2. Dán đường dẫn callback (có ?code=...) hoặc mã code:',
            ),
            const SizedBox(height: 8),
            TextField(
              controller: controller,
              decoration: const InputDecoration(
                hintText: 'http://localhost:3000/auth.html?code=...',
              ),
              maxLines: 2,
            ),
          ],
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx),
            child: const Text('Hủy'),
          ),
          FilledButton(
            onPressed: () async {
              final raw = controller.text.trim();
              if (raw.isEmpty) return;
              String code = raw;
              String? state;
              if (raw.startsWith('http')) {
                final uri = Uri.tryParse(raw);
                code = uri?.queryParameters['code'] ?? '';
                state = uri?.queryParameters['state'];
              }
              if (code.isEmpty) return;
              Navigator.pop(ctx);
              try {
                await ApiService().completeFacebookCallback(
                  code,
                  state: state,
                  redirectUri: redirectUri,
                );
                if (mounted) {
                  ScaffoldMessenger.of(context).showSnackBar(
                    const SnackBar(
                      content: Text('Đã kết nối các Trang thành công!'),
                    ),
                  );
                  _loadAll();
                  widget.onPagesChanged?.call();
                }
              } catch (e) {
                if (mounted) {
                  ScaffoldMessenger.of(context).showSnackBar(
                    SnackBar(content: Text(ApiService.formatError(e))),
                  );
                }
              }
            },
            child: const Text('Kết nối'),
          ),
        ],
      ),
    );
  }

  Future<void> _togglePage(Map<String, dynamic> page, bool active) async {
    try {
      await ApiService().togglePageActive(page['id'] as int, active);
      await _loadAll();
      widget.onPagesChanged?.call();
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text(ApiService.formatError(e))));
      }
    }
  }

  Future<void> _verifyPage(Map<String, dynamic> page) async {
    try {
      final res = await ApiService().verifyPage(page['id'] as int);
      if (!mounted) return;
      final valid = res['valid'] == true;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            valid
                ? 'Token hợp lệ cho ${res['page']?['name'] ?? page['page_name']}'
                : 'Token không hợp lệ: ${res['error']}',
          ),
          backgroundColor: valid ? Colors.green.shade700 : Colors.red.shade700,
        ),
      );
      if (valid) _loadAll();
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text(ApiService.formatError(e))));
      }
    }
  }

  Future<void> _disconnectPage(Map<String, dynamic> page) async {
    final confirm = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Ngắt kết nối Trang'),
        content: Text('Xóa "${page['page_name']}" khỏi tài khoản này?'),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx, false),
            child: const Text('Hủy'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(ctx, true),
            style: FilledButton.styleFrom(backgroundColor: Colors.red),
            child: const Text('Ngắt kết nối'),
          ),
        ],
      ),
    );
    if (confirm != true) return;
    try {
      await ApiService().disconnectPage(page['id'] as int);
      await _loadAll();
      widget.onPagesChanged?.call();
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text(ApiService.formatError(e))));
      }
    }
  }

  Future<void> _editServerUrl() async {
    final controller = TextEditingController(text: _currentBaseUrl);
    await showDialog(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('URL máy chủ Backend'),
        content: TextField(
          controller: controller,
          decoration: const InputDecoration(labelText: 'Địa chỉ máy chủ'),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx),
            child: const Text('Hủy'),
          ),
          FilledButton(
            onPressed: () async {
              await ApiService().setBaseUrl(controller.text);
              if (ctx.mounted) Navigator.pop(ctx);
              _loadAll();
            },
            child: const Text('Lưu'),
          ),
        ],
      ),
    );
  }

  Future<void> _logout() async {
    await ApiService().logout();
    if (!mounted) return;
    Navigator.of(context).pushAndRemoveUntil(
      MaterialPageRoute(builder: (_) => const LoginRegisterScreen()),
      (_) => false,
    );
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return RefreshIndicator(
      onRefresh: _loadAll,
      child: ListView(
        padding: const EdgeInsets.all(20),
        children: [
          // Account & Server Card
          Card(
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      CircleAvatar(
                        backgroundColor: theme.colorScheme.primaryContainer,
                        child: Icon(
                          Icons.person,
                          color: theme.colorScheme.primary,
                        ),
                      ),
                      const SizedBox(width: 12),
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              _user?['email'] ?? 'Người dùng',
                              style: theme.textTheme.titleMedium?.copyWith(
                                fontWeight: FontWeight.w600,
                              ),
                            ),
                            Text(
                              'Máy chủ: $_currentBaseUrl',
                              style: theme.textTheme.bodySmall?.copyWith(
                                color: Colors.grey.shade600,
                              ),
                            ),
                          ],
                        ),
                      ),
                      IconButton(
                        tooltip: 'Cài đặt máy chủ',
                        icon: const Icon(Icons.settings_outlined),
                        onPressed: _editServerUrl,
                      ),
                      IconButton(
                        tooltip: 'Đăng xuất',
                        icon: const Icon(Icons.logout, color: Colors.red),
                        onPressed: _logout,
                      ),
                    ],
                  ),
                ],
              ),
            ),
          ),
          const SizedBox(height: 16),

          Card(
            child: Padding(
              padding: const EdgeInsets.all(18),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    'Tài khoản TikTok',
                    style: theme.textTheme.titleMedium?.copyWith(
                      fontWeight: FontWeight.bold,
                    ),
                  ),
                  const SizedBox(height: 6),
                  Text(
                    'MVP đăng video trực tiếp ở chế độ Chỉ mình tôi. TikTok yêu cầu app được cấp quyền video.publish; app chưa qua Audit chỉ được đăng riêng tư.',
                    style: theme.textTheme.bodySmall?.copyWith(
                      color: Colors.grey.shade700,
                    ),
                  ),
                  const SizedBox(height: 12),
                  FilledButton.icon(
                    onPressed: _isConnecting ? null : _connectTikTok,
                    icon: const Icon(Icons.music_note),
                    label: Text(
                      _tiktokAccounts.isEmpty
                          ? 'Kết nối TikTok'
                          : 'Thêm tài khoản TikTok',
                    ),
                  ),
                  if (_tiktokAccounts.isNotEmpty) ...[
                    const SizedBox(height: 6),
                    Text(
                      'Mẹo: muốn thêm nick khác, hãy chuyển/đăng xuất nick cũ trên tiktok.com hoặc chọn "Đổi tài khoản" trong cửa sổ TikTok. Nếu dùng Sandbox, nhớ thêm nick mới vào Target Users.',
                      style: theme.textTheme.bodySmall?.copyWith(
                        color: Colors.grey.shade600,
                      ),
                    ),
                  ],
                  if (_tiktokAccounts.isNotEmpty) ...[
                    const SizedBox(height: 12),
                    ..._tiktokAccounts.map((account) {
                      final active = account['is_active'] == true;
                      return ListTile(
                        contentPadding: EdgeInsets.zero,
                        leading: CircleAvatar(
                          backgroundColor: active
                              ? Colors.black
                              : Colors.grey.shade300,
                          child: const Icon(
                            Icons.music_note,
                            color: Colors.white,
                          ),
                        ),
                        title: Text(
                          account['page_name']?.toString() ?? 'TikTok',
                        ),
                        subtitle: Text(
                          'TikTok • ${active ? 'Đang hoạt động' : 'Tạm dừng'}',
                          style: TextStyle(
                            fontSize: 12,
                            color: Colors.grey.shade600,
                          ),
                        ),
                        trailing: Row(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            Switch(
                              value: active,
                              onChanged: (value) =>
                                  _toggleTikTokAccount(account, value),
                            ),
                            IconButton(
                              tooltip: 'Ngắt kết nối TikTok',
                              icon: const Icon(
                                Icons.delete_outline,
                                color: Colors.red,
                              ),
                              onPressed: () =>
                                  _disconnectTikTokAccount(account),
                            ),
                          ],
                        ),
                      );
                    }),
                  ],
                ],
              ),
            ),
          ),
          const SizedBox(height: 16),

          // Connect Facebook CTA
          Card(
            child: Padding(
              padding: const EdgeInsets.all(18),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    'Trang Facebook đã kết nối',
                    style: theme.textTheme.titleMedium?.copyWith(
                      fontWeight: FontWeight.bold,
                    ),
                  ),
                  const SizedBox(height: 6),
                  Text(
                    'Cấp quyền Meta OAuth để đồng bộ các Trang Facebook bạn quản lý. Mẹo: nếu vừa tạo Trang mới, hãy bấm "Chỉnh sửa cài đặt trước đó" trong cửa sổ Facebook và tích chọn Trang mới.',
                    style: theme.textTheme.bodySmall?.copyWith(
                      color: Colors.grey.shade700,
                    ),
                  ),
                  const SizedBox(height: 14),
                  Wrap(
                    spacing: 10,
                    runSpacing: 10,
                    children: [
                      FilledButton.icon(
                        onPressed: _isConnecting ? null : _connectFacebook,
                        icon: _isConnecting
                            ? const SizedBox(
                                width: 16,
                                height: 16,
                                child: CircularProgressIndicator(
                                  strokeWidth: 2,
                                  color: Colors.white,
                                ),
                              )
                            : const Icon(Icons.facebook),
                        label: Text(
                          _isConnecting
                              ? 'Đang kết nối...'
                              : 'Kết nối / Đồng bộ Trang Facebook',
                        ),
                      ),
                      OutlinedButton.icon(
                        onPressed: _manualCodeConnect,
                        icon: const Icon(Icons.link),
                        label: const Text('Nhập callback thủ công'),
                      ),
                    ],
                  ),
                ],
              ),
            ),
          ),
          const SizedBox(height: 16),

          if (_isLoading)
            const Padding(
              padding: EdgeInsets.all(32),
              child: Center(child: CircularProgressIndicator()),
            )
          else if (_pages.isEmpty)
            Card(
              child: Padding(
                padding: const EdgeInsets.all(32),
                child: Column(
                  children: [
                    Icon(
                      Icons.pages_outlined,
                      size: 48,
                      color: Colors.grey.shade400,
                    ),
                    const SizedBox(height: 10),
                    const Text('Chưa có Trang Facebook nào được kết nối.'),
                  ],
                ),
              ),
            )
          else
            ..._pages.map((page) {
              final active = page['is_active'] == true;
              return Card(
                margin: const EdgeInsets.only(bottom: 10),
                child: ListTile(
                  contentPadding: const EdgeInsets.symmetric(
                    horizontal: 16,
                    vertical: 6,
                  ),
                  leading: CircleAvatar(
                    backgroundColor: active
                        ? const Color(0xFFE7F0FE)
                        : Colors.grey.shade200,
                    child: Icon(
                      Icons.flag_rounded,
                      color: active ? const Color(0xFF1877F2) : Colors.grey,
                    ),
                  ),
                  title: Text(
                    page['page_name']?.toString() ?? 'Trang không tên',
                    style: const TextStyle(fontWeight: FontWeight.w600),
                  ),
                  subtitle: Text(
                    'ID Trang: ${page['fb_page_id']} • ${active ? 'Đang hoạt động' : 'Tạm dừng'}',
                    style: TextStyle(fontSize: 12, color: Colors.grey.shade600),
                  ),
                  trailing: Row(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Switch(
                        value: active,
                        onChanged: (val) => _togglePage(page, val),
                      ),
                      IconButton(
                        tooltip: 'Kiểm tra token Trang',
                        icon: const Icon(Icons.verified_user_outlined),
                        onPressed: () => _verifyPage(page),
                      ),
                      IconButton(
                        tooltip: 'Ngắt kết nối Trang',
                        icon: const Icon(
                          Icons.delete_outline,
                          color: Colors.red,
                        ),
                        onPressed: () => _disconnectPage(page),
                      ),
                    ],
                  ),
                ),
              );
            }),
        ],
      ),
    );
  }
}
