import Foundation
import Vision
import ImageIO

guard CommandLine.arguments.count > 1,
      let source = CGImageSourceCreateWithURL(URL(fileURLWithPath: CommandLine.arguments[1]) as CFURL, nil),
      let image = CGImageSourceCreateImageAtIndex(source, 0, nil) else { exit(1) }
let request = VNRecognizeTextRequest()
request.recognitionLevel = .accurate
request.usesLanguageCorrection = false
request.recognitionLanguages = ["zh-Hans", "en-US"]
let classify = VNClassifyImageRequest()
let handler = VNImageRequestHandler(cgImage: image, options: [:])
do {
    try handler.perform([request, classify])
    let text = (request.results ?? []).compactMap { $0.topCandidates(1).first?.string }.joined(separator: "\n")
    let labels = (classify.results ?? []).filter { $0.confidence >= 0.15 }.prefix(5).map { $0.identifier }
    let data = try JSONSerialization.data(withJSONObject: ["text": text, "labels": labels])
    print(String(decoding: data, as: UTF8.self))
} catch { exit(1) }
