// Draws Tunescoop's app icon as a 1024 x 1024 PNG.
//
// Usage: swift packaging/icon/draw_icon.swift <output.png>
//
// The icon follows the macOS layout: an 824-point rounded square, centered
// on a 1024-point canvas with room for its shadow. It uses the app's accent
// colors (coral #FF7A8A to violet #8B7BFF) and the waveform from the menu
// bar, resting in a scoop.
import AppKit

let canvas: CGFloat = 1024
let body: CGFloat = 824

func color(_ hex: UInt32, _ alpha: CGFloat = 1) -> CGColor {
    CGColor(
        srgbRed: CGFloat((hex >> 16) & 0xFF) / 255,
        green: CGFloat((hex >> 8) & 0xFF) / 255,
        blue: CGFloat(hex & 0xFF) / 255,
        alpha: alpha
    )
}

/// The rounded square, with a corner radius of 22.5% like Apple's icons.
func iconShape(in rect: CGRect) -> CGPath {
    let r = rect.width * 0.225
    return CGPath(roundedRect: rect, cornerWidth: r, cornerHeight: r, transform: nil)
}

guard CommandLine.arguments.count == 2 else {
    FileHandle.standardError.write("usage: draw_icon.swift <output.png>\n".data(using: .utf8)!)
    exit(2)
}
let output = URL(fileURLWithPath: CommandLine.arguments[1])

let space = CGColorSpace(name: CGColorSpace.sRGB)!
guard let ctx = CGContext(
    data: nil, width: Int(canvas), height: Int(canvas), bitsPerComponent: 8,
    bytesPerRow: 0, space: space, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue
) else { exit(1) }

let inset = (canvas - body) / 2
let bodyRect = CGRect(x: inset, y: inset + 10, width: body, height: body)
let shape = iconShape(in: bodyRect)

// Shadow under the body.
ctx.saveGState()
ctx.setShadow(offset: CGSize(width: 0, height: -12), blur: 28, color: color(0x000000, 0.30))
ctx.addPath(shape)
ctx.setFillColor(color(0x8B7BFF))
ctx.fillPath()
ctx.restoreGState()

// Body: coral at the top left to violet at the bottom right (y points up).
ctx.saveGState()
ctx.addPath(shape)
ctx.clip()
let gradient = CGGradient(
    colorsSpace: space,
    colors: [color(0xFF7A8A), color(0xB97BD0), color(0x8B7BFF), color(0x6F5FE8)] as CFArray,
    locations: [0, 0.38, 0.75, 1]
)!
ctx.drawLinearGradient(
    gradient,
    start: CGPoint(x: bodyRect.minX, y: bodyRect.maxY),
    end: CGPoint(x: bodyRect.maxX, y: bodyRect.minY),
    options: []
)
// Soft light from the top.
let sheen = CGGradient(
    colorsSpace: space,
    colors: [color(0xFFFFFF, 0.18), color(0xFFFFFF, 0)] as CFArray,
    locations: [0, 1]
)!
ctx.drawLinearGradient(
    sheen,
    start: CGPoint(x: bodyRect.midX, y: bodyRect.maxY),
    end: CGPoint(x: bodyRect.midX, y: bodyRect.midY),
    options: []
)
ctx.restoreGState()

let white = color(0xFFFFFF)
let cx = bodyRect.midX

// The scoop: a bowl the waveform rests in.
let bowlTop = bodyRect.minY + body * 0.44
let bowlWidth = body * 0.66
let bowlDepth = body * 0.19
let bowl = CGMutablePath()
bowl.move(to: CGPoint(x: cx - bowlWidth / 2, y: bowlTop))
bowl.addCurve(
    to: CGPoint(x: cx + bowlWidth / 2, y: bowlTop),
    control1: CGPoint(x: cx - bowlWidth / 2, y: bowlTop - bowlDepth * 1.33),
    control2: CGPoint(x: cx + bowlWidth / 2, y: bowlTop - bowlDepth * 1.33)
)
let shadow = color(0x3A2A8A, 0.30)
ctx.saveGState()
ctx.setShadow(offset: CGSize(width: 0, height: -6), blur: 18, color: shadow)
ctx.addPath(bowl)
ctx.setStrokeColor(white)
ctx.setLineWidth(body * 0.052)
ctx.setLineCap(.round)
ctx.strokePath()
ctx.restoreGState()

// The waveform: rounded bars of uneven height, sitting in the scoop.
let heights: [CGFloat] = [0.10, 0.24, 0.17, 0.36, 0.23, 0.29, 0.12]
let barWidth = body * 0.048
let gap = body * 0.026
let total = CGFloat(heights.count) * barWidth + CGFloat(heights.count - 1) * gap
let barBase = bowlTop - bowlDepth * 0.50
ctx.saveGState()
ctx.setShadow(offset: CGSize(width: 0, height: -6), blur: 18, color: shadow)
ctx.setFillColor(white)
for (i, h) in heights.enumerated() {
    let x = cx - total / 2 + CGFloat(i) * (barWidth + gap)
    let rect = CGRect(x: x, y: barBase, width: barWidth, height: body * h)
    ctx.addPath(CGPath(roundedRect: rect, cornerWidth: barWidth / 2, cornerHeight: barWidth / 2, transform: nil))
}
ctx.fillPath()
ctx.restoreGState()

guard let image = ctx.makeImage(),
      let dest = CGImageDestinationCreateWithURL(output as CFURL, "public.png" as CFString, 1, nil)
else { exit(1) }
CGImageDestinationAddImage(dest, image, nil)
guard CGImageDestinationFinalize(dest) else { exit(1) }
