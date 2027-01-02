import Foundation
import MacflowCore
import Testing
@testable import Macflow

struct ApplicationIdentityTests {
    @Test func activeInstanceComesFirstWithoutReorderingInactiveInstances() {
        let candidates: [(pid: pid_t, isActive: Bool)] = [(12, false), (10, true), (11, false)]
        #expect(ApplicationService.orderedPIDs(candidates) == [10, 12, 11])
    }

    @Test(arguments: ["-user-data-dir", "--user-data-dir"])
    func runningIdentitySelectsTheExactProfileAmongChromeProcesses(option: String) {
        let bundle = "com.google.Chrome"
        let service = ApplicationService(profileBundleIDs: [bundle])
        let path = "/Users/Shared/Chrome Browse"
        let arguments: [pid_t: [String]] = [
            11: ["Chrome", "\(option)=\(path)-other"],
            12: ["Chrome"],
            13: ["Chrome", "\(option)=\(path)"],
            14: ["Chrome"],
            15: ["Chrome", "\(option)=\(path)"],
        ]
        let candidates: [pid_t] = [10, 11, 15, 14, 13, 12]
        #expect(service.matchingPIDs(.bundle(bundle), candidates: candidates) { arguments[$0] } == [14, 12])
        #expect(service.matchingPIDs(
            .isolatedProfile(bundleID: bundle, userDataDir: path), candidates: candidates
        ) { arguments[$0] } == [15, 13])
        #expect(service.matchingPIDs(.bundle(bundle), candidates: [10, 11, 13]) { arguments[$0] }.isEmpty)
    }

    @Test(arguments: [("-user-data-dir", "--user-data-dir"), ("--user-data-dir", "-user-data-dir")])
    func lastProfileSwitchWinsAcrossSpellings(earlier: String, later: String) {
        let identity = ApplicationIdentity.isolatedProfile(bundleID: "com.google.Chrome", userDataDir: "/browse=work")
        let service = ApplicationService()
        #expect(service.matchingPIDs(identity, candidates: [10]) { _ in
            ["Chrome", "\(earlier)=/other", "\(later)=/browse=work"]
        } == [10])
        #expect(service.matchingPIDs(identity, candidates: [10]) { _ in
            ["Chrome", "\(earlier)=/browse=work", "\(later)=/other"]
        }.isEmpty)
    }

    @Test(arguments: ["-user-data-dir", "--user-data-dir", "-user-data-dir=", "--user-data-dir="])
    func emptyProfileSwitchSelectsTheDefaultOverAnEarlierValue(option: String) {
        let bundle = "com.google.Chrome"
        let service = ApplicationService(profileBundleIDs: [bundle])
        let arguments = ["Chrome", "--user-data-dir=/browse", option]
        #expect(service.matchingPIDs(.bundle(bundle), candidates: [10]) { _ in arguments } == [10])
        #expect(service.matchingPIDs(
            .isolatedProfile(bundleID: bundle, userDataDir: "/browse"), candidates: [10]
        ) { _ in arguments }.isEmpty)
        #expect(service.matchingPIDs(
            .isolatedProfile(bundleID: bundle, userDataDir: ""), candidates: [10]
        ) { _ in arguments }.isEmpty)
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

    @Test(arguments: ["-user-data-dir", "--user-data-dir"])
    func processArgsAfterTheOptionTerminatorDoNotIdentifyAProfile(option: String) {
        let identity = ApplicationIdentity.isolatedProfile(bundleID: "com.google.Chrome", userDataDir: "/browse")
        #expect(ApplicationService().matchingPIDs(identity, candidates: [10]) { _ in
            ["Chrome", "--", "\(option)=/browse"]
        }.isEmpty)
    }

    @Test func unrelatedBundleLookupReturnsAllCandidatesInOrderWithoutReadableProcessArguments() {
        let service = ApplicationService(profileBundleIDs: ["com.google.Chrome"])
        let candidates: [pid_t] = [12, 10, 11]
        #expect(service.matchingPIDs(.bundle("com.superlogical.rex"), candidates: candidates) { _ in nil } == candidates)
    }
}
