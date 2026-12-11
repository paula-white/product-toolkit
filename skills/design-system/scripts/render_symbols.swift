// Draws SF Symbols to PNG for the docs page (macOS only).
import AppKit
// usage: render <outdir> <name:weight> ...
let args = CommandLine.arguments
let out = args[1]
let weights: [String: NSFont.Weight] = ["ultraLight": .ultraLight, "thin": .thin, "light": .light, "regular": .regular,
    "medium": .medium, "semibold": .semibold, "bold": .bold, "heavy": .heavy, "black": .black]
for spec in args.dropFirst(2) {
    let parts = spec.split(separator: ":").map(String.init)
    let name = parts[0], weight = weights[parts.count > 1 ? parts[1] : "regular"] ?? .regular
    let config = NSImage.SymbolConfiguration(pointSize: 64, weight: weight)
        .applying(NSImage.SymbolConfiguration(paletteColors: [.white]))
    guard let img = NSImage(systemSymbolName: name, accessibilityDescription: nil)?.withSymbolConfiguration(config),
          let tiff = img.tiffRepresentation, let rep = NSBitmapImageRep(data: tiff),
          let png = rep.representation(using: .png, properties: [:]) else { print("MISSING \(name)"); continue }
    try? png.write(to: URL(fileURLWithPath: "\(out)/\(name)-\(parts.count > 1 ? parts[1] : "regular").png"))
}
