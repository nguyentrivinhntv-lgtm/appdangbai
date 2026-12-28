import 'dart:async';
import 'package:dio/dio.dart';
import 'package:flutter/foundation.dart';
import 'package:image_picker/image_picker.dart';
import 'package:shared_preferences/shared_preferences.dart';

class ApiService {
  static final ApiService _instance = ApiService._internal();
  factory ApiService() => _instance;

  static const _tokenKey = 'jwt_token';
  static const _baseUrlKey = 'api_base_url';

  late final Dio dio;
  final StreamController<void> _unauthorizedController =
      StreamController<void>.broadcast();

  Stream<void> get onUnauthorized => _unauthorizedController.stream;

  static const _envBaseUrl = String.fromEnvironment('API_BASE_URL');

  static String get defaultBaseUrl {
    if (_envBaseUrl.isNotEmpty) {
      return _envBaseUrl.replaceAll(RegExp(r'/+$'), '');
    }
    if (!kIsWeb && defaultTargetPlatform == TargetPlatform.android) {
      return 'http://10.0.2.2:8000';
    }
    return 'http://localhost:8000';
  }

  ApiService._internal() {
    dio = Dio(
      BaseOptions(
        baseUrl: defaultBaseUrl,
        connectTimeout: const Duration(seconds: 10),
        receiveTimeout: const Duration(seconds: 60),
      ),
    );

    dio.interceptors.add(
      InterceptorsWrapper(
        onRequest: (options, handler) async {
          final prefs = await SharedPreferences.getInstance();
          final customBase = prefs.getString(_baseUrlKey);
          if (customBase != null && customBase.isNotEmpty) {
            options.baseUrl = customBase;
          }
          final token = prefs.getString(_tokenKey);
          if (token != null && token.isNotEmpty) {
            options.headers['Authorization'] = 'Bearer $token';
          }
          return handler.next(options);
        },
        onError: (error, handler) async {
          if (error.response?.statusCode == 401 &&
              !error.requestOptions.path.contains('/auth/login')) {
            final prefs = await SharedPreferences.getInstance();
            await prefs.remove(_tokenKey);
            _unauthorizedController.add(null);
          }
          return handler.next(error);
        },
      ),
    );
  }

  Future<String> getBaseUrl() async {
    final prefs = await SharedPreferences.getInstance();
    return prefs.getString(_baseUrlKey) ?? defaultBaseUrl;
  }

  Future<void> setBaseUrl(String url) async {
    final normalized = url.trim().replaceAll(RegExp(r'/+$'), '');
    final prefs = await SharedPreferences.getInstance();
    if (normalized.isEmpty) {
      await prefs.remove(_baseUrlKey);
      dio.options.baseUrl = defaultBaseUrl;
    } else {
      await prefs.setString(_baseUrlKey, normalized);
      dio.options.baseUrl = normalized;
    }
  }

  static String formatError(Object error) {
    if (error is DioException) {
      final data = error.response?.data;
      if (data is Map && data['detail'] != null) {
        final detail = data['detail'];
        if (detail is String) return detail;
        if (detail is List && detail.isNotEmpty) {
          return detail
              .map((e) => e is Map ? (e['msg'] ?? e.toString()) : e.toString())
              .join('; ');
        }
      }
      if (error.type == DioExceptionType.connectionError ||
          error.type == DioExceptionType.connectionTimeout) {
        return 'Không thể kết nối máy chủ (${error.requestOptions.baseUrl}). Hãy kiểm tra xem backend FastAPI đã chạy chưa.';
      }
      return error.message ?? 'Lỗi mạng';
    }
    return error.toString();
  }

  // --- Auth ---

  Future<String> login(String email, String password) async {
    final formData = FormData.fromMap({
      'username': email.trim(),
      'password': password,
    });
    final res = await dio.post('/auth/login', data: formData);
    final token = res.data['access_token'] as String;
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(_tokenKey, token);
    return token;
  }

  Future<void> register(String email, String password) async {
    await dio.post(
      '/auth/register',
      data: {'email': email.trim(), 'password': password},
    );
  }

  Future<void> logout() async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.remove(_tokenKey);
  }

  Future<Map<String, dynamic>> getMe() async {
    final res = await dio.get('/auth/me');
    return Map<String, dynamic>.from(res.data);
  }

  // --- Facebook Pages ---

  Future<Map<String, dynamic>> getFacebookLoginUrl({
    String? redirectUri,
  }) async {
    final res = await dio.get(
      '/auth/facebook/login-url',
      queryParameters: {if (redirectUri != null) 'redirect_uri': redirectUri},
    );
    return Map<String, dynamic>.from(res.data);
  }

  Future<Map<String, dynamic>> completeFacebookCallback(
    String code, {
    String? state,
    String? redirectUri,
  }) async {
    final res = await dio.get(
      '/auth/facebook/callback',
      queryParameters: {
        'code': code,
        if (state != null) 'state': state,
        if (redirectUri != null) 'redirect_uri': redirectUri,
      },
    );
    return Map<String, dynamic>.from(res.data);
  }

  Future<Map<String, dynamic>> getTikTokLoginUrl({String? redirectUri}) async {
    final res = await dio.get(
      '/auth/tiktok/login-url',
      queryParameters: {if (redirectUri != null) 'redirect_uri': redirectUri},
    );
    return Map<String, dynamic>.from(res.data);
  }

  Future<Map<String, dynamic>> completeTikTokCallback(
    String code, {
    required String state,
    required String redirectUri,
  }) async {
    final res = await dio.get(
      '/auth/tiktok/callback',
      queryParameters: {
        'code': code,
        'state': state,
        'redirect_uri': redirectUri,
      },
    );
    return Map<String, dynamic>.from(res.data);
  }

  Future<Map<String, dynamic>> getTikTokCreatorInfo(int accountId) async {
    final res = await dio.get('/auth/tiktok/accounts/$accountId/creator-info');
    return Map<String, dynamic>.from(res.data);
  }

  Future<List<Map<String, dynamic>>> getPages({
    bool includeInactive = false,
  }) async {
    final res = await dio.get(
      '/auth/facebook/pages',
      queryParameters: {'include_inactive': includeInactive},
    );
    return List<Map<String, dynamic>>.from(
      (res.data as List).map((e) => Map<String, dynamic>.from(e)),
    );
  }

  Future<List<Map<String, dynamic>>> getAccounts({
    bool includeInactive = false,
  }) async {
    final res = await dio.get(
      '/auth/accounts',
      queryParameters: {'include_inactive': includeInactive},
    );
    return List<Map<String, dynamic>>.from(
      (res.data as List).map((e) => Map<String, dynamic>.from(e)),
    );
  }

  Future<Map<String, dynamic>> togglePageActive(
    int accountId,
    bool isActive,
  ) async {
    final res = await dio.patch(
      '/auth/facebook/pages/$accountId',
      data: {'is_active': isActive},
    );
    return Map<String, dynamic>.from(res.data);
  }

  Future<Map<String, dynamic>> toggleAccountActive(
    int accountId,
    bool isActive,
  ) async {
    final res = await dio.patch(
      '/auth/accounts/$accountId',
      data: {'is_active': isActive},
    );
    return Map<String, dynamic>.from(res.data);
  }

  Future<Map<String, dynamic>> verifyPage(int accountId) async {
    final res = await dio.post('/auth/facebook/pages/$accountId/verify');
    return Map<String, dynamic>.from(res.data);
  }

  Future<void> disconnectPage(int accountId) async {
    await dio.delete('/auth/facebook/pages/$accountId');
  }

  Future<void> disconnectAccount(int accountId) async {
    await dio.delete('/auth/accounts/$accountId');
  }

  // --- Media & Posts ---

  Future<Map<String, dynamic>> uploadMedia(XFile file) async {
    final bytes = await file.readAsBytes();
    final formData = FormData.fromMap({
      'file': MultipartFile.fromBytes(bytes, filename: file.name),
    });
    final res = await dio.post('/posts/upload-media', data: formData);
    return Map<String, dynamic>.from(res.data);
  }

  Future<Map<String, dynamic>> getStats() async {
    final res = await dio.get('/posts/stats');
    return Map<String, dynamic>.from(res.data);
  }

  Future<List<Map<String, dynamic>>> getPosts({
    String? status,
    String? search,
    int? accountId,
  }) async {
    final res = await dio.get(
      '/posts',
      queryParameters: {
        if (status != null && status != 'all') 'status': status,
        if (search != null && search.trim().isNotEmpty) 'search': search.trim(),
        if (accountId != null) 'account_id': accountId,
      },
    );
    return List<Map<String, dynamic>>.from(
      (res.data as List).map((e) => Map<String, dynamic>.from(e)),
    );
  }

  Future<Map<String, dynamic>> createPost({
    required String caption,
    required String mediaType,
    List<String> mediaPaths = const [],
    String? linkUrl,
    DateTime? scheduledAt,
    bool tiktokConsent = false,
    String? tiktokPrivacyLevel,
    bool tiktokAllowComment = false,
    bool tiktokAllowDuet = false,
    bool tiktokAllowStitch = false,
    bool tiktokDiscloseCommercial = false,
    bool tiktokBrandContent = false,
    bool tiktokBrandOrganic = false,
    bool isDraft = false,
    required List<int> targetAccountIds,
  }) async {
    final res = await dio.post(
      '/posts',
      data: {
        'caption': caption,
        'media_type': mediaType,
        'media_path': mediaPaths.isNotEmpty ? mediaPaths.first : null,
        'media_paths': mediaPaths,
        'link_url': linkUrl,
        'scheduled_at': scheduledAt?.toUtc().toIso8601String(),
        'tiktok_consent': tiktokConsent,
        'tiktok_privacy_level': tiktokPrivacyLevel,
        'tiktok_allow_comment': tiktokAllowComment,
        'tiktok_allow_duet': tiktokAllowDuet,
        'tiktok_allow_stitch': tiktokAllowStitch,
        'tiktok_disclose_commercial': tiktokDiscloseCommercial,
        'tiktok_brand_content': tiktokBrandContent,
        'tiktok_brand_organic': tiktokBrandOrganic,
        'is_draft': isDraft,
        'target_account_ids': targetAccountIds,
      },
    );
    return Map<String, dynamic>.from(res.data);
  }

  Future<Map<String, dynamic>> updatePost(
    int postId, {
    String? caption,
    String? mediaType,
    List<String>? mediaPaths,
    String? linkUrl,
    DateTime? scheduledAt,
    bool? tiktokConsent,
    String? tiktokPrivacyLevel,
    bool? tiktokAllowComment,
    bool? tiktokAllowDuet,
    bool? tiktokAllowStitch,
    bool? tiktokDiscloseCommercial,
    bool? tiktokBrandContent,
    bool? tiktokBrandOrganic,
    bool? isDraft,
    List<int>? targetAccountIds,
  }) async {
    final res = await dio.patch(
      '/posts/$postId',
      data: {
        if (caption != null) 'caption': caption,
        if (mediaType != null) 'media_type': mediaType,
        if (mediaPaths != null)
          'media_path': mediaPaths.isNotEmpty ? mediaPaths.first : null,
        if (mediaPaths != null) 'media_paths': mediaPaths,
        if (linkUrl != null) 'link_url': linkUrl,
        if (scheduledAt != null)
          'scheduled_at': scheduledAt.toUtc().toIso8601String(),
        if (tiktokConsent != null) 'tiktok_consent': tiktokConsent,
        if (tiktokPrivacyLevel != null)
          'tiktok_privacy_level': tiktokPrivacyLevel,
        if (tiktokAllowComment != null)
          'tiktok_allow_comment': tiktokAllowComment,
        if (tiktokAllowDuet != null) 'tiktok_allow_duet': tiktokAllowDuet,
        if (tiktokAllowStitch != null) 'tiktok_allow_stitch': tiktokAllowStitch,
        if (tiktokDiscloseCommercial != null)
          'tiktok_disclose_commercial': tiktokDiscloseCommercial,
        if (tiktokBrandContent != null)
          'tiktok_brand_content': tiktokBrandContent,
        if (tiktokBrandOrganic != null)
          'tiktok_brand_organic': tiktokBrandOrganic,
        if (isDraft != null) 'is_draft': isDraft,
        if (targetAccountIds != null) 'target_account_ids': targetAccountIds,
      },
    );
    return Map<String, dynamic>.from(res.data);
  }

  Future<Map<String, dynamic>> publishNow(int postId) async {
    final res = await dio.post('/posts/$postId/publish-now');
    return Map<String, dynamic>.from(res.data);
  }

  Future<Map<String, dynamic>> retryPost(int postId) async {
    final res = await dio.post('/posts/$postId/retry');
    return Map<String, dynamic>.from(res.data);
  }

  Future<Map<String, dynamic>> duplicatePost(int postId) async {
    final res = await dio.post('/posts/$postId/duplicate');
    return Map<String, dynamic>.from(res.data);
  }

  Future<Map<String, dynamic>> getPostEngagement(int postId) async {
    final res = await dio.get('/posts/$postId/engagement');
    return Map<String, dynamic>.from(res.data);
  }

  Future<void> deletePost(int postId) async {
    await dio.delete('/posts/$postId');
  }

  // --- Chatbot (Comment Auto-Reply) ---

  Future<Map<String, dynamic>> getChatbotWebhookInfo() async {
    final res = await dio.get('/chatbot/webhook-info');
    return Map<String, dynamic>.from(res.data);
  }

  Future<List<Map<String, dynamic>>> getChatbotRules() async {
    final res = await dio.get('/chatbot/rules');
    return List<Map<String, dynamic>>.from(
      (res.data as List).map((e) => Map<String, dynamic>.from(e)),
    );
  }

  Future<Map<String, dynamic>> createChatbotRule({
    required String name,
    int? socialAccountId,
    String? fbPostId,
    String triggerSource = 'both',
    required String keywords,
    String? replyComment,
    String? privateMessage,
    String? quickReplies,
    bool isActive = true,
  }) async {
    final res = await dio.post(
      '/chatbot/rules',
      data: {
        'name': name,
        'social_account_id': socialAccountId,
        'fb_post_id': fbPostId,
        'trigger_source': triggerSource,
        'keywords': keywords,
        'reply_comment': replyComment,
        'private_message': privateMessage,
        'quick_replies': quickReplies,
        'is_active': isActive,
      },
    );
    return Map<String, dynamic>.from(res.data);
  }

  Future<Map<String, dynamic>> updateChatbotRule(
    int ruleId, {
    String? name,
    int? socialAccountId,
    String? fbPostId,
    String? triggerSource,
    String? keywords,
    String? replyComment,
    String? privateMessage,
    String? quickReplies,
    bool? isActive,
  }) async {
    final res = await dio.patch(
      '/chatbot/rules/$ruleId',
      data: {
        if (name != null) 'name': name,
        if (socialAccountId != null) 'social_account_id': socialAccountId,
        if (fbPostId != null) 'fb_post_id': fbPostId,
        if (triggerSource != null) 'trigger_source': triggerSource,
        if (keywords != null) 'keywords': keywords,
        if (replyComment != null) 'reply_comment': replyComment,
        if (privateMessage != null) 'private_message': privateMessage,
        if (quickReplies != null) 'quick_replies': quickReplies,
        if (isActive != null) 'is_active': isActive,
      },
    );
    return Map<String, dynamic>.from(res.data);
  }

  Future<void> deleteChatbotRule(int ruleId) async {
    await dio.delete('/chatbot/rules/$ruleId');
  }

  Future<List<Map<String, dynamic>>> getChatbotLogs() async {
    final res = await dio.get('/chatbot/logs');
    return List<Map<String, dynamic>>.from(
      (res.data as List).map((e) => Map<String, dynamic>.from(e)),
    );
  }

  Future<Map<String, dynamic>> simulateChatbotComment({
    required String commentText,
    String source = 'messenger',
    int? socialAccountId,
    String? fbPostId,
    String commenterName = 'Khách hàng thử nghiệm',
  }) async {
    final res = await dio.post(
      '/chatbot/simulate',
      data: {
        'comment_text': commentText,
        'source': source,
        'social_account_id': socialAccountId,
        'fb_post_id': fbPostId,
        'commenter_name': commenterName,
        'save_log': true,
      },
    );
    return Map<String, dynamic>.from(res.data);
  }

  Future<Map<String, dynamic>> pollChatbotNow() async {
    final res = await dio.post('/chatbot/poll-now');
    return Map<String, dynamic>.from(res.data);
  }

  Future<Map<String, dynamic>> getChatbotAISettings() async {
    final res = await dio.get('/chatbot/ai-settings');
    return Map<String, dynamic>.from(res.data);
  }

  Future<Map<String, dynamic>> updateChatbotAISettings({
    required bool isEnabled,
    required String provider,
    String? apiBaseUrl,
    required String model,
    String? apiKey,
    bool clearApiKey = false,
    String? systemPrompt,
    required String replyMode,
    String? defaultQuickReplies,
  }) async {
    final res = await dio.put(
      '/chatbot/ai-settings',
      data: {
        'is_enabled': isEnabled,
        'provider': provider,
        'api_base_url': apiBaseUrl,
        'model': model,
        if (apiKey != null && apiKey.isNotEmpty) 'api_key': apiKey,
        'clear_api_key': clearApiKey,
        'system_prompt': systemPrompt,
        'reply_mode': replyMode,
        'default_quick_replies': defaultQuickReplies,
      },
    );
    return Map<String, dynamic>.from(res.data);
  }

  Future<Map<String, dynamic>> testChatbotAI({
    required String message,
    String source = 'messenger',
    int? profileId,
  }) async {
    final res = await dio.post(
      '/chatbot/ai-test',
      data: {
        'message': message,
        'source': source,
        if (profileId != null) 'profile_id': profileId,
      },
    );
    return Map<String, dynamic>.from(res.data);
  }

  Future<Map<String, dynamic>> generateTikTokAIContent({
    required String idea,
    required String mode,
    int? profileId,
  }) async {
    final res = await dio.post(
      '/chatbot/tiktok-ai-content',
      data: {
        'idea': idea,
        'mode': mode,
        if (profileId != null) 'profile_id': profileId,
      },
    );
    return Map<String, dynamic>.from(res.data);
  }

  Future<List<Map<String, dynamic>>> getChatbotAIProfiles() async {
    final res = await dio.get('/chatbot/ai-profiles');
    return List<Map<String, dynamic>>.from(
      (res.data as List).map((e) => Map<String, dynamic>.from(e)),
    );
  }

  Future<Map<String, dynamic>> createChatbotAIProfile({
    required String name,
    required String provider,
    String? apiBaseUrl,
    required String model,
    String? apiKey,
    int priority = 1,
    bool isActive = true,
  }) async {
    final res = await dio.post(
      '/chatbot/ai-profiles',
      data: {
        'name': name,
        'provider': provider,
        'api_base_url': apiBaseUrl,
        'model': model,
        if (apiKey != null && apiKey.isNotEmpty) 'api_key': apiKey,
        'priority': priority,
        'is_active': isActive,
      },
    );
    return Map<String, dynamic>.from(res.data);
  }

  Future<Map<String, dynamic>> updateChatbotAIProfile(
    int profileId, {
    String? name,
    String? provider,
    String? apiBaseUrl,
    String? model,
    String? apiKey,
    bool clearApiKey = false,
    int? priority,
    bool? isActive,
  }) async {
    final res = await dio.patch(
      '/chatbot/ai-profiles/$profileId',
      data: {
        if (name != null) 'name': name,
        if (provider != null) 'provider': provider,
        if (apiBaseUrl != null) 'api_base_url': apiBaseUrl,
        if (model != null) 'model': model,
        if (apiKey != null && apiKey.isNotEmpty) 'api_key': apiKey,
        'clear_api_key': clearApiKey,
        if (priority != null) 'priority': priority,
        if (isActive != null) 'is_active': isActive,
      },
    );
    return Map<String, dynamic>.from(res.data);
  }

  Future<void> deleteChatbotAIProfile(int profileId) async {
    await dio.delete('/chatbot/ai-profiles/$profileId');
  }

  // --- AI Customer Orders (Bảng chốt đơn hàng) ---

  Future<List<Map<String, dynamic>>> getChatbotOrders({
    String? status,
    String? search,
  }) async {
    final res = await dio.get(
      '/chatbot/orders',
      queryParameters: {
        if (status != null && status != 'all') 'status': status,
        if (search != null && search.trim().isNotEmpty) 'search': search.trim(),
      },
    );
    return List<Map<String, dynamic>>.from(
      (res.data as List).map((e) => Map<String, dynamic>.from(e)),
    );
  }

  Future<Map<String, dynamic>> createChatbotOrder({
    int? socialAccountId,
    String source = 'comment',
    required String customerName,
    String? phone,
    String? address,
    required String productSummary,
    int quantity = 1,
    String? rawMessage,
    String? note,
    String status = 'pending',
  }) async {
    final res = await dio.post(
      '/chatbot/orders',
      data: {
        'social_account_id': socialAccountId,
        'source': source,
        'customer_name': customerName,
        'phone': phone,
        'address': address,
        'product_summary': productSummary,
        'quantity': quantity,
        'raw_message': rawMessage,
        'note': note,
        'status': status,
      },
    );
    return Map<String, dynamic>.from(res.data);
  }

  Future<Map<String, dynamic>> updateChatbotOrder(
    int orderId, {
    String? customerName,
    String? phone,
    String? address,
    String? productSummary,
    int? quantity,
    String? note,
    String? status,
  }) async {
    final res = await dio.patch(
      '/chatbot/orders/$orderId',
      data: {
        if (customerName != null) 'customer_name': customerName,
        if (phone != null) 'phone': phone,
        if (address != null) 'address': address,
        if (productSummary != null) 'product_summary': productSummary,
        if (quantity != null) 'quantity': quantity,
        if (note != null) 'note': note,
        if (status != null) 'status': status,
      },
    );
    return Map<String, dynamic>.from(res.data);
  }

  Future<void> deleteChatbotOrder(int orderId) async {
    await dio.delete('/chatbot/orders/$orderId');
  }

  Future<Map<String, dynamic>> scanChatbotOrdersFromLogs({int limit = 30}) async {
    final res = await dio.post(
      '/chatbot/orders/scan-logs',
      queryParameters: {'limit': limit},
    );
    return Map<String, dynamic>.from(res.data);
  }

  // --- Read-only Product Catalog ---

  Future<List<Map<String, dynamic>>> getProductCategories() async {
    final res = await dio.get('/products/categories');
    return List<Map<String, dynamic>>.from(
      (res.data as List).map((e) => Map<String, dynamic>.from(e)),
    );
  }

  Future<List<Map<String, dynamic>>> getProducts({
    String? q,
    String? categoryCode,
    int limit = 200,
    int offset = 0,
  }) async {
    final res = await dio.get(
      '/products',
      queryParameters: {
        if (q != null && q.trim().isNotEmpty) 'q': q.trim(),
        if (categoryCode != null && categoryCode.isNotEmpty)
          'category_code': categoryCode,
        'only_selected': true,
        'limit': limit,
        'offset': offset,
      },
    );
    return List<Map<String, dynamic>>.from(
      (res.data as List).map((e) => Map<String, dynamic>.from(e)),
    );
  }
}
