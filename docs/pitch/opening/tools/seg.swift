// usage: seg <in.png> <out_mask.png> <out.json>
import Foundation
import Vision
import CoreImage
import AppKit

let a = CommandLine.arguments
let url = URL(fileURLWithPath: a[1])
let ci = CIImage(contentsOf: url)!
let handler = VNImageRequestHandler(ciImage: ci, options: [:])
let fg = VNGenerateForegroundInstanceMaskRequest()
let person = VNGeneratePersonSegmentationRequest(); person.qualityLevel = .accurate; person.outputPixelFormat = kCVPixelFormatType_OneComponent8
let faces = VNDetectFaceLandmarksRequest()
try handler.perform([fg, person, faces])
let ctx = CIContext()
// combine: foreground instance mask (all instances) max person mask
var maskCI: CIImage? = nil
if let r = fg.results?.first {
  let pb = try r.generateScaledMaskForImage(forInstances: r.allInstances, from: handler)
  maskCI = CIImage(cvPixelBuffer: pb)
}
var personCI: CIImage? = nil
if let p = person.results?.first {
  var m = CIImage(cvPixelBuffer: p.pixelBuffer)
  m = m.transformed(by: CGAffineTransform(scaleX: ci.extent.width / m.extent.width, y: ci.extent.height / m.extent.height))
  personCI = m
}
func save(_ img: CIImage, _ path: String) {
  let cs = CGColorSpaceCreateDeviceGray()
  try! ctx.writePNGRepresentation(of: img, to: URL(fileURLWithPath: path), format: .L8, colorSpace: cs)
}
if let m = maskCI { save(m.cropped(to: ci.extent), a[2]) }
if let p = personCI { save(p.cropped(to: ci.extent), a[2].replacingOccurrences(of: ".png", with: "_person.png")) }
var out: [[String: Any]] = []
let W = ci.extent.width, H = ci.extent.height
for f in faces.results ?? [] {
  let b = f.boundingBox
  var d: [String: Any] = ["x": b.minX * W, "y": (1 - b.maxY) * H, "w": b.width * W, "h": b.height * H, "roll": f.roll?.doubleValue ?? 0]
  if let lm = f.landmarks, let c = lm.faceContour {
    d["contour"] = c.pointsInImage(imageSize: CGSize(width: W, height: H)).map { [$0.x, H - $0.y] }
  }
  out.append(d)
}
let j = try JSONSerialization.data(withJSONObject: ["w": W, "h": H, "faces": out])
try j.write(to: URL(fileURLWithPath: a[3]))
