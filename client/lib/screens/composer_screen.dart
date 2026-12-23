import 'dart:typed_data';
import 'package:flutter/material.dart';
import 'package:image_picker/image_picker.dart';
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

  const ComposerScreen({
    super.key,
    this.existingPost,
    this.onPostSaved,
  });

  @override
  State<ComposerScreen> createState() => _ComposerScreenState();
}

class _ComposerScreenState extends State<ComposerScreen> {
  final _captionController = TextEditingController();
  final _linkController = TextEditingController();

  List<Map<String, dynamic>> _pages = [];
  final Set<int> _selectedPageIds = {};

  String _mediaType = 'text'; // text | image | video | link
  final List<_PickedMediaItem> _mediaItems = [];
  String _publishMode = 'now'; // now | schedule | draft
  DateTime? _scheduledTime;

  bool _isLoadingPages = true;
  bool _isSubmitting = false;

  bool get _isEditing => widget.existingPost != null;

  @override
  void initState() {
    super.initState();
    _prefillFromExisting();
    _fetchPages();
    _captionController.addListener(() => setState(() {}));
    _linkController.addListener(() => setState(() {}));
  }

  void _prefillFromExisting() {
    final post = widget.existingPost;
    if (post == null) return;
    _captionController.text = post['caption']?.toString() ?? '';
    _mediaType = post['media_type']?.toString() ?? 'text';
    _linkController.text = post['link_url']?.toString() ?? '';

    final rawPaths = (post['media_paths'] as List?)?.cast<String>() ?? [];
    if (rawPaths.isEmpty && post['media_path'] != null) {
      rawPaths.add(post['media_path'].toString());
    }
    for (final url in rawPaths) {
      _mediaItems.add(_PickedMediaItem(
        uploadedUrl: url,
        name: url.split('/').last,
      ));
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
      final pages = await ApiService().getPages();
      if (!mounted) return;
      setState(() {
        _pages = pages;
        if (!_isEditing && _selectedPageIds.isEmpty && _pages.isNotEmpty) {
          _selectedPageIds.add(_pages.first['id'] as int);
        }
      });
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Không tải được danh sách Trang: ${ApiService.formatError(e)}')),
        );
      }
    } finally {
      if (mounted) setState(() => _isLoadingPages = false);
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
      _scheduledTime = DateTime(date.year, date.month, date.day, time.hour, time.minute);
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
    _captionController.selection = TextSelection.collapsed(offset: updated.length);
  }

  Future<void> _submitPost() async {
    final isDraft = _publishMode == 'draft';
    if (!isDraft && _selectedPageIds.isEmpty) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Vui lòng chọn ít nhất một Trang đích.')),
      );
      return;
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
          const SnackBar(content: Text('Thời gian hẹn đăng phải ở trong tương lai.')),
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

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final selectedNames = _pages
        .where((p) => _selectedPageIds.contains(p['id']))
        .map((p) => p['page_name']?.toString() ?? 'Page')
        .toList();

    final body = RefreshIndicator(
      onRefresh: _fetchPages,
      child: ListView(
        padding: const EdgeInsets.all(20),
        children: [
          // 1. Target Pages Card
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
                        'Trang đích (${_selectedPageIds.length}/${_pages.length})',
                        style: theme.textTheme.titleSmall?.copyWith(fontWeight: FontWeight.bold),
                      ),
                      if (_pages.isNotEmpty)
                        TextButton(
                          onPressed: () {
                            setState(() {
                              if (_selectedPageIds.length == _pages.length) {
                                _selectedPageIds.clear();
                              } else {
                                _selectedPageIds.addAll(_pages.map((p) => p['id'] as int));
                              }
                            });
                          },
                          child: Text(
                            _selectedPageIds.length == _pages.length ? 'Bỏ chọn tất cả' : 'Chọn tất cả',
                          ),
                        ),
                    ],
                  ),
                  const SizedBox(height: 8),
                  if (_isLoadingPages)
                    const LinearProgressIndicator()
                  else if (_pages.isEmpty)
                    Text(
                      'Chưa có Trang Facebook nào đang hoạt động. Vui lòng kết nối Trang ở mục Trang trước.',
                      style: TextStyle(color: Colors.orange.shade800, fontSize: 13),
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
                          avatar: const Icon(Icons.flag, size: 16),
                          label: Text(page['page_name']?.toString() ?? 'Page #$id'),
                          onSelected: (val) {
                            setState(() {
                              if (val) {
                                _selectedPageIds.add(id);
                              } else {
                                _selectedPageIds.remove(id);
                              }
                            });
                          },
                        );
                      }).toList(),
                    ),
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
                    style: theme.textTheme.titleSmall?.copyWith(fontWeight: FontWeight.bold),
                  ),
                  const SizedBox(height: 10),
                  SegmentedButton<String>(
                    segments: const [
                      ButtonSegment(value: 'text', icon: Icon(Icons.notes), label: Text('Văn bản')),
                      ButtonSegment(value: 'image', icon: Icon(Icons.photo_library), label: Text('Ảnh')),
                      ButtonSegment(value: 'video', icon: Icon(Icons.videocam), label: Text('Video')),
                      ButtonSegment(value: 'link', icon: Icon(Icons.link), label: Text('Liên kết')),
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
                        avatar: const Icon(Icons.tag, size: 16),
                        label: const Text('#khuyenmai'),
                        onPressed: () => _insertTemplate('#khuyenmai #uudai'),
                      ),
                      ActionChip(
                        avatar: const Icon(Icons.auto_awesome, size: 16),
                        label: const Text('Mẫu kêu gọi inbox'),
                        onPressed: () => _insertTemplate('Inbox ngay để được tư vấn chi tiết!'),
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
                          label: Text(_mediaItems.isEmpty ? 'Chọn ảnh' : 'Thêm ảnh'),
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
                      label: Text(_mediaItems.isEmpty ? 'Chọn video' : 'Đổi video'),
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
                                    ? Image.memory(item.bytes!, fit: BoxFit.cover)
                                    : (item.uploadedUrl != null && _mediaType == 'image')
                                        ? Image.network(
                                            item.uploadedUrl!,
                                            fit: BoxFit.cover,
                                            errorBuilder: (_, __, ___) => Center(
                                              child: Text(item.name, textAlign: TextAlign.center),
                                            ),
                                          )
                                        : Center(
                                            child: Padding(
                                              padding: const EdgeInsets.all(8),
                                              child: Column(
                                                mainAxisAlignment: MainAxisAlignment.center,
                                                children: [
                                                  const Icon(Icons.videocam, size: 28),
                                                  const SizedBox(height: 4),
                                                  Text(
                                                    item.name,
                                                    maxLines: 2,
                                                    overflow: TextOverflow.ellipsis,
                                                    style: const TextStyle(fontSize: 11),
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
                                  onTap: () => setState(() => _mediaItems.removeAt(i)),
                                  child: Container(
                                    padding: const EdgeInsets.all(4),
                                    decoration: const BoxDecoration(
                                      color: Colors.black54,
                                      shape: BoxShape.circle,
                                    ),
                                    child: const Icon(Icons.close, size: 14, color: Colors.white),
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
                    style: theme.textTheme.titleSmall?.copyWith(fontWeight: FontWeight.bold),
                  ),
                  const SizedBox(height: 10),
                  SegmentedButton<String>(
                    segments: const [
                      ButtonSegment(value: 'now', icon: Icon(Icons.send), label: Text('Đăng ngay')),
                      ButtonSegment(value: 'schedule', icon: Icon(Icons.schedule), label: Text('Hẹn giờ')),
                      ButtonSegment(value: 'draft', icon: Icon(Icons.drafts), label: Text('Lưu nháp')),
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
                            final tmr = DateTime.now().add(const Duration(days: 1));
                            _applyQuickSchedule(DateTime(tmr.year, tmr.month, tmr.day, 9, 0));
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
                              selectedNames.isEmpty ? 'Chọn một Trang Facebook' : selectedNames.join(', '),
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                              style: const TextStyle(fontWeight: FontWeight.w600),
                            ),
                            Text(
                              _publishMode == 'schedule' && _scheduledTime != null
                                  ? 'Hẹn giờ • ${_formatDateTime(_scheduledTime!)}'
                                  : (_publishMode == 'draft' ? 'Bản nháp' : 'Vừa xong • Công khai'),
                              style: TextStyle(fontSize: 12, color: Colors.grey.shade600),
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
                  if (_mediaType == 'link' && _linkController.text.trim().isNotEmpty) ...[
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
                              style: const TextStyle(color: Colors.blue, fontSize: 13),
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
            onPressed: _isSubmitting ? null : _submitPost,
            style: FilledButton.styleFrom(
              padding: const EdgeInsets.symmetric(vertical: 16),
              shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
            ),
            icon: _isSubmitting
                ? const SizedBox(
                    width: 18,
                    height: 18,
                    child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white),
                  )
                : Icon(
                    _publishMode == 'draft'
                        ? Icons.save_outlined
                        : (_publishMode == 'schedule' ? Icons.schedule_send : Icons.send),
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
