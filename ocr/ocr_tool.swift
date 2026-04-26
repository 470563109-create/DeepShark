// Swift OCR Tool for Deep Shark 🦈
// Uses macOS built-in Vision framework (VNRecognizeTextRequest)
// No external dependencies needed.
//
// Compile:
//   swiftc -o /tmp/deepshark_ocr ocr_tool.swift -framework Vision -framework AppKit
//
// Usage:
//   /tmp/deepshark_ocr <image_path>
//   Outputs JSON with recognized text and confidence

import Foundation
import AppKit
import Vision

// MARK: - Card Pattern Matcher

/// Known card ranks and suits for cleanup
let RANK_PATTERN = try! NSRegularExpression(pattern: "[AKQJT2-9]", options: [])
let SUIT_PATTERN = try! NSRegularExpression(pattern: "[♠♥♦♣shdc]", options: [])

/// Clean up recognized text to extract card patterns
func extractCards(from text: String) -> [String] {
    var results: [String] = []
    
    // Match patterns like "Ah", "Kd", "10s", "A♠", "K♥"
    let pattern = try! NSRegularExpression(
        pattern: "([AKQJT2-9]|10)[♠♥♦♣shdc]",
        options: [.caseInsensitive]
    )
    
    let range = NSRange(text.startIndex..., in: text)
    let matches = pattern.matches(in: text, options: [], range: range)
    
    for match in matches {
        if let range = Range(match.range, in: text) {
            let card = String(text[range]).uppercased()
            // Normalize 10 -> T
            let normalized = card.replacingOccurrences(of: "10", with: "T")
            results.append(normalized)
        }
    }
    
    return results
}

func normalizeCard(_ card: String) -> String {
    // Map suit symbols to letters
    var result = card
    let suitMap: [Character: Character] = [
        "♠": "s", "♥": "h", "♦": "d", "♣": "c"
    ]
    if let last = result.last, let mapped = suitMap[last] {
        result = String(result.dropLast()) + String(mapped)
    }
    return result
}

// MARK: - OCR with Vision

func recognizeText(in image: NSImage) -> [(String, Float)] {
    guard let cgImage = image.cgImage(forProposedRect: nil, context: nil, hints: nil) else {
        print("{\"error\": \"Failed to convert NSImage to CGImage\"}")
        return []
    }
    
    let request = VNRecognizeTextRequest()
    request.recognitionLevel = .accurate
    request.usesLanguageCorrection = false
    
    let handler = VNImageRequestHandler(cgImage: cgImage, options: [:])
    
    do {
        try handler.perform([request])
    } catch {
        print("{\"error\": \"Vision recognition failed: \(error.localizedDescription)\"}")
        return []
    }
    
    var results: [(String, Float)] = []
    
    if let observations = request.results {
        for observation in observations {
            let text = observation.topCandidates(1).first?.string ?? ""
            let confidence = observation.confidence
            results.append((text, confidence))
        }
    }
    
    return results
}

// MARK: - Main

func main() {
    let args = CommandLine.arguments
    
    guard args.count > 1 else {
        print("{\"error\": \"Usage: ocr_tool <image_path>\"}")
        return
    }
    
    let imagePath = args[1]
    
    guard FileManager.default.fileExists(atPath: imagePath) else {
        print("{\"error\": \"File not found: \(imagePath)\"}")
        return
    }
    
    guard let image = NSImage(contentsOfFile: imagePath) else {
        print("{\"error\": \"Failed to load image: \(imagePath)\"}")
        return
    }
    
    // Perform OCR
    let results = recognizeText(in: image)
    
    // Extract card patterns
    var allCards: [String] = []
    var allTexts: [[String: Any]] = []
    
    for (text, confidence) in results {
        let cleanText = text.trimmingCharacters(in: .whitespacesAndNewlines)
        let cards = extractCards(from: cleanText).map { normalizeCard($0) }
        allCards.append(contentsOf: cards)
        
        allTexts.append([
            "text": cleanText,
            "confidence": confidence,
            "cards_found": cards
        ])
    }
    
    // Deduplicate while preserving order
    var seen = Set<String>()
    var uniqueCards: [String] = []
    for card in allCards {
        if !seen.contains(card) {
            seen.insert(card)
            uniqueCards.append(card)
        }
    }
    
    // Output JSON
    let output: [String: Any] = [
        "cards": uniqueCards,
        "count": uniqueCards.count,
        "all_text": allTexts,
        "image": imagePath
    ]
    
    if let jsonData = try? JSONSerialization.data(withJSONObject: output, options: [.prettyPrinted]),
       let jsonStr = String(data: jsonData, encoding: .utf8) {
        print(jsonStr)
    }
}

main()
