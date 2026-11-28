import AppKit

let app = NSApplication.shared
app.setActivationPolicy(.accessory)

func showError(_ message: String) {
    app.activate(ignoringOtherApps: true)
    let alert = NSAlert()
    alert.messageText = "无法启动 Claude OpenAI"
    alert.informativeText = message
    alert.runModal()
}

guard let launcher = Bundle.main.url(forResource: "Start", withExtension: "command"),
      let terminal = NSWorkspace.shared.urlForApplication(withBundleIdentifier: "com.apple.Terminal") else {
    showError("找不到应用启动文件或 macOS 终端。")
    exit(1)
}

NSWorkspace.shared.open([launcher], withApplicationAt: terminal, configuration: .init()) { _, error in
    DispatchQueue.main.async {
        if let error {
            showError(error.localizedDescription)
        }
        app.terminate(nil)
    }
}
app.run()
