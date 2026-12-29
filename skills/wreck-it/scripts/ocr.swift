// The text on a picture, read by macOS itself: `swift ocr.swift a.png b.png` prints {"<path>": ["line", ...]}.
// Language correction is off: a wrong word must stay wrong.
import Foundation
import ImageIO
import Vision

var out: [String: [String]] = [:]
for path in CommandLine.arguments.dropFirst() {
  guard let src = CGImageSourceCreateWithURL(URL(fileURLWithPath: path) as CFURL, nil),
        let image = CGImageSourceCreateImageAtIndex(src, 0, nil) else { continue }
  let request = VNRecognizeTextRequest()
  request.recognitionLevel = .accurate
  request.usesLanguageCorrection = false
  request.automaticallyDetectsLanguage = true
  request.minimumTextHeight = 0.006
  try? VNImageRequestHandler(cgImage: image).perform([request])
  out[path] = (request.results ?? []).compactMap { $0.topCandidates(1).first?.string }
}
print(String(data: try! JSONSerialization.data(withJSONObject: out), encoding: .utf8)!)
