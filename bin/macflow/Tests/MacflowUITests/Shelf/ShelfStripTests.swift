import Testing
@testable import MacflowUI

@Suite struct ShelfStripTests {
    private let strip = ShelfStrip(margin: 12, spacing: 8, cardWidth: 220, maxItems: 5)

    @Test func panelFitsTheMaximumNumberOfCardsAndTheirMargins() {
        #expect(strip.panelWidth == 1156)
    }

    @Test func lastPossibleCardEndsOneMarginBeforeTheRightEdge() {
        let last = strip.cardFrame(at: strip.maxItems - 1, height: 250)
        #expect(last.maxX + strip.margin == strip.panelWidth)
    }

    @Test func cardsAreSeparatedBySpacingAndInsetByMargin() {
        let first = strip.cardFrame(at: 0, height: 250)
        let second = strip.cardFrame(at: 1, height: 250)
        #expect(first.minX == 12)
        #expect(second.minX - first.maxX == 8)
        #expect(first.minY == 12)
        #expect(first.height == 226)
    }
}
