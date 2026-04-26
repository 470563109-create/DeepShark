// Deep Shark 🦈 — Real-time Screen Monitor
//
// Uses ScreenCaptureKit (macOS 15+ native API) for efficient real-time capture.
//
// Key features:
//   - Full display OR window-level capture via SCContentFilter
//   - Efficient frame callback (no polling, no disk I/O)
//   - Per-region change detection (hand/board/info bar)
//   - Only sends base64 PNG of changed regions via stdout JSON
//
// Compile:
//   swiftc -O -o /tmp/deepshark_stream stream_capture.swift \
//     -framework ScreenCaptureKit -framework Foundation -framework AppKit \
//     -framework CoreGraphics
//
// Usage:
//   /tmp/deepshark_stream [options]
//
// Pipe to Python:
//   /tmp/deepshark_stream --find-window "iPhone" --interval 0.1 | python3 -u live_server.py --stream
//
// IMPORTANT: On macOS 15+, ScreenCaptureKit requires screen recording permission.
// The first run will prompt for it via System Settings > Privacy > Screen Recording.

import Foundation
import ScreenCaptureKit
import AppKit
import CoreGraphics
import CoreImage

// MARK: - Configuration

struct Config {
    var minInterval: Double = 0.1       // ~10 fps max processing
    var captureWindow: Bool = false     // false = capture display
    var windowName: String? = nil       // e.g., "iPhone Mirror"
    var debug: Bool = false
}

var config = Config()
let outputQueue = DispatchQueue(label: "com.deepshark.output", qos: .userInitiated)

// MARK: - App State

enum MonitorState {
    case idle
    case requestingPermission
    case running
    case error(String)
}

// MARK: - In-Memory Hash Change Detection

/// Compute a fast 64-bit hash of a CGImage (downsampled for speed).
func imageHash(_ image: CGImage) -> UInt64 {
    let strideVal = max(1, image.width / 64)
    let bpr = image.bytesPerRow
    
    guard let provider = image.dataProvider,
          let data = provider.data,
          let ptr = CFDataGetBytePtr(data) else { return 0 }
    
    var hash: UInt64 = 0
    var n: UInt64 = 0
    let s = strideVal * 2
    
    var y = 0
    while y < image.height {
        var x = 0
        while x < image.width {
            let offset = y * bpr + x * 4
            if offset + 3 < bpr * image.height {
                let r = UInt64(ptr[offset])
                let g = UInt64(ptr[offset + 1])
                let b = UInt64(ptr[offset + 2])
                hash ^= (r << 42) ^ (g << 21) ^ b
                n += 1
            }
            x += s
        }
        y += s
    }
    return hash ^ (n << 1)
}

struct RegionHashes: Equatable {
    var full: UInt64
    var hand: UInt64
    var board: UInt64
    var info: UInt64
}

func computeRegionHashes(from cgImage: CGImage, w: Int, h: Int) -> RegionHashes {
    let full = imageHash(cgImage)
    
    let handR = CGRect(x: 0, y: Double(h) * 0.65, width: Double(w), height: Double(h) * 0.20)
    let boardR = CGRect(x: 0, y: Double(h) * 0.28, width: Double(w), height: Double(h) * 0.14)
    let infoR = CGRect(x: 0, y: Double(h) * 0.85, width: Double(w), height: Double(h) * 0.10)
    
    let handH = cgImage.cropping(to: handR).map { imageHash($0) } ?? 0
    let boardH = cgImage.cropping(to: boardR).map { imageHash($0) } ?? 0
    let infoH = cgImage.cropping(to: infoR).map { imageHash($0) } ?? 0
    
    return RegionHashes(full: full, hand: handH, board: boardH, info: infoH)
}

// MARK: - PNG Encoding (in-memory)

func cgImageToBase64(_ image: CGImage) -> String? {
    let bitmap = NSBitmapImageRep(cgImage: image)
    guard let pngData = bitmap.representation(using: .png, properties: [:]) else { return nil }
    return pngData.base64EncodedString()
}

// MARK: - Window Detection (AppleScript fallback)

func findWindow(named pattern: String) -> (Int, Int, Int, Int)? {
    let escaped = pattern.replacingOccurrences(of: "\"", with: "\\\"")
    let script = """
    tell application "System Events"
        set procs to every process whose background only is false
        repeat with proc in procs
            try
                set wins to every window of proc
                repeat with win in wins
                    set n to name of win
                    if n contains "\(escaped)" then
                        set pos to position of win
                        set sz to size of win
                        set x to item 1 of pos
                        set y to item 2 of pos
                        set w to item 1 of sz
                        set h to item 2 of sz
                        return (x as text) & "," & (y as text) & "," & (w as text) & "," & (h as text)
                    end if
                end repeat
            end try
        end repeat
        return ""
    end tell
    """
    
    let task = Process()
    task.launchPath = "/usr/bin/osascript"
    task.arguments = ["-e", script]
    let pipe = Pipe()
    task.standardOutput = pipe
    task.launch()
    let data = pipe.fileHandleForReading.readDataToEndOfFile()
    task.waitUntilExit()
    
    guard let out = String(data: data, encoding: .utf8)?.trimmingCharacters(in: .whitespacesAndNewlines),
          !out.isEmpty else { return nil }
    
    let parts = out.split(separator: ",").compactMap { Int($0.trimmingCharacters(in: .whitespaces)) }
    guard parts.count == 4 else { return nil }
    return (parts[0], parts[1], parts[2], parts[3])
}

// MARK: - Stream Manager

class StreamManager: NSObject, SCStreamOutput {
    var stream: SCStream?
    var lastHashes = RegionHashes(full: 0, hand: 0, board: 0, info: 0)
    var frameId: UInt64 = 0
    var lastProcessTime: CFAbsoluteTime = 0
    
    func startCapture(filter: SCContentFilter, configuration: SCStreamConfiguration) async throws {
        let stream = SCStream(filter: filter, configuration: configuration, delegate: nil)
        try stream.addStreamOutput(self, type: .screen, sampleHandlerQueue: outputQueue)
        try await stream.startCapture()
        self.stream = stream
        fputs("[DS] ScreenCaptureKit stream started\n", stderr)
    }
    
    func stream(_ stream: SCStream, didOutput sampleBuffer: CMSampleBuffer, of type: SCStreamOutputType) {
        guard type == .screen else { return }
        
        // Rate limit processing
        let now = CFAbsoluteTimeGetCurrent()
        guard now - lastProcessTime >= config.minInterval else { return }
        lastProcessTime = now
        
        guard let imageBuffer = sampleBuffer.imageBuffer else { return }
        
        // Convert CVPixelBuffer → CGImage
        let ciImage = CIImage(cvPixelBuffer: imageBuffer)
        let context = CIContext(options: [.workingColorSpace: NSNull()])
        guard let cgImage = context.createCGImage(ciImage, from: ciImage.extent) else { return }
        
        frameId += 1
        let w = cgImage.width
        let h = cgImage.height
        
        let hashes = computeRegionHashes(from: cgImage, w: w, h: h)
        
        guard hashes != lastHashes else {
            if config.debug && frameId % 120 == 0 {
                fputs("[DS] Keepalive: \(frameId) frames\n", stderr)
            }
            return
        }
        
        let handChanged = hashes.hand != 0 && hashes.hand != lastHashes.hand
        let boardChanged = hashes.board != 0 && hashes.board != lastHashes.board
        let infoChanged = hashes.info != 0 && hashes.info != lastHashes.info
        lastHashes = hashes
        
        guard handChanged || boardChanged || infoChanged else { return }
        
        let cw = Double(w)
        let ch = Double(h)
        
        var output: [String: Any] = [
            "type": "frame",
            "id": frameId,
            "ts": Date().timeIntervalSince1970,
            "changed_regions": [
                "hand": handChanged,
                "board": boardChanged,
                "info": infoChanged
            ],
        ]
        
        // Encode only changed regions
        if handChanged {
            let r = CGRect(x: 0, y: ch * 0.65, width: cw, height: ch * 0.20)
            if let img = cgImage.cropping(to: r), let b64 = cgImageToBase64(img) {
                output["hand"] = b64
            }
        }
        if boardChanged {
            let r = CGRect(x: 0, y: ch * 0.28, width: cw, height: ch * 0.14)
            if let img = cgImage.cropping(to: r), let b64 = cgImageToBase64(img) {
                output["board"] = b64
            }
        }
        if infoChanged {
            let r = CGRect(x: 0, y: ch * 0.85, width: cw, height: ch * 0.10)
            if let img = cgImage.cropping(to: r), let b64 = cgImageToBase64(img) {
                output["info"] = b64
            }
        }
        
        if let json = try? JSONSerialization.data(withJSONObject: output, options: []),
           let str = String(data: json, encoding: .utf8) {
            fputs(str + "\n", stdout)
            fflush(stdout)
        }
        
        if config.debug {
            let tags = (handChanged ? "H" : "") + (boardChanged ? "B" : "") + (infoChanged ? "I" : "")
            fputs("[DS] Frame #\(frameId) [\(tags)] \(w)x\(h)\n", stderr)
        }
    }
}

// MARK: - Permission & Setup

func requestPermission() async -> Bool {
    do {
        _ = try await SCShareableContent.current
        return true
    } catch {
        fputs("[DS] ❌ Screen recording permission required.\n", stderr)
        fputs("[DS] Go to System Settings > Privacy & Security > Screen Recording\n", stderr)
        fputs("[DS] and allow Terminal (or your IDE) to record the screen.\n", stderr)
        return false
    }
}

func findTargetWindow(named pattern: String) async -> SCWindow? {
    guard let content = try? await SCShareableContent.current else { return nil }
    
    // Look for window whose title contains the pattern
    for window in content.windows {
        if window.title?.localizedCaseInsensitiveContains(pattern) == true {
            return window
        }
    }
    // Fallback: check app name
    for window in content.windows {
        if window.owningApplication?.applicationName.localizedCaseInsensitiveContains(pattern) == true {
            return window
        }
    }
    return nil
}

func findTargetDisplay() async -> SCDisplay? {
    guard let content = try? await SCShareableContent.current else { return nil }
    // Use the main display
    return content.displays.first
}

// MARK: - Main

@MainActor
func main() async -> Int32 {
    let args = Array(CommandLine.arguments.dropFirst())
    var i = 0
    
    while i < args.count {
        switch args[i] {
        case "--window":
            i += 1
            guard i < args.count else { fputs("--window needs name\n", stderr); return 1 }
            config.windowName = args[i]
            config.captureWindow = true
            
        case "--find-window":
            i += 1
            guard i < args.count else { fputs("--find-window needs name\n", stderr); return 1 }
            config.windowName = args[i]
            config.captureWindow = true
            
        case "--interval":
            i += 1
            guard i < args.count, let v = Double(args[i]), v >= 0.05 else {
                fputs("--interval min 0.05s\n", stderr); return 1
            }
            config.minInterval = v
            
        case "--debug": config.debug = true
        case "--help", "-h":
            print("Usage: stream_capture [--window NAME] [--interval SEC] [--debug]")
            print("  --window NAME    Capture a specific window by name (e.g., 'iPhone')")
            print("  --interval SEC   Min time between frame outputs (default: 0.1)")
            print("  --debug          Verbose logging to stderr")
            print("")
            print("Output: JSON lines to stdout")
            return 0
        default:
            fputs("Unknown: \(args[i])\n", stderr); return 1
        }
        i += 1
    }
    
    // 1. Check permission
    guard await requestPermission() else { return 1 }
    
    // 2. Set up filter
    let filter: SCContentFilter
    let configuration = SCStreamConfiguration()
    configuration.pixelFormat = kCVPixelFormatType_32BGRA
    configuration.showsCursor = false
    configuration.queueDepth = 2  // Minimize latency
    configuration.scalesToFit = false
    configuration.width = 0        // Auto
    configuration.height = 0
    
    if config.captureWindow, let windowName = config.windowName {
        // Try to find window by name
        if let win = await findTargetWindow(named: windowName) {
            filter = SCContentFilter(desktopIndependentWindow: win)
            fputs("[DS] Capturing window: \(win.title ?? "?")\n", stderr)
        } else {
            // Fallback: use positional info from AppleScript
            fputs("[DS] Window '\(windowName)' not found via SCKit, trying AppleScript...\n", stderr)
            if let pos = findWindow(named: windowName) {
                // Capture display and crop to window region
                guard let display = await findTargetDisplay() else {
                    fputs("[DS] No display found\n", stderr); return 1
                }
                fputs("[DS] Found at: \(pos.0),\(pos.1) \(pos.2)x\(pos.3)\n", stderr)
                
                // Use display filter with crop rect
                filter = SCContentFilter(display: display, excludingWindows: [])
                configuration.width = pos.2
                configuration.height = pos.3
                configuration.sourceRect = CGRect(x: CGFloat(pos.0), y: CGFloat(pos.1),
                                                  width: CGFloat(pos.2), height: CGFloat(pos.3))
            } else {
                guard let display = await findTargetDisplay() else {
                    fputs("[DS] No display found\n", stderr); return 1
                }
                fputs("[DS] Window not found, capturing full display\n", stderr)
                filter = SCContentFilter(display: display, excludingWindows: [])
            }
        }
    } else {
        // Full display capture
        guard let display = await findTargetDisplay() else {
            fputs("[DS] No display found\n", stderr); return 1
        }
        filter = SCContentFilter(display: display, excludingWindows: [])
        let fps = 1.0 / config.minInterval
        fputs("[DS] Capturing display: \(display.width)x\(display.height) @ \(String(format: "%.1f", fps))fps\n", stderr)
    }
    
    // 3. Start capture
    let manager = StreamManager()
    
    do {
        try await manager.startCapture(filter: filter, configuration: configuration)
    } catch {
        fputs("[DS] ❌ Failed to start capture: \(error.localizedDescription)\n", stderr)
        return 1
    }
    
    // 4. Keep alive
    dispatchMain()
    return 0
}

await main()
