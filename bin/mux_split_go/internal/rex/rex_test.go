package rex

import (
	"context"
	"encoding/json"
	"errors"
	"slices"
	"strings"
	"testing"

	"mux_split_go/internal/pane"
	"mux_split_go/internal/runner/runnertest"
)

const endpoint = "unix:///Users/me/Profile%20Space/server.sock"

var rexCommand = []string{"rex", "--autostart=false", "-S", endpoint}

func call(args ...string) []string { return append(slices.Clone(rexCommand), args...) }

func recordsCall() []string {
	return call("block", "call", "-b", "block:anchor", "program_resume_records")
}

func processCall() []string { return call("block", "call", "-b", "block:anchor", "process") }

type obj = map[string]any

func rexRecord(session string, fields obj) obj {
	r := obj{
		"owner":       obj{"pid": 69613, "name": "opencode.exe"},
		"program":     "opencode",
		"command":     []string{"opencode", "--session", session},
		"cwd":         "/reported",
		"reported_at": "2026-12-06T13:10:14Z",
		"chosen":      true,
		"trusted":     true,
	}
	for k, v := range fields {
		r[k] = v
	}
	return r
}

func agyRecord(command ...string) obj {
	return rexRecord("", obj{
		"owner":   obj{"pid": 400, "name": "node"},
		"program": "agy",
		"command": append([]string{"agy"}, command...),
	})
}

var (
	opencodeForeground = obj{
		"pid": 69613, "name": "opencode.exe",
		"path":         "/me/.local/lib/node_modules/@opencode/cli/bin/opencode.exe",
		"invoked_path": "/me/.local/bin/opencode", "argv0": "/me/.local/bin/opencode",
		"cwd": "/work/foreground",
	}
	// agy under the osc7577 wrapper: Rex reports the wrapper, which leads agy's job and
	// owns the report.
	agyForeground = obj{
		"pid": 400, "name": "node", "path": "/opt/homebrew/bin/node", "argv0": "node",
		"script": "/me/dotfiles/bin/osc7577/plugins/agy/runtime/agy", "cwd": "/work/foreground",
	}
	// agy itself, as Rex reports an agy started without the wrapper.
	agyItself = obj{
		"pid": 500, "name": "antigravity", "path": "/me/mise/installs/agy/1.5.25/antigravity",
		"argv0": "agy", "cwd": "/work/foreground",
	}
	shellForeground = obj{"pid": 300, "name": "zsh", "argv0": "-zsh", "cwd": "/work/shell"}
)

func mustJSON(t testing.TB, v any) string {
	t.Helper()
	data, err := json.Marshal(v)
	if err != nil {
		t.Fatal(err)
	}
	return string(data)
}

// blockShowing is a block whose Rex replies hold records and a foreground with ancestors.
func blockShowing(t testing.TB, records []obj, foreground any, ancestors []obj) (Block, *runnertest.Fake) {
	t.Helper()
	if ancestors == nil {
		ancestors = []obj{}
	}
	fake := runnertest.New(t).
		On(recordsCall(), runnertest.Out(mustJSON(t, obj{"records": records}))).
		On(processCall(), runnertest.Out(mustJSON(t, obj{
			"foreground": foreground,
			"ancestors":  ancestors,
			"child":      obj{"pid": 200, "name": "login", "cwd": "/work/child"},
		})))
	server, err := ParseServer(endpoint)
	if err != nil {
		t.Fatal(err)
	}
	return Block{Runner: fake, Server: server, ID: "block:anchor"}, fake
}

func sameLaunch(a, b pane.Launch) bool { return a.Cwd == b.Cwd && slices.Equal(a.Argv, b.Argv) }

func TestParseServerAcceptsOnlyALocalUnixSocket(t *testing.T) {
	tests := []struct {
		raw string
		ok  bool
	}{
		{endpoint, true},
		{"unix:///tmp/rex.sock", true},
		{"unix://host/tmp/rex.sock", false},
		{"unix:relative.sock", false},
		{"unix://", false},
		{"tcp://127.0.0.1:1234", false},
		{"/tmp/rex.sock", false},
		{"", false},
	}
	for _, tt := range tests {
		server, err := ParseServer(tt.raw)
		if (err == nil) != tt.ok {
			t.Errorf("ParseServer(%q) error = %v, want ok %v", tt.raw, err, tt.ok)
		}
		if tt.ok && server.endpoint != tt.raw {
			t.Errorf("ParseServer(%q) endpoint = %q", tt.raw, server.endpoint)
		}
	}
}

func TestStateReadsTheLiveReportOfTheForegroundJob(t *testing.T) {
	tests := []struct {
		name       string
		records    []obj
		foreground obj
		ancestors  []obj
		launch     pane.Launch
		active     bool
	}{
		{"opencode reports from its own process",
			[]obj{rexRecord("ses_a", obj{"command": []string{"opencode", "--auto", "--standalone", "-s", "ses_a"}})},
			opencodeForeground, nil, pane.Launch{Cwd: "/reported", Argv: []string{"opencode", "--auto", "--standalone"}}, true},
		{"opencode-native",
			[]obj{rexRecord("", obj{"owner": obj{"pid": 69613, "name": "opencode-native"}, "command": []string{"opencode-native", "--standalone", "--session", "ses_a"}})},
			obj{"pid": 69613, "name": "opencode-native", "argv0": "opencode-native", "cwd": "/work/foreground"},
			nil, pane.Launch{Cwd: "/reported", Argv: []string{"opencode-native", "--standalone"}}, true},
		{"agy wrapper from a shell",
			[]obj{agyRecord("-model", "m", "--sandbox", "--conversation", "c1")},
			agyForeground, []obj{{"pid": 300, "name": "zsh"}, {"pid": 200, "name": "login"}},
			pane.Launch{Cwd: "/reported", Argv: []string{"agy", "-model", "m", "--sandbox"}}, true},
		{"owner above the foreground",
			[]obj{agyRecord("--conversation", "c1")},
			agyItself, []obj{{"pid": 400, "name": "node"}, {"pid": 300, "name": "zsh"}},
			pane.Launch{Cwd: "/reported", Argv: []string{"agy"}}, true},
		{"the raw report wins over the restart policy",
			[]obj{rexRecord("ses_rewritten", obj{"reported_command": []string{"/me/bin/opencode", "--no-auto", "--session=ses_b"}})},
			opencodeForeground, nil, pane.Launch{Cwd: "/reported", Argv: []string{"opencode"}}, true},
		{"an interpreter's script",
			[]obj{rexRecord("ses_a", obj{"owner": obj{"pid": 69613, "name": "bun"}})},
			obj{"pid": 69613, "name": "bun", "path": "/bin/bun", "script": "/bin/opencode"},
			nil, pane.Launch{Cwd: "/reported", Argv: []string{"opencode"}}, true},
		// OpenCode Home, Mini or a password server: OpenCode runs, nothing reports.
		{"no report", nil, opencodeForeground, nil, pane.Launch{Cwd: "/work/foreground", Argv: []string{"opencode"}}, false},
		{"a detected launch command is not a report",
			[]obj{rexRecord("ses_a", obj{"source": "detected"})},
			opencodeForeground, nil, pane.Launch{Cwd: "/work/foreground", Argv: []string{"opencode"}}, false},
		{"a report left by an exited OpenCode",
			[]obj{rexRecord("ses_a", obj{"owner": obj{"pid": 99, "name": "opencode.exe"}})},
			opencodeForeground, nil, pane.Launch{Cwd: "/work/foreground", Argv: []string{"opencode"}}, false},
		{"same pid, other name",
			[]obj{rexRecord("ses_a", obj{"owner": obj{"pid": 69613, "name": "other-process"}})},
			opencodeForeground, nil, pane.Launch{Cwd: "/work/foreground", Argv: []string{"opencode"}}, false},
		{"agy without a report", nil, agyItself, []obj{{"pid": 300, "name": "zsh"}},
			pane.Launch{Cwd: "/work/foreground", Argv: []string{"agy"}}, false},
		// OpenCode crashed and kept its report; the shell runs again.
		{"crashed opencode", []obj{rexRecord("ses_a", nil)}, shellForeground, nil, pane.Launch{Cwd: "/work/shell"}, false},
		// A suspended agy's wrapper is below the shell, not above it.
		{"suspended agy", []obj{agyRecord("--conversation", "c1")}, shellForeground, []obj{{"pid": 200, "name": "login"}},
			pane.Launch{Cwd: "/work/shell"}, false},
		{"a driverless program reporting for itself",
			[]obj{rexRecord("", obj{"owner": obj{"pid": 700, "name": "zed"}, "program": "zed", "command": []string{"zed", "--project", "p"}})},
			obj{"pid": 700, "name": "zed", "cwd": "/work/zed"}, nil, pane.Launch{Cwd: "/work/zed"}, false},
		{"the shell's directory when the foreground's is unknown", nil, obj{"pid": 300, "name": "zsh"}, nil,
			pane.Launch{Cwd: "/work/child"}, false},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			if tt.records == nil {
				tt.records = []obj{}
			}
			block, fake := blockShowing(t, tt.records, tt.foreground, tt.ancestors)
			state, err := block.State(context.Background())
			if err != nil {
				t.Fatalf("State: %v", err)
			}
			if got := state.New(); !sameLaunch(got, tt.launch) {
				t.Errorf("New() = %v, want %v", got, tt.launch)
			}
			if _, ok := state.(pane.ActiveSession); ok != tt.active {
				t.Errorf("state = %T, want active %v", state, tt.active)
			}
			if calls := fake.Calls(); !slices.EqualFunc(calls, [][]string{recordsCall(), processCall()}, slices.Equal) {
				t.Errorf("calls = %q", calls)
			}
		})
	}
}

func TestStateFailsForAnAmbiguousOrEmptyBlock(t *testing.T) {
	tests := []struct {
		name       string
		records    []obj
		foreground any
		want       string
	}{
		{"two live reports", []obj{rexRecord("ses_a", nil), rexRecord("ses_b", nil)}, opencodeForeground, "more than one OSC 7577 report"},
		{"nothing runs", []obj{rexRecord("ses_a", nil)}, nil, "nothing runs in Rex block block:anchor"},
		{"malformed report", []obj{rexRecord("ses_a", obj{"command": []string{"opencode", "-s"}})}, opencodeForeground, "no value for -s"},
		{"record without cwd", []obj{rexRecord("ses_a", obj{"cwd": nil})}, opencodeForeground, "without owner, command or cwd"},
		{"foreground without a name", nil, obj{"pid": 1}, "foreground without pid or name"},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			if tt.records == nil {
				tt.records = []obj{}
			}
			block, _ := blockShowing(t, tt.records, tt.foreground, nil)
			_, err := block.State(context.Background())
			if err == nil || !strings.Contains(err.Error(), tt.want) || errors.Is(err, pane.ErrForkRefused) {
				t.Errorf("error = %v, want %q", err, tt.want)
			}
		})
	}
}

func TestStateErrorDoesNotQuoteAMalformedCommand(t *testing.T) {
	record := rexRecord("", obj{"command": []any{obj{"token": "never-log-this"}}})
	block, _ := blockShowing(t, []obj{record}, opencodeForeground, nil)
	fake := block.Runner.(*runnertest.Fake)
	_, err := block.State(context.Background())
	if err == nil || strings.Contains(err.Error(), "never-log-this") {
		t.Errorf("error = %v", err)
	}
	if calls := fake.Calls(); len(calls) != 1 {
		t.Errorf("calls = %q, want only the records", calls)
	}
}

func TestSplitPlacesTheLaunchRightOfTheBlock(t *testing.T) {
	tests := []struct {
		name     string
		launch   pane.Launch
		focus    bool
		keepOpen bool
		words    []string
	}{
		{"new shell, no directory", pane.Launch{}, true, false, []string{"--focus=true"}},
		{"new app", pane.Launch{Cwd: "/w", Argv: []string{"agy", "--sandbox"}}, true, false,
			[]string{"--focus=true", "--cwd", "/w", "--", "agy", "--sandbox"}},
		{"fork", pane.Launch{Cwd: "/work with spaces", Argv: []string{"opencode", "--session", "ses_fork"}}, false, true,
			[]string{"--focus=false", "--keep-open", "--cwd", "/work with spaces", "--", "opencode", "--session", "ses_fork"}},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			argv := append(call("split", "--json", "-b", "block:anchor", "--split", "right"), tt.words...)
			fake := runnertest.New(t).On(argv, runnertest.Out(`{"block_ids":["block:new","block:other"]}`))
			server, _ := ParseServer(endpoint)
			block := Block{Runner: fake, Server: server, ID: "block:anchor"}
			placement, err := block.Split(context.Background(), tt.launch, tt.focus, tt.keepOpen)
			if err != nil || placement != (Placement{New: "block:new", Anchor: "block:anchor"}) {
				t.Errorf("Split = %v, %v", placement, err)
			}
		})
	}
}

func TestSplitFailsWithoutANewBlock(t *testing.T) {
	argv := call("split", "--json", "-b", "block:anchor", "--split", "right", "--focus=true")
	fake := runnertest.New(t).On(argv, runnertest.Out(`{"block_ids":[]}`), runnertest.Fail("no such block"))
	server, _ := ParseServer(endpoint)
	block := Block{Runner: fake, Server: server, ID: "block:anchor"}
	for _, want := range []string{"rex split named no new block", "no such block"} {
		if _, err := block.Split(context.Background(), pane.Launch{}, true, false); err == nil || err.Error() != want {
			t.Errorf("Split error = %v, want %q", err, want)
		}
	}
}

func TestPlacementJSONAndText(t *testing.T) {
	p := Placement{New: "block:new", Anchor: "block:anchor"}
	if got := mustJSON(t, p); got != `{"new":"block:new","anchor":"block:anchor"}` {
		t.Errorf("JSON = %s", got)
	}
	if p.String() != "Placed block:new right of block:anchor" {
		t.Errorf("String = %q", p.String())
	}
}

func BenchmarkState(b *testing.B) {
	records := runnertest.Out(mustJSON(b, obj{"records": []obj{
		rexRecord("ses_background", obj{"owner": obj{"pid": 70000, "name": "opencode.exe"}}),
		rexRecord("ses_a", obj{"command": []string{"opencode", "--auto", "--session", "ses_a"}}),
	}}))
	process := runnertest.Out(mustJSON(b, obj{"foreground": opencodeForeground, "ancestors": []obj{{"pid": 300, "name": "zsh"}}}))
	fake := runnertest.New(b)
	server, _ := ParseServer(endpoint)
	block := Block{Runner: fake, Server: server, ID: "block:anchor"}
	for b.Loop() {
		fake.On(recordsCall(), records).On(processCall(), process)
		if _, err := block.State(context.Background()); err != nil {
			b.Fatal(err)
		}
	}
}
