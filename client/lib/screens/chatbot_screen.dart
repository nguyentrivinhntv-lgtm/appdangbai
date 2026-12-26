import 'package:flutter/material.dart';
import '../services/api_service.dart';

class ChatbotScreen extends StatefulWidget {
  const ChatbotScreen({super.key});

  @override
  State<ChatbotScreen> createState() => _ChatbotScreenState();
}

class _ChatbotScreenState extends State<ChatbotScreen> {
  final _simController = TextEditingController();
  final _aiKeyController = TextEditingController();
  final _aiModelController = TextEditingController(text: 'gemini-2.5-flash');
  final _aiBaseUrlController = TextEditingController();
  final _aiPromptController = TextEditingController();
  final _aiQuickRepliesController = TextEditingController();
  final _aiTestMsgController = TextEditingController(text: 'Shop ơi tư vấn giúp mình mẫu mới nhé');

  List<Map<String, dynamic>> _pages = [];
  List<Map<String, dynamic>> _rules = [];
  List<Map<String, dynamic>> _logs = [];
  List<Map<String, dynamic>> _aiProfiles = [];
  Map<String, dynamic>? _webhookInfo;
  Map<String, dynamic>? _simResult;
  Map<String, dynamic>? _aiTestResult;
  int? _simPageId;
  String _simSource = 'messenger';

  bool _aiEnabled = false;
  String _aiProvider = 'gemini';
  String _aiReplyMode = 'fallback';
  bool _aiHasKey = false;
  String? _aiKeyMasked;
  bool _obscureAiKey = true;
  bool _isSavingAI = false;
  bool _isTestingAI = false;

  bool _isLoading = true;
  bool _isSimulating = false;
  bool _isPolling = false;

  @override
  void initState() {
    super.initState();
    _loadAll();
  }

  @override
  void dispose() {
    _simController.dispose();
    _aiKeyController.dispose();
    _aiModelController.dispose();
    _aiBaseUrlController.dispose();
    _aiPromptController.dispose();
    _aiQuickRepliesController.dispose();
    _aiTestMsgController.dispose();
    super.dispose();
  }

  Future<void> _loadAll() async {
    setState(() => _isLoading = true);
    try {
      final results = await Future.wait([
        ApiService().getPages(includeInactive: true),
        ApiService().getChatbotRules(),
        ApiService().getChatbotLogs(),
        ApiService().getChatbotWebhookInfo(),
        ApiService().getChatbotAISettings(),
        ApiService().getChatbotAIProfiles(),
      ]);
      if (!mounted) return;
      final ai = results[4] as Map<String, dynamic>;
      setState(() {
        _pages = results[0] as List<Map<String, dynamic>>;
        _rules = results[1] as List<Map<String, dynamic>>;
        _logs = results[2] as List<Map<String, dynamic>>;
        _webhookInfo = results[3] as Map<String, dynamic>;
        _aiProfiles = results[5] as List<Map<String, dynamic>>;
        _aiEnabled = ai['is_enabled'] == true;
        _aiProvider = ai['provider']?.toString() ?? 'gemini';
        _aiReplyMode = ai['reply_mode']?.toString() ?? 'fallback';
        _aiHasKey = ai['has_api_key'] == true;
        _aiKeyMasked = ai['api_key_masked']?.toString();
        _aiModelController.text = ai['model']?.toString() ?? 'gemini-2.5-flash';
        _aiBaseUrlController.text = ai['api_base_url']?.toString() ?? '';
        _aiPromptController.text = ai['system_prompt']?.toString() ?? '';
        _aiQuickRepliesController.text = ai['default_quick_replies']?.toString() ?? '';
      });
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Không tải được dữ liệu chatbot: ${ApiService.formatError(e)}')),
        );
      }
    } finally {
      if (mounted) setState(() => _isLoading = false);
    }
  }

  Future<void> _openRuleDialog({Map<String, dynamic>? existing}) async {
    final nameCtrl = TextEditingController(text: existing?['name']?.toString() ?? '');
    final kwCtrl = TextEditingController(text: existing?['keywords']?.toString() ?? 'giá, ib, tư vấn');
    final postIdCtrl = TextEditingController(text: existing?['fb_post_id']?.toString() ?? '');
    final replyCtrl = TextEditingController(
      text: existing?['reply_comment']?.toString() ?? 'Chào {name}, shop đã inbox tư vấn cho bạn rồi nhé!',
    );
    final pmCtrl = TextEditingController(
      text: existing?['private_message']?.toString() ??
          'Chào {name}, cảm ơn bạn đã nhắn tin! Bạn cần shop hỗ trợ gì ạ?',
    );
    final qrCtrl = TextEditingController(
      text: existing?['quick_replies']?.toString() ?? 'Xem bảng giá, Đặt hàng ngay, Địa chỉ shop',
    );
    String triggerSource = existing?['trigger_source']?.toString() ?? 'both';
    int? selectedPageId = existing?['social_account_id'] as int?;
    bool isSaving = false;
    String? dialogError;

    await showDialog(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setDialogState) => AlertDialog(
          title: Text(existing == null ? 'Thêm quy tắc trả lời tự động' : 'Sửa quy tắc'),
          content: SizedBox(
            width: 480,
            child: SingleChildScrollView(
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  if (dialogError != null) ...[
                    Container(
                      padding: const EdgeInsets.all(10),
                      decoration: BoxDecoration(
                        color: Colors.red.shade50,
                        borderRadius: BorderRadius.circular(8),
                        border: Border.all(color: Colors.red.shade200),
                      ),
                      child: Text(
                        dialogError!,
                        style: TextStyle(color: Colors.red.shade800, fontSize: 12.5),
                      ),
                    ),
                    const SizedBox(height: 12),
                  ],
                  TextField(
                    controller: nameCtrl,
                    decoration: const InputDecoration(
                      labelText: 'Tên quy tắc',
                      hintText: 'Ví dụ: Báo giá tự động',
                    ),
                  ),
                  const SizedBox(height: 12),
                  DropdownButtonFormField<int?>(
                    initialValue: selectedPageId,
                    decoration: const InputDecoration(labelText: 'Áp dụng cho Trang'),
                    items: [
                      const DropdownMenuItem<int?>(
                        value: null,
                        child: Text('Tất cả các Trang'),
                      ),
                      ..._pages.map((p) => DropdownMenuItem<int?>(
                            value: p['id'] as int,
                            child: Text(p['page_name']?.toString() ?? 'Trang #${p['id']}'),
                          )),
                    ],
                    onChanged: (v) => setDialogState(() => selectedPageId = v),
                  ),
                  const SizedBox(height: 12),
                  DropdownButtonFormField<String>(
                    initialValue: triggerSource,
                    decoration: const InputDecoration(labelText: 'Kênh áp dụng'),
                    items: const [
                      DropdownMenuItem(value: 'both', child: Text('Cả Bình luận & Messenger')),
                      DropdownMenuItem(value: 'comment', child: Text('Chỉ Bình luận bài viết')),
                      DropdownMenuItem(value: 'messenger', child: Text('Chỉ Tin nhắn Messenger')),
                    ],
                    onChanged: (v) => setDialogState(() => triggerSource = v ?? 'both'),
                  ),
                  const SizedBox(height: 12),
                  TextField(
                    controller: kwCtrl,
                    decoration: const InputDecoration(
                      labelText: 'Từ khóa kích hoạt (cách nhau dấu phẩy)',
                      hintText: 'giá, ib, mua — để trống hoặc * để trả lời mọi bình luận',
                    ),
                  ),
                  const SizedBox(height: 12),
                  TextField(
                    controller: postIdCtrl,
                    decoration: const InputDecoration(
                      labelText: 'ID bài viết Facebook (tùy chọn)',
                      hintText: 'Để trống nếu áp dụng cho mọi bài viết',
                    ),
                  ),
                  const SizedBox(height: 12),
                  TextField(
                    controller: replyCtrl,
                    maxLines: 2,
                    decoration: const InputDecoration(
                      labelText: 'Trả lời công khai dưới bình luận',
                      helperText: 'Dùng {name} để chèn tên người bình luận',
                    ),
                  ),
                  const SizedBox(height: 12),
                  TextField(
                    controller: pmCtrl,
                    maxLines: 3,
                    decoration: const InputDecoration(
                      labelText: 'Tin nhắn Messenger (trả lời DM & Private Reply)',
                      helperText: 'Dùng {name} để chèn tên khách hàng',
                    ),
                  ),
                  const SizedBox(height: 12),
                  TextField(
                    controller: qrCtrl,
                    decoration: const InputDecoration(
                      labelText: 'Câu hỏi gợi ý trên Messenger (cách nhau dấu phẩy)',
                      hintText: 'Xem bảng giá, Đặt hàng ngay, Địa chỉ shop',
                      helperText: 'Tối đa 20 ký tự mỗi nút gợi ý',
                    ),
                  ),
                ],
              ),
            ),
          ),
          actions: [
            TextButton(
              onPressed: isSaving ? null : () => Navigator.pop(ctx),
              child: const Text('Hủy'),
            ),
            FilledButton(
              onPressed: isSaving
                  ? null
                  : () async {
                      if (nameCtrl.text.trim().isEmpty) {
                        setDialogState(() {
                          dialogError = 'Vui lòng nhập Tên quy tắc trước khi lưu.';
                        });
                        return;
                      }
                      if (replyCtrl.text.trim().isEmpty && pmCtrl.text.trim().isEmpty) {
                        setDialogState(() {
                          dialogError = 'Vui lòng nhập nội dung trả lời bình luận hoặc tin nhắn Messenger.';
                        });
                        return;
                      }
                      setDialogState(() {
                        isSaving = true;
                        dialogError = null;
                      });
                      try {
                        if (existing == null) {
                          await ApiService().createChatbotRule(
                            name: nameCtrl.text.trim(),
                            socialAccountId: selectedPageId,
                            fbPostId: postIdCtrl.text.trim().isEmpty ? null : postIdCtrl.text.trim(),
                            triggerSource: triggerSource,
                            keywords: kwCtrl.text.trim(),
                            replyComment: replyCtrl.text.trim().isEmpty ? null : replyCtrl.text.trim(),
                            privateMessage: pmCtrl.text.trim().isEmpty ? null : pmCtrl.text.trim(),
                            quickReplies: qrCtrl.text.trim().isEmpty ? null : qrCtrl.text.trim(),
                          );
                        } else {
                          await ApiService().updateChatbotRule(
                            existing['id'] as int,
                            name: nameCtrl.text.trim(),
                            socialAccountId: selectedPageId,
                            fbPostId: postIdCtrl.text.trim(),
                            triggerSource: triggerSource,
                            keywords: kwCtrl.text.trim(),
                            replyComment: replyCtrl.text.trim(),
                            privateMessage: pmCtrl.text.trim(),
                            quickReplies: qrCtrl.text.trim(),
                          );
                        }
                        if (ctx.mounted) Navigator.pop(ctx);
                        await _loadAll();
                      } catch (e) {
                        setDialogState(() {
                          isSaving = false;
                          dialogError = ApiService.formatError(e);
                        });
                      }
                    },
              child: Text(existing == null ? 'Tạo quy tắc' : 'Lưu'),
            ),
          ],
        ),
      ),
    );
  }

  Future<void> _toggleRule(Map<String, dynamic> rule, bool active) async {
    try {
      await ApiService().updateChatbotRule(rule['id'] as int, isActive: active);
      await _loadAll();
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text(ApiService.formatError(e))),
        );
      }
    }
  }

  Future<void> _deleteRule(Map<String, dynamic> rule) async {
    try {
      await ApiService().deleteChatbotRule(rule['id'] as int);
      await _loadAll();
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text(ApiService.formatError(e))),
        );
      }
    }
  }

  Future<void> _simulate() async {
    final text = _simController.text.trim();
    if (text.isEmpty) return;
    setState(() => _isSimulating = true);
    try {
      final res = await ApiService().simulateChatbotComment(
        commentText: text,
        source: _simSource,
        socialAccountId: _simPageId,
      );
      if (!mounted) return;
      setState(() => _simResult = res);
      await _loadAll();
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text(ApiService.formatError(e))),
        );
      }
    } finally {
      if (mounted) setState(() => _isSimulating = false);
    }
  }

  Future<void> _pollNow() async {
    setState(() => _isPolling = true);
    try {
      final res = await ApiService().pollChatbotNow();
      if (!mounted) return;
      final count = res['processed_comments'] ?? 0;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Đã quét bình luận mới: xử lý $count bình luận.')),
      );
      await _loadAll();
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text(ApiService.formatError(e))),
        );
      }
    } finally {
      if (mounted) setState(() => _isPolling = false);
    }
  }

  Future<void> _saveAISettings({bool clearKey = false}) async {
    setState(() => _isSavingAI = true);
    try {
      final res = await ApiService().updateChatbotAISettings(
        isEnabled: _aiEnabled,
        provider: _aiProvider,
        apiBaseUrl: _aiBaseUrlController.text.trim().isEmpty ? null : _aiBaseUrlController.text.trim(),
        model: _aiModelController.text.trim(),
        apiKey: clearKey ? null : _aiKeyController.text.trim(),
        clearApiKey: clearKey,
        systemPrompt: _aiPromptController.text.trim().isEmpty ? null : _aiPromptController.text.trim(),
        replyMode: _aiReplyMode,
        defaultQuickReplies: _aiQuickRepliesController.text.trim().isEmpty
            ? null
            : _aiQuickRepliesController.text.trim(),
      );
      if (!mounted) return;
      setState(() {
        _aiHasKey = res['has_api_key'] == true;
        _aiKeyMasked = res['api_key_masked']?.toString();
        _aiKeyController.clear();
      });
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(clearKey ? 'Đã xóa API Key AI.' : 'Đã lưu cấu hình AI thành công!')),
      );
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text(ApiService.formatError(e))),
        );
      }
    } finally {
      if (mounted) setState(() => _isSavingAI = false);
    }
  }

  Future<void> _testAI({int? profileId}) async {
    final msg = _aiTestMsgController.text.trim();
    if (msg.isEmpty) return;
    setState(() => _isTestingAI = true);
    try {
      final res = await ApiService().testChatbotAI(
        message: msg,
        source: _simSource,
        profileId: profileId,
      );
      if (!mounted) return;
      setState(() => _aiTestResult = res);
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Test AI lỗi: ${ApiService.formatError(e)}')),
        );
      }
    } finally {
      if (mounted) setState(() => _isTestingAI = false);
    }
  }

  Future<void> _openAIProfileDialog({Map<String, dynamic>? existing}) async {
    final nameCtrl = TextEditingController(text: existing?['name']?.toString() ?? '');
    final modelCtrl = TextEditingController(text: existing?['model']?.toString() ?? 'gemini-2.5-flash');
    final baseUrlCtrl = TextEditingController(text: existing?['api_base_url']?.toString() ?? '');
    final keyCtrl = TextEditingController();
    final priorityCtrl = TextEditingController(
      text: (existing?['priority'] ?? (_aiProfiles.length + 1)).toString(),
    );
    String provider = existing?['provider']?.toString() ?? 'gemini';
    bool isSaving = false;
    bool obscure = true;
    String? dialogError;

    const presets = {
      'gemini': ('gemini-2.5-flash', ''),
      'openai': ('gpt-4o-mini', ''),
      'groq': ('openai/gpt-oss-120b', 'https://api.groq.com/openai/v1'),
      'deepseek': ('deepseek-chat', 'https://api.deepseek.com/v1'),
      'openrouter': ('openai/gpt-4o-mini', 'https://openrouter.ai/api/v1'),
      'ollama': ('llama3.2', 'http://localhost:11434/v1'),
    };

    await showDialog(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setDialogState) => AlertDialog(
          title: Text(existing == null ? 'Thêm AI Key / Model' : 'Sửa AI Key / Model'),
          content: SizedBox(
            width: 460,
            child: SingleChildScrollView(
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  if (dialogError != null) ...[
                    Container(
                      padding: const EdgeInsets.all(10),
                      decoration: BoxDecoration(
                        color: Colors.red.shade50,
                        borderRadius: BorderRadius.circular(8),
                        border: Border.all(color: Colors.red.shade200),
                      ),
                      child: Text(
                        dialogError!,
                        style: TextStyle(color: Colors.red.shade800, fontSize: 12.5),
                      ),
                    ),
                    const SizedBox(height: 12),
                  ],
                  TextField(
                    controller: nameCtrl,
                    decoration: const InputDecoration(
                      labelText: 'Tên gợi nhớ',
                      hintText: 'Ví dụ: Gemini Chính, Groq Dự phòng',
                    ),
                  ),
                  const SizedBox(height: 12),
                  DropdownButtonFormField<String>(
                    initialValue: provider,
                    decoration: const InputDecoration(labelText: 'Nhà cung cấp AI'),
                    items: const [
                      DropdownMenuItem(value: 'gemini', child: Text('Google Gemini')),
                      DropdownMenuItem(value: 'openai', child: Text('OpenAI (GPT)')),
                      DropdownMenuItem(value: 'groq', child: Text('Groq (Llama / Mixtral)')),
                      DropdownMenuItem(value: 'deepseek', child: Text('DeepSeek')),
                      DropdownMenuItem(value: 'openrouter', child: Text('OpenRouter (Đa model)')),
                      DropdownMenuItem(value: 'ollama', child: Text('Ollama (Local)')),
                      DropdownMenuItem(value: 'custom', child: Text('Khác (OpenAI-compatible)')),
                    ],
                    onChanged: (v) {
                      if (v == null) return;
                      setDialogState(() {
                        provider = v;
                        final p = presets[v];
                        if (p != null) {
                          modelCtrl.text = p.$1;
                          baseUrlCtrl.text = p.$2;
                        }
                      });
                    },
                  ),
                  const SizedBox(height: 12),
                  TextField(
                    controller: modelCtrl,
                    decoration: const InputDecoration(labelText: 'Model'),
                  ),
                  if (provider != 'gemini' && provider != 'openai') ...[
                    const SizedBox(height: 12),
                    TextField(
                      controller: baseUrlCtrl,
                      decoration: const InputDecoration(
                        labelText: 'API Base URL',
                        hintText: 'https://api.groq.com/openai/v1',
                      ),
                    ),
                  ],
                  const SizedBox(height: 12),
                  TextField(
                    controller: keyCtrl,
                    obscureText: obscure,
                    decoration: InputDecoration(
                      labelText: existing != null
                          ? 'API Key mới (hiện tại: ${existing['api_key_masked'] ?? "trống"})'
                          : 'API Key',
                      hintText: existing != null ? 'Để trống nếu giữ nguyên key cũ' : 'AIza... hoặc sk-...',
                      prefixIcon: const Icon(Icons.key_outlined),
                      suffixIcon: IconButton(
                        icon: Icon(obscure ? Icons.visibility_outlined : Icons.visibility_off_outlined),
                        onPressed: () => setDialogState(() => obscure = !obscure),
                      ),
                    ),
                  ),
                  const SizedBox(height: 12),
                  TextField(
                    controller: priorityCtrl,
                    keyboardType: TextInputType.number,
                    decoration: const InputDecoration(
                      labelText: 'Độ ưu tiên (số nhỏ chạy trước)',
                      helperText: 'Ví dụ: 1 chạy trước, nếu lỗi sẽ tự chuyển sang 2, 3...',
                    ),
                  ),
                ],
              ),
            ),
          ),
          actions: [
            TextButton(
              onPressed: isSaving ? null : () => Navigator.pop(ctx),
              child: const Text('Hủy'),
            ),
            FilledButton(
              onPressed: isSaving
                  ? null
                  : () async {
                      if (nameCtrl.text.trim().isEmpty) {
                        setDialogState(() => dialogError = 'Vui lòng nhập Tên gợi nhớ trước khi lưu.');
                        return;
                      }
                      if (existing == null && provider != 'ollama' && keyCtrl.text.trim().isEmpty) {
                        setDialogState(() => dialogError = 'Vui lòng nhập API Key.');
                        return;
                      }
                      final priority = int.tryParse(priorityCtrl.text.trim()) ?? 1;
                      setDialogState(() {
                        isSaving = true;
                        dialogError = null;
                      });
                      try {
                        if (existing == null) {
                          await ApiService().createChatbotAIProfile(
                            name: nameCtrl.text.trim(),
                            provider: provider,
                            apiBaseUrl: baseUrlCtrl.text.trim().isEmpty ? null : baseUrlCtrl.text.trim(),
                            model: modelCtrl.text.trim(),
                            apiKey: keyCtrl.text.trim(),
                            priority: priority,
                          );
                        } else {
                          await ApiService().updateChatbotAIProfile(
                            existing['id'] as int,
                            name: nameCtrl.text.trim(),
                            provider: provider,
                            apiBaseUrl: baseUrlCtrl.text.trim(),
                            model: modelCtrl.text.trim(),
                            apiKey: keyCtrl.text.trim().isEmpty ? null : keyCtrl.text.trim(),
                            priority: priority,
                          );
                        }
                        if (ctx.mounted) Navigator.pop(ctx);
                        await _loadAll();
                      } catch (e) {
                        setDialogState(() {
                          isSaving = false;
                          dialogError = ApiService.formatError(e);
                        });
                      }
                    },
              child: Text(existing == null ? 'Thêm Model' : 'Lưu'),
            ),
          ],
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    if (_isLoading) {
      return const Center(child: CircularProgressIndicator());
    }

    return RefreshIndicator(
      onRefresh: _loadAll,
      child: ListView(
        padding: const EdgeInsets.all(20),
        children: [
          // 1. Webhook Config Guide Card
          Card(
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      Icon(Icons.smart_toy_outlined, color: theme.colorScheme.primary),
                      const SizedBox(width: 8),
                      Expanded(
                        child: Text(
                          'Chatbot trả lời bình luận tự động',
                          style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.bold),
                        ),
                      ),
                      FilledButton.tonalIcon(
                        onPressed: _isPolling ? null : _pollNow,
                        icon: _isPolling
                            ? const SizedBox(
                                width: 14,
                                height: 14,
                                child: CircularProgressIndicator(strokeWidth: 2),
                              )
                            : const Icon(Icons.sync, size: 16),
                        label: Text(_isPolling ? 'Đang quét...' : 'Quét bình luận ngay'),
                      ),
                    ],
                  ),
                  const SizedBox(height: 8),
                  Text(
                    'Khi có khách bình luận khớp từ khóa, bot sẽ tự trả lời công khai dưới bình luận và/hoặc gửi tin nhắn riêng qua Messenger.',
                    style: TextStyle(fontSize: 13, color: Colors.grey.shade700),
                  ),
                  const SizedBox(height: 10),
                  if (_webhookInfo != null) ...[
                    Container(
                      width: double.infinity,
                      padding: const EdgeInsets.all(12),
                      decoration: BoxDecoration(
                        color: Colors.blue.shade50,
                        borderRadius: BorderRadius.circular(10),
                        border: Border.all(color: Colors.blue.shade100),
                      ),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          const Text(
                            'Cấu hình Meta Webhook (dùng domain HTTPS / ngrok khi chạy thật):',
                            style: TextStyle(fontWeight: FontWeight.w600, fontSize: 12.5),
                          ),
                          const SizedBox(height: 4),
                          SelectableText(
                            'Callback path: ${_webhookInfo!['callback_path']}',
                            style: const TextStyle(fontSize: 12),
                          ),
                          SelectableText(
                            'Verify token: ${_webhookInfo!['verify_token']}',
                            style: const TextStyle(fontSize: 12),
                          ),
                          const SizedBox(height: 4),
                          const Text(
                            'Quyền cần bật trên Meta: pages_manage_engagement (bình luận), pages_messaging (Messenger) & subscribe cả "feed" + "messages".',
                            style: TextStyle(fontSize: 12, color: Colors.black54),
                          ),
                        ],
                      ),
                    ),
                  ],
                ],
              ),
            ),
          ),
          const SizedBox(height: 16),

          // 1b. AI API Key Settings Card
          Card(
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      Icon(Icons.auto_awesome, color: theme.colorScheme.primary),
                      const SizedBox(width: 8),
                      Expanded(
                        child: Text(
                          'Tích hợp AI trả lời tự động (Gemini / OpenAI)',
                          style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.bold),
                        ),
                      ),
                      Switch(
                        value: _aiEnabled,
                        onChanged: (v) => setState(() => _aiEnabled = v),
                      ),
                    ],
                  ),
                  const SizedBox(height: 4),
                  Text(
                    'API Key được mã hóa an toàn trên backend. Bạn có thể tự thêm hoặc thay đổi key bất kỳ lúc nào.',
                    style: TextStyle(fontSize: 12.5, color: Colors.grey.shade700),
                  ),
                  const SizedBox(height: 12),
                  Wrap(
                    spacing: 12,
                    runSpacing: 12,
                    children: [
                      SizedBox(
                        width: 240,
                        child: DropdownButtonFormField<String>(
                          initialValue: _aiProvider,
                          decoration: const InputDecoration(labelText: 'Nhà cung cấp AI'),
                          items: const [
                            DropdownMenuItem(value: 'gemini', child: Text('Google Gemini')),
                            DropdownMenuItem(value: 'openai', child: Text('OpenAI (GPT)')),
                            DropdownMenuItem(value: 'groq', child: Text('Groq (Llama / Mixtral)')),
                            DropdownMenuItem(value: 'deepseek', child: Text('DeepSeek')),
                            DropdownMenuItem(value: 'openrouter', child: Text('OpenRouter (Đa model)')),
                            DropdownMenuItem(value: 'ollama', child: Text('Ollama (Local)')),
                            DropdownMenuItem(value: 'custom', child: Text('Khác (OpenAI-compatible)')),
                          ],
                          onChanged: (v) {
                            if (v == null) return;
                            const presets = {
                              'gemini': ('gemini-2.5-flash', ''),
                              'openai': ('gpt-4o-mini', ''),
                              'groq': ('openai/gpt-oss-120b', 'https://api.groq.com/openai/v1'),
                              'deepseek': ('deepseek-chat', 'https://api.deepseek.com/v1'),
                              'openrouter': ('openai/gpt-4o-mini', 'https://openrouter.ai/api/v1'),
                              'ollama': ('llama3.2', 'http://localhost:11434/v1'),
                            };
                            setState(() {
                              _aiProvider = v;
                              final preset = presets[v];
                              if (preset != null) {
                                _aiModelController.text = preset.$1;
                                _aiBaseUrlController.text = preset.$2;
                              }
                            });
                          },
                        ),
                      ),
                      SizedBox(
                        width: 220,
                        child: TextField(
                          controller: _aiModelController,
                          decoration: const InputDecoration(
                            labelText: 'Model',
                            hintText: 'gemini-2.5-flash',
                          ),
                        ),
                      ),
                      SizedBox(
                        width: 260,
                        child: DropdownButtonFormField<String>(
                          initialValue: _aiReplyMode,
                          decoration: const InputDecoration(labelText: 'Chế độ trả lời'),
                          items: const [
                            DropdownMenuItem(value: 'fallback', child: Text('Ưu tiên từ khóa, AI dự phòng')),
                            DropdownMenuItem(value: 'always', child: Text('Luôn dùng AI trả lời trước')),
                          ],
                          onChanged: (v) => setState(() => _aiReplyMode = v ?? 'fallback'),
                        ),
                      ),
                    ],
                  ),
                  if (_aiProvider == 'custom') ...[
                    const SizedBox(height: 12),
                    TextField(
                      controller: _aiBaseUrlController,
                      decoration: const InputDecoration(
                        labelText: 'API Base URL',
                        hintText: 'https://api.groq.com/openai/v1',
                      ),
                    ),
                  ],
                  const SizedBox(height: 12),
                  Row(
                    children: [
                      Expanded(
                        child: TextField(
                          controller: _aiKeyController,
                          obscureText: _obscureAiKey,
                          decoration: InputDecoration(
                            labelText: _aiHasKey
                                ? 'API Key mới (đã lưu: ${_aiKeyMasked ?? "***"})'
                                : 'Nhập API Key (Gemini / OpenAI...)',
                            hintText: _aiHasKey ? 'Để trống nếu giữ nguyên key cũ' : 'AIza... hoặc sk-...',
                            prefixIcon: const Icon(Icons.key_outlined),
                            suffixIcon: IconButton(
                              icon: Icon(_obscureAiKey ? Icons.visibility_outlined : Icons.visibility_off_outlined),
                              onPressed: () => setState(() => _obscureAiKey = !_obscureAiKey),
                            ),
                          ),
                        ),
                      ),
                      if (_aiHasKey) ...[
                        const SizedBox(width: 8),
                        IconButton(
                          tooltip: 'Xóa API Key đã lưu',
                          icon: const Icon(Icons.delete_outline, color: Colors.red),
                          onPressed: _isSavingAI ? null : () => _saveAISettings(clearKey: true),
                        ),
                      ],
                    ],
                  ),
                  const SizedBox(height: 12),
                  TextField(
                    controller: _aiPromptController,
                    maxLines: 3,
                    decoration: const InputDecoration(
                      labelText: 'Thông tin shop / Prompt cho AI',
                      hintText: 'Ví dụ: Shop bán quần áo nữ, freeship đơn từ 300k, giờ mở cửa 8h-22h...',
                    ),
                  ),
                  const SizedBox(height: 12),
                  TextField(
                    controller: _aiQuickRepliesController,
                    decoration: const InputDecoration(
                      labelText: 'Câu hỏi gợi ý mặc định (cách nhau dấu phẩy)',
                      hintText: 'Xem bảng giá, Phí ship, Đặt hàng ngay',
                    ),
                  ),
                  const SizedBox(height: 12),
                  Wrap(
                    spacing: 10,
                    runSpacing: 8,
                    crossAxisAlignment: WrapCrossAlignment.center,
                    children: [
                      FilledButton.icon(
                        onPressed: _isSavingAI ? null : () => _saveAISettings(),
                        icon: _isSavingAI
                            ? const SizedBox(
                                width: 14,
                                height: 14,
                                child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white),
                              )
                            : const Icon(Icons.save_outlined, size: 18),
                        label: const Text('Lưu cấu hình AI'),
                      ),
                      SizedBox(
                        width: 280,
                        child: TextField(
                          controller: _aiTestMsgController,
                          decoration: const InputDecoration(
                            isDense: true,
                            hintText: 'Câu hỏi test AI...',
                          ),
                        ),
                      ),
                      OutlinedButton.icon(
                        onPressed: (_isTestingAI || (!_aiHasKey && _aiProfiles.every((p) => p['is_active'] != true)))
                            ? null
                            : () => _testAI(),
                        icon: _isTestingAI
                            ? const SizedBox(
                                width: 14,
                                height: 14,
                                child: CircularProgressIndicator(strokeWidth: 2),
                              )
                            : const Icon(Icons.bolt, size: 18),
                        label: const Text('Test AI ngay'),
                      ),
                    ],
                  ),
                  const SizedBox(height: 16),
                  const Divider(height: 1),
                  const SizedBox(height: 12),
                  Row(
                    mainAxisAlignment: MainAxisAlignment.spaceBetween,
                    children: [
                      Expanded(
                        child: Text(
                          'Danh sách nhiều AI Key & Model (${_aiProfiles.length}) — tự chuyển dự phòng khi lỗi',
                          style: theme.textTheme.titleSmall?.copyWith(fontWeight: FontWeight.bold),
                        ),
                      ),
                      FilledButton.tonalIcon(
                        onPressed: () => _openAIProfileDialog(),
                        icon: const Icon(Icons.add, size: 18),
                        label: const Text('Thêm AI Key'),
                      ),
                    ],
                  ),
                  const SizedBox(height: 8),
                  if (_aiProfiles.isEmpty)
                    Text(
                      'Chưa có model phụ nào. Bấm "Thêm AI Key" để thêm nhiều provider (Gemini, OpenAI, Groq, DeepSeek, OpenRouter, Ollama...) — bot sẽ tự thử theo thứ tự ưu tiên.',
                      style: TextStyle(fontSize: 12.5, color: Colors.grey.shade600),
                    )
                  else
                    ..._aiProfiles.map((prof) {
                      final active = prof['is_active'] == true;
                      return Container(
                        margin: const EdgeInsets.only(bottom: 8),
                        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
                        decoration: BoxDecoration(
                          color: active ? Colors.grey.shade50 : Colors.grey.shade100,
                          borderRadius: BorderRadius.circular(10),
                          border: Border.all(color: Colors.grey.shade300),
                        ),
                        child: Row(
                          children: [
                            CircleAvatar(
                              radius: 14,
                              backgroundColor: theme.colorScheme.primaryContainer,
                              child: Text(
                                '${prof['priority'] ?? 1}',
                                style: TextStyle(
                                  fontSize: 12,
                                  fontWeight: FontWeight.bold,
                                  color: theme.colorScheme.primary,
                                ),
                              ),
                            ),
                            const SizedBox(width: 10),
                            Expanded(
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Text(
                                    '${prof['name']} (${prof['provider']})',
                                    style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 13.5),
                                  ),
                                  Text(
                                    'Model: ${prof['model']}  •  Key: ${prof['api_key_masked'] ?? "không cần"}',
                                    style: TextStyle(fontSize: 12, color: Colors.grey.shade700),
                                  ),
                                ],
                              ),
                            ),
                            IconButton(
                              tooltip: 'Test riêng model này',
                              icon: const Icon(Icons.bolt, size: 18),
                              onPressed: _isTestingAI ? null : () => _testAI(profileId: prof['id'] as int),
                            ),
                            Switch(
                              value: active,
                              onChanged: (v) async {
                                await ApiService().updateChatbotAIProfile(prof['id'] as int, isActive: v);
                                _loadAll();
                              },
                            ),
                            IconButton(
                              tooltip: 'Sửa',
                              icon: const Icon(Icons.edit_outlined, size: 18),
                              onPressed: () => _openAIProfileDialog(existing: prof),
                            ),
                            IconButton(
                              tooltip: 'Xóa',
                              icon: const Icon(Icons.delete_outline, size: 18, color: Colors.red),
                              onPressed: () async {
                                await ApiService().deleteChatbotAIProfile(prof['id'] as int);
                                _loadAll();
                              },
                            ),
                          ],
                        ),
                      );
                    }),
                  if (_aiTestResult != null) ...[
                    const SizedBox(height: 10),
                    Container(
                      width: double.infinity,
                      padding: const EdgeInsets.all(12),
                      decoration: BoxDecoration(
                        color: const Color(0xFFF6F5F2),
                        borderRadius: BorderRadius.circular(8),
                        border: Border.all(color: const Color(0xFFE4E1DA)),
                      ),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          if (_aiTestResult!['model'] != null)
                            Padding(
                              padding: const EdgeInsets.only(bottom: 4),
                              child: Text(
                                'Model đã dùng: ${_aiTestResult!['profile_name'] != null ? '${_aiTestResult!['profile_name']} — ' : ''}${_aiTestResult!['provider']}/${_aiTestResult!['model']}',
                                style: TextStyle(
                                  fontSize: 11.5,
                                  fontWeight: FontWeight.w600,
                                  color: const Color(0xFF57554F),
                                ),
                              ),
                            ),
                          Text(
                            'AI trả lời: ${_aiTestResult!['reply']}',
                            style: const TextStyle(fontSize: 13),
                          ),
                          if (_aiTestResult!['quick_replies'] is List &&
                              (_aiTestResult!['quick_replies'] as List).isNotEmpty) ...[
                            const SizedBox(height: 6),
                            Wrap(
                              spacing: 6,
                              children: (_aiTestResult!['quick_replies'] as List)
                                  .map((q) => Chip(
                                        label: Text(q.toString(), style: const TextStyle(fontSize: 11.5)),
                                        visualDensity: VisualDensity.compact,
                                      ))
                                  .toList(),
                            ),
                          ],
                        ],
                      ),
                    ),
                  ],
                ],
              ),
            ),
          ),
          const SizedBox(height: 16),

          // 2. Rules Section
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              Text(
                'Quy tắc trả lời (${_rules.length})',
                style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.bold),
              ),
              FilledButton.icon(
                onPressed: () => _openRuleDialog(),
                icon: const Icon(Icons.add),
                label: const Text('Thêm quy tắc'),
              ),
            ],
          ),
          const SizedBox(height: 8),
          if (_rules.isEmpty)
            const Card(
              child: Padding(
                padding: EdgeInsets.all(24),
                child: Center(
                  child: Text('Chưa có quy tắc nào. Bấm "Thêm quy tắc" để bắt đầu!'),
                ),
              ),
            )
          else
            ..._rules.map((rule) {
              final active = rule['is_active'] == true;
              final kw = (rule['keywords']?.toString().trim().isEmpty ?? true)
                  ? 'Mọi bình luận'
                  : rule['keywords'].toString();
              return Card(
                margin: const EdgeInsets.only(bottom: 10),
                child: Padding(
                  padding: const EdgeInsets.all(14),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Row(
                        children: [
                          Expanded(
                            child: Text(
                              rule['name']?.toString() ?? 'Quy tắc',
                              style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 15),
                            ),
                          ),
                          Switch(
                            value: active,
                            onChanged: (v) => _toggleRule(rule, v),
                          ),
                          IconButton(
                            tooltip: 'Sửa',
                            icon: const Icon(Icons.edit_outlined),
                            onPressed: () => _openRuleDialog(existing: rule),
                          ),
                          IconButton(
                            tooltip: 'Xóa',
                            icon: const Icon(Icons.delete_outline, color: Colors.red),
                            onPressed: () => _deleteRule(rule),
                          ),
                        ],
                      ),
                      Text(
                        'Trang: ${rule['page_name'] ?? 'Tất cả'}  •  Kênh: ${rule['trigger_source'] == 'messenger' ? 'Messenger' : rule['trigger_source'] == 'comment' ? 'Bình luận' : 'Cả hai'}  •  Từ khóa: $kw',
                        style: TextStyle(fontSize: 12.5, color: Colors.grey.shade700),
                      ),
                      if (rule['reply_comment'] != null && rule['reply_comment'].toString().isNotEmpty) ...[
                        const SizedBox(height: 6),
                        Text('💬 Bình luận: ${rule['reply_comment']}', style: const TextStyle(fontSize: 13)),
                      ],
                      if (rule['private_message'] != null && rule['private_message'].toString().isNotEmpty) ...[
                        const SizedBox(height: 4),
                        Text('✉️ Messenger: ${rule['private_message']}', style: const TextStyle(fontSize: 13)),
                      ],
                      if (rule['quick_replies'] != null && rule['quick_replies'].toString().trim().isNotEmpty) ...[
                        const SizedBox(height: 6),
                        Wrap(
                          spacing: 6,
                          runSpacing: 4,
                          children: rule['quick_replies']
                              .toString()
                              .split(',')
                              .map((s) => s.trim())
                              .where((s) => s.isNotEmpty)
                              .map((s) => Chip(
                                    label: Text(s, style: const TextStyle(fontSize: 11.5)),
                                    visualDensity: VisualDensity.compact,
                                  ))
                              .toList(),
                        ),
                      ],
                    ],
                  ),
                ),
              );
            }),
          const SizedBox(height: 16),

          // 3. Simulator Card
          Card(
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    'Thử nghiệm Chatbot (Bình luận / Messenger & Câu hỏi gợi ý)',
                    style: theme.textTheme.titleSmall?.copyWith(fontWeight: FontWeight.bold),
                  ),
                  const SizedBox(height: 10),
                  SegmentedButton<String>(
                    segments: const [
                      ButtonSegment(value: 'messenger', icon: Icon(Icons.chat_bubble_outline), label: Text('Messenger')),
                      ButtonSegment(value: 'comment', icon: Icon(Icons.comment_outlined), label: Text('Bình luận')),
                    ],
                    selected: {_simSource},
                    onSelectionChanged: (s) => setState(() => _simSource = s.first),
                  ),
                  const SizedBox(height: 10),
                  if (_pages.isNotEmpty) ...[
                    DropdownButtonFormField<int?>(
                      initialValue: _simPageId,
                      decoration: const InputDecoration(labelText: 'Giả lập trên Trang'),
                      items: [
                        const DropdownMenuItem<int?>(value: null, child: Text('Bất kỳ Trang nào')),
                        ..._pages.map((p) => DropdownMenuItem<int?>(
                              value: p['id'] as int,
                              child: Text(p['page_name']?.toString() ?? 'Trang'),
                            )),
                      ],
                      onChanged: (v) => setState(() => _simPageId = v),
                    ),
                    const SizedBox(height: 10),
                  ],
                  Row(
                    children: [
                      Expanded(
                        child: TextField(
                          controller: _simController,
                          decoration: const InputDecoration(
                            hintText: 'Nhập thử: Shop ơi giá bao nhiêu?',
                          ),
                          onSubmitted: (_) => _simulate(),
                        ),
                      ),
                      const SizedBox(width: 10),
                      FilledButton.icon(
                        onPressed: _isSimulating ? null : _simulate,
                        icon: const Icon(Icons.play_arrow),
                        label: const Text('Thử ngay'),
                      ),
                    ],
                  ),
                  if (_simResult != null) ...[
                    const SizedBox(height: 12),
                    Container(
                      width: double.infinity,
                      padding: const EdgeInsets.all(12),
                      decoration: BoxDecoration(
                        color: _simResult!['matched'] == true ? Colors.green.shade50 : Colors.orange.shade50,
                        borderRadius: BorderRadius.circular(10),
                      ),
                      child: _simResult!['matched'] == true
                          ? Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Text(
                                  '✅ Khớp quy tắc: ${_simResult!['rule_name']}',
                                  style: TextStyle(fontWeight: FontWeight.bold, color: Colors.green.shade800),
                                ),
                                if (_simResult!['reply_comment'] != null)
                                  Text('💬 Trả lời bình luận: ${_simResult!['reply_comment']}'),
                                if (_simResult!['private_message'] != null)
                                  Text('✉️ Messenger: ${_simResult!['private_message']}'),
                                if (_simResult!['quick_replies'] is List && (_simResult!['quick_replies'] as List).isNotEmpty) ...[
                                  const SizedBox(height: 8),
                                  const Text('Câu hỏi gợi ý (bấm để thử tiếp):', style: TextStyle(fontSize: 12, fontWeight: FontWeight.w600)),
                                  const SizedBox(height: 4),
                                  Wrap(
                                    spacing: 6,
                                    runSpacing: 6,
                                    children: (_simResult!['quick_replies'] as List)
                                        .map((q) => ActionChip(
                                              label: Text(q.toString()),
                                              onPressed: () {
                                                _simController.text = q.toString();
                                                _simulate();
                                              },
                                            ))
                                        .toList(),
                                  ),
                                ],
                              ],
                            )
                          : Text(_simResult!['message']?.toString() ?? 'Không khớp quy tắc nào.'),
                    ),
                  ],
                ],
              ),
            ),
          ),
          const SizedBox(height: 16),

          // 4. Logs Section
          Text(
            'Lịch sử phản hồi gần đây (${_logs.length})',
            style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.bold),
          ),
          const SizedBox(height: 8),
          if (_logs.isEmpty)
            const Card(
              child: Padding(
                padding: EdgeInsets.all(20),
                child: Center(child: Text('Chưa có lượt trả lời nào.')),
              ),
            )
          else
            ..._logs.take(15).map((log) {
              final st = log['status']?.toString() ?? '';
              return Card(
                margin: const EdgeInsets.only(bottom: 8),
                child: ListTile(
                  leading: Icon(
                    st == 'replied'
                        ? Icons.check_circle
                        : st == 'simulated'
                            ? Icons.science_outlined
                            : Icons.error_outline,
                    color: st == 'replied'
                        ? Colors.green
                        : st == 'simulated'
                            ? Colors.blue
                            : Colors.red,
                  ),
                  title: Text('${log['commenter_name'] ?? 'Khách'}: ${log['comment_text'] ?? ''}'),
                  subtitle: Text(
                    [
                      if (log['rule_name'] != null) 'Quy tắc: ${log['rule_name']} (${log['source'] == 'messenger' ? 'Messenger' : 'Bình luận'})',
                      if (log['comment_reply_sent'] != null) 'BL: ${log['comment_reply_sent']}',
                      if (log['private_message_sent'] != null) 'Mes: ${log['private_message_sent']}',
                      if (log['quick_replies_sent'] != null) 'Gợi ý: ${log['quick_replies_sent']}',
                      if (log['error_message'] != null) 'Lỗi: ${log['error_message']}',
                    ].join('\n'),
                    style: const TextStyle(fontSize: 12),
                  ),
                  isThreeLine: true,
                ),
              );
            }),
        ],
      ),
    );
  }
}
