import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'package:fb_autopost_client/main.dart';

void main() {
  testWidgets('Shows login screen when no JWT token is stored', (WidgetTester tester) async {
    SharedPreferences.setMockInitialValues({});
    await tester.pumpWidget(const FBAutoPosterApp());
    await tester.pumpAndSettle();

    expect(find.text('FB Auto-Poster'), findsOneWidget);
    expect(find.text('Đăng nhập'), findsOneWidget);
    expect(find.byType(TextFormField), findsNWidgets(2));
  });
}
