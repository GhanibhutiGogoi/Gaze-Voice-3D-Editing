import AppKit
import CoreGraphics
import Foundation

// Translucent, 100% click-through whole-screen liquid-glass gaze overlay for macOS.
// Reads NDJSON commands on stdin:
//   {"x": 640, "y": 360, "r": 46, "listening": false, "visible": true, "label": ""}
// Exits cleanly as soon as stdin closes (EOF).

struct GazeState {
    var targetX: CGFloat = 0
    var targetY: CGFloat = 0
    var smoothX: CGFloat = 0
    var smoothY: CGFloat = 0
    var hasPos: Bool = false
    var radius: CGFloat = 46
    var listening: Bool = false
    var visible: Bool = false
    var label: String = ""
}

final class LiquidReticleView: NSView {
    var radius: CGFloat = 46
    var listening: Bool = false
    var phase: CGFloat = 0
    var label: String = ""

    override var isOpaque: Bool { false }

    override func draw(_ dirtyRect: NSRect) {
        guard let ctx = NSGraphicsContext.current?.cgContext else { return }
        ctx.clear(bounds)

        let cx = bounds.midX
        let cy = bounds.midY
        let pulse = 1.0 + 0.055 * sin(phase * (listening ? 7.5 : 3.4))
        let r = max(14.0, min(radius, min(bounds.width, bounds.height) * 0.34)) * pulse

        // Expanding liquid ripple ring (stronger when listening)
        let ripplePhase = (phase * (listening ? 1.35 : 0.65)).truncatingRemainder(dividingBy: 1.0)
        let rippleR = r * (0.95 + ripplePhase * (listening ? 0.85 : 0.45))
        let rippleAlpha = (1.0 - ripplePhase) * (listening ? 0.72 : 0.30)
        if rippleAlpha > 0.01 {
            let rippleColor = listening
                ? CGColor(red: 0.16, green: 1.0, blue: 0.68, alpha: rippleAlpha)
                : CGColor(red: 0.24, green: 0.94, blue: 0.92, alpha: rippleAlpha)
            ctx.saveGState()
            ctx.setStrokeColor(rippleColor)
            ctx.setLineWidth(listening ? 2.4 : 1.6)
            ctx.strokeEllipse(in: CGRect(x: cx - rippleR, y: cy - rippleR, width: rippleR * 2, height: rippleR * 2))
            ctx.restoreGState()
        }

        // Outer soft luminous bloom
        let space = CGColorSpaceCreateDeviceRGB()
        let tintR: CGFloat = listening ? 0.14 : 0.20
        let tintG: CGFloat = listening ? 1.00 : 0.93
        let tintB: CGFloat = listening ? 0.66 : 0.90
        let haloColors = [
            CGColor(red: tintR, green: tintG, blue: tintB, alpha: 0.28),
            CGColor(red: tintR, green: tintG, blue: tintB, alpha: 0.10),
            CGColor(red: tintR, green: tintG, blue: tintB, alpha: 0.0),
        ] as CFArray
        if let grad = CGGradient(colorsSpace: space, colors: haloColors, locations: [0.45, 0.78, 1.0]) {
            ctx.drawRadialGradient(
                grad,
                startCenter: CGPoint(x: cx, y: cy),
                startRadius: 0,
                endCenter: CGPoint(x: cx, y: cy),
                endRadius: r * 1.38,
                options: []
            )
        }

        // Translucent liquid-glass interior body (brighter toward Fresnel edge)
        let bodyColors = [
            CGColor(red: tintR, green: tintG, blue: tintB, alpha: 0.09),
            CGColor(red: tintR, green: tintG, blue: tintB, alpha: 0.22),
            CGColor(red: 0.68, green: 0.99, blue: 1.0, alpha: 0.42),
        ] as CFArray
        if let grad = CGGradient(colorsSpace: space, colors: bodyColors, locations: [0.0, 0.76, 1.0]) {
            ctx.saveGState()
            let orbRect = CGRect(x: cx - r, y: cy - r, width: r * 2, height: r * 2)
            ctx.addEllipse(in: orbRect)
            ctx.clip()
            ctx.drawRadialGradient(
                grad,
                startCenter: CGPoint(x: cx, y: cy),
                startRadius: 0,
                endCenter: CGPoint(x: cx, y: cy),
                endRadius: r,
                options: []
            )

            // Liquid-glass top-left curved specular sheen
            let specColors = [
                CGColor(red: 1.0, green: 1.0, blue: 1.0, alpha: 0.62),
                CGColor(red: 1.0, green: 1.0, blue: 1.0, alpha: 0.0),
            ] as CFArray
            if let sgrad = CGGradient(colorsSpace: space, colors: specColors, locations: [0.0, 1.0]) {
                let specCenter = CGPoint(x: cx - r * 0.32, y: cy + r * 0.34)
                ctx.drawRadialGradient(
                    sgrad,
                    startCenter: specCenter,
                    startRadius: 0,
                    endCenter: specCenter,
                    endRadius: r * 0.56,
                    options: []
                )
            }
            ctx.restoreGState()
        }

        // Crisp luminous Fresnel glass rim
        ctx.saveGState()
        let rimColor = listening
            ? CGColor(red: 0.60, green: 1.0, blue: 0.85, alpha: 0.92)
            : CGColor(red: 0.58, green: 0.98, blue: 1.0, alpha: 0.88)
        ctx.setStrokeColor(rimColor)
        ctx.setLineWidth(2.2)
        ctx.strokeEllipse(in: CGRect(x: cx - r, y: cy - r, width: r * 2, height: r * 2))
        ctx.restoreGState()

        // Glowing center focus jewel dot
        let dotR: CGFloat = listening ? 4.4 : 3.6
        ctx.setFillColor(CGColor(red: 1.0, green: 1.0, blue: 1.0, alpha: 0.95))
        ctx.fillEllipse(in: CGRect(x: cx - dotR, y: cy - dotR, width: dotR * 2, height: dotR * 2))

        // Optional compact frosted pill below the orb
        if !label.isEmpty {
            let attrs: [NSAttributedString.Key: Any] = [
                .font: NSFont.systemFont(ofSize: 11.5, weight: .semibold),
                .foregroundColor: NSColor(calibratedRed: 0.94, green: 0.99, blue: 1.0, alpha: 0.96),
            ]
            let textSize = (label as NSString).size(withAttributes: attrs)
            let pillW = min(bounds.width - 12, textSize.width + 18)
            let pillH: CGFloat = 22
            let pillRect = CGRect(x: cx - pillW * 0.5, y: max(4, cy - r - pillH - 8), width: pillW, height: pillH)
            let path = NSBezierPath(roundedRect: pillRect, xRadius: 11, yRadius: 11)
            NSColor(calibratedRed: 0.05, green: 0.09, blue: 0.12, alpha: 0.82).setFill()
            path.fill()
            NSColor(calibratedRed: tintR, green: tintG, blue: tintB, alpha: 0.55).setStroke()
            path.lineWidth = 1.0
            path.stroke()
            let textRect = CGRect(
                x: pillRect.minX + 9,
                y: pillRect.minY + (pillH - textSize.height) * 0.5,
                width: pillW - 18,
                height: textSize.height
            )
            (label as NSString).draw(in: textRect, withAttributes: attrs)
        }
    }
}

final class OverlayController {
    let lock = NSLock()
    var state = GazeState()
    let window: NSWindow
    let view: LiquidReticleView
    let boxSize: CGFloat = 260
    var lastTick = CFAbsoluteTimeGetCurrent()

    init() {
        let frame = NSRect(x: 0, y: 0, width: boxSize, height: boxSize)
        window = NSWindow(contentRect: frame, styleMask: .borderless, backing: .buffered, defer: false)
        window.isOpaque = false
        window.backgroundColor = .clear
        window.hasShadow = false
        window.ignoresMouseEvents = true
        window.level = NSWindow.Level(rawValue: Int(CGWindowLevelForKey(.statusWindow)) + 2)
        window.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary, .ignoresCycle]
        view = LiquidReticleView(frame: frame)
        window.contentView = view
    }

    func startStdinReader() {
        DispatchQueue.global(qos: .userInteractive).async { [weak self] in
            while let line = readLine() {
                guard let data = line.data(using: .utf8),
                      let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else {
                    continue
                }
                guard let self = self else { return }
                self.lock.lock()
                if let vis = obj["visible"] as? Bool { self.state.visible = vis }
                if let x = obj["x"] as? Double, let y = obj["y"] as? Double, x.isFinite, y.isFinite {
                    self.state.targetX = CGFloat(x)
                    self.state.targetY = CGFloat(y)
                    if !self.state.hasPos {
                        self.state.smoothX = CGFloat(x)
                        self.state.smoothY = CGFloat(y)
                        self.state.hasPos = true
                    }
                    if obj["visible"] == nil { self.state.visible = true }
                }
                if let r = obj["r"] as? Double, r.isFinite { self.state.radius = CGFloat(max(14, min(90, r))) }
                if let l = obj["listening"] as? Bool { self.state.listening = l }
                if let lbl = obj["label"] as? String { self.state.label = lbl }
                self.lock.unlock()
            }
            DispatchQueue.main.async {
                NSApplication.shared.terminate(nil)
            }
        }
    }

    func tick() {
        let now = CFAbsoluteTimeGetCurrent()
        let dt = CGFloat(min(0.1, max(0.004, now - lastTick)))
        lastTick = now

        lock.lock()
        let visible = state.visible && state.hasPos
        let alpha = 1.0 - exp(-dt * 14.0)
        if state.hasPos {
            state.smoothX += (state.targetX - state.smoothX) * alpha
            state.smoothY += (state.targetY - state.smoothY) * alpha
        }
        let sx = state.smoothX
        let sy = state.smoothY
        let r = state.radius
        let listening = state.listening
        let label = state.label
        lock.unlock()

        if !visible {
            if window.isVisible { window.orderOut(nil) }
            return
        }

        // Convert top-left logical points (CG/CSS space) into Cocoa bottom-left screen coordinates.
        let primaryHeight = NSScreen.screens.first?.frame.height ?? 900.0
        let cocoaX = sx - boxSize * 0.5
        let cocoaY = (primaryHeight - sy) - boxSize * 0.5
        window.setFrameOrigin(NSPoint(x: cocoaX, y: cocoaY))

        view.radius = r
        view.listening = listening
        view.label = label
        view.phase += dt
        view.needsDisplay = true

        if !window.isVisible {
            window.orderFrontRegardless()
        }
    }
}

let app = NSApplication.shared
app.setActivationPolicy(.accessory)
let controller = OverlayController()
controller.startStdinReader()
let timer = Timer.scheduledTimer(withTimeInterval: 1.0 / 60.0, repeats: true) { _ in
    controller.tick()
}
RunLoop.main.add(timer, forMode: .common)
app.run()
