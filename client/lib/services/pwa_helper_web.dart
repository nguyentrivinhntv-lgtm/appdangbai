import 'dart:js_interop';

@JS('pwaCanInstall')
external JSBoolean _pwaCanInstall();

@JS('pwaIsStandalone')
external JSBoolean _pwaIsStandalone();

@JS('pwaInstall')
external JSPromise<JSBoolean> _pwaInstall();

@JS('pwaOnStateChange')
external void _pwaOnStateChange(JSFunction callback);

class PwaHelper {
  static bool get canInstall {
    try {
      return _pwaCanInstall().toDart;
    } catch (_) {
      return false;
    }
  }

  static bool get isStandalone {
    try {
      return _pwaIsStandalone().toDart;
    } catch (_) {
      return false;
    }
  }

  static void listenStateChange(void Function() onChange) {
    try {
      _pwaOnStateChange(onChange.toJS);
    } catch (_) {}
  }

  static Future<bool> promptInstall() async {
    try {
      final result = await _pwaInstall().toDart;
      return result.toDart;
    } catch (_) {
      return false;
    }
  }
}
