import Testing
@testable import MacflowUI

@Suite
struct FileShelfStateTests {
    @Test
    func selectionStartsAtFirstSourceAndChangesOnlyToKnownSource() throws {
        var state = try #require(FileShelfState(sourceIDs: ["first", "second"]))
        #expect(state.selectedSourceID == "first")

        let selectedSecond = state.select("second")
        #expect(selectedSecond)
        #expect(state.selectedSourceID == "second")

        let selectedMissing = state.select("missing")
        #expect(!selectedMissing)
        #expect(state.selectedSourceID == "second")
    }
}
