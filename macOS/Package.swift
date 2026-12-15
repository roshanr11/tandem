// swift-tools-version: 5.10
import PackageDescription

var products: [Product] = [.library(name: "BarCore", targets: ["BarCore"])]
var targets: [Target] = [
    .target(name: "BarCore"),
    .testTarget(name: "BarCoreTests", dependencies: ["BarCore"]),
]
#if os(macOS)
products.append(.executable(name: "Tandem", targets: ["Aftertouch"]))
targets.append(.target(name: "Shortcuts", linkerSettings: [.linkedFramework("Carbon")]))
targets.append(.executableTarget(name: "Aftertouch", dependencies: ["BarCore", "Shortcuts"]))
#endif

let package = Package(
    name: "Tandem",
    platforms: [.macOS(.v14)],
    products: products,
    targets: targets
)
