import Foundation
import MacflowCore

/// One row of equal-width cards inside a shelf panel, optionally after a narrow leading tile.
///
/// The panel is as wide as `maxItems` cards even when fewer are shown, so its width does not change with
/// the content and the last possible card ends exactly `margin` before the right edge.
public struct ShelfStrip: Equatable {
    public let margin: Double
    public let spacing: Double
    public let cardWidth: Double
    public let maxItems: Int
    /// Width of the tile before the cards; nil when the strip has none.
    public let leadingWidth: Double?

    public init(margin: Double, spacing: Double, cardWidth: Double, maxItems: Int, leadingWidth: Double? = nil) {
        self.margin = margin
        self.spacing = spacing
        self.cardWidth = cardWidth
        self.maxItems = maxItems
        self.leadingWidth = leadingWidth
    }

    public init(shelf: WorkflowConfiguration.Shelf) {
        self.init(margin: shelf.margin, spacing: shelf.spacing, cardWidth: shelf.thumbnailWidth, maxItems: shelf.maxItems)
    }

    /// The notes shelf's strip: a `+` tile, then the notes.
    public init(notesShelf: WorkflowConfiguration.NotesShelf) {
        self.init(
            margin: notesShelf.margin,
            spacing: notesShelf.spacing,
            cardWidth: notesShelf.cardWidth,
            maxItems: notesShelf.maxItems,
            leadingWidth: 44
        )
    }

    public var panelWidth: Double {
        margin * 2 + leadingSpan + Double(maxItems) * cardWidth + Double(max(0, maxItems - 1)) * spacing
    }

    /// The leading tile's frame in a view `height` points tall, if the strip has one.
    public func leadingFrame(height: Double) -> NSRect? {
        leadingWidth.map { NSRect(x: margin, y: margin, width: $0, height: height - margin * 2) }
    }

    /// The frame of the card at `index` in a view `height` points tall.
    public func cardFrame(at index: Int, height: Double) -> NSRect {
        NSRect(
            x: margin + leadingSpan + Double(index) * (cardWidth + spacing),
            y: margin,
            width: cardWidth,
            height: height - margin * 2
        )
    }

    private var leadingSpan: Double {
        leadingWidth.map { $0 + spacing } ?? 0
    }
}
