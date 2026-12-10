// Draws SQL.app's icon: a dark rounded square with an orange database stack and a cursor.
import AppKit
let out = CommandLine.arguments[1]
for (size, scale) in [(16,1),(16,2),(32,1),(32,2),(128,1),(128,2),(256,1),(256,2),(512,1),(512,2)] {
    let px = size * scale
    let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: px, pixelsHigh: px, bitsPerSample: 8,
                               samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB,
                               bytesPerRow: 0, bitsPerPixel: 0)!
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
    let s = CGFloat(px)
    let r = NSRect(x: s*0.1, y: s*0.1, width: s*0.8, height: s*0.8)
    let bg = NSBezierPath(roundedRect: r, xRadius: s*0.18, yRadius: s*0.18)
    NSGradient(starting: NSColor(srgbRed: 0.17, green: 0.18, blue: 0.22, alpha: 1),
               ending: NSColor(srgbRed: 0.09, green: 0.10, blue: 0.12, alpha: 1))!.draw(in: bg, angle: -90)
    let orange = NSColor(srgbRed: 0.94, green: 0.63, blue: 0.29, alpha: 1)
    let w = s*0.40, h = s*0.10, x = s*0.30
    for (i, y) in [s*0.58, s*0.45, s*0.32].enumerated() {
        let body = NSBezierPath(rect: NSRect(x: x, y: y, width: w, height: s*0.10))
        orange.withAlphaComponent(i == 0 ? 1 : 0.85 - CGFloat(i)*0.15).setFill(); body.fill()
        let top = NSBezierPath(ovalIn: NSRect(x: x, y: y + s*0.10 - h/2, width: w, height: h))
        NSColor(srgbRed: 1, green: 0.78, blue: 0.5, alpha: 1).setFill(); top.fill()
        let bottom = NSBezierPath(ovalIn: NSRect(x: x, y: y - h/2, width: w, height: h))
        orange.withAlphaComponent(i == 0 ? 1 : 0.85 - CGFloat(i)*0.15).setFill(); bottom.fill()
    }
    NSColor(srgbRed: 0.6, green: 0.8, blue: 0.6, alpha: 1).setFill()
    NSBezierPath(rect: NSRect(x: s*0.73, y: s*0.22, width: s*0.035, height: s*0.16)).fill()
    NSGraphicsContext.restoreGraphicsState()
    let name = scale == 1 ? "icon_\(size)x\(size).png" : "icon_\(size)x\(size)@2x.png"
    try! rep.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: "\(out)/\(name)"))
}
