import AVFoundation

/// Microphone permission, asked by the app itself in packaged builds so the
/// macOS prompt names Tunescoop and shows its usage text. The engine records
/// as a child of the app and inherits the answer.
enum MicrophonePermission {
    /// Asking without NSMicrophoneUsageDescription in Info.plist crashes the
    /// app, so builds run from source (no Info.plist) leave it to the engine.
    static var appCanAsk: Bool {
        Bundle.main.object(forInfoDictionaryKey: "NSMicrophoneUsageDescription") != nil
    }

    /// True if recording may go ahead. Shows the system prompt the first time.
    static func ensureAllowed() async -> Bool {
        guard appCanAsk else { return true }
        switch AVCaptureDevice.authorizationStatus(for: .audio) {
        case .authorized:
            return true
        case .notDetermined:
            return await AVCaptureDevice.requestAccess(for: .audio)
        case .denied, .restricted:
            return false
        @unknown default:
            return false
        }
    }
}
