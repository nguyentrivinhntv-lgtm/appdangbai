class PwaHelper {
  static bool get canInstall => false;
  static bool get isStandalone => false;
  static void listenStateChange(void Function() onChange) {}
  static Future<bool> promptInstall() async => false;
}
