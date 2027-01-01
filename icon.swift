import AppKit
let px = 1024, r = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: 1024, pixelsHigh: 1024, bitsPerSample: 8,
  samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: r)
NSGradient(starting: NSColor(red: 0.1, green: 0.55, blue: 0.4, alpha: 1), ending: NSColor(red: 0.04, green: 0.2, blue: 0.25, alpha: 1))!
  .draw(in: NSBezierPath(roundedRect: NSRect(x: 100, y: 100, width: 824, height: 824), xRadius: 185, yRadius: 185), angle: -90)
let s = NSImage(systemSymbolName: "waveform", accessibilityDescription: nil)!
  .withSymbolConfiguration(.init(pointSize: 420, weight: .semibold).applying(.init(paletteColors: [.white])))!
s.draw(in: NSRect(x: 512 - s.size.width / 2, y: 512 - s.size.height / 2, width: s.size.width, height: s.size.height))
try! r.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: CommandLine.arguments[1]))
