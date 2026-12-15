import AppKit
import CoreImage
import CryptoKit
import ImageIO
import UniformTypeIdentifiers

/// Both editors render from an immutable original. They share color math
/// and no session state, IPC, window references or desktop permissions.
package struct Grade: Equatable, Sendable {
  package var saturation: Int
  package var exposure: Int
  package var warmth: Int

  package init(saturation: Int = 0, exposure: Int = 0, warmth: Int = 0) {
    self.saturation = saturation
    self.exposure = exposure
    self.warmth = warmth
  }
}

package enum ImageProblem: Error { case unreadable, existing, export }

/// The original image and context are immutable references. Core Image
/// renders here, outside the AppKit slider action and accessibility reply.
package actor PhotoRenderer {
  let photo: Photo
  package init(_ photo: Photo) { self.photo = photo }

  package static func fingerprint(_ image: CGImage) throws -> String {
    // The same pixels used to construct the displayed preview. Exclude
    // window chrome, slider numbers, uninitialized padding and timestamps.
    let w = image.width
    let h = image.height
    guard w <= 1920 && h <= 1920,
      let space = CGColorSpace(name: CGColorSpace.sRGB),
      let buffer = CGContext(
        data: nil, width: w, height: h, bitsPerComponent: 8, bytesPerRow: 4 * w,
        space: space, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue),
      let base = buffer.data
    else { throw ImageProblem.unreadable }
    buffer.setBlendMode(.copy)
    buffer.draw(image, in: CGRect(x: 0, y: 0, width: w, height: h))
    let bytes = Data(bytes: base, count: w * h * 4)
    return SHA256.hash(data: bytes).map { String(format: "%02x", $0) }.joined()
  }

  package func checked(_ grade: Grade) -> (image: CGImage, fingerprint: String)? {
    guard let frame = preview(grade), let digest = try? Self.fingerprint(frame) else { return nil }
    return (frame, digest)
  }

  package func preview(_ grade: Grade) -> CGImage? {
    try? photo.render(grade, limit: 1920)
  }
}

package struct Photo {
  package let original: CIImage
  package let name: String
  let color = CGColorSpace(name: CGColorSpace.sRGB)!
  let context: CIContext

  package init(url: URL) throws {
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

  package func render(_ grade: Grade, limit: CGFloat? = nil) throws -> CGImage {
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

  package func export(_ grade: Grade, to destination: URL) throws {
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
