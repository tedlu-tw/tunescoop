import Foundation
import ServiceManagement

/// Opening Tunescoop when you log in, through macOS's login items.
///
/// macOS lists the app under System Settings, General, Login Items, where
/// it can also be turned off; `status` always reads the current setting.
/// Only a packaged app can be a login item.
enum LoginItem {
    enum Status: Equatable {
        case on
        case off
        /// Turned on, but macOS wants it allowed in System Settings.
        case needsApproval
    }

    static var isAvailable: Bool {
        Bundle.main.bundleURL.pathExtension == "app"
    }

    static var status: Status {
        switch SMAppService.mainApp.status {
        case .enabled: .on
        case .requiresApproval: .needsApproval
        default: .off
        }
    }

    static func set(_ on: Bool) throws {
        if on {
            try SMAppService.mainApp.register()
        } else {
            try SMAppService.mainApp.unregister()
        }
    }

    static func openSystemSettings() {
        SMAppService.openSystemSettingsLoginItems()
    }
}
