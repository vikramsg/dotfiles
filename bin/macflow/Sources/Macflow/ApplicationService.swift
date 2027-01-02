import AppKit
import Darwin
import Foundation
import MacflowCore

final class ApplicationService {
    private let profileBundleIDs: Set<String>

    init(profileBundleIDs: Set<String> = []) {
        self.profileBundleIDs = profileBundleIDs
    }

    func all() -> [[String: Any]] {
        NSWorkspace.shared.runningApplications
            .filter { $0.activationPolicy == .regular }
            .map {
                [
                    "pid": $0.processIdentifier,
                    "bundle_id": $0.bundleIdentifier ?? "",
                    "name": $0.localizedName ?? "",
                    "active": $0.isActive,
                    "hidden": $0.isHidden,
                ]
            }
    }

    func running(_ identity: ApplicationIdentity) -> pid_t? {
        matchingPID(identity, candidates: candidates(bundleID: identity.bundleID), arguments: Self.arguments)
    }

    private func candidates(bundleID: String) -> [pid_t] {
        NSWorkspace.shared.runningApplications.filter {
            $0.bundleIdentifier == bundleID && $0.activationPolicy == .regular
        }.map(\.processIdentifier)
    }

    func launch(_ identity: ApplicationIdentity, completion: @escaping (Result<pid_t, Error>) -> Void) {
        let bundleID = identity.bundleID
        let candidates = candidates(bundleID: bundleID)
        if let running = matchingPID(identity, candidates: candidates, arguments: Self.arguments) {
            completion(.success(running))
            return
        }
        guard let url = NSWorkspace.shared.urlForApplication(withBundleIdentifier: bundleID) else {
            completion(.failure(AutomationError.applicationNotFound(bundleID)))
            return
        }
        let configuration = NSWorkspace.OpenConfiguration()
        configuration.activates = true
        switch identity {
        case .bundle:
            configuration.createsNewApplicationInstance = !candidates.isEmpty
        case let .isolatedProfile(_, path):
            do {
                try FileManager.default.createDirectory(atPath: path, withIntermediateDirectories: true)
            } catch {
                completion(.failure(error))
                return
            }
            configuration.createsNewApplicationInstance = true
            configuration.arguments = ["--user-data-dir=\(path)"]
        }
        NSWorkspace.shared.openApplication(at: url, configuration: configuration) { app, error in
            DispatchQueue.main.async {
                if let app, app.bundleIdentifier == bundleID,
                   let pid = self.matchingPID(identity, candidates: [app.processIdentifier], arguments: Self.arguments) {
                    completion(.success(pid))
                } else {
                    completion(.failure(error ?? AutomationError.applicationIdentityMismatch(bundleID)))
                }
            }
        }
    }

    func matchingPID(
        _ identity: ApplicationIdentity, candidates: [pid_t], arguments: (pid_t) -> [String]?
    ) -> pid_t? {
        if case .bundle = identity, !profileBundleIDs.contains(identity.bundleID) { return candidates.first }
        return candidates.first { pid in
            guard let args = arguments(pid) else { return false }
            let option = "-user-data-dir"
            let prefix = "\(option)="
            let switches = args.dropFirst().prefix { $0 != "--" }
            let profilePath = switches.reversed().lazy
                .map { $0.hasPrefix("--") ? $0.dropFirst() : $0[...] }
                .first { $0 == option || $0.hasPrefix(prefix) }
                .flatMap { argument -> Substring? in
                    let path = argument.dropFirst(prefix.count)
                    return path.isEmpty ? nil : path
                }
            switch identity {
            case .bundle: return profilePath == nil
            case let .isolatedProfile(_, path): return profilePath == Substring(path)
            }
        }
    }

    static func arguments(pid: pid_t) -> [String]? {
        var maximum = Int32(0)
        var size = MemoryLayout.size(ofValue: maximum)
        var limitMIB: [Int32] = [CTL_KERN, KERN_ARGMAX]
        guard sysctl(&limitMIB, 2, &maximum, &size, nil, 0) == 0, maximum > 0 else { return nil }
        var bytes = [UInt8](repeating: 0, count: Int(maximum))
        size = bytes.count
        var argumentsMIB: [Int32] = [CTL_KERN, KERN_PROCARGS2, pid]
        let result = bytes.withUnsafeMutableBytes { buffer in
            sysctl(&argumentsMIB, 3, buffer.baseAddress, &size, nil, 0)
        }
        guard result == 0 else { return nil }
        return decodeArguments(bytes.prefix(size))
    }

    static func decodeArguments(_ bytes: ArraySlice<UInt8>) -> [String]? {
        let headerSize = MemoryLayout<Int32>.size
        guard bytes.count >= headerSize else { return nil }
        let count = bytes.withUnsafeBytes { $0.loadUnaligned(as: Int32.self) }
        guard count > 0, let executableEnd = bytes.dropFirst(headerSize).firstIndex(of: 0) else { return nil }
        // Darwin stores the executable path and NUL padding before argv, then the environment after it.
        guard let start = bytes[executableEnd...].firstIndex(where: { $0 != 0 }) else { return nil }
        var remaining = bytes[start...]
        var args: [String] = []
        for _ in 0..<count {
            guard let end = remaining.firstIndex(of: 0) else { return nil }
            args.append(String(decoding: remaining[..<end], as: UTF8.self))
            remaining = remaining.dropFirst(end - remaining.startIndex + 1)
        }
        return args
    }
}
