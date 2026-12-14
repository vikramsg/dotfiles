package rex

import (
	"context"
	"encoding/json"
	"errors"
	"slices"
	"strings"
	"testing"

	"mux_split_go/internal/pane"
)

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

// payload is the replies rex/mux_split.lua passes for a block showing records and a
// foreground with ancestors.
func payload(t testing.TB, records []obj, foreground any, ancestors []obj) []byte {
	t.Helper()
	if ancestors == nil {
		ancestors = []obj{}
	}
	return []byte(mustJSON(t, obj{
		"program_resume_records": obj{"records": records},
		"process": obj{
			"foreground": foreground,
			"ancestors":  ancestors,
			"child":      obj{"pid": 200, "name": "login", "cwd": "/work/child"},
		},
	}))
}

// blockShowing is the block payload describes.
func blockShowing(t testing.TB, records []obj, foreground any, ancestors []obj) (Block, error) {
	t.Helper()
	return ParseBlock("block:anchor", payload(t, records, foreground, ancestors))
}

func sameLaunch(a, b pane.Launch) bool { return a.Cwd == b.Cwd && slices.Equal(a.Argv, b.Argv) }

func TestStateReadsTheLiveReportOfTheForegroundJob(t *testing.T) {
	tests := []struct {
		name       string
		records    []obj
		foreground obj
		ancestors  []obj
		launch     pane.Launch
	}{
		{"opencode reports from its own process",
			[]obj{rexRecord("ses_a", obj{"command": []string{"opencode", "--auto", "--standalone", "-s", "ses_a"}})},
			opencodeForeground, nil, pane.Launch{Cwd: "/reported", Argv: []string{"opencode", "--auto", "--standalone"}}},
		{"opencode-native",
			[]obj{rexRecord("", obj{"owner": obj{"pid": 69613, "name": "opencode-native"}, "command": []string{"opencode-native", "--standalone", "--session", "ses_a"}})},
			obj{"pid": 69613, "name": "opencode-native", "argv0": "opencode-native", "cwd": "/work/foreground"},
			nil, pane.Launch{Cwd: "/reported", Argv: []string{"opencode-native", "--standalone"}}},
		{"agy wrapper from a shell",
			[]obj{agyRecord("-model", "m", "--sandbox", "--conversation", "c1")},
			agyForeground, []obj{{"pid": 300, "name": "zsh"}, {"pid": 200, "name": "login"}},
			pane.Launch{Cwd: "/reported", Argv: []string{"agy", "-model", "m", "--sandbox"}}},
		{"owner above the foreground",
			[]obj{agyRecord("--conversation", "c1")},
			agyItself, []obj{{"pid": 400, "name": "node"}, {"pid": 300, "name": "zsh"}},
			pane.Launch{Cwd: "/reported", Argv: []string{"agy"}}},
		{"the raw report wins over the restart policy",
			[]obj{rexRecord("ses_rewritten", obj{"reported_command": []string{"/me/bin/opencode", "--no-auto", "--session=ses_b"}})},
			opencodeForeground, nil, pane.Launch{Cwd: "/reported", Argv: []string{"opencode"}}},
		{"an interpreter's script",
			[]obj{rexRecord("ses_a", obj{"owner": obj{"pid": 69613, "name": "bun"}})},
			obj{"pid": 69613, "name": "bun", "path": "/bin/bun", "script": "/bin/opencode"},
			nil, pane.Launch{Cwd: "/reported", Argv: []string{"opencode"}}},
		// OpenCode Home, Mini or a password server: OpenCode runs, nothing reports.
		{"no report", nil, opencodeForeground, nil, pane.Launch{Cwd: "/work/foreground", Argv: []string{"opencode"}}},
		{"a detected launch command is not a report",
			[]obj{rexRecord("ses_a", obj{"source": "detected"})},
			opencodeForeground, nil, pane.Launch{Cwd: "/work/foreground", Argv: []string{"opencode"}}},
		{"a report left by an exited OpenCode",
			[]obj{rexRecord("ses_a", obj{"owner": obj{"pid": 99, "name": "opencode.exe"}})},
			opencodeForeground, nil, pane.Launch{Cwd: "/work/foreground", Argv: []string{"opencode"}}},
		{"same pid, other name",
			[]obj{rexRecord("ses_a", obj{"owner": obj{"pid": 69613, "name": "other-process"}})},
			opencodeForeground, nil, pane.Launch{Cwd: "/work/foreground", Argv: []string{"opencode"}}},
		{"agy without a report", nil, agyItself, []obj{{"pid": 300, "name": "zsh"}},
			pane.Launch{Cwd: "/work/foreground", Argv: []string{"agy"}}},
		// OpenCode crashed and kept its report; the shell runs again.
		{"crashed opencode", []obj{rexRecord("ses_a", nil)}, shellForeground, nil, pane.Launch{Cwd: "/work/shell"}},
		// A suspended agy's wrapper is below the shell, not above it.
		{"suspended agy", []obj{agyRecord("--conversation", "c1")}, shellForeground, []obj{{"pid": 200, "name": "login"}},
			pane.Launch{Cwd: "/work/shell"}},
		{"a driverless program reporting for itself",
			[]obj{rexRecord("", obj{"owner": obj{"pid": 700, "name": "zed"}, "program": "zed", "command": []string{"zed", "--project", "p"}})},
			obj{"pid": 700, "name": "zed", "cwd": "/work/zed"}, nil, pane.Launch{Cwd: "/work/zed"}},
		{"the shell's directory when the foreground's is unknown", nil, obj{"pid": 300, "name": "zsh"}, nil,
			pane.Launch{Cwd: "/work/child"}},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			if tt.records == nil {
				tt.records = []obj{}
			}
			block, err := blockShowing(t, tt.records, tt.foreground, tt.ancestors)
			if err != nil {
				t.Fatalf("ParseBlock: %v", err)
			}
			state, err := block.State(context.Background())
			if err != nil {
				t.Fatalf("State: %v", err)
			}
			if got := state.New(); !sameLaunch(got, tt.launch) {
				t.Errorf("New() = %v, want %v", got, tt.launch)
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
			block, err := blockShowing(t, tt.records, tt.foreground, nil)
			if err == nil {
				_, err = block.State(context.Background())
			}
			if err == nil || !strings.Contains(err.Error(), tt.want) || errors.Is(err, pane.ErrForkRefused) {
				t.Errorf("error = %v, want %q", err, tt.want)
			}
		})
	}
}

func TestStateErrorDoesNotQuoteAMalformedCommand(t *testing.T) {
	record := rexRecord("", obj{"command": []any{obj{"token": "never-log-this"}}})
	_, err := blockShowing(t, []obj{record}, opencodeForeground, nil)
	if err == nil || strings.Contains(err.Error(), "never-log-this") {
		t.Errorf("error = %v", err)
	}
}

// rex.json.encode writes an empty Lua table as {}, so Lua passes empty lists that way.
func TestParseBlockReadsAnEmptyListWrittenAsAnObject(t *testing.T) {
	data := `{"program_resume_records":{"records":{}},"process":{"foreground":{"pid":300,"name":"zsh","cwd":"/work/shell"},"ancestors":{}}}`
	block, err := ParseBlock("block:anchor", []byte(data))
	if err != nil {
		t.Fatalf("ParseBlock: %v", err)
	}
	state, err := block.State(context.Background())
	if err != nil || !sameLaunch(state.New(), pane.Launch{Cwd: "/work/shell"}) {
		t.Errorf("State = %v, %v", state, err)
	}
	record := `{"owner":{"pid":69613,"name":"opencode.exe"},"command":["opencode"],"reported_command":{},"cwd":"/r"}`
	data = `{"program_resume_records":{"records":[` + record + `]},"process":{"foreground":` + mustJSON(t, opencodeForeground) + `}}`
	if block, err = ParseBlock("block:anchor", []byte(data)); err != nil {
		t.Fatalf("ParseBlock: %v", err)
	}
	// An empty raw report wins over the command and names no app.
	if state, err = block.State(context.Background()); err != nil {
		t.Fatalf("State: %v", err)
	}
	if _, ok := state.(pane.NoApp); !ok {
		t.Errorf("State = %#v, want NoApp", state)
	}
}

func TestParseBlockNeedsBothReplies(t *testing.T) {
	for _, data := range []string{
		``,
		`[]`,
		`{"process":{}}`,
		`{"program_resume_records":{"records":[]}}`,
		`{"program_resume_records":{},"process":{}}`,
		`{"program_resume_records":{"records":"x"},"process":{}}`,
	} {
		if _, err := ParseBlock("block:anchor", []byte(data)); err == nil {
			t.Errorf("ParseBlock(%q) accepted it", data)
		}
	}
}

func BenchmarkParseBlockAndState(b *testing.B) {
	data := payload(b, []obj{
		rexRecord("ses_background", obj{"owner": obj{"pid": 70000, "name": "opencode.exe"}}),
		rexRecord("ses_a", obj{"command": []string{"opencode", "--auto", "--session", "ses_a"}}),
	}, opencodeForeground, []obj{{"pid": 300, "name": "zsh"}})
	for b.Loop() {
		block, err := ParseBlock("block:anchor", data)
		if err != nil {
			b.Fatal(err)
		}
		if _, err := block.State(context.Background()); err != nil {
			b.Fatal(err)
		}
	}
}
