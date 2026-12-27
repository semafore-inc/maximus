import AppKit
import WebKit

// A made-up window of another app with things of all kinds, for the test of marks on GitHub: once with the parts of macOS, and
// once as a page. It tells where everything really is, counted by AppKit and by the page and not by Accessibility:
// "kind|name|x|y|width|height", from the upper left of the main display. What does not show has the kind "away".

@MainActor final class Native: NSView, NSTableViewDataSource, NSTableViewDelegate {
    static let columns = ["City", "Nights", "Price"]
    static let first = [["Oslo", "3 nights", "$420"], ["Lisbon", "5 nights", "$380"], ["Porto", "2 nights", "$310"], ["Tallinn", "4 nights", "$275"]]
    let rows = first + (5...40).map { ["Village \($0)", "\($0) days", "$\($0 * 11 + 500)"] }
    let table = NSTableView(), tableScroll = NSScrollView(frame: NSRect(x: 20, y: 20, width: 420, height: 230))
    let letter = NSTextView(usingTextLayoutManager: false), letterScroll = NSScrollView(frame: NSRect(x: 460, y: 20, width: 400, height: 230))
    let label = NSTextField(labelWithString: "Bring gloves and a warm coat to the garden on Saturday")
    var buttons: [NSButton] = [], pictures: [(String, NSImageView)] = []
    let words = ["harbour", "Friday", "lunch", "candles", "umbrella"]

    override init(frame: NSRect) {
        super.init(frame: frame)
        for (index, name) in Self.columns.enumerated() {
            let column = NSTableColumn(identifier: .init(name))
            (column.title, column.width) = (name, index == 0 ? 150 : 110)
            table.addTableColumn(column)
        }
        (table.dataSource, table.delegate, table.rowHeight) = (self, self, 26)
        (tableScroll.documentView, tableScroll.hasVerticalScroller) = (table, true)
        letter.frame = NSRect(x: 0, y: 0, width: 385, height: 230)
        letter.font = .systemFont(ofSize: 15)
        letter.string = "Dear Kim,\n\nwe meet at the harbour on Friday. The boat leaves after lunch, and there will be candles on every table. Please take an umbrella with you, because it often rains there."
        letterScroll.documentView = letter
        label.font = .systemFont(ofSize: 15)
        label.frame = NSRect(x: 20, y: 270, width: 460, height: 22)
        for (index, name) in ["Save", "Send", "Print", "Share"].enumerated() {
            let button = NSButton(title: name, target: nil, action: nil)
            button.frame = NSRect(x: 20 + 100 * index, y: 310, width: 90, height: 30)
            buttons.append(button)
        }
        for (index, name) in ["Red bicycle", "Blue boat", "the green tree"].enumerated() {
            let view = NSImageView(frame: NSRect(x: 460 + 135 * index, y: 290, width: 110, height: 80))
            let colour = [NSColor.systemRed, .systemBlue, .systemGreen][index]
            view.image = NSImage(size: NSSize(width: 110, height: 80), flipped: false) { colour.setFill(); $0.fill(); return true }
            view.setAccessibilityElement(true)
            // The last one has no description, as most pictures.
            if index < 2 { view.setAccessibilityLabel(name) }
            pictures.append((name, view))
        }
        ([tableScroll, letterScroll, label] + buttons + pictures.map(\.1)).forEach(addSubview)
        table.reloadData()
    }
    required init?(coder: NSCoder) { nil }

    func numberOfRows(in tableView: NSTableView) -> Int { rows.count }
    func tableView(_ tableView: NSTableView, viewFor column: NSTableColumn?, row: Int) -> NSView? {
        guard let index = tableView.tableColumns.firstIndex(where: { $0 === column }) else { return nil }
        let cell = NSTableCellView(), text = NSTextField(labelWithString: rows[row][index])
        // As in a sheet: it can be written in.
        text.isEditable = index == 2
        text.frame = NSRect(x: 2, y: 3, width: 100, height: 20)
        cell.addSubview(text)
        cell.textField = text
        return cell
    }

    func places() -> [(kind: String, name: String, frame: NSRect)] {
        var all: [(String, String, NSRect)] = buttons.map { ("button", $0.title, $0.convert($0.bounds, to: nil)) }
        all += pictures.map { ("picture", $0.0, $0.1.convert($0.1.bounds, to: nil)) }
        if let layout = letter.layoutManager, let box = letter.textContainer {
            for word in words {
                let glyphs = layout.glyphRange(forCharacterRange: (letter.string as NSString).range(of: word), actualCharacterRange: nil)
                let place = layout.boundingRect(forGlyphRange: glyphs, in: box).offsetBy(dx: letter.textContainerOrigin.x, dy: letter.textContainerOrigin.y)
                all.append(("word", word, letter.convert(place, to: nil)))
            }
        }
        for word in ["gloves", "coat", "garden"] {
            guard let range = label.stringValue.range(of: word), let font = label.font else { continue }
            func width(_ text: Substring) -> CGFloat { (String(text) as NSString).size(withAttributes: [.font: font]).width }
            let start = width(label.stringValue[..<range.lowerBound])
            all.append(("word", word, label.convert(NSRect(x: 2 + start, y: 0, width: width(label.stringValue[range]), height: 20), to: nil)))
        }
        let view = tableScroll.contentView.convert(tableScroll.contentView.bounds, to: nil)
        for (row, names) in rows.enumerated() {
            let whole = table.convert(table.rect(ofRow: row), to: nil)
            let shows = whole.midY < view.maxY - 26 && whole.midY > view.minY + 13
            if !shows, row % 10 != 9 { continue }
            if !shows {
                all.append(("away", names[0], whole))
                continue
            }
            all.append(("row", names[0], whole.intersection(view)))
            for column in 0..<3 { all.append(("cell", names[column], table.convert(table.frameOfCell(atColumn: column, row: row), to: nil))) }
        }
        return all
    }
}

let page = """
<!doctype html><meta charset=utf-8><style>
body{font:16px sans-serif;margin:16px} td,th{border:1px solid #999;padding:5px 16px;text-align:left} table{border-collapse:collapse}
li{margin:3px 0} img{width:110px;height:80px;margin-right:14px} button{margin-right:8px} .far{margin-top:900px}
</style>
<p id=text>We meet at the <span>harbour</span> on <span>Friday</span>. The boat leaves after <span>lunch</span>, and there will be
<span>candles</span> on every table. Please take an umbrella with you, because it often rains there in the <b>autumn</b>.</p>
<p><button>Save</button><button>Send</button><button>Print</button><a href="#x">Opening hours</a></p>
<table><tr><th>City<th>Nights<th>Price</tr><tr><td>Oslo<td>3 nights<td>$420</tr><tr><td>Lisbon<td>5 nights<td>$380</tr><tr><td>Porto<td>2 nights<td>$310</tr></table>
<p><img alt="Red bicycle" src="COLOUR1"><img alt="Blue boat" src="COLOUR2"><img src="COLOUR3"></p>
<ul><li>Milk and bread</li><li>Green apples</li><li>Dark chocolate</li></ul>
<h2 class=far>Refund policy</h2><p>Tell us within ten days.</p><h2 class=far>Contact us</h2>
"""

let measure = """
(() => { const all = []; const add = (kind, name, r) => { const shows = r.bottom <= innerHeight && r.top >= 0;
  if (shows || kind == 'heading') all.push([shows ? kind : 'away', name, r.left, r.top, r.width, r.height].join('|')) };
const walk = document.createTreeWalker(document.getElementById('text'), NodeFilter.SHOW_TEXT); let node;
const words = ['harbour', 'Friday', 'lunch', 'candles', 'umbrella', 'autumn'];
while (node = walk.nextNode()) for (const w of words) { const at = node.data.indexOf(w); if (at < 0) continue;
  const range = document.createRange(); range.setStart(node, at); range.setEnd(node, at + w.length); add('word', w, range.getBoundingClientRect()) }
document.querySelectorAll('button,a').forEach(e => add('button', e.textContent, e.getBoundingClientRect()));
document.querySelectorAll('td,th').forEach(e => add('cell', e.textContent, e.getBoundingClientRect()));
document.querySelectorAll('tr').forEach(e => add('row', e.cells[0].textContent, e.getBoundingClientRect()));
document.querySelectorAll('li').forEach(e => { const r = document.createRange(); r.selectNodeContents(e); add('item', e.textContent, r.getBoundingClientRect()) });
document.querySelectorAll('img').forEach(e => add('picture', e.alt || 'the green tree', e.getBoundingClientRect()));
document.querySelectorAll('h2').forEach(e => { const r = document.createRange(); r.selectNodeContents(e); add('heading', e.textContent, r.getBoundingClientRect()) });
return all.join('\\n') })()
"""

@MainActor final class Maker: NSObject, NSApplicationDelegate, WKNavigationDelegate {
    let window = NSWindow(contentRect: NSRect(x: 60, y: 60, width: 880, height: 600), styleMask: [.titled, .closable], backing: .buffered, defer: false)
    let native = Native(frame: NSRect(x: 0, y: 0, width: 880, height: 400))
    let note = NSWindow(contentRect: NSRect(x: 560, y: 520, width: 300, height: 90), styleMask: [.titled], backing: .buffered, defer: false)
    let menu = NSMenu()
    let web = WKWebView(frame: NSRect(x: 0, y: 0, width: 880, height: 600))

    func applicationDidFinishLaunching(_: Notification) {
        window.title = "Things"
        window.isReleasedWhenClosed = false
        web.navigationDelegate = self
        let colours = [NSColor.red, .blue, .green].map { colour in
            let bitmap = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: 4, pixelsHigh: 4, bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)
            for x in 0..<4 { for y in 0..<4 { bitmap?.setColor(colour, atX: x, y: y) } }
            return "data:image/png;base64," + (bitmap?.representation(using: .png, properties: [:])?.base64EncodedString() ?? "")
        }
        web.loadHTMLString(colours.enumerated().reduce(page) { $0.replacingOccurrences(of: "COLOUR\($1.offset + 1)", with: $1.element) }, baseURL: nil)
        show(native)
        NSApp.activate(ignoringOtherApps: true)
        FileHandle.standardInput.readabilityHandler = { file in
            let data = file.availableData
            guard !data.isEmpty else { exit(0) }
            let lines = String(decoding: data, as: UTF8.self).split(separator: "\n").map(String.init)
            Task { @MainActor in for line in lines { await self.obey(line) } }
        }
        say("ready")
    }

    /// A menu runs until it closes, so it opens outside of the queue that the next words come from.
    func openMenu() {
        for name in ["Rename", "Duplicate", "Archive"] { menu.addItem(withTitle: name, action: #selector(nothing), keyEquivalent: "").target = self }
        let place = NSPoint(x: 560, y: 350), there = window.convertPoint(toScreen: native.convert(place, to: nil))
        RunLoop.main.perform { MainActor.assumeIsolated { _ = self.menu.popUp(positioning: nil, at: place, in: self.native) } }
        say("\(there.x)|\(NSScreen.screens[0].frame.maxY - there.y)")
        say("end")
    }
    @objc func nothing() {}

    /// A small window over the empty upper part of the large one. The same app answers for both.
    func openNote() {
        let content = NSView(frame: NSRect(x: 0, y: 0, width: 300, height: 90)), button = NSButton(title: "Reply", target: self, action: #selector(nothing))
        button.frame = NSRect(x: 180, y: 15, width: 100, height: 30)
        let text = NSTextField(labelWithString: "See you at the harbour")
        text.frame = NSRect(x: 20, y: 55, width: 260, height: 20)
        [button, text].forEach(content.addSubview)
        note.title = "Note"
        note.isReleasedWhenClosed = false
        note.contentView = content
        note.makeKeyAndOrderFront(nil)
        let place = note.convertToScreen(button.convert(button.bounds, to: nil))
        say("\(place.midX)|\(NSScreen.screens[0].frame.maxY - place.midY)")
        say("end")
    }

    func show(_ view: NSView) {
        let content = NSView(frame: NSRect(x: 0, y: 0, width: 880, height: 600))
        content.addSubview(view)
        window.contentView = content
        window.makeKeyAndOrderFront(nil)
    }

    func obey(_ line: String) async {
        let words = line.split(separator: " ").map(String.init)
        switch words.first {
        case "native": show(native)
        case "web": show(web)
        case "menu": openMenu()
        case "unmenu": menu.cancelTracking()
        case "note": openNote()
        case "scroll":
            let row = Int(words[1]) ?? 0
            if web.window == nil { native.table.scrollRowToVisible(row == 0 ? 0 : min(row + 4, native.rows.count - 1)) } else { _ = try? await web.evaluateJavaScript("scrollTo(0, \(row)); 1") }
        case "where":
            let places: [(kind: String, name: String, frame: NSRect)]
            if web.window == nil {
                places = native.places()
            } else {
                let lines = (try? await web.evaluateJavaScript(measure)) as? String ?? ""
                places = lines.split(separator: "\n").map { line in
                    let parts = line.split(separator: "|").map(String.init), n = parts[2...].compactMap(Double.init)
                    return (parts[0], parts[1], web.convert(NSRect(x: n[0], y: web.isFlipped ? n[1] : web.bounds.height - n[1] - n[3], width: n[2], height: n[3]), to: nil))
                }
            }
            let top = NSScreen.screens[0].frame.maxY
            for one in places {
                let place = window.convertToScreen(one.frame)
                say("\(one.kind)|\(one.name)|\(place.minX)|\(top - place.maxY)|\(place.width)|\(place.height)")
            }
            say("end")
        default: say("unknown")
        }
    }

    func say(_ words: String) { FileHandle.standardOutput.write(Data((words + "\n").utf8)) }
}

@main struct Main {
    @MainActor static func main() {
        let app = NSApplication.shared, maker = Maker()
        app.setActivationPolicy(.regular)
        app.delegate = maker
        withExtendedLifetime(maker) { app.run() }
    }
}
