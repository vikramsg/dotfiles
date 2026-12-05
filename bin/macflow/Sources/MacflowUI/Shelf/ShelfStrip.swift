import Foundation
import MacflowCore

/// One row of equal-width cards inside a shelf panel.
///
/// The panel is as wide as `maxItems` cards even when fewer are shown, so its width does not change with
/// the content and the last possible card ends exactly `margin` before the right edge.
public struct ShelfStrip: Equatable {
    public let margin: Double
    public let spacing: Double
    public let cardWidth: Double
    public let maxItems: Int

    public init(margin: Double, spacing: Double, cardWidth: Double, maxItems: Int) {
        self.margin = margin
        self.spacing = spacing
        self.cardWidth = cardWidth
        self.maxItems = maxItems
    }

    public init(shelf: WorkflowConfiguration.Shelf) {
        self.init(margin: shelf.margin, spacing: shelf.spacing, cardWidth: shelf.thumbnailWidth, maxItems: shelf.maxItems)
    }

    public var panelWidth: Double {
        margin * 2 + Double(maxItems) * cardWidth + Double(max(0, maxItems - 1)) * spacing
    }

    /// The frame of the card at `index` in a flipped view `height` points tall.
    public func cardFrame(at index: Int, height: Double) -> NSRect {
        NSRect(
            x: margin + Double(index) * (cardWidth + spacing),
            y: margin,
            width: cardWidth,
            height: height - margin * 2
        )
    }
}
