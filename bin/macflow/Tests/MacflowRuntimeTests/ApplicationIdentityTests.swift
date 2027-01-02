import Foundation
import MacflowCore
import Testing
@testable import Macflow

struct ApplicationIdentityTests {
    @Test func runningIdentitySelectsTheExactProfileAmongChromeProcesses() {
        let bundle = "com.google.Chrome"
        let service = ApplicationService(profileBundleIDs: [bundle])
        let path = "/Users/Shared/Chrome Browse"
        let arguments: [pid_t: [String]] = [
            11: ["Chrome", "--user-data-dir=\(path)-other"],
            12: ["Chrome"],
            13: ["Chrome", "--user-data-dir=\(path)"],
        ]
        let candidates: [pid_t] = [10, 11, 13, 12]
        #expect(service.matchingPID(.bundle(bundle), candidates: candidates) { arguments[$0] } == 12)
        #expect(service.matchingPID(
            .isolatedProfile(bundleID: bundle, userDataDir: path), candidates: candidates
        ) { arguments[$0] } == 13)
        #expect(service.matchingPID(.bundle(bundle), candidates: [10, 11, 13]) { arguments[$0] } == nil)
    }

    @Test func processArgumentParsingStopsBeforeEnvironmentAndRespectsArgumentBoundaries() {
        let path = "/Users/Shared/Chrome Browse"
        var count: Int32 = 3
        var bytes = withUnsafeBytes(of: &count) { Array($0) }
        bytes.append(contentsOf: "/Applications/Chrome\0\0Chrome\0\0--user-data-dir=\(path)\0--user-data-dir=/environment\0".utf8)
        #expect(ApplicationService.decodeArguments(bytes[...]) == ["Chrome", "", "--user-data-dir=\(path)"])
    }

    @Test func darwinProcessArgumentsCanBeReadWithoutIncludingTheEnvironment() {
        #expect(ApplicationService.arguments(pid: getpid()) == CommandLine.arguments)
    }

    @Test func processArgsAfterTheOptionTerminatorDoNotIdentifyAProfile() {
        let identity = ApplicationIdentity.isolatedProfile(bundleID: "com.google.Chrome", userDataDir: "/browse")
        #expect(ApplicationService().matchingPID(identity, candidates: [10]) { _ in
            ["Chrome", "--", "--user-data-dir=/browse"]
        } == nil)
    }

    @Test func unrelatedBundleLookupDoesNotRequireReadableProcessArguments() {
        let service = ApplicationService(profileBundleIDs: ["com.google.Chrome"])
        #expect(service.matchingPID(.bundle("example.editor"), candidates: [10]) { _ in nil } == 10)
    }
}
