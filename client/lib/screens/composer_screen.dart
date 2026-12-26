import 'dart:typed_data';
import 'package:flutter/material.dart';
import 'package:image_picker/image_picker.dart';
import 'package:url_launcher/url_launcher.dart';
import '../services/api_service.dart';

class _PickedMediaItem {
  final XFile? file;
  final Uint8List? bytes;
  final String? uploadedUrl;
  final String name;

  _PickedMediaItem({
    this.file,
    this.bytes,
    this.uploadedUrl,
    required this.name,
  });
}

class ComposerScreen extends StatefulWidget {
  final Map<String, dynamic>? existingPost;
  final VoidCallback? onPostSaved;

  const ComposerScreen({super.key, this.existingPost, this.onPostSaved});

  @override
  State<ComposerScreen> createState() => _ComposerScreenState();
}

class _ComposerScreenState extends State<ComposerScreen> {
  final _captionController = TextEditingController();
  final _linkController = TextEditingController();

  List<Map<String, dynamic>> _pages = [];
  final Set<int> _selectedPageIds = {};
  final Map<int, Map<String, dynamic>> _tiktokCreatorInfo = {};
  final Set<int> _loadingTikTokInfoIds = {};

  String _mediaType = 'text'; // text | image | video | link
  final List<_PickedMediaItem> _mediaItems = [];
  String _publishMode = 'now'; // now | schedule | draft
  DateTime? _scheduledTime;
  bool _tiktokConsentGiven = false;
  String? _tiktokPrivacyLevel;
  bool _tiktokAllowComment = false;
  bool _tiktokAllowDuet = false;
  bool _tiktokAllowStitch = false;
  bool _tiktokDiscloseCommercial = false;
  bool _tiktokBrandContent = false;
  bool _tiktokBrandOrganic = false;

  bool _isLoadingPages = true;
  bool _isSubmitting = false;
  bool _isGeneratingTikTokAI = false;

  bool get _isEditing => widget.existingPost != null;

  void _resetTikTokPublishingOptions() {
    _tiktokConsentGiven = false;
    _tiktokPrivacyLevel = null;
    _tiktokAllowComment = false;
    _tiktokAllowDuet = false;
    _tiktokAllowStitch = false;
    _tiktokDiscloseCommercial = false;
    _tiktokBrandContent = false;
    _tiktokBrandOrganic = false;
  }

  @override
  void initState() {
    super.initState();
    _prefillFromExisting();
    _fetchPages();
    _captionController.addListener(
      () => setState(() => _tiktokConsentGiven = false),
    );
    _linkController.addListener(() => setState(() {}));
  }

  void _prefillFromExisting() {
    final post = widget.existingPost;
    if (post == null) return;
    _captionController.text = post['caption']?.toString() ?? '';
    _tiktokConsentGiven = post['tiktok_consent'] == true;
    _tiktokPrivacyLevel = post['tiktok_privacy_level']?.toString();
    _tiktokAllowComment = post['tiktok_allow_comment'] == true;
    _tiktokAllowDuet = post['tiktok_allow_duet'] == true;
    _tiktokAllowStitch = post['tiktok_allow_stitch'] == true;
    _tiktokDiscloseCommercial = post['tiktok_disclose_commercial'] == true;
    _tiktokBrandContent = post['tiktok_brand_content'] == true;
    _tiktokBrandOrganic = post['tiktok_brand_organic'] == true;
    _mediaType = post['media_type']?.toString() ?? 'text';
    _linkController.text = post['link_url']?.toString() ?? '';

    final rawPaths = (post['media_paths'] as List?)?.cast<String>() ?? [];
    if (rawPaths.isEmpty && post['media_path'] != null) {
      rawPaths.add(post['media_path'].toString());
    }
    for (final url in rawPaths) {
      _mediaItems.add(
        _PickedMediaItem(uploadedUrl: url, name: url.split('/').last),
      );
    }

    final status = post['status']?.toString();
    if (status == 'draft') {
      _publishMode = 'draft';
    } else if (post['scheduled_at'] != null) {
      _publishMode = 'schedule';
      final raw = post['scheduled_at'].toString();
      final parsed = DateTime.tryParse(raw.endsWith('Z') ? raw : '${raw}Z');
      _scheduledTime = parsed?.toLocal();
    }

    final targets = (post['targets'] as List?) ?? [];
    for (final t in targets) {
      if (t['social_account_id'] is int) {
        _selectedPageIds.add(t['social_account_id'] as int);
      }
    }
  }

  @override
  void dispose() {
    _captionController.dispose();
    _linkController.dispose();
    super.dispose();
  }

  Future<void> _fetchPages() async {
    setState(() => _isLoadingPages = true);
    try {
      final pages = await ApiService().getAccounts();
      if (!mounted) return;
      setState(() {
        _pages = pages;
        if (!_isEditing && _selectedPageIds.isEmpty && _pages.isNotEmpty) {
          _selectedPageIds.add(_pages.first['id'] as int);
        }
      });
      for (final account in pages) {
        final id = account['id'] as int;
        if (account['platform'] == 'tiktok' && _selectedPageIds.contains(id)) {
          await _loadTikTokCreatorInfo(id);
        }
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(
              'Không tải được danh sách Trang: ${ApiService.formatError(e)}',
            ),
          ),
        );
      }
    } finally {
      if (mounted) setState(() => _isLoadingPages = false);
    }
  }

  List<Map<String, dynamic>> get _selectedTikTokAccounts => _pages
      .where(
        (account) =>
            account['platform'] == 'tiktok' &&
            _selectedPageIds.contains(account['id']),
      )
      .toList();

  bool get _tiktokPrivacyAvailable =>
      _selectedTikTokAccounts.isNotEmpty &&
      _selectedTikTokAccounts.every((account) {
        final info = _tiktokCreatorInfo[account['id'] as int];
        final levels = info?['privacy_level_options'];
        return levels is List && levels.contains('SELF_ONLY');
      });

  bool get _canSubmitWithTikTokOptions {
    if (_publishMode == 'draft' || _selectedTikTokAccounts.isEmpty) return true;
    if (_mediaType != 'video' || _mediaItems.length != 1) return false;
    if (_tiktokPrivacyLevel != 'SELF_ONLY' ||
        !_tiktokPrivacyAvailable ||
        !_tiktokConsentGiven) {
      return false;
    }
    if (_selectedTikTokAccounts.any((account) {
      final info = _tiktokCreatorInfo[account['id'] as int];
      return info == null || info['can_post'] == false;
    })) {
      return false;
    }
    if (_tiktokDiscloseCommercial &&
        !_tiktokBrandContent &&
        !_tiktokBrandOrganic) {
      return false;
    }
    return !_tiktokBrandContent || _tiktokPrivacyLevel != 'SELF_ONLY';
  }

  Future<void> _loadTikTokCreatorInfo(int accountId) async {
    if (_loadingTikTokInfoIds.contains(accountId) ||
        _tiktokCreatorInfo.containsKey(accountId)) {
      return;
    }
    setState(() => _loadingTikTokInfoIds.add(accountId));
    try {
      final info = await ApiService().getTikTokCreatorInfo(accountId);
      if (!mounted) return;
      setState(() => _tiktokCreatorInfo[accountId] = info);
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(
              'Không tải được thông tin TikTok: ${ApiService.formatError(e)}',
            ),
          ),
        );
      }
    } finally {
      if (mounted) setState(() => _loadingTikTokInfoIds.remove(accountId));
    }
  }

  Future<void> _pickImages() async {
    final picker = ImagePicker();
    final files = await picker.pickMultiImage();
    if (files.isEmpty) return;

    final loaded = <_PickedMediaItem>[];
    for (final f in files) {
      final bytes = await f.readAsBytes();
      loaded.add(_PickedMediaItem(file: f, bytes: bytes, name: f.name));
    }
    if (!mounted) return;
    setState(() {
      _mediaType = 'image';
      _mediaItems.addAll(loaded);
      _tiktokConsentGiven = false;
    });
  }

  Future<void> _pickVideo() async {
    final picker = ImagePicker();
    final video = await picker.pickVideo(source: ImageSource.gallery);
    if (video == null) return;
    setState(() {
      _mediaType = 'video';
      _mediaItems
        ..clear()
        ..add(_PickedMediaItem(file: video, name: video.name));
      _tiktokConsentGiven = false;
    });
  }

  Future<void> _pickCustomDateTime() async {
    final now = DateTime.now();
    final initial = _scheduledTime ?? now.add(const Duration(hours: 1));
    final date = await showDatePicker(
      context: context,
      initialDate: initial.isBefore(now) ? now : initial,
      firstDate: now,
      lastDate: now.add(const Duration(days: 365)),
    );
    if (date == null || !mounted) return;
    final time = await showTimePicker(
      context: context,
      initialTime: TimeOfDay.fromDateTime(initial),
    );
    if (time == null) return;
    setState(() {
      _publishMode = 'schedule';
      _scheduledTime = DateTime(
        date.year,
        date.month,
        date.day,
        time.hour,
        time.minute,
      );
    });
  }

  void _applyQuickSchedule(DateTime dt) {
    setState(() {
      _publishMode = 'schedule';
      _scheduledTime = dt;
    });
  }

  void _insertTemplate(String snippet) {
    final current = _captionController.text;
    final updated = current.isEmpty ? snippet : '$current\n$snippet';
    _captionController.text = updated;
    _captionController.selection = TextSelection.collapsed(
      offset: updated.length,
    );
  }

  Future<void> _openTikTokAIHelper() async {
    final ideaController = TextEditingController(
      text: _captionController.text.trim(),
    );
    String mode = 'caption';
    bool replaceContent = false;

    final result = await showDialog<Map<String, dynamic>>(
      context: context,
      builder: (dialogContext) {
        return StatefulBuilder(
          builder: (context, setDialogState) {
            return AlertDialog(
              title: const Text('AI nội dung TikTok'),
              content: SizedBox(
                width: 520,
                child: SingleChildScrollView(
                  child: Column(
                    mainAxisSize: MainAxisSize.min,
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      SegmentedButton<String>(
                        segments: const [
                          ButtonSegment(
                            value: 'caption',
                            label: Text('Caption'),
                          ),
                          ButtonSegment(
                            value: 'script',
                            label: Text('Kịch bản'),
                          ),
                          ButtonSegment(
                            value: 'shorten',
                            label: Text('Rút gọn'),
                          ),
                        ],
                        selected: {mode},
                        onSelectionChanged: (values) {
                          setDialogState(() => mode = values.first);
                        },
                      ),
                      const SizedBox(height: 12),
                      TextField(
                        controller: ideaController,
                        minLines: 4,
                        maxLines: 8,
                        decoration: InputDecoration(
                          labelText: mode == 'script'
                              ? 'Tên sản phẩm, ý tưởng hoặc thông tin video'
                              : mode == 'shorten'
                              ? 'Nội dung Facebook cần rút gọn'
                              : 'Ý tưởng caption',
                          alignLabelWithHint: true,
                        ),
                      ),
                      const SizedBox(height: 8),
                      CheckboxListTile(
                        contentPadding: EdgeInsets.zero,
                        value: replaceContent,
                        onChanged: (value) {
                          setDialogState(() => replaceContent = value ?? false);
                        },
                        title: const Text('Thay nội dung hiện có'),
                      ),
                    ],
                  ),
                ),
              ),
              actions: [
                TextButton(
                  onPressed: () => Navigator.pop(dialogContext),
                  child: const Text('Hủy'),
                ),
                FilledButton.icon(
                  onPressed: ideaController.text.trim().isEmpty
                      ? null
                      : () async {
                          Navigator.pop(dialogContext, {
                            'idea': ideaController.text.trim(),
                            'mode': mode,
                            'replace': replaceContent,
                          });
                        },
                  icon: const Icon(Icons.auto_awesome),
                  label: const Text('Tạo nội dung'),
                ),
              ],
            );
          },
        );
      },
    );
    ideaController.dispose();
    if (result == null || !mounted) return;

    setState(() => _isGeneratingTikTokAI = true);
    try {
      final response = await ApiService().generateTikTokAIContent(
        idea: result['idea'] as String,
        mode: result['mode'] as String,
      );
      final content = response['content']?.toString().trim() ?? '';
      if (content.isEmpty) throw Exception('AI không trả về nội dung.');
      if (!mounted) return;
      setState(() {
        if (result['replace'] == true ||
            _captionController.text.trim().isEmpty) {
          _captionController.text = content;
        } else {
          _insertTemplate('\n\n$content');
        }
        _captionController.selection = TextSelection.collapsed(
          offset: _captionController.text.length,
        );
      });
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            'Đã tạo nội dung bằng ${response['provider'] ?? 'AI'}.',
          ),
        ),
      );
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text(ApiService.formatError(e))));
      }
    } finally {
      if (mounted) setState(() => _isGeneratingTikTokAI = false);
    }
  }

  Future<void> _submitPost() async {
    final isDraft = _publishMode == 'draft';
    final tiktokAccounts = _selectedTikTokAccounts;
    if (!isDraft && _selectedPageIds.isEmpty) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('Vui lòng chọn ít nhất một tài khoản đích.'),
        ),
      );
      return;
    }

    if (!isDraft && tiktokAccounts.isNotEmpty) {
      if (_mediaType != 'video' || _mediaItems.length != 1) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('TikTok yêu cầu chọn đúng một video.')),
        );
        return;
      }
      if (!_tiktokConsentGiven) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text('Vui lòng xác nhận đồng ý đăng video lên TikTok.'),
          ),
        );
        return;
      }
      final creatorInfoIsReady = tiktokAccounts.every((account) {
        final info = _tiktokCreatorInfo[account['id'] as int];
        final levels = info?['privacy_level_options'];
        return levels is List &&
            levels.contains('SELF_ONLY') &&
            info?['can_post'] != false;
      });
      if (!creatorInfoIsReady) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text(
              'Tài khoản TikTok chưa sẵn sàng đăng riêng tư hoặc đã đạt giới hạn bài đăng.',
            ),
          ),
        );
        return;
      }
      if (_tiktokPrivacyLevel != 'SELF_ONLY') {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text(
              'Vui lòng chọn quyền riêng tư Chỉ mình tôi cho TikTok.',
            ),
          ),
        );
        return;
      }
      if (_tiktokDiscloseCommercial &&
          !_tiktokBrandContent &&
          !_tiktokBrandOrganic) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text('Vui lòng chọn nội dung quảng bá thương hiệu nào.'),
          ),
        );
        return;
      }
    }

    if (_publishMode == 'schedule') {
      if (_scheduledTime == null) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Vui lòng chọn ngày giờ hẹn đăng.')),
        );
        return;
      }
      if (_scheduledTime!.isBefore(DateTime.now())) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text('Thời gian hẹn đăng phải ở trong tương lai.'),
          ),
        );
        return;
      }
    }

    setState(() => _isSubmitting = true);
    try {
      final uploadedUrls = <String>[];
      if (_mediaType == 'image' || _mediaType == 'video') {
        for (final item in _mediaItems) {
          if (item.uploadedUrl != null) {
            uploadedUrls.add(item.uploadedUrl!);
          } else if (item.file != null) {
            final res = await ApiService().uploadMedia(item.file!);
            uploadedUrls.add(res['media_url'] as String);
          }
        }
      }

      final caption = _captionController.text.trim();
      final linkUrl = _mediaType == 'link' ? _linkController.text.trim() : null;
      final scheduledAt = _publishMode == 'schedule' ? _scheduledTime : null;

      if (_isEditing) {
        await ApiService().updatePost(
          widget.existingPost!['id'] as int,
          caption: caption,
          mediaType: _mediaType,
          mediaPaths: uploadedUrls,
          linkUrl: linkUrl,
          scheduledAt: scheduledAt,
          tiktokConsent: _tiktokConsentGiven,
          tiktokPrivacyLevel: _tiktokPrivacyLevel,
          tiktokAllowComment: _tiktokAllowComment,
          tiktokAllowDuet: _tiktokAllowDuet,
          tiktokAllowStitch: _tiktokAllowStitch,
          tiktokDiscloseCommercial: _tiktokDiscloseCommercial,
          tiktokBrandContent: _tiktokBrandContent,
          tiktokBrandOrganic: _tiktokBrandOrganic,
          isDraft: isDraft,
          targetAccountIds: _selectedPageIds.toList(),
        );
      } else {
        await ApiService().createPost(
          caption: caption,
          mediaType: _mediaType,
          mediaPaths: uploadedUrls,
          linkUrl: linkUrl,
          scheduledAt: scheduledAt,
          tiktokConsent: _tiktokConsentGiven,
          tiktokPrivacyLevel: _tiktokPrivacyLevel,
          tiktokAllowComment: _tiktokAllowComment,
          tiktokAllowDuet: _tiktokAllowDuet,
          tiktokAllowStitch: _tiktokAllowStitch,
          tiktokDiscloseCommercial: _tiktokDiscloseCommercial,
          tiktokBrandContent: _tiktokBrandContent,
          tiktokBrandOrganic: _tiktokBrandOrganic,
          isDraft: isDraft,
          targetAccountIds: _selectedPageIds.toList(),
        );
      }

      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            isDraft
                ? 'Đã lưu vào Bản nháp!'
                : (_publishMode == 'schedule'
                      ? 'Đã lên lịch đăng bài thành công!'
                      : 'Đã gửi bài viết để đăng ngay!'),
          ),
        ),
      );

      if (_isEditing) {
        Navigator.of(context).pop(true);
      } else {
        _captionController.clear();
        _linkController.clear();
        setState(() {
          _mediaItems.clear();
          _mediaType = 'text';
          _publishMode = 'now';
          _scheduledTime = null;
          _tiktokConsentGiven = false;
          _tiktokPrivacyLevel = null;
          _tiktokAllowComment = false;
          _tiktokAllowDuet = false;
          _tiktokAllowStitch = false;
          _tiktokDiscloseCommercial = false;
          _tiktokBrandContent = false;
          _tiktokBrandOrganic = false;
        });
        widget.onPostSaved?.call();
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Thất bại: ${ApiService.formatError(e)}')),
        );
      }
    } finally {
      if (mounted) setState(() => _isSubmitting = false);
    }
  }

  String _formatDateTime(DateTime dt) {
    String two(int n) => n.toString().padLeft(2, '0');
    return '${two(dt.day)}/${two(dt.month)}/${dt.year} ${two(dt.hour)}:${two(dt.minute)}';
  }

  Future<void> _openTikTokPolicy(String url) async {
    final opened = await launchUrl(
      Uri.parse(url),
      mode: LaunchMode.externalApplication,
    );
    if (!opened && mounted) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Không thể mở trang chính sách TikTok.')),
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final selectedNames = _pages
        .where((p) => _selectedPageIds.contains(p['id']))
        .map((p) {
          final name = p['page_name']?.toString() ?? 'Tài khoản';
          return p['platform'] == 'tiktok'
              ? 'TikTok: $name'
              : 'Facebook: $name';
        })
        .toList();

    final body = RefreshIndicator(
      onRefresh: _fetchPages,
      child: ListView(
        padding: const EdgeInsets.all(20),
        children: [
          // 1. Target accounts card
          Card(
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    mainAxisAlignment: MainAxisAlignment.spaceBetween,
                    children: [
                      Text(
                        'Tài khoản đích (${_selectedPageIds.length}/${_pages.length})',
                        style: theme.textTheme.titleSmall?.copyWith(
                          fontWeight: FontWeight.bold,
                        ),
                      ),
                      if (_pages.isNotEmpty)
                        TextButton(
                          onPressed: () {
                            final selectAll =
                                _selectedPageIds.length != _pages.length;
                            setState(() {
                              _resetTikTokPublishingOptions();
                              if (!selectAll) {
                                _selectedPageIds.clear();
                              } else {
                                _selectedPageIds.addAll(
                                  _pages.map((p) => p['id'] as int),
                                );
                              }
                            });
                            if (selectAll) {
                              for (final account in _pages.where(
                                (item) => item['platform'] == 'tiktok',
                              )) {
                                _loadTikTokCreatorInfo(account['id'] as int);
                              }
                            }
                          },
                          child: Text(
                            _selectedPageIds.length == _pages.length
                                ? 'Bỏ chọn tất cả'
                                : 'Chọn tất cả',
                          ),
                        ),
                    ],
                  ),
                  const SizedBox(height: 8),
                  if (_isLoadingPages)
                    const LinearProgressIndicator()
                  else if (_pages.isEmpty)
                    Text(
                      'Chưa có tài khoản mạng xã hội đang hoạt động. Hãy kết nối ở mục Trang trước.',
                      style: TextStyle(
                        color: Colors.orange.shade800,
                        fontSize: 13,
                      ),
                    )
                  else
                    Wrap(
                      spacing: 8,
                      runSpacing: 8,
                      children: _pages.map((page) {
                        final id = page['id'] as int;
                        final selected = _selectedPageIds.contains(id);
                        return FilterChip(
                          selected: selected,
                          selectedColor: const Color(0xFF141413),
                          checkmarkColor: Colors.white,
                          avatar: Icon(
                            page['platform'] == 'tiktok'
                                ? Icons.music_note
                                : Icons.flag,
                            size: 16,
                            color: selected
                                ? Colors.white
                                : const Color(0xFF57554F),
                          ),
                          label: Text(
                            '${page['platform'] == 'tiktok' ? 'TikTok' : 'Facebook'}: '
                            '${page['page_name']?.toString() ?? 'Tài khoản #$id'}',
                            style: TextStyle(
                              fontSize: 12.5,
                              fontWeight: FontWeight.w500,
                              color: selected
                                  ? Colors.white
                                  : const Color(0xFF141413),
                            ),
                          ),
                          onSelected: (val) {
                            setState(() {
                              if (val) {
                                _selectedPageIds.add(id);
                              } else {
                                _selectedPageIds.remove(id);
                              }
                              if (page['platform'] == 'tiktok') {
                                _resetTikTokPublishingOptions();
                              }
                            });
                            if (val && page['platform'] == 'tiktok') {
                              _loadTikTokCreatorInfo(id);
                            }
                          },
                        );
                      }).toList(),
                    ),
                  if (_selectedTikTokAccounts.isNotEmpty) ...[
                    const SizedBox(height: 12),
                    ..._selectedTikTokAccounts.map((account) {
                      final id = account['id'] as int;
                      final info = _tiktokCreatorInfo[id];
                      final privacyOptions = info?['privacy_level_options'];
                      final canPostPrivately =
                          privacyOptions is List &&
                          privacyOptions.contains('SELF_ONLY');
                      return Container(
                        width: double.infinity,
                        margin: const EdgeInsets.only(bottom: 8),
                        padding: const EdgeInsets.all(12),
                        decoration: BoxDecoration(
                          color: const Color(0x0A000000),
                          borderRadius: BorderRadius.circular(10),
                        ),
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              _loadingTikTokInfoIds.contains(id)
                                  ? 'Đang kiểm tra quyền đăng TikTok...'
                                  : info == null
                                  ? 'Chưa lấy được thông tin quyền đăng TikTok.'
                                  : 'Đăng tới ${info['creator_nickname'] ?? account['page_name']} '
                                        '(@${info['creator_username'] ?? account['fb_page_id']})'
                                        '${canPostPrivately ? '' : ' • Không thể đăng riêng tư'}',
                              style: TextStyle(
                                color: canPostPrivately
                                    ? null
                                    : Colors.orange.shade900,
                                fontWeight: FontWeight.w600,
                              ),
                            ),
                            if (info != null && info['can_post'] == false)
                              const Text(
                                'Tài khoản hiện không thể đăng thêm bài. Hãy thử lại sau.',
                                style: TextStyle(color: Colors.red),
                              ),
                          ],
                        ),
                      );
                    }),
                    if (_publishMode != 'draft') ...[
                      DropdownButtonFormField<String>(
                        initialValue: _tiktokPrivacyLevel,
                        decoration: const InputDecoration(
                          labelText: 'Quyền riêng tư TikTok (bắt buộc chọn)',
                        ),
                        items: [
                          if (_tiktokPrivacyAvailable)
                            const DropdownMenuItem(
                              value: 'SELF_ONLY',
                              child: Text('Chỉ mình tôi'),
                            ),
                        ],
                        onChanged: _tiktokPrivacyAvailable
                            ? (value) => setState(() {
                                _tiktokPrivacyLevel = value;
                                _tiktokConsentGiven = false;
                              })
                            : null,
                      ),
                      const SizedBox(height: 4),
                      Text(
                        'App chưa qua TikTok Audit nên MVP chỉ cho phép đăng riêng tư. '
                        'TikTok có thể mất vài phút để xử lý video sau khi gửi.',
                        style: theme.textTheme.bodySmall?.copyWith(
                          color: Colors.grey.shade700,
                        ),
                      ),
                      const SizedBox(height: 8),
                      CheckboxListTile(
                        contentPadding: EdgeInsets.zero,
                        value: _tiktokAllowComment,
                        onChanged:
                            _selectedTikTokAccounts.every(
                              (account) =>
                                  _tiktokCreatorInfo[account['id']]?['comment_disabled'] !=
                                  true,
                            )
                            ? (value) => setState(() {
                                _tiktokAllowComment = value ?? false;
                                _tiktokConsentGiven = false;
                              })
                            : null,
                        title: const Text('Cho phép bình luận'),
                        controlAffinity: ListTileControlAffinity.leading,
                      ),
                      CheckboxListTile(
                        contentPadding: EdgeInsets.zero,
                        value: _tiktokAllowDuet,
                        onChanged:
                            _selectedTikTokAccounts.every(
                              (account) =>
                                  _tiktokCreatorInfo[account['id']]?['duet_disabled'] !=
                                  true,
                            )
                            ? (value) => setState(() {
                                _tiktokAllowDuet = value ?? false;
                                _tiktokConsentGiven = false;
                              })
                            : null,
                        title: const Text('Cho phép Duet'),
                        controlAffinity: ListTileControlAffinity.leading,
                      ),
                      CheckboxListTile(
                        contentPadding: EdgeInsets.zero,
                        value: _tiktokAllowStitch,
                        onChanged:
                            _selectedTikTokAccounts.every(
                              (account) =>
                                  _tiktokCreatorInfo[account['id']]?['stitch_disabled'] !=
                                  true,
                            )
                            ? (value) => setState(() {
                                _tiktokAllowStitch = value ?? false;
                                _tiktokConsentGiven = false;
                              })
                            : null,
                        title: const Text('Cho phép Stitch'),
                        controlAffinity: ListTileControlAffinity.leading,
                      ),
                      SwitchListTile(
                        contentPadding: EdgeInsets.zero,
                        value: _tiktokDiscloseCommercial,
                        onChanged: (value) => setState(() {
                          _tiktokDiscloseCommercial = value;
                          _tiktokConsentGiven = false;
                          if (!value) {
                            _tiktokBrandContent = false;
                            _tiktokBrandOrganic = false;
                          }
                        }),
                        title: const Text('Nội dung có quảng bá thương mại'),
                      ),
                      if (_tiktokDiscloseCommercial) ...[
                        CheckboxListTile(
                          contentPadding: EdgeInsets.zero,
                          value: _tiktokBrandOrganic,
                          onChanged: (value) => setState(() {
                            _tiktokBrandOrganic = value ?? false;
                            _tiktokConsentGiven = false;
                          }),
                          title: const Text('Thương hiệu của bạn'),
                          subtitle: _tiktokBrandOrganic
                              ? const Text(
                                  "Video sẽ được gắn nhãn 'Promotional content'.",
                                )
                              : null,
                          controlAffinity: ListTileControlAffinity.leading,
                        ),
                        const CheckboxListTile(
                          contentPadding: EdgeInsets.zero,
                          value: false,
                          onChanged: null,
                          title: Text('Nội dung có thương hiệu bên thứ ba'),
                          subtitle: Text(
                            'Không khả dụng khi đăng riêng tư; TikTok yêu cầu chế độ Công khai/Bạn bè.',
                          ),
                          controlAffinity: ListTileControlAffinity.leading,
                        ),
                      ],
                      CheckboxListTile(
                        contentPadding: EdgeInsets.zero,
                        value: _tiktokConsentGiven,
                        onChanged:
                            _tiktokPrivacyAvailable &&
                                _tiktokPrivacyLevel == 'SELF_ONLY'
                            ? (value) => setState(
                                () => _tiktokConsentGiven = value ?? false,
                              )
                            : null,
                        title: const Text(
                          'Tôi đồng ý gửi video và caption lên tài khoản TikTok đã chọn.',
                        ),
                        controlAffinity: ListTileControlAffinity.leading,
                      ),
                      Wrap(
                        crossAxisAlignment: WrapCrossAlignment.center,
                        children: [
                          const Text('Bằng việc đăng, bạn đồng ý với '),
                          InkWell(
                            onTap: () => _openTikTokPolicy(
                              'https://www.tiktok.com/legal/page/global/music-usage-confirmation/en',
                            ),
                            child: const Text(
                              'Music Usage Confirmation',
                              style: TextStyle(
                                color: Colors.blue,
                                decoration: TextDecoration.underline,
                              ),
                            ),
                          ),
                          if (_tiktokBrandContent) ...[
                            const Text(' và '),
                            InkWell(
                              onTap: () => _openTikTokPolicy(
                                'https://www.tiktok.com/legal/page/global/bc-policy/en',
                              ),
                              child: const Text(
                                'Branded Content Policy',
                                style: TextStyle(
                                  color: Colors.blue,
                                  decoration: TextDecoration.underline,
                                ),
                              ),
                            ),
                          ],
                          const Text('.'),
                        ],
                      ),
                    ],
                  ],
                ],
              ),
            ),
          ),
          const SizedBox(height: 14),

          // 2. Content & Media Card
          Card(
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    'Loại bài & Nội dung',
                    style: theme.textTheme.titleSmall?.copyWith(
                      fontWeight: FontWeight.bold,
                    ),
                  ),
                  const SizedBox(height: 10),
                  SegmentedButton<String>(
                    segments: const [
                      ButtonSegment(
                        value: 'text',
                        icon: Icon(Icons.notes),
                        label: Text('Văn bản'),
                      ),
                      ButtonSegment(
                        value: 'image',
                        icon: Icon(Icons.photo_library),
                        label: Text('Ảnh'),
                      ),
                      ButtonSegment(
                        value: 'video',
                        icon: Icon(Icons.videocam),
                        label: Text('Video'),
                      ),
                      ButtonSegment(
                        value: 'link',
                        icon: Icon(Icons.link),
                        label: Text('Liên kết'),
                      ),
                    ],
                    selected: {_mediaType},
                    onSelectionChanged: (sel) {
                      setState(() {
                        _mediaType = sel.first;
                        if (_mediaType == 'text' || _mediaType == 'link') {
                          _mediaItems.clear();
                        }
                      });
                    },
                  ),
                  const SizedBox(height: 14),
                  TextField(
                    controller: _captionController,
                    maxLines: 5,
                    decoration: InputDecoration(
                      labelText: 'Viết nội dung bài đăng...',
                      alignLabelWithHint: true,
                      counterText: '${_captionController.text.length} ký tự',
                    ),
                  ),
                  const SizedBox(height: 8),
                  Wrap(
                    spacing: 8,
                    runSpacing: 6,
                    children: [
                      ActionChip(
                        avatar: _isGeneratingTikTokAI
                            ? const SizedBox(
                                width: 16,
                                height: 16,
                                child: CircularProgressIndicator(
                                  strokeWidth: 2,
                                ),
                              )
                            : const Icon(Icons.auto_awesome, size: 16),
                        label: const Text('AI TikTok'),
                        onPressed: _isGeneratingTikTokAI
                            ? null
                            : _openTikTokAIHelper,
                      ),
                      ActionChip(
                        avatar: const Icon(Icons.tag, size: 16),
                        label: const Text('#khuyenmai'),
                        onPressed: () => _insertTemplate('#khuyenmai #uudai'),
                      ),
                      ActionChip(
                        avatar: const Icon(Icons.auto_awesome, size: 16),
                        label: const Text('Mẫu kêu gọi inbox'),
                        onPressed: () => _insertTemplate(
                          'Inbox ngay để được tư vấn chi tiết!',
                        ),
                      ),
                    ],
                  ),
                  if (_mediaType == 'link') ...[
                    const SizedBox(height: 12),
                    TextField(
                      controller: _linkController,
                      decoration: const InputDecoration(
                        labelText: 'Đường dẫn liên kết (URL)',
                        hintText: 'https://example.com',
                        prefixIcon: Icon(Icons.link),
                      ),
                    ),
                  ],
                  if (_mediaType == 'image') ...[
                    const SizedBox(height: 14),
                    Row(
                      children: [
                        OutlinedButton.icon(
                          onPressed: _pickImages,
                          icon: const Icon(Icons.add_photo_alternate_outlined),
                          label: Text(
                            _mediaItems.isEmpty ? 'Chọn ảnh' : 'Thêm ảnh',
                          ),
                        ),
                        if (_mediaItems.isNotEmpty) ...[
                          const SizedBox(width: 10),
                          Text('${_mediaItems.length} ảnh'),
                        ],
                      ],
                    ),
                  ],
                  if (_mediaType == 'video') ...[
                    const SizedBox(height: 14),
                    OutlinedButton.icon(
                      onPressed: _pickVideo,
                      icon: const Icon(Icons.video_file_outlined),
                      label: Text(
                        _mediaItems.isEmpty ? 'Chọn video' : 'Đổi video',
                      ),
                    ),
                  ],
                  if (_mediaItems.isNotEmpty) ...[
                    const SizedBox(height: 12),
                    SizedBox(
                      height: 108,
                      child: ListView.separated(
                        scrollDirection: Axis.horizontal,
                        itemCount: _mediaItems.length,
                        separatorBuilder: (_, __) => const SizedBox(width: 10),
                        itemBuilder: (ctx, i) {
                          final item = _mediaItems[i];
                          return Stack(
                            children: [
                              Container(
                                width: 108,
                                height: 108,
                                decoration: BoxDecoration(
                                  borderRadius: BorderRadius.circular(12),
                                  color: Colors.grey.shade200,
                                ),
                                clipBehavior: Clip.antiAlias,
                                child: item.bytes != null
                                    ? Image.memory(
                                        item.bytes!,
                                        fit: BoxFit.cover,
                                      )
                                    : (item.uploadedUrl != null &&
                                          _mediaType == 'image')
                                    ? Image.network(
                                        item.uploadedUrl!,
                                        fit: BoxFit.cover,
                                        errorBuilder: (_, __, ___) => Center(
                                          child: Text(
                                            item.name,
                                            textAlign: TextAlign.center,
                                          ),
                                        ),
                                      )
                                    : Center(
                                        child: Padding(
                                          padding: const EdgeInsets.all(8),
                                          child: Column(
                                            mainAxisAlignment:
                                                MainAxisAlignment.center,
                                            children: [
                                              const Icon(
                                                Icons.videocam,
                                                size: 28,
                                              ),
                                              const SizedBox(height: 4),
                                              Text(
                                                item.name,
                                                maxLines: 2,
                                                overflow: TextOverflow.ellipsis,
                                                style: const TextStyle(
                                                  fontSize: 11,
                                                ),
                                              ),
                                            ],
                                          ),
                                        ),
                                      ),
                              ),
                              Positioned(
                                top: 4,
                                right: 4,
                                child: InkWell(
                                  onTap: () =>
                                      setState(() => _mediaItems.removeAt(i)),
                                  child: Container(
                                    padding: const EdgeInsets.all(4),
                                    decoration: const BoxDecoration(
                                      color: Colors.black54,
                                      shape: BoxShape.circle,
                                    ),
                                    child: const Icon(
                                      Icons.close,
                                      size: 14,
                                      color: Colors.white,
                                    ),
                                  ),
                                ),
                              ),
                            ],
                          );
                        },
                      ),
                    ),
                  ],
                ],
              ),
            ),
          ),
          const SizedBox(height: 14),

          // 3. Schedule / Publishing Mode Card
          Card(
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    'Tùy chọn đăng bài',
                    style: theme.textTheme.titleSmall?.copyWith(
                      fontWeight: FontWeight.bold,
                    ),
                  ),
                  const SizedBox(height: 10),
                  SegmentedButton<String>(
                    segments: const [
                      ButtonSegment(
                        value: 'now',
                        icon: Icon(Icons.send),
                        label: Text('Đăng ngay'),
                      ),
                      ButtonSegment(
                        value: 'schedule',
                        icon: Icon(Icons.schedule),
                        label: Text('Hẹn giờ'),
                      ),
                      ButtonSegment(
                        value: 'draft',
                        icon: Icon(Icons.drafts),
                        label: Text('Lưu nháp'),
                      ),
                    ],
                    selected: {_publishMode},
                    onSelectionChanged: (sel) {
                      setState(() => _publishMode = sel.first);
                    },
                  ),
                  if (_publishMode == 'schedule') ...[
                    const SizedBox(height: 12),
                    Wrap(
                      spacing: 8,
                      runSpacing: 8,
                      children: [
                        ActionChip(
                          label: const Text('+1 giờ'),
                          onPressed: () => _applyQuickSchedule(
                            DateTime.now().add(const Duration(hours: 1)),
                          ),
                        ),
                        ActionChip(
                          label: const Text('+3 giờ'),
                          onPressed: () => _applyQuickSchedule(
                            DateTime.now().add(const Duration(hours: 3)),
                          ),
                        ),
                        ActionChip(
                          label: const Text('Ngày mai 09:00'),
                          onPressed: () {
                            final tmr = DateTime.now().add(
                              const Duration(days: 1),
                            );
                            _applyQuickSchedule(
                              DateTime(tmr.year, tmr.month, tmr.day, 9, 0),
                            );
                          },
                        ),
                        OutlinedButton.icon(
                          onPressed: _pickCustomDateTime,
                          icon: const Icon(Icons.calendar_month, size: 18),
                          label: Text(
                            _scheduledTime == null
                                ? 'Chọn ngày & giờ'
                                : _formatDateTime(_scheduledTime!),
                          ),
                        ),
                      ],
                    ),
                  ],
                ],
              ),
            ),
          ),
          const SizedBox(height: 14),

          // 4. Live Facebook Preview Card
          Card(
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    'Xem trước bài đăng',
                    style: theme.textTheme.titleSmall?.copyWith(
                      fontWeight: FontWeight.bold,
                      color: Colors.grey.shade700,
                    ),
                  ),
                  const SizedBox(height: 12),
                  Row(
                    children: [
                      const CircleAvatar(
                        backgroundColor: Color(0xFF1877F2),
                        child: Icon(Icons.flag, color: Colors.white, size: 18),
                      ),
                      const SizedBox(width: 10),
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              selectedNames.isEmpty
                                  ? 'Chọn một Trang Facebook'
                                  : selectedNames.join(', '),
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                              style: const TextStyle(
                                fontWeight: FontWeight.w600,
                              ),
                            ),
                            Text(
                              _publishMode == 'schedule' &&
                                      _scheduledTime != null
                                  ? 'Hẹn giờ • ${_formatDateTime(_scheduledTime!)}'
                                  : (_publishMode == 'draft'
                                        ? 'Bản nháp'
                                        : 'Vừa xong • Công khai'),
                              style: TextStyle(
                                fontSize: 12,
                                color: Colors.grey.shade600,
                              ),
                            ),
                          ],
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 12),
                  Text(
                    _captionController.text.trim().isEmpty
                        ? 'Nội dung bài viết của bạn sẽ hiển thị tại đây...'
                        : _captionController.text.trim(),
                    style: TextStyle(
                      color: _captionController.text.trim().isEmpty
                          ? Colors.grey.shade400
                          : Colors.black87,
                    ),
                  ),
                  if (_mediaType == 'link' &&
                      _linkController.text.trim().isNotEmpty) ...[
                    const SizedBox(height: 10),
                    Container(
                      padding: const EdgeInsets.all(10),
                      decoration: BoxDecoration(
                        color: Colors.grey.shade100,
                        borderRadius: BorderRadius.circular(10),
                      ),
                      child: Row(
                        children: [
                          const Icon(Icons.link, size: 18),
                          const SizedBox(width: 8),
                          Expanded(
                            child: Text(
                              _linkController.text.trim(),
                              style: const TextStyle(
                                color: Colors.blue,
                                fontSize: 13,
                              ),
                              overflow: TextOverflow.ellipsis,
                            ),
                          ),
                        ],
                      ),
                    ),
                  ],
                ],
              ),
            ),
          ),
          const SizedBox(height: 20),

          FilledButton.icon(
            onPressed: _isSubmitting || !_canSubmitWithTikTokOptions
                ? null
                : _submitPost,
            style: FilledButton.styleFrom(
              padding: const EdgeInsets.symmetric(vertical: 16),
              shape: RoundedRectangleBorder(
                borderRadius: BorderRadius.circular(12),
              ),
            ),
            icon: _isSubmitting
                ? const SizedBox(
                    width: 18,
                    height: 18,
                    child: CircularProgressIndicator(
                      strokeWidth: 2,
                      color: Colors.white,
                    ),
                  )
                : Icon(
                    _publishMode == 'draft'
                        ? Icons.save_outlined
                        : (_publishMode == 'schedule'
                              ? Icons.schedule_send
                              : Icons.send),
                  ),
            label: Text(
              _isSubmitting
                  ? 'Đang gửi...'
                  : _isEditing
                  ? 'Lưu thay đổi'
                  : _publishMode == 'draft'
                  ? 'Lưu nháp'
                  : _publishMode == 'schedule'
                  ? 'Lên lịch đăng'
                  : 'Đăng ngay',
              style: const TextStyle(fontSize: 16),
            ),
          ),
        ],
      ),
    );

    if (_isEditing) {
      return Scaffold(
        appBar: AppBar(title: const Text('Chỉnh sửa bài viết')),
        body: body,
      );
    }
    return body;
  }
}
