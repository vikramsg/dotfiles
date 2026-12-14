package main

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"

	"mux_split_go/internal/herdr"
	"mux_split_go/internal/pane"
	"mux_split_go/internal/rex"
	"mux_split_go/internal/runner"
	"mux_split_go/internal/runner/runnertest"
)

const (
	endpoint     = "unix:///Users/me/Profile%20Space/server.sock"
	opencodePath = "/me/bin/opencode"
)

type obj = map[string]any

func mustJSON(t testing.TB, v any) string {
	t.Helper()
	data, err := json.Marshal(v)
	if err != nil {
		t.Fatal(err)
	}
	return string(data)
}

func testEnv(r runner.Runner, vars map[string]string) env {
	return env{
		Runner:   r,
		OpenCode: opencodePath,
		Getenv:   func(name string) string { return vars[name] },
		HomeDir:  func() (string, error) { return "", errors.New("no home in tests") },
	}
}

// result is one run's exit status and output.
type result struct {
	code           int
	stdout, stderr string
}

func runWith(e env, args ...string) result {
	var stdout, stderr bytes.Buffer
	code := run(context.Background(), args, e, &stdout, &stderr)
	return result{code, stdout.String(), stderr.String()}
}

func jsonLines(t *testing.T, output string) []obj {
	t.Helper()
	var lines []obj
	for line := range strings.Lines(output) {
		var v obj
		if err := json.Unmarshal([]byte(line), &v); err != nil {
			t.Fatalf("line %q is not JSON: %v", line, err)
		}
		lines = append(lines, v)
	}
	return lines
}

func sameJSON(t *testing.T, got []obj, want ...obj) bool {
	t.Helper()
	return mustJSON(t, got) == mustJSON(t, want)
}

// --- Rex ---------------------------------------------------------------------------------

func rexCall(args ...string) []string {
	return append([]string{"rex", "--autostart=false", "-S", endpoint}, args...)
}

var (
	recordsCall = rexCall("block", "call", "-b", "block:anchor", "program_resume_records")
	processCall = rexCall("block", "call", "-b", "block:anchor", "process")
)

func splitCall(focus string, words ...string) []string {
	return append(rexCall("split", "--json", "-b", "block:anchor", "--split", "right", focus), words...)
}

// rexBlock is a fake whose block shows command, reported by foreground pid 100 named name.
func rexBlock(t *testing.T, name string, command ...string) *runnertest.Fake {
	t.Helper()
	records := []obj{}
	if len(command) > 0 {
		records = append(records, obj{"owner": obj{"pid": 100, "name": name}, "command": command, "cwd": "/reported"})
	}
	return runnertest.New(t).
		On(recordsCall, runnertest.Out(mustJSON(t, obj{"records": records}))).
		On(processCall, runnertest.Out(mustJSON(t, obj{
			"foreground": obj{"pid": 100, "name": name, "cwd": "/work/foreground"},
			"ancestors":  []obj{{"pid": 90, "name": "zsh"}},
		})))
}

func rexEnv(r runner.Runner) env {
	return testEnv(r, map[string]string{"REX_SERVER": endpoint})
}

func wait(session, where string) string {
	data, _ := json.Marshal(struct {
		Text   string `json:"text"`
		Resume bool   `json:"resume"`
	}{"You were forked from OpenCode session " + session + " in " + where + ". Stop and wait for instructions.", true})
	return string(data)
}

func TestRexForkForksTheReportedSessionIntoABlockRightOfIt(t *testing.T) {
	tests := []struct {
		program string
		flags   []string
		server  string
		session string
		path    string
	}{
		{"opencode", []string{"--auto"}, "", "ses_shown", "ses_shown"},
		{"opencode", []string{"--auto"}, "http://host:1234/", "ses_shown", "ses_shown"},
		// A session ID goes into the API path encoded.
		{"opencode-native", nil, "", "ses shown", "ses%20shown"},
	}
	for _, tt := range tests {
		t.Run(tt.program+tt.server, func(t *testing.T) {
			var connection []string
			if tt.server != "" {
				connection = []string{"--server", tt.server}
			}
			fake := rexBlock(t, tt.program, slices.Concat([]string{tt.program}, tt.flags, connection, []string{"--session", tt.session})...)
			api := slices.Concat([]string{opencodePath}, connection, []string{"api", "post"})
			forkCall := slices.Concat(api, []string{"/api/session/" + tt.path + "/fork", "--data", "{}"})
			waitCall := slices.Concat(api, []string{"/api/session/ses_fork/prompt", "--data", wait(tt.session, "Rex block block:anchor")})
			// A remote server's session directory may be on another machine.
			cwd := "/work with spaces"
			if tt.server != "" {
				cwd = "/reported"
			}
			split := splitCall("--focus=false", slices.Concat([]string{"--keep-open", "--cwd", cwd, "--", tt.program}, tt.flags, connection, []string{"--session", "ses_fork"})...)
			fake.On(forkCall, runnertest.Out(`{"data":{"id":"ses_fork","location":{"directory":"/work with spaces"}}}`)).
				On(waitCall, runnertest.Out(`{"data":{}}`)).
				On(split, runnertest.Out(`{"block_ids":["block:new"]}`))

			got := runWith(rexEnv(fake), "fork", "--json", "--rex-block", "block:anchor")

			if got.code != 0 || got.stderr != "" {
				t.Fatalf("run = %+v", got)
			}
			if lines := jsonLines(t, got.stdout); !sameJSON(t, lines, obj{"forked": "ses_fork"}, obj{"new": "block:new", "anchor": "block:anchor"}) {
				t.Errorf("stdout = %v", lines)
			}
			want := [][]string{recordsCall, processCall, forkCall, waitCall, split}
			if calls := fake.Calls(); !slices.EqualFunc(calls, want, slices.Equal) {
				t.Errorf("calls = %q\nwant %q", calls, want)
			}
		})
	}
}

func TestRexNewReadsTheBlockThenSplitsFocused(t *testing.T) {
	tests := []struct {
		name    string
		program string
		command []string
		words   []string
	}{
		{"opencode", "opencode", []string{"opencode", "--auto", "-s", "ses_a"}, []string{"--cwd", "/reported", "--", "opencode", "--auto"}},
		{"node without the agy script", "node", nil, []string{"--cwd", "/work/foreground"}},
		{"shell", "zsh", nil, []string{"--cwd", "/work/foreground"}},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			fake := rexBlock(t, tt.program, tt.command...)
			split := splitCall("--focus=true", tt.words...)
			fake.On(split, runnertest.Out(`{"block_ids":["block:new"]}`))

			got := runWith(rexEnv(fake), "new", "--rex-block", "block:anchor")

			if got != (result{0, "Placed block:new right of block:anchor\n", ""}) {
				t.Errorf("run = %+v", got)
			}
			if calls := fake.Calls(); !slices.EqualFunc(calls, [][]string{recordsCall, processCall, split}, slices.Equal) {
				t.Errorf("calls = %q", calls)
			}
		})
	}
}

func TestRexForkRefusesBeforeAnyChange(t *testing.T) {
	tests := []struct {
		name    string
		program string
		command []string
		refusal string
	}{
		{"standalone", "opencode", []string{"opencode", "--standalone", "--session", "ses_a"}, "this OpenCode runs --standalone; its private server cannot be reached to fork the session"},
		{"agy", "node", []string{"agy", "--model", "m", "--conversation", "c1"}, "agy does not support forking conversations"},
		{"no session", "opencode-native", []string{"opencode-native"}, "opencode-native has no active session to fork"},
		{"shell", "zsh", nil, "zsh is not opencode or agy; there is no session to fork"},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			fake := rexBlock(t, tt.program, tt.command...)
			got := runWith(rexEnv(fake), "fork", "--json", "--rex-block", "block:anchor")
			if got.code != 1 || got.stderr != "" || !sameJSON(t, jsonLines(t, got.stdout), obj{"error": tt.refusal}) {
				t.Errorf("run = %+v", got)
			}
			if calls := fake.Calls(); len(calls) != 2 {
				t.Errorf("calls = %q, want only the two reads", calls)
			}
		})
	}
}

func TestRexMalformedReportFailsBothKeysBeforeAnyChange(t *testing.T) {
	for _, verb := range []string{"new", "fork"} {
		t.Run(verb, func(t *testing.T) {
			fake := rexBlock(t, "opencode", "opencode", "-s", "ses_a", "--prompt", "a-secret-value")
			got := runWith(rexEnv(fake), verb, "--rex-block", "block:anchor")
			if got.code != 1 || got.stdout != "" || got.stderr != "mux-split-go: the opencode report has an unsupported argument --prompt\n" {
				t.Errorf("run = %+v", got)
			}
			if calls := fake.Calls(); len(calls) != 2 {
				t.Errorf("calls = %q, want only the two reads", calls)
			}
		})
	}
}

func promptFailsAfterFork(t *testing.T, fake *runnertest.Fake, where string) *runnertest.Fake {
	return fake.
		On([]string{opencodePath, "api", "post", "/api/session/ses_a/fork", "--data", "{}"}, runnertest.Out(`{"data":{"id":"ses_fork","location":{"directory":"/work"}}}`)).
		On([]string{opencodePath, "api", "post", "/api/session/ses_fork/prompt", "--data", wait("ses_a", where)}, runnertest.Fail("prompt refused"))
}

func TestAForkWhoseWaitMessageFailsStillReportsTheFork(t *testing.T) {
	tests := []struct {
		name string
		json bool
		want result
	}{
		{"json", true, result{1, `{"forked":"ses_fork"}` + "\n" + `{"error":"prompt refused"}` + "\n", ""}},
		{"text", false, result{1, "Forked OpenCode session: ses_fork\n", "mux-split-go: prompt refused\n"}},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			fake := promptFailsAfterFork(t, rexBlock(t, "opencode", "opencode", "--session", "ses_a"), "Rex block block:anchor")
			args := []string{"fork", "--rex-block", "block:anchor"}
			if tt.json {
				args = append(args, "--json")
			}
			if got := runWith(rexEnv(fake), args...); got != tt.want {
				t.Errorf("run = %+v, want %+v", got, tt.want)
			}
		})
	}
}

// --- Herdr -------------------------------------------------------------------------------

// herdrTerminal is a fake whose t1 runs argv as pid 100, and the env reading its saved
// reports from a temporary XDG_STATE_HOME and HC_SESSION s1.
func herdrTerminal(t *testing.T, argv []string, words obj) (*runnertest.Fake, env) {
	t.Helper()
	state := t.TempDir()
	file := herdr.TerminalsFile(state, "s1")
	if err := os.MkdirAll(filepath.Dir(file), 0o700); err != nil {
		t.Fatal(err)
	}
	saved := obj{"terminals": obj{"1": obj{"address": "t1", "resume": obj{"words": words}}}}
	if err := os.WriteFile(file, []byte(mustJSON(t, saved)), 0o600); err != nil {
		t.Fatal(err)
	}
	fake := runnertest.New(t).On([]string{"hc", "get", "--json", "t1"}, runnertest.Out(mustJSON(t, obj{
		"foreground": obj{"pid": 100, "name": filepath.Base(argv[0]), "argv": argv, "cwd": "/work/foreground"},
	})))
	return fake, testEnv(fake, map[string]string{"XDG_STATE_HOME": state, "HC_SESSION": "s1"})
}

func report(argv ...string) obj {
	return obj{"100": obj{"offset": 10, "record": obj{
		"owner": obj{"pid": 100, "start": 1}, "ancestors": []obj{}, "argv": argv, "reported_cwd": "/reported",
	}}}
}

func TestHerdrNewPrintsTheLaunchForTheAppToOpen(t *testing.T) {
	tests := []struct {
		name  string
		argv  []string
		words obj
		want  string
	}{
		{"opencode", []string{"opencode"}, report("opencode", "--auto", "--session", "ses_a"), `{"cwd":"/reported","argv":["opencode","--auto"]}`},
		{"native home", []string{"opencode-native"}, report("opencode-native", "--standalone"), `{"cwd":"/reported","argv":["opencode-native","--standalone"]}`},
		{"agy without a report", []string{"node", "/me/dotfiles/bin/osc7577/plugins/agy/runtime/agy"}, obj{}, `{"cwd":"/work/foreground","argv":["agy"]}`},
		// A shell gets a shell: the app opens the machine's own when given no program.
		{"shell", []string{"zsh"}, obj{}, `{"cwd":"/work/foreground","argv":[]}`},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			fake, e := herdrTerminal(t, tt.argv, tt.words)
			if got := runWith(e, "new", "--json", "--terminal", "t1"); got != (result{0, tt.want + "\n", ""}) {
				t.Errorf("run = %+v", got)
			}
			if calls := fake.Calls(); len(calls) != 1 {
				t.Errorf("calls = %q, want only hc get", calls)
			}
		})
	}
}

func TestHerdrForkTellsTheForkToWaitAndPrintsItsLaunch(t *testing.T) {
	fake, e := herdrTerminal(t, []string{"/bin/opencode"}, report("opencode", "--auto", "--server", "http://host:1234", "--session", "ses_a"))
	api := []string{opencodePath, "--server", "http://host:1234/", "api", "post"}
	forkCall := slices.Concat(api, []string{"/api/session/ses_a/fork", "--data", "{}"})
	waitCall := slices.Concat(api, []string{"/api/session/ses_fork/prompt", "--data", wait("ses_a", "Herdr terminal t1")})
	fake.On(forkCall, runnertest.Out(`{"data":{"id":"ses_fork","location":{"directory":"/remote/work"}}}`)).
		On(waitCall, runnertest.Out(`{}`))

	got := runWith(e, "fork", "--json", "--terminal", "t1")

	want := "Forked OpenCode session: ses_fork\n" + `{"cwd":"/reported","argv":["opencode","--auto","--server","http://host:1234/","--session","ses_fork"]}` + "\n"
	if got != (result{0, want, ""}) {
		t.Errorf("run = %+v", got)
	}
	if calls := fake.Calls(); !slices.EqualFunc(calls, [][]string{{"hc", "get", "--json", "t1"}, forkCall, waitCall}, slices.Equal) {
		t.Errorf("calls = %q", calls)
	}
}

func TestHerdrFailuresGoToStderr(t *testing.T) {
	t.Run("refusal", func(t *testing.T) {
		fake, e := herdrTerminal(t, []string{"opencode"}, report("opencode", "--standalone", "--session", "ses_a"))
		got := runWith(e, "fork", "--json", "--terminal", "t1")
		if got.code != 1 || got.stdout != "" || !strings.Contains(got.stderr, "--standalone") {
			t.Errorf("run = %+v", got)
		}
		if len(fake.Calls()) != 1 {
			t.Errorf("calls = %q", fake.Calls())
		}
	})
	t.Run("wait message", func(t *testing.T) {
		fake, e := herdrTerminal(t, []string{"opencode"}, report("opencode", "--session", "ses_a"))
		promptFailsAfterFork(t, fake, "Herdr terminal t1")
		want := result{1, "Forked OpenCode session: ses_fork\n", "mux-split-go: prompt refused\n"}
		if got := runWith(e, "fork", "--json", "--terminal", "t1"); got != want {
			t.Errorf("run = %+v", got)
		}
	})
}

func TestTheTerminalsFileDefaultsToTheHomeStateDirectory(t *testing.T) {
	home := t.TempDir()
	file := filepath.Join(home, ".local", "state", "herdr-core", "default", "terminals.json")
	if err := os.MkdirAll(filepath.Dir(file), 0o700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(file, []byte(`{"terminals":{"1":{"address":"t1"}}}`), 0o600); err != nil {
		t.Fatal(err)
	}
	fake := runnertest.New(t).On([]string{"hc", "get", "--json", "t1"}, runnertest.Out(`{"foreground":{"pid":1,"name":"zsh","argv":["zsh"],"cwd":"/work"}}`))
	e := testEnv(fake, map[string]string{"XDG_STATE_HOME": "", "HC_SESSION": ""})
	e.HomeDir = func() (string, error) { return home, nil }
	if got := runWith(e, "new", "--json", "--terminal", "t1"); got != (result{0, `{"cwd":"/work","argv":[]}` + "\n", ""}) {
		t.Errorf("run = %+v", got)
	}
}

// --- The shared fork and the command line ----------------------------------------------

func TestForkFromReturnsARefusalMatchingErrForkRefused(t *testing.T) {
	fake := rexBlock(t, "zsh")
	server, err := rex.ParseServer(endpoint)
	if err != nil {
		t.Fatal(err)
	}
	notified := false
	_, err = forkFrom(context.Background(), rex.Block{Runner: fake, Server: server, ID: "block:anchor"}, rexEnv(fake), func(string) error {
		notified = true
		return nil
	})
	if !errors.Is(err, pane.ErrForkRefused) || notified {
		t.Errorf("forkFrom error = %v, notified %v", err, notified)
	}
}

// failingWriter fails every write, as stdout does when its reader has gone.
type failingWriter struct{}

func (failingWriter) Write([]byte) (int, error) { return 0, errors.New("stdout closed") }

func TestAFailedStdoutWriteFailsTheRun(t *testing.T) {
	t.Run("herdr launch", func(t *testing.T) {
		_, e := herdrTerminal(t, []string{"zsh"}, obj{})
		var stderr bytes.Buffer
		if code := run(context.Background(), []string{"new", "--json", "--terminal", "t1"}, e, failingWriter{}, &stderr); code != 1 || stderr.String() != "mux-split-go: stdout closed\n" {
			t.Errorf("run = %d, stderr %q", code, stderr.String())
		}
	})
	t.Run("rex fork notice", func(t *testing.T) {
		fake := rexBlock(t, "opencode", "opencode", "--session", "ses_a").
			On([]string{opencodePath, "api", "post", "/api/session/ses_a/fork", "--data", "{}"}, runnertest.Out(`{"data":{"id":"ses_fork","location":{"directory":"/work"}}}`))
		var stderr bytes.Buffer
		code := run(context.Background(), []string{"fork", "--json", "--rex-block", "block:anchor"}, rexEnv(fake), failingWriter{}, &stderr)
		// The fork exists, so its ID must still reach the user.
		if code != 1 || !strings.Contains(stderr.String(), "ses_fork") || !strings.Contains(stderr.String(), "stdout closed") {
			t.Errorf("run = %d, stderr %q", code, stderr.String())
		}
		// Neither the wait message nor the split runs once the fork's ID cannot be shown.
		if calls := fake.Calls(); len(calls) != 3 {
			t.Errorf("calls = %q", calls)
		}
	})
}

func TestRunFailsBeforeReadingThePane(t *testing.T) {
	tests := []struct {
		name     string
		args     []string
		opencode string
		server   string
		want     result
	}{
		{"fork without opencode, Rex JSON", []string{"fork", "--json", "--rex-block", "b"}, "", endpoint,
			result{1, `{"error":"opencode is not on PATH"}` + "\n", ""}},
		{"fork without opencode, Rex", []string{"fork", "--rex-block", "b"}, "", endpoint,
			result{1, "", "mux-split-go: opencode is not on PATH\n"}},
		{"fork without opencode, Herdr JSON", []string{"fork", "--json", "--terminal", "t1"}, "", "",
			result{1, "", "mux-split-go: opencode is not on PATH\n"}},
		{"no REX_SERVER", []string{"new", "--json", "--rex-block", "b"}, opencodePath, "",
			result{1, `{"error":"REX_SERVER must be this machine's Rex server as a unix:///<path> socket"}` + "\n", ""}},
		{"remote REX_SERVER", []string{"new", "--rex-block", "b"}, opencodePath, "tcp://10.0.0.1:7000",
			result{1, "", "mux-split-go: REX_SERVER must be this machine's Rex server as a unix:///<path> socket\n"}},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			fake := runnertest.New(t)
			e := testEnv(fake, map[string]string{"REX_SERVER": tt.server})
			e.OpenCode = tt.opencode
			if got := runWith(e, tt.args...); got != tt.want {
				t.Errorf("run = %+v, want %+v", got, tt.want)
			}
		})
	}
}

func TestCommandLineErrorsExit2AndHelpExits0(t *testing.T) {
	tests := []struct {
		args []string
		code int
	}{
		{nil, 2},
		{[]string{"split"}, 2},
		{[]string{"new"}, 2},
		{[]string{"new", "--rex-block", ""}, 2},
		{[]string{"new", "--terminal", ""}, 2},
		{[]string{"new", "--terminal", "t1", "--rex-block", "b"}, 2},
		{[]string{"fork", "--rex-block", "b", "--rex-session", "s"}, 2},
		{[]string{"fork", "--terminal", "t1", "extra"}, 2},
		{[]string{"-h"}, 0},
		{[]string{"--help"}, 0},
		{[]string{"new", "--help"}, 0},
		{[]string{"fork", "-h"}, 0},
	}
	for _, tt := range tests {
		t.Run(strings.Join(tt.args, " "), func(t *testing.T) {
			fake := runnertest.New(t)
			got := runWith(testEnv(fake, map[string]string{"REX_SERVER": endpoint}), tt.args...)
			if got.code != tt.code || got.stdout != "" || got.stderr == "" {
				t.Errorf("run = %+v, want exit %d with only stderr", got, tt.code)
			}
			if len(fake.Calls()) != 0 {
				t.Errorf("calls = %q", fake.Calls())
			}
		})
	}
}

func BenchmarkRexFork(b *testing.B) {
	records := mustJSON(b, obj{"records": []obj{{"owner": obj{"pid": 100, "name": "opencode"}, "command": []string{"opencode", "--auto", "--session", "ses_a"}, "cwd": "/reported"}}})
	process := mustJSON(b, obj{"foreground": obj{"pid": 100, "name": "opencode", "cwd": "/work"}})
	forkCall := []string{opencodePath, "api", "post", "/api/session/ses_a/fork", "--data", "{}"}
	waitCall := []string{opencodePath, "api", "post", "/api/session/ses_fork/prompt", "--data", wait("ses_a", "Rex block block:anchor")}
	split := splitCall("--focus=false", "--keep-open", "--cwd", "/work", "--", "opencode", "--auto", "--session", "ses_fork")
	replies := runnertest.Replies{}.
		Reply(recordsCall, runnertest.Out(records)).Reply(processCall, runnertest.Out(process)).
		Reply(forkCall, runnertest.Out(`{"data":{"id":"ses_fork","location":{"directory":"/work"}}}`)).
		Reply(waitCall, runnertest.Out(`{}`)).
		Reply(split, runnertest.Out(`{"block_ids":["block:new"]}`))
	e := rexEnv(replies)
	for b.Loop() {
		if got := runWith(e, "fork", "--json", "--rex-block", "block:anchor"); got.code != 0 {
			b.Fatal(got)
		}
	}
}
