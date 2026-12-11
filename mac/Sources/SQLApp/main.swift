// SQL.app — sql's own window. A small native terminal (SwiftTerm) that runs the `sql` app, so nobody
// needs Ghostty, iTerm or Terminal. Over plain Terminal it adds: the hand pointer over buttons (OSC 22),
// ⌘ shortcuts that reach sql (⌘S save, ⌘R run, ⌘↵ statement, ⌘A select all…), ⌘+ / ⌘− zoom,
// the dark look of the app edge to edge, and a window that remembers its size.

import AppKit
import SwiftTerm

// ---------- what to run ----------

let home = FileManager.default.homeDirectoryForCurrentUser.path

func sqlCommand(_ extra: [String]) -> (String, [String]) {
    // `SQLApp --run <program> <args…>` runs exactly that (used by "New window" inside sql).
    if let i = extra.firstIndex(of: "--run"), i + 1 < extra.count {
        return (extra[i + 1], Array(extra[(i + 2)...]))
    }
    let env = ProcessInfo.processInfo.environment
    let candidates = [env["SQL_BIN"], "\(home)/.local/bin/sql"].compactMap { $0 }
    for c in candidates where FileManager.default.isExecutableFile(atPath: c) {
        return (c, extra)
    }
    let py = "\(home)/.config/sql-practice/venv/bin/python"        // older installs
    if FileManager.default.isExecutableFile(atPath: py) {
        return (py, ["\(home)/.config/sql-practice/sql_app.py"] + extra)
    }
    return ("/bin/zsh", ["-lic", "sql " + extra.joined(separator: " ")])
}

func environment() -> [String] {
    var env = ProcessInfo.processInfo.environment
    let brew = ["/opt/homebrew/bin", "/opt/homebrew/sbin", "/usr/local/bin"]
    env["PATH"] = (["\(home)/.local/bin"] + brew + [env["PATH"] ?? "/usr/bin:/bin:/usr/sbin:/sbin"]).joined(separator: ":")
    env["TERM"] = "xterm-256color"
    env["COLORTERM"] = "truecolor"
    env["TERM_PROGRAM"] = "SQLApp"
    env["SQL_APP_BUNDLE"] = Bundle.main.bundlePath
    if env["LANG"] == nil { env["LANG"] = "en_US.UTF-8" }
    return env.map { "\($0.key)=\($0.value)" }
}

// ---------- colours (match sql's dark theme) ----------

func rgb(_ hex: UInt32) -> NSColor {
    NSColor(srgbRed: CGFloat((hex >> 16) & 0xFF) / 255, green: CGFloat((hex >> 8) & 0xFF) / 255,
            blue: CGFloat(hex & 0xFF) / 255, alpha: 1)
}

func tc(_ hex: UInt32) -> SwiftTerm.Color {
    SwiftTerm.Color(red: UInt16((hex >> 16) & 0xFF) * 257, green: UInt16((hex >> 8) & 0xFF) * 257,
                    blue: UInt16(hex & 0xFF) * 257)
}

let background: UInt32 = 0x1B1D23
let palette: [UInt32] = [0x1B1D23, 0xF2777A, 0x99CC99, 0xFFCC66, 0x6699CC, 0xCC99CC, 0x66CCCC, 0xD3D0C8,
                         0x747369, 0xF2777A, 0x99CC99, 0xFFCC66, 0x6699CC, 0xCC99CC, 0x66CCCC, 0xF2F0EC]

// ---------- the terminal view ----------

@MainActor
final class SQLTerminal: LocalProcessTerminalView {
    var fontSize: CGFloat = CGFloat(UserDefaults.standard.double(forKey: "fontSize")) {
        didSet { applyFont(); UserDefaults.standard.set(Double(fontSize), forKey: "fontSize") }
    }

    func applyFont() {
        let size = min(max(fontSize, 9), 28)
        font = NSFont(name: "SF Mono", size: size) ?? NSFont(name: "Menlo", size: size)
            ?? NSFont.monospacedSystemFont(ofSize: size, weight: .regular)
    }

    func setup() {
        if fontSize == 0 { fontSize = 15 } else { applyFont() }
        nativeBackgroundColor = rgb(background)
        nativeForegroundColor = rgb(0xE6E6E6)
        caretColor = rgb(0xF0A04B)
        selectedTextBackgroundColor = rgb(0x3A4150)
        installColors(palette.map(tc))
        optionAsMetaKey = true          // ⌥R arrives as Alt+R, exactly what sql expects
    }

    /// Sends a key to sql as the program sees it (ESC + key = Alt+key, or a control byte).
    func key(_ s: String) { send(txt: s) }
}

// ---------- window + menu ----------

@MainActor
final class Controller: NSObject, NSWindowDelegate, LocalProcessTerminalViewDelegate {
    let window: NSWindow
    let term: SQLTerminal

    init(args: [String]) {
        let frame = NSRect(x: 0, y: 0, width: 1400, height: 880)
        window = NSWindow(contentRect: frame, styleMask: [.titled, .closable, .miniaturizable, .resizable,
                                                          .fullSizeContentView],
                          backing: .buffered, defer: false)
        term = SQLTerminal(frame: frame)
        super.init()
        window.title = "SQL"
        window.titlebarAppearsTransparent = true
        window.backgroundColor = rgb(background)
        window.appearance = NSAppearance(named: .darkAqua)
        window.minSize = NSSize(width: 700, height: 420)
        window.tabbingMode = .disallowed
        window.delegate = self
        if !window.setFrameUsingName("SQLMain") { window.center() }
        window.setFrameAutosaveName("SQLMain")

        // a little room under the title bar so the traffic lights don't sit on sql's top bar
        let container = NSView(frame: frame)
        container.wantsLayer = true
        container.layer?.backgroundColor = rgb(background).cgColor
        term.translatesAutoresizingMaskIntoConstraints = false
        container.addSubview(term)
        NSLayoutConstraint.activate([
            term.leadingAnchor.constraint(equalTo: container.leadingAnchor, constant: 6),
            term.trailingAnchor.constraint(equalTo: container.trailingAnchor, constant: -6),
            term.topAnchor.constraint(equalTo: container.topAnchor, constant: 28),
            term.bottomAnchor.constraint(equalTo: container.bottomAnchor, constant: -4),
        ])
        window.contentView = container
        term.setup()
        term.processDelegate = self

        let (exe, argv) = sqlCommand(args)
        term.startProcess(executable: exe, args: argv, environment: environment(), execName: nil,
                          currentDirectory: home)
        window.makeKeyAndOrderFront(nil)
        window.makeFirstResponder(term)
    }

    // LocalProcessTerminalViewDelegate
    func sizeChanged(source: LocalProcessTerminalView, newCols: Int, newRows: Int) {}
    func setTerminalTitle(source: LocalProcessTerminalView, title: String) {
        window.title = title.isEmpty ? "SQL" : title
    }
    func hostCurrentDirectoryUpdate(source: TerminalView, directory: String?) {}
    func processTerminated(source: TerminalView, exitCode: Int32?) {
        DispatchQueue.main.async { self.window.close() }
    }

    // Closing the window asks sql to quit (it checks for unsaved files first).
    func windowShouldClose(_ sender: NSWindow) -> Bool {
        if term.process.running {
            term.key("\u{1b}q")
            return false
        }
        return true
    }

    func windowWillClose(_ notification: Notification) {
        App.shared.controllers.removeAll { $0 === self }
        if App.shared.controllers.isEmpty { NSApp.terminate(nil) }
    }
}

@MainActor
final class App: NSObject, NSApplicationDelegate {
    static let shared = App()
    var controllers: [Controller] = []

    var front: Controller? {
        controllers.first { $0.window.isKeyWindow } ?? controllers.last
    }

    func applicationDidFinishLaunching(_ n: Notification) {
        buildMenu()
        let args = Array(CommandLine.arguments.dropFirst()).filter { !$0.hasPrefix("-psn_") && !$0.hasPrefix("-NS") }
        controllers.append(Controller(args: args))
        NSApp.activate(ignoringOtherApps: true)
    }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        let running = controllers.filter { $0.term.process.running }
        if running.isEmpty { return .terminateNow }
        running.forEach { $0.term.key("\u{1b}q") }        // let sql save/ask, then the windows close
        return .terminateCancel
    }

    // ---- menu: each ⌘ shortcut sends sql's own key ----

    private func item(_ title: String, _ key: String, _ mods: NSEvent.ModifierFlags = [.command],
                      send: String? = nil, action: Selector? = nil) -> NSMenuItem {
        let it = NSMenuItem(title: title, action: action ?? #selector(sendKey(_:)), keyEquivalent: key)
        it.keyEquivalentModifierMask = mods
        it.representedObject = send
        it.target = action == nil ? self : nil
        if action == #selector(zoomIn) || action == #selector(zoomOut) || action == #selector(zoomReset)
            || action == #selector(newWindow) || action == #selector(copyText) { it.target = self }
        return it
    }

    @objc func sendKey(_ sender: NSMenuItem) {
        if let s = sender.representedObject as? String { front?.term.key(s) }
    }
    @objc func zoomIn() { front.map { $0.term.fontSize += 1 } }
    @objc func zoomOut() { front.map { $0.term.fontSize -= 1 } }
    @objc func zoomReset() { front.map { $0.term.fontSize = 15 } }
    @objc func newWindow() { controllers.append(Controller(args: [])) }
    @objc func copyText() {
        // a mouse selection in the window (⌥-drag) copies as is; otherwise sql copies its own selection
        guard let t = front?.term else { return }
        let pb = NSPasteboard.general
        let before = pb.changeCount
        t.copy(self)
        if pb.changeCount == before || (pb.string(forType: .string) ?? "").isEmpty { t.key("\u{03}") }
    }

    func buildMenu() {
        let main = NSMenu()
        func sub(_ title: String, _ items: [NSMenuItem]) {
            let m = NSMenu(title: title)
            items.forEach { m.addItem($0) }
            let top = NSMenuItem(title: title, action: nil, keyEquivalent: "")
            top.submenu = m
            main.addItem(top)
        }
        let esc = "\u{1b}"
        sub("SQL", [
            NSMenuItem(title: "About SQL", action: #selector(NSApplication.orderFrontStandardAboutPanel(_:)),
                       keyEquivalent: ""),
            .separator(),
            item("Keyboard Shortcuts…", "/", send: "\u{1b}[24~"),            // F12: sql's keys screen
            .separator(),
            NSMenuItem(title: "Hide SQL", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h"),
            item("Quit SQL", "q", send: esc + "q"),
        ])
        sub("File", [
            item("New Window", "n", [.command, .shift], action: #selector(newWindow)),
            item("New File…", "n", send: esc + "n"),
            item("Open…", "o", send: esc + "o"),
            item("Save", "s", send: esc + "s"),
            item("Close Tab", "w", send: esc + "w"),
            .separator(),
            item("Next Tab", "]", send: "\u{1b}[6;5~"),
            item("Previous Tab", "[", send: "\u{1b}[5;5~"),
            .separator(),
            item("Home (connections)", "g", send: esc + "g"),
        ])
        sub("Edit", [
            item("Undo", "z", send: "\u{1a}"),
            item("Redo", "z", [.command, .shift], send: "\u{19}"),
            .separator(),
            item("Cut", "x", send: "\u{18}"),
            item("Copy", "c", action: #selector(copyText)),
            NSMenuItem(title: "Paste", action: #selector(TerminalView.paste(_:)), keyEquivalent: "v"),
            item("Select All", "a", send: "\u{01}"),
            .separator(),
            item("Find…", "f", send: "\u{06}"),
            item("Find Next", "g", send: "\u{07}"),
            .separator(),
            item("Command Palette…", "p", [.command, .shift], send: "\u{10}"),
        ])
        sub("Query", [
            item("Run Statement", "\r", send: "\u{1b}[13;3u"),
            item("Run All", "r", send: esc + "r"),
            item("Run New Only", "r", [.command, .shift], send: esc + "R"),
            item("Explain", "e", send: esc + "e"),
            item("Format", "f", [.command, .option], send: esc + "f"),
            .separator(),
            item("Previous Command", String(UnicodeScalar(NSUpArrowFunctionKey)!), send: "\u{1b}[1;3A"),
            item("Next Command", String(UnicodeScalar(NSDownArrowFunctionKey)!), send: "\u{1b}[1;3B"),
            item("History", "y", send: esc + "h"),
            .separator(),
            item("What Does This Query Do?", "e", [.command, .shift], send: esc + "E"),
        ])
        sub("Learn", [
            item("Course & Interview Practice", "p", send: esc + "p"),
            item("Check Practice Answer", "2", send: "\u{1b}OQ"),       // F2
            item("AI Tutor", "i", send: esc + "i"),
        ])
        sub("Database", [
            item("Choose Database…", "d", send: esc + "d"),
            item("Connections…", "k", send: esc + "k"),
            item("Search Objects…", "j", send: esc + "j"),
            item("Files / Database Sidebar", "t", send: esc + "t"),
            item("Editor ⇄ Results", "l", send: esc + "l"),
        ])
        sub("View", [
            item("Zoom In", "+", action: #selector(zoomIn)),
            item("Zoom In", "=", action: #selector(zoomIn)),
            item("Zoom Out", "-", action: #selector(zoomOut)),
            item("Actual Size", "0", action: #selector(zoomReset)),
            .separator(),
            item("Context Help", "1", send: "\u{1b}OP"),                  // F1
            NSMenuItem(title: "Enter Full Screen", action: #selector(NSWindow.toggleFullScreen(_:)),
                       keyEquivalent: "f").withMods([.command, .control]),
        ])
        let win = NSMenu(title: "Window")
        win.addItem(NSMenuItem(title: "Minimize", action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m"))
        win.addItem(NSMenuItem(title: "Zoom", action: #selector(NSWindow.performZoom(_:)), keyEquivalent: ""))
        let wtop = NSMenuItem(title: "Window", action: nil, keyEquivalent: "")
        wtop.submenu = win
        main.addItem(wtop)
        NSApp.windowsMenu = win
        NSApp.mainMenu = main
    }
}

extension NSMenuItem {
    func withMods(_ m: NSEvent.ModifierFlags) -> NSMenuItem { keyEquivalentModifierMask = m; return self }
}

let app = NSApplication.shared
app.setActivationPolicy(.regular)
app.delegate = App.shared
app.run()
