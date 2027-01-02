import Foundation
import MacflowCore
import Testing
@testable import Macflow

struct ApplicationIdentityTests {
    @Test(arguments: ["-user-data-dir", "--user-data-dir"])
    func runningIdentitySelectsTheExactProfileAmongChromeProcesses(option: String) {
        let bundle = "com.google.Chrome"
        let service = ApplicationService(profileBundleIDs: [bundle])
        let path = "/Users/Shared/Chrome Browse"
        let arguments: [pid_t: [String]] = [
            11: ["Chrome", "\(option)=\(path)-other"],
            12: ["Chrome"],
            13: ["Chrome", "\(option)=\(path)"],
        ]
        let candidates: [pid_t] = [10, 11, 13, 12]
        #expect(service.matchingPID(.bundle(bundle), candidates: candidates) { arguments[$0] } == 12)
        #expect(service.matchingPID(
            .isolatedProfile(bundleID: bundle, userDataDir: path), candidates: candidates
        ) { arguments[$0] } == 13)
        #expect(service.matchingPID(.bundle(bundle), candidates: [10, 11, 13]) { arguments[$0] } == nil)
    }

    @Test(arguments: [("-user-data-dir", "--user-data-dir"), ("--user-data-dir", "-user-data-dir")])
    func lastProfileSwitchWinsAcrossSpellings(earlier: String, later: String) {
        let identity = ApplicationIdentity.isolatedProfile(bundleID: "com.google.Chrome", userDataDir: "/browse=work")
        let service = ApplicationService()
        #expect(service.matchingPID(identity, candidates: [10]) { _ in
            ["Chrome", "\(earlier)=/other", "\(later)=/browse=work"]
        } == 10)
        #expect(service.matchingPID(identity, candidates: [10]) { _ in
            ["Chrome", "\(earlier)=/browse=work", "\(later)=/other"]
        } == nil)
    }

    @Test(arguments: ["-user-data-dir", "--user-data-dir", "-user-data-dir=", "--user-data-dir="])
    func emptyProfileSwitchSelectsTheDefaultOverAnEarlierValue(option: String) {
        let bundle = "com.google.Chrome"
        let service = ApplicationService(profileBundleIDs: [bundle])
        let arguments = ["Chrome", "--user-data-dir=/browse", option]
        #expect(service.matchingPID(.bundle(bundle), candidates: [10]) { _ in arguments } == 10)
        #expect(service.matchingPID(
            .isolatedProfile(bundleID: bundle, userDataDir: "/browse"), candidates: [10]
        ) { _ in arguments } == nil)
        #expect(service.matchingPID(
            .isolatedProfile(bundleID: bundle, userDataDir: ""), candidates: [10]
        ) { _ in arguments } == nil)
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
        #expect(ApplicationService().matchingPID(identity, candidates: [10]) { _ in
            ["Chrome", "--", "\(option)=/browse"]
        } == nil)
    }

    @Test func unrelatedBundleLookupDoesNotRequireReadableProcessArguments() {
        let service = ApplicationService(profileBundleIDs: ["com.google.Chrome"])
        #expect(service.matchingPID(.bundle("example.editor"), candidates: [10]) { _ in nil } == 10)
    }
}
