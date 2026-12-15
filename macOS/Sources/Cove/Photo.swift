import AppKit
import CoreImage
import ImageIO
import UniformTypeIdentifiers

/// Cove is a standalone editor. It has no IPC or knowledge of the assistant.
/// Keep one original and always render from it. Export never rewrites input.
struct Grade: Equatable, Sendable {
  var saturation = 0
  var exposure = 0
  var warmth = 0
}

enum ImageProblem: Error { case unreadable, existing, export }

/// The original image and context are immutable references. Core Image
/// renders here, outside the AppKit slider action and accessibility reply.
actor PhotoRenderer {
  let photo: Photo
  init(_ photo: Photo) { self.photo = photo }

  func preview(_ grade: Grade) -> CGImage? {
    try? photo.render(grade, limit: 1920)
  }
}

struct Photo {
  let original: CIImage
  let name: String
  let color = CGColorSpace(name: CGColorSpace.sRGB)!
  let context: CIContext

  init(url: URL) throws {
    guard let source = CGImageSourceCreateWithURL(url as CFURL, nil),
      CGImageSourceGetCount(source) == 1,
      let properties = CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [String: Any],
      let w = properties[kCGImagePropertyPixelWidth as String] as? Int,
      let h = properties[kCGImagePropertyPixelHeight as String] as? Int,
      (1...8192).contains(w), (1...8192).contains(h), w * h <= 24_000_000,
      let cg = CGImageSourceCreateImageAtIndex(source, 0, nil)
    else { throw ImageProblem.unreadable }
    let orientation =
      (properties[kCGImagePropertyOrientation as String] as? NSNumber)?.int32Value ?? 1
    original = CIImage(cgImage: cg).oriented(forExifOrientation: orientation)
    name = url.deletingPathExtension().lastPathComponent
    context = CIContext(options: [.workingColorSpace: color, .outputColorSpace: color])
  }

  func render(_ grade: Grade, limit: CGFloat? = nil) throws -> CGImage {
    var picture = original
    if let limit {
      let scale = min(1, limit / max(picture.extent.width, picture.extent.height))
      if scale < 1 {
        picture = picture.applyingFilter(
          "CILanczosScaleTransform", parameters: ["inputScale": scale, "inputAspectRatio": 1])
      }
    }
    let light = CGFloat(pow(2.0, Double(grade.exposure)))
    let tint = CGFloat(grade.warmth) / 255
    picture = picture.applyingFilter(
      "CIColorControls",
      parameters: [
        kCIInputSaturationKey: 1 + Double(grade.saturation) / 50
      ])
    picture = picture.applyingFilter(
      "CIColorMatrix",
      parameters: [
        "inputRVector": CIVector(x: light, y: 0, z: 0, w: 0),
        "inputGVector": CIVector(x: 0, y: light, z: 0, w: 0),
        "inputBVector": CIVector(x: 0, y: 0, z: light, w: 0),
        "inputBiasVector": CIVector(
          x: 1.2 * tint * light, y: 0.1 * tint * light, z: -1.1 * tint * light, w: 0),
      ])
    guard
      let result = context.createCGImage(
        picture, from: picture.extent.integral, format: .RGBA8, colorSpace: color)
    else { throw ImageProblem.unreadable }
    return result
  }

  func export(_ grade: Grade, to destination: URL) throws {
    guard !FileManager.default.fileExists(atPath: destination.path) else {
      throw ImageProblem.existing
    }
    let data = NSMutableData()
    guard
      let target = CGImageDestinationCreateWithData(
        data, UTType.png.identifier as CFString, 1, nil)
    else { throw ImageProblem.export }
    CGImageDestinationAddImage(target, try render(grade), nil)
    guard CGImageDestinationFinalize(target) else { throw ImageProblem.export }
    try (data as Data).write(to: destination, options: [.withoutOverwriting])
  }
}
