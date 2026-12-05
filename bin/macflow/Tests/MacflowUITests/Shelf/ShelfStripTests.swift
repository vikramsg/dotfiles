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

    @Test func leadingTileWidensThePanelAndShiftsTheCardsByItsSpan() throws {
        let withTile = ShelfStrip(margin: 12, spacing: 8, cardWidth: 220, maxItems: 5, leadingWidth: 44)

        let tile = try #require(withTile.leadingFrame(height: 250))
        let first = withTile.cardFrame(at: 0, height: 250)
        let last = withTile.cardFrame(at: 4, height: 250)
        #expect(withTile.panelWidth == strip.panelWidth + 44 + 8)
        #expect(tile.minX == 12)
        #expect(first.minX - tile.maxX == 8)
        #expect(last.maxX + 12 == withTile.panelWidth)
        #expect(strip.leadingFrame(height: 250) == nil)
    }
}
