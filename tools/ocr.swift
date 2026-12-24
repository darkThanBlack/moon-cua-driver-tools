import Foundation
import Vision
import AppKit

let args = CommandLine.arguments
guard args.count > 1 else {
    fputs("usage: ocr <png> [maxCandidates]\n", stderr)
    exit(2)
}
let path = args[1]
let maxCandidates = args.count > 2 ? (Int(args[2]) ?? 1) : 1
guard let image = NSImage(contentsOfFile: path),
      let cg = image.cgImage(forProposedRect: nil, context: nil, hints: nil) else {
    fputs("cannot load image\n", stderr)
    exit(1)
}
var target = cg
if args.count > 6, args[2] == "--crop",
   let cx = Double(args[3]), let cy = Double(args[4]),
   let cw = Double(args[5]), let ch = Double(args[6]) {
    let rect = CGRect(x: cx, y: cy, width: cw, height: ch).intersection(CGRect(x: 0, y: 0, width: cg.width, height: cg.height))
    if let cropped = cg.cropping(to: rect) { target = cropped }
}
let w = CGFloat(target.width), h = CGFloat(target.height)
let req = VNRecognizeTextRequest()
req.recognitionLevel = .accurate
req.recognitionLanguages = ["zh-Hans", "en-US"]
req.usesLanguageCorrection = false
let handler = VNImageRequestHandler(cgImage: target, options: [:])
let t0 = CFAbsoluteTimeGetCurrent()
do {
    try handler.perform([req])
} catch {
    fputs("ocr error: \(error)\n", stderr)
    exit(1)
}
let elapsed = (CFAbsoluteTimeGetCurrent() - t0) * 1000.0
var items: [[String: Any]] = []
for obs in (req.results ?? []) {
    guard let cand = obs.topCandidates(1).first else { continue }
    let b = obs.boundingBox // normalized, origin bottom-left
    let x = b.origin.x * w
    let y = (1.0 - b.origin.y - b.size.height) * h
    let bw = b.size.width * w
    let bh = b.size.height * h
    items.append([
        "text": cand.string,
        "confidence": Double(cand.confidence),
        "x": Double(x), "y": Double(y), "w": Double(bw), "h": Double(bh),
        "cx": Double(x + bw / 2), "cy": Double(y + bh / 2)
    ])
}
let out: [String: Any] = [
    "width": Double(w), "height": Double(h),
    "elapsed_ms": elapsed,
    "count": items.count,
    "items": items
]
let data = try JSONSerialization.data(withJSONObject: out, options: [.sortedKeys])
print(String(data: data, encoding: .utf8)!)
