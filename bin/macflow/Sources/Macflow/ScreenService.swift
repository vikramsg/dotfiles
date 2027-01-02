import AppKit
import CoreGraphics
import MacflowCore

struct ScreenRecord {
    let id: CGDirectDisplayID
    let name: String
    let frame: CGRect
    let visibleFrame: CGRect
    let main: Bool

    var json: [String: Any] {
        [
            "id": id,
            "name": name,
            "main": main,
            "frame": frame.dictionary,
            "visible_frame": visibleFrame.dictionary,
        ]
    }
}

extension CGRect {
    var dictionary: [String: Double] {
        ["x": origin.x, "y": origin.y, "width": width, "height": height]
    }

    var workflowFrame: Frame {
        Frame(x: origin.x, y: origin.y, width: width, height: height)
    }
}

extension Frame {
    var rect: CGRect { CGRect(x: x, y: y, width: width, height: height) }
}

final class ScreenService {
    // The same reflection converts in either direction between AppKit and AX.
    static func flipVerticalOrigin(_ frame: CGRect) -> CGRect {
        let primaryTop = NSScreen.screens.first?.frame.maxY ?? 0
        return CGRect(x: frame.minX, y: primaryTop - frame.maxY, width: frame.width, height: frame.height)
    }

    func all() -> [ScreenRecord] {
        NSScreen.screens.compactMap { screen in
            guard let number = screen.deviceDescription[NSDeviceDescriptionKey("NSScreenNumber")] as? NSNumber else {
                return nil
            }
            let id = CGDirectDisplayID(number.uint32Value)
            return ScreenRecord(
                id: id,
                name: screen.localizedName,
                frame: CGDisplayBounds(id),
                visibleFrame: Self.flipVerticalOrigin(screen.visibleFrame),
                main: CGDisplayIsMain(id) != 0
            )
        }
    }

    func containing(_ frame: CGRect) -> ScreenRecord? {
        let point = CGPoint(x: frame.midX, y: frame.midY)
        return all().first { $0.frame.contains(point) } ?? all().first(where: \.main)
    }
}
