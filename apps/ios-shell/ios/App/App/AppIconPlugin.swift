import Capacitor
import Foundation
import UIKit

/// Native side of apps/web/components/native-app-icon.ts's `AppIcon` plugin
/// (Seasonal Themes Phase 6). The smallest bridge over Apple's documented
/// alternate-icon API:
/// `UIApplication.shared.supportsAlternateIcons`, `.alternateIconName` and
/// `.setAlternateIconName(_:completionHandler:)`.
///
/// Security: the web layer names an icon by an approved *key*; only the keys
/// in `approvedIcons` map to an icon set compiled into this build
/// (ASSETCATALOG_COMPILER_ALTERNATE_APPICON_NAMES). Anything else is refused.
/// Nothing here accepts an icon name, path or URL from PCC, remote
/// configuration or the frontend, and nothing else about the app can be
/// configured through it. "classic" restores the primary icon (nil).
///
/// Behaviour: UIKit is used on the main thread only; one change at a time
/// (a second request while one is pending is refused, never queued); a
/// change is reported only after the operating system's completion handler
/// confirms it, and the result is the icon iOS then reports. iOS shows its
/// own confirmation alert, which this plugin never tries to suppress.
/// Nothing calls this automatically: every change is a user action in the
/// App Themes page.
///
/// Repo-local plugin: registered in MainViewController.capacitorDidLoad(),
/// installed by scripts/install-widget-sources.sh.
@objc(AppIconPlugin)
public class AppIconPlugin: CAPPlugin, CAPBridgedPlugin {
    public let identifier = "AppIconPlugin"
    public let jsName = "AppIcon"
    public let pluginMethods: [CAPPluginMethod] = [
        CAPPluginMethod(name: "getState", returnType: CAPPluginReturnPromise),
        CAPPluginMethod(name: "setIcon", returnType: CAPPluginReturnPromise),
    ]

    /// Approved key -> alternate icon set name (nil = the primary AppIcon).
    /// Must match the asset catalogue and the build setting.
    private static let approvedIcons: [String: String?] = [
        "classic": nil,
        "christmas": "AppIcon-Christmas",
    ]

    /// Main-thread only.
    private var changeInFlight = false

    private static func key(forIconName name: String?) -> String {
        guard let name = name else { return "classic" }
        for (key, value) in approvedIcons where value == name {
            return key
        }
        return "unknown"
    }

    private func state() -> [String: Any] {
        let app = UIApplication.shared
        return [
            "supported": app.supportsAlternateIcons,
            "current": AppIconPlugin.key(forIconName: app.alternateIconName),
            "available": AppIconPlugin.approvedIcons.keys.sorted(),
        ]
    }

    @objc func getState(_ call: CAPPluginCall) {
        DispatchQueue.main.async {
            call.resolve(self.state())
        }
    }

    @objc func setIcon(_ call: CAPPluginCall) {
        guard let key = call.getString("icon"), let target = AppIconPlugin.approvedIcons[key] else {
            call.reject("This icon is not available", "unknown_icon")
            return
        }
        DispatchQueue.main.async {
            let app = UIApplication.shared
            guard app.supportsAlternateIcons else {
                call.reject("This device does not support alternate icons", "unsupported")
                return
            }
            guard !self.changeInFlight else {
                call.reject("An icon change is already in progress", "busy")
                return
            }
            guard app.applicationState == .active else {
                call.reject("The app must be in the foreground to change its icon", "not_active")
                return
            }
            if app.alternateIconName == target {
                var result = self.state()
                result["changed"] = false
                call.resolve(result)
                return
            }
            self.changeInFlight = true
            app.setAlternateIconName(target) { error in
                DispatchQueue.main.async {
                    self.changeInFlight = false
                    if error != nil {
                        // Never surface raw system error text to the web layer.
                        call.reject("iOS could not change the icon", "failed")
                        return
                    }
                    var result = self.state()
                    result["changed"] = true
                    call.resolve(result)
                }
            }
        }
    }
}
