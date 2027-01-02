import ApplicationServices
import Testing
@testable import Macflow

struct WindowListingTests {
    private enum LookupError: Error, Equatable {
        case unreadable(pid_t)
    }

    @Test func failedLookupDoesNotHideAnotherInstancesWindows() throws {
        let window = WindowRecord(
            pid: 20, index: 0, element: AXUIElementCreateApplication(20), title: "",
            frame: .zero, minimized: false, standard: true, onScreen: true, main: false
        )
        let windows = try WindowService.windows(pids: [10, 20]) { pid in
            guard pid == window.pid else { throw LookupError.unreadable(pid) }
            return [window]
        }

        #expect(windows.map(\.identifier) == [window.identifier])
    }

    @Test func aReadableInstanceWithNoWindowsStillCountsAsSuccess() throws {
        let windows = try WindowService.windows(pids: [10, 20]) { pid in
            guard pid == 10 else { throw LookupError.unreadable(pid) }
            return []
        }

        #expect(windows.isEmpty)
    }

    @Test func allFailedLookupsReportTheFirstError() {
        #expect(throws: LookupError.unreadable(10)) {
            try WindowService.windows(pids: [10, 20]) { pid in
                throw LookupError.unreadable(pid)
            }
        }
    }
}
