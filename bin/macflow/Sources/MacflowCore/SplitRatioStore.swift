import Foundation

public struct SplitRatioStore {
    private struct State: Codable {
        var splitRatios: [String: Double]

        enum CodingKeys: String, CodingKey {
            case splitRatios = "split_ratios"
        }
    }

    private let url: URL

    public init(url: URL) {
        self.url = url
    }

    public func ratio(for layoutID: String) -> Double? {
        (try? read())?.splitRatios[layoutID]
    }

    public func save(_ ratio: Double, for layoutID: String) throws {
        var state = try read()
        state.splitRatios[layoutID] = ratio
        let data = try JSONEncoder().encode(state)
        try FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
        try data.write(to: url, options: .atomic)
    }

    private func read() throws -> State {
        let data: Data
        do {
            data = try Data(contentsOf: url)
        } catch CocoaError.fileReadNoSuchFile {
            return State(splitRatios: [:])
        }
        return try JSONDecoder().decode(State.self, from: data)
    }
}
