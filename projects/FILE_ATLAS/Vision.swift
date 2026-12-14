import Foundation
import Vision
import ImageIO

func inspect(_ path: String) -> String {
    guard let source = CGImageSourceCreateWithURL(URL(fileURLWithPath: path) as CFURL, nil),
          let image = CGImageSourceCreateImageAtIndex(source, 0, nil) else { return "{}" }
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
        return String(decoding: data, as: UTF8.self)
    } catch { return "{}" }
}

if CommandLine.arguments.count > 1 {
    print(inspect(CommandLine.arguments[1]))
} else {
    // One JSON string per line. Keep Vision loaded across images.
    while let line = readLine() {
        autoreleasepool {
            let path = try? JSONDecoder().decode(String.self, from: Data(line.utf8))
            print(path.map(inspect) ?? "{}")
            fflush(stdout)
        }
    }
}
