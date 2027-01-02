import Foundation
import MacflowCore
import Testing

struct SplitRatioStoreTests {
    @Test func savedRatiosSurviveReopeningAndUpdatingOtherLayouts() throws {
        let directory = temporaryDirectory()
        defer { try? FileManager.default.removeItem(at: directory) }
        let url = directory.appendingPathComponent("nested/state.json")
        let first = SplitRatioStore(url: url)
        #expect(first.ratio(for: "work/split") == nil)
        try first.save(0.6, for: "work/split")
        try first.save(0.4, for: "other")

        let reopened = SplitRatioStore(url: url)
        #expect(reopened.ratio(for: "work/split") == 0.6)
        try reopened.save(0.55, for: "work/split")

        let json = try JSONSerialization.jsonObject(with: Data(contentsOf: url)) as? [String: [String: Double]]
        #expect(json == ["split_ratios": ["work/split": 0.55, "other": 0.4]])
        #expect(first.ratio(for: "work/split") == 0.55)
        #expect(first.ratio(for: "other") == 0.4)
    }

    @Test(arguments: ["{", #"{"split_ratios":{"work/split":"0.6"}}"#, #"{"other_setting":true}"#])
    func ignoresInvalidStateOnReadAndPreservesItOnSave(json: String) throws {
        let directory = temporaryDirectory()
        defer { try? FileManager.default.removeItem(at: directory) }
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        let url = directory.appendingPathComponent("state.json")
        let original = Data(json.utf8)
        try original.write(to: url)
        let store = SplitRatioStore(url: url)

        #expect(store.ratio(for: "work/split") == nil)
        #expect(throws: DecodingError.self) { try store.save(0.6, for: "work/split") }
        #expect(try Data(contentsOf: url) == original)
    }

    private func temporaryDirectory() -> URL {
        FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString, isDirectory: true)
    }
}
