import Cocoa
import WebKit

@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate, WKNavigationDelegate, WKUIDelegate, WKDownloadDelegate {
    private var window: NSWindow!
    private var webView: WKWebView!
    private var serverProcess: Process?
    private var serverBaseURL: URL?
    private var activeDownloads: [ObjectIdentifier: URL] = [:]

    func applicationDidFinishLaunching(_ notification: Notification) {
        setupMenuBar()
        setupWindow()
        showLoadingSplash()
        startBackendServer()
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        return true
    }

    func applicationWillTerminate(_ notification: Notification) {
        stopBackendServer()
    }

    // MARK: - Menu Bar (Enables Cmd+C / Cmd+V / Cmd+A / Cmd+Q natively)
    private func setupMenuBar() {
        let mainMenu = NSMenu()

        // App menu
        let appMenuItem = NSMenuItem()
        mainMenu.addItem(appMenuItem)
        let appMenu = NSMenu(title: "Class Downloader")
        appMenu.addItem(withTitle: "درباره Class Downloader", action: #selector(showAbout), keyEquivalent: "")
        appMenu.addItem(NSMenuItem.separator())
        appMenu.addItem(withTitle: "خروج", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        appMenuItem.submenu = appMenu

        // Edit menu (critical for Cmd+V pasting links!)
        let editMenuItem = NSMenuItem()
        mainMenu.addItem(editMenuItem)
        let editMenu = NSMenu(title: "Edit")
        editMenu.addItem(withTitle: "Undo", action: Selector(("undo:")), keyEquivalent: "z")
        editMenu.addItem(withTitle: "Redo", action: Selector(("redo:")), keyEquivalent: "Z")
        editMenu.addItem(NSMenuItem.separator())
        editMenu.addItem(withTitle: "Cut", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        editMenu.addItem(withTitle: "Copy", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        editMenu.addItem(withTitle: "Paste", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        editMenu.addItem(withTitle: "Select All", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        editMenuItem.submenu = editMenu

        // View menu (Cmd+R reload)
        let viewMenuItem = NSMenuItem()
        mainMenu.addItem(viewMenuItem)
        let viewMenu = NSMenu(title: "View")
        viewMenu.addItem(withTitle: "بارگذاری مجدد", action: #selector(reloadPage), keyEquivalent: "r")
        viewMenuItem.submenu = viewMenu

        NSApplication.shared.mainMenu = mainMenu
    }

    @objc private func showAbout() {
        let alert = NSAlert()
        alert.messageText = "Class Downloader"
        alert.informativeText = "استودیو دانلود و استخراج هوشمند کلاس آنلاین (Adobe Connect)\nنسخه ۲.۰ — طراحی و توسعه توسط AmiRRezA"
        alert.alertStyle = .informational
        alert.addButton(withTitle: "باشه")
        alert.runModal()
    }

    @objc private func reloadPage() {
        if let url = serverBaseURL {
            webView.load(URLRequest(url: url))
        } else {
            webView.reload()
        }
    }

    // MARK: - Window & WebView
    private func setupWindow() {
        let screenFrame = NSScreen.main?.visibleFrame ?? NSRect(x: 0, y: 0, width: 1280, height: 800)
        let width: CGFloat = min(1060, screenFrame.width * 0.85)
        let height: CGFloat = min(800, screenFrame.height * 0.88)
        let originX = screenFrame.midX - width / 2
        let originY = screenFrame.midY - height / 2

        window = NSWindow(
            contentRect: NSRect(x: originX, y: originY, width: width, height: height),
            styleMask: [.titled, .closable, .miniaturizable, .resizable],
            backing: .buffered,
            defer: false
        )
        window.title = "Class Downloader"
        window.minSize = NSSize(width: 720, height: 560)
        window.backgroundColor = NSColor(calibratedRed: 0.027, green: 0.043, blue: 0.078, alpha: 1.0)
        window.titlebarAppearsTransparent = false
        window.appearance = NSAppearance(named: .darkAqua)

        let config = WKWebViewConfiguration()
        config.preferences.setValue(true, forKey: "allowFileAccessFromFileURLs")
        config.websiteDataStore = .default()

        webView = WKWebView(frame: window.contentView!.bounds, configuration: config)
        webView.autoresizingMask = [.width, .height]
        webView.navigationDelegate = self
        webView.uiDelegate = self
        webView.setValue(false, forKey: "drawsBackground")

        window.contentView?.addSubview(webView)
        window.makeKeyAndOrderFront(nil)
        NSApplication.shared.activate(ignoringOtherApps: true)
    }

    private func showLoadingSplash() {
        let html = """
        <!DOCTYPE html>
        <html lang="fa" dir="rtl">
        <head><meta charset="utf-8"><style>
        body {
            margin: 0; height: 100vh; display: flex; flex-direction: column;
            align-items: center; justify-content: center; gap: 16px;
            background: radial-gradient(circle at top right, #1e1b4b, #070b14 60%);
            color: #f8fafc; font-family: -apple-system, BlinkMacSystemFont, Tahoma, sans-serif;
        }
        .spinner {
            width: 44px; height: 44px; border-radius: 50%;
            border: 3px solid rgba(245, 196, 81, 0.2);
            border-top-color: #f5c451;
            animation: spin 0.85s linear infinite;
        }
        @keyframes spin { to { transform: rotate(360deg); } }
        h2 { margin: 0; font-size: 1.15rem; font-weight: 700; }
        p { margin: 0; font-size: 0.85rem; color: #94a3b8; }
        .gold { color: #f5c451; font-weight: 800; }
        </style></head>
        <body>
            <div class="spinner"></div>
            <h2>استودیو دانلود کلاس آنلاین</h2>
            <p>در حال راه‌اندازی موتور پردازش...</p>
        </body></html>
        """
        webView.loadHTMLString(html, baseURL: nil)
    }

    private func showStartupError(_ message: String) {
        let escaped = message
            .replacingOccurrences(of: "&", with: "&amp;")
            .replacingOccurrences(of: "<", with: "&lt;")
            .replacingOccurrences(of: ">", with: "&gt;")
        let html = """
        <!DOCTYPE html>
        <html lang="fa" dir="rtl">
        <head><meta charset="utf-8"><style>
        body {
            margin: 0; padding: 40px; min-height: 100vh; box-sizing: border-box;
            display: flex; align-items: center; justify-content: center;
            background: #070b14; color: #f8fafc; font-family: -apple-system, Tahoma, sans-serif;
        }
        .box {
            max-width: 620px; background: rgba(244, 63, 94, 0.12);
            border: 1px solid rgba(244, 63, 94, 0.35); border-radius: 16px; padding: 24px;
        }
        h2 { margin: 0 0 10px; color: #fb7185; font-size: 1.1rem; }
        pre {
            direction: ltr; text-align: left; white-space: pre-wrap;
            background: rgba(0,0,0,0.35); padding: 12px; border-radius: 10px;
            font-size: 0.82rem; color: #e2e8f0; overflow-x: auto;
        }
        </style></head>
        <body><div class="box">
            <h2>خطا در راه‌اندازی موتور برنامه</h2>
            <pre>\(escaped)</pre>
        </div></body></html>
        """
        webView.loadHTMLString(html, baseURL: nil)
    }

    // MARK: - Embedded Python Backend Lifecycle
    private func findPythonExecutable() -> String? {
        let candidates = [
            "/opt/homebrew/bin/python3",
            "/usr/local/bin/python3",
            "/usr/bin/python3",
        ]
        for path in candidates {
            if FileManager.default.isExecutableFile(atPath: path) {
                return path
            }
        }
        return nil
    }

    private func startBackendServer() {
        guard let pythonPath = findPythonExecutable() else {
            showStartupError("Python 3 روی این سیستم پیدا نشد.\nلطفاً ابتدا Python 3 را نصب کرده و دوباره برنامه را باز کنید.")
            return
        }

        guard let resURL = Bundle.main.resourceURL else {
            showStartupError("پوشه Resources داخل اپلیکیشن پیدا نشد.")
            return
        }

        let srcDir = resURL.appendingPathComponent("src")
        let appPy = srcDir.appendingPathComponent("app.py")
        guard FileManager.default.fileExists(atPath: appPy.path) else {
            showStartupError("فایل app.py در مسیر \(appPy.path) پیدا نشد.")
            return
        }

        let docsDir = FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("Documents")
            .appendingPathComponent("Class Downloader")
        try? FileManager.default.createDirectory(at: docsDir, withIntermediateDirectories: true)

        let proc = Process()
        proc.executableURL = URL(fileURLWithPath: pythonPath)
        proc.arguments = ["-u", appPy.path, "--host", "127.0.0.1", "--port", "0", "--no-browser"]
        proc.currentDirectoryURL = srcDir

        var env = ProcessInfo.processInfo.environment
        env["AMIRREZA_APP_DATA_DIR"] = docsDir.path
        env["PYTHONUNBUFFERED"] = "1"
        env["PATH"] = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:" + (env["PATH"] ?? "")
        proc.environment = env

        let stdoutPipe = Pipe()
        let stderrPipe = Pipe()
        proc.standardOutput = stdoutPipe
        proc.standardError = stderrPipe

        self.serverProcess = proc

        let outHandle = stdoutPipe.fileHandleForReading
        let errHandle = stderrPipe.fileHandleForReading

        var readyFired = false
        var collectedStderr = ""

        errHandle.readabilityHandler = { handle in
            let data = handle.availableData
            if data.isEmpty {
                handle.readabilityHandler = nil
                return
            }
            if let chunk = String(data: data, encoding: .utf8) {
                Task { @MainActor in
                    collectedStderr += chunk
                }
            }
        }

        outHandle.readabilityHandler = { [weak self] handle in
            let data = handle.availableData
            if data.isEmpty {
                handle.readabilityHandler = nil
                return
            }
            guard let text = String(data: data, encoding: .utf8) else { return }
            for rawLine in text.split(separator: "\n") {
                let line = rawLine.trimmingCharacters(in: .whitespacesAndNewlines)
                if line.hasPrefix("AMIRREZA_READY ") {
                    let urlStr = String(line.dropFirst("AMIRREZA_READY ".count)).trimmingCharacters(in: .whitespaces)
                    if let url = URL(string: urlStr) {
                        Task { @MainActor in
                            guard let self = self, !readyFired else { return }
                            readyFired = true
                            self.serverBaseURL = url
                            self.webView.load(URLRequest(url: url))
                        }
                    }
                }
            }
        }

        proc.terminationHandler = { [weak self] p in
            Task { @MainActor in
                guard let self = self else { return }
                if !readyFired {
                    let msg = collectedStderr.isEmpty
                        ? "موتور پایتون با کد \(p.terminationStatus) متوقف شد."
                        : collectedStderr
                    self.showStartupError(msg)
                }
            }
        }

        do {
            try proc.run()
        } catch {
            showStartupError("خطا در اجرای Python:\n\(error.localizedDescription)")
        }
    }

    private func stopBackendServer() {
        if let proc = serverProcess, proc.isRunning {
            proc.terminate()
        }
        serverProcess = nil
    }

    // MARK: - WKNavigationDelegate (Local vs External vs Download)
    func webView(
        _ webView: WKWebView,
        decidePolicyFor navigationAction: WKNavigationAction,
        decisionHandler: @escaping @MainActor (WKNavigationActionPolicy) -> Void
    ) {
        guard let url = navigationAction.request.url else {
            decisionHandler(.allow)
            return
        }

        // Open external URLs (like university Adobe Connect ZIP download) in the user's browser
        if let host = url.host, host != "127.0.0.1", host != "localhost" {
            NSWorkspace.shared.open(url)
            decisionHandler(.cancel)
            return
        }

        // Handle local /api/download via native macOS download
        if url.path == "/api/download" {
            decisionHandler(.download)
            return
        }

        decisionHandler(.allow)
    }

    func webView(
        _ webView: WKWebView,
        decidePolicyFor navigationResponse: WKNavigationResponse,
        decisionHandler: @escaping @MainActor (WKNavigationResponsePolicy) -> Void
    ) {
        if let url = navigationResponse.response.url, url.path == "/api/download" {
            decisionHandler(.download)
            return
        }
        decisionHandler(.allow)
    }

    func webView(_ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) {
        download.delegate = self
    }

    func webView(_ webView: WKWebView, navigationResponse: WKNavigationResponse, didBecome download: WKDownload) {
        download.delegate = self
    }

    // MARK: - WKDownloadDelegate (Native Save Dialog for Downloaded Files)
    func download(
        _ download: WKDownload,
        decideDestinationUsing response: URLResponse,
        suggestedFilename: String,
        completionHandler: @escaping @MainActor (URL?) -> Void
    ) {
        let savePanel = NSSavePanel()
        savePanel.canCreateDirectories = true
        savePanel.nameFieldStringValue = suggestedFilename
        savePanel.directoryURL = FileManager.default.urls(for: .downloadsDirectory, in: .userDomainMask).first

        savePanel.beginSheetModal(for: window) { [weak self] result in
            if result == .OK, let dest = savePanel.url {
                try? FileManager.default.removeItem(at: dest)
                self?.activeDownloads[ObjectIdentifier(download)] = dest
                completionHandler(dest)
            } else {
                completionHandler(nil)
            }
        }
    }

    func downloadDidFinish(_ download: WKDownload) {
        let key = ObjectIdentifier(download)
        if let savedURL = activeDownloads.removeValue(forKey: key) {
            NSWorkspace.shared.activateFileViewerSelecting([savedURL])
        }
    }

    func download(_ download: WKDownload, didFailWithError error: Error, resumeData: Data?) {
        activeDownloads.removeValue(forKey: ObjectIdentifier(download))
    }

    // MARK: - WKUIDelegate (External target=_blank, File Picker, Alerts & Confirms)
    func webView(
        _ webView: WKWebView,
        createWebViewWith configuration: WKWebViewConfiguration,
        for navigationAction: WKNavigationAction,
        windowFeatures: WKWindowFeatures
    ) -> WKWebView? {
        if let url = navigationAction.request.url {
            NSWorkspace.shared.open(url)
        }
        return nil
    }

    func webView(
        _ webView: WKWebView,
        runOpenPanelWith parameters: WKOpenPanelParameters,
        initiatedByFrame frame: WKFrameInfo,
        completionHandler: @escaping @MainActor ([URL]?) -> Void
    ) {
        let panel = NSOpenPanel()
        panel.canChooseFiles = true
        panel.canChooseDirectories = false
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        panel.beginSheetModal(for: window) { result in
            completionHandler(result == .OK ? panel.urls : nil)
        }
    }

    func webView(
        _ webView: WKWebView,
        runJavaScriptAlertPanelWithMessage message: String,
        initiatedByFrame frame: WKFrameInfo,
        completionHandler: @escaping @MainActor () -> Void
    ) {
        let alert = NSAlert()
        alert.messageText = "Class Downloader"
        alert.informativeText = message
        alert.addButton(withTitle: "باشه")
        alert.beginSheetModal(for: window) { _ in
            completionHandler()
        }
    }

    func webView(
        _ webView: WKWebView,
        runJavaScriptConfirmPanelWithMessage message: String,
        initiatedByFrame frame: WKFrameInfo,
        completionHandler: @escaping @MainActor (Bool) -> Void
    ) {
        let alert = NSAlert()
        alert.messageText = "تأیید عملیات"
        alert.informativeText = message
        alert.alertStyle = .warning
        alert.addButton(withTitle: "بله، انجام شود")
        alert.addButton(withTitle: "انصراف")
        alert.beginSheetModal(for: window) { response in
            completionHandler(response == .alertFirstButtonReturn)
        }
    }
}

MainActor.assumeIsolated {
    let app = NSApplication.shared
    app.setActivationPolicy(.regular)
    let delegate = AppDelegate()
    app.delegate = delegate
    app.run()
}
