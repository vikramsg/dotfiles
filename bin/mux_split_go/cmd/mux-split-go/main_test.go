package main

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"net/http/httptest"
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
		Runner:  r,
		HTTP:    &http.Client{},
		Getenv:  func(name string) string { return vars[name] },
		HomeDir: func() (string, error) { return "", errors.New("no home in tests") },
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

// --- OpenCode ----------------------------------------------------------------------------

// call is one request the fake OpenCode received: its path and body.
type call struct{ path, body string }

// openCode is a fake OpenCode server answering each path with its reply, 404 otherwise.
type openCode struct {
	*httptest.Server
	calls []call
}

func newOpenCode(t testing.TB, replies map[string]string) *openCode {
	t.Helper()
	o := &openCode{}
	o.Server = httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		body, _ := io.ReadAll(r.Body)
		o.calls = append(o.calls, call{r.URL.EscapedPath(), string(body)})
		reply, ok := replies[r.URL.EscapedPath()]
		if !ok {
			w.WriteHeader(http.StatusNotFound)
			io.WriteString(w, `{"message":"prompt refused"}`)
			return
		}
		io.WriteString(w, reply)
	}))
	t.Cleanup(o.Close)
	return o
}

// stateHome is an XDG_STATE_HOME whose OpenCode service file names o.
func (o *openCode) stateHome(t testing.TB) string {
	t.Helper()
	home := t.TempDir()
	o.writeService(t, home)
	return home
}

// writeService writes the OpenCode service file naming o into the state directory home.
func (o *openCode) writeService(t testing.TB, home string) {
	t.Helper()
	if err := os.MkdirAll(filepath.Join(home, "opencode"), 0o700); err != nil {
		t.Fatal(err)
	}
	service := mustJSON(t, obj{"url": o.URL, "password": "pw", "pid": 1})
	if err := os.WriteFile(filepath.Join(home, "opencode", "service.json"), []byte(service), 0o600); err != nil {
		t.Fatal(err)
	}
}

func forkCall(path string) call { return call{"/api/session/" + path + "/fork", "{}"} }

func waitCall(session, where string) call {
	data, _ := json.Marshal(struct {
		Text   string `json:"text"`
		Resume bool   `json:"resume"`
	}{"You were forked from OpenCode session " + session + " in " + where + ". Stop and wait for instructions.", true})
	return call{"/api/session/ses_fork/prompt", string(data)}
}

func forkReply(directory string) string {
	return `{"data":{"id":"ses_fork","location":{"directory":"` + directory + `"}}}`
}

// --- Rex ---------------------------------------------------------------------------------

// rexPane is the replies rex/mux_split.lua passes for a block showing command, reported by
// foreground pid 100 named name.
func rexPane(t testing.TB, name string, command ...string) string {
	t.Helper()
	records := []obj{}
	if len(command) > 0 {
		records = append(records, obj{"owner": obj{"pid": 100, "name": name}, "command": command, "cwd": "/reported"})
	}
	return mustJSON(t, obj{
		"program_resume_records": obj{"records": records},
		"process": obj{
			"foreground": obj{"pid": 100, "name": name, "cwd": "/work/foreground"},
			"ancestors":  []obj{{"pid": 90, "name": "zsh"}},
		},
	})
}

// rexEnv runs no command: Rex's replies come from the variable and OpenCode from stateHome.
func rexEnv(t testing.TB, pane, stateHome string) env {
	return testEnv(runnertest.New(t), map[string]string{rexPaneVariable: pane, "XDG_STATE_HOME": stateHome})
}

func TestRexForkForksTheReportedSessionAndPrintsItsLaunch(t *testing.T) {
	tests := []struct {
		program string
		flags   []string
		remote  bool
		session string
		path    string
	}{
		{"opencode", []string{"--auto"}, false, "ses_shown", "ses_shown"},
		{"opencode", []string{"--auto"}, true, "ses_shown", "ses_shown"},
		// A session ID goes into the API path encoded.
		{"opencode-native", nil, false, "ses shown", "ses%20shown"},
	}
	for _, tt := range tests {
		t.Run(tt.program+map[bool]string{true: " remote"}[tt.remote], func(t *testing.T) {
			o := newOpenCode(t, map[string]string{
				"/api/session/" + tt.path + "/fork": forkReply("/work with spaces"),
				"/api/session/ses_fork/prompt":      `{"data":{}}`,
			})
			var connection []string
			if tt.remote {
				connection = []string{"--server", o.URL + "/"}
			}
			pane := rexPane(t, tt.program, slices.Concat([]string{tt.program}, tt.flags, connection, []string{"--session", tt.session})...)
			// The remote case has no service file: it must not need one.
			home := t.TempDir()
			if !tt.remote {
				home = o.stateHome(t)
			}

			got := runWith(rexEnv(t, pane, home), "fork", "--json", "--rex-block", "block:anchor")

			if got.code != 0 || got.stderr != "" {
				t.Fatalf("run = %+v", got)
			}
			// A remote server's session directory may be on another machine.
			cwd := "/work with spaces"
			if tt.remote {
				cwd = "/reported"
			}
			launch := obj{"cwd": cwd, "argv": slices.Concat([]string{tt.program}, tt.flags, connection, []string{"--session", "ses_fork"})}
			if lines := jsonLines(t, got.stdout); !sameJSON(t, lines, obj{"forked": "ses_fork"}, launch) {
				t.Errorf("stdout = %v", lines)
			}
			want := []call{forkCall(tt.path), waitCall(tt.session, "Rex block block:anchor")}
			if !slices.Equal(o.calls, want) {
				t.Errorf("calls = %q\nwant %q", o.calls, want)
			}
		})
	}
}

func TestRexNewPrintsTheLaunch(t *testing.T) {
	tests := []struct {
		name    string
		program string
		command []string
		want    string
	}{
		{"opencode", "opencode", []string{"opencode", "--auto", "-s", "ses_a"}, `{"cwd":"/reported","argv":["opencode","--auto"]}`},
		{"node without the agy script", "node", nil, `{"cwd":"/work/foreground","argv":[]}`},
		{"shell", "zsh", nil, `{"cwd":"/work/foreground","argv":[]}`},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			got := runWith(rexEnv(t, rexPane(t, tt.program, tt.command...), ""), "new", "--json", "--rex-block", "block:anchor")
			if got != (result{0, tt.want + "\n", ""}) {
				t.Errorf("run = %+v", got)
			}
		})
	}
	t.Run("text", func(t *testing.T) {
		got := runWith(rexEnv(t, rexPane(t, "zsh"), ""), "new", "--rex-block", "block:anchor")
		if got != (result{0, "Open a shell in /work/foreground\n", ""}) {
			t.Errorf("run = %+v", got)
		}
	})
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
			o := newOpenCode(t, nil)
			got := runWith(rexEnv(t, rexPane(t, tt.program, tt.command...), o.stateHome(t)), "fork", "--json", "--rex-block", "block:anchor")
			if got.code != 1 || got.stderr != "" || !sameJSON(t, jsonLines(t, got.stdout), obj{"error": tt.refusal}) {
				t.Errorf("run = %+v", got)
			}
			if len(o.calls) != 0 {
				t.Errorf("OpenCode calls = %q", o.calls)
			}
		})
	}
}

func TestRexMalformedReportFailsBothKeysBeforeAnyChange(t *testing.T) {
	for _, verb := range []string{"new", "fork"} {
		t.Run(verb, func(t *testing.T) {
			o := newOpenCode(t, nil)
			pane := rexPane(t, "opencode", "opencode", "-s", "ses_a", "--prompt", "a-secret-value")
			got := runWith(rexEnv(t, pane, o.stateHome(t)), verb, "--rex-block", "block:anchor")
			if got.code != 1 || got.stdout != "" || got.stderr != "mux-split-go: the opencode report has an unsupported argument --prompt\n" {
				t.Errorf("run = %+v", got)
			}
			if len(o.calls) != 0 {
				t.Errorf("OpenCode calls = %q", o.calls)
			}
		})
	}
}

// promptFails is an OpenCode that forks ses_a into ses_fork in /work and refuses the wait message.
func promptFails(t *testing.T) *openCode {
	return newOpenCode(t, map[string]string{"/api/session/ses_a/fork": forkReply("/work")})
}

// TestAForkWhoseWaitMessageFailsStillReportsTheFork checks that the run fails, the fork's
// ID comes first, and no launch follows.
func TestAForkWhoseWaitMessageFailsStillReportsTheFork(t *testing.T) {
	pane := func(t *testing.T, o *openCode) env {
		return rexEnv(t, rexPane(t, "opencode", "opencode", "--session", "ses_a"), o.stateHome(t))
	}
	t.Run("json", func(t *testing.T) {
		got := runWith(pane(t, promptFails(t)), "fork", "--json", "--rex-block", "block:anchor")
		lines := jsonLines(t, got.stdout)
		if got.code != 1 || got.stderr != "" || len(lines) != 2 || lines[0]["forked"] != "ses_fork" || lines[1]["error"] == nil {
			t.Errorf("run = %+v", got)
		}
	})
	t.Run("text", func(t *testing.T) {
		got := runWith(pane(t, promptFails(t)), "fork", "--rex-block", "block:anchor")
		if got.code != 1 || got.stdout != "Forked OpenCode session: ses_fork\n" || got.stderr == "" {
			t.Errorf("run = %+v", got)
		}
	})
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
	o := newOpenCode(t, map[string]string{
		"/api/session/ses_a/fork":      forkReply("/remote/work"),
		"/api/session/ses_fork/prompt": `{}`,
	})
	fake, e := herdrTerminal(t, []string{"/bin/opencode"}, report("opencode", "--auto", "--server", o.URL, "--session", "ses_a"))

	got := runWith(e, "fork", "--json", "--terminal", "t1")

	want := "Forked OpenCode session: ses_fork\n" + `{"cwd":"/reported","argv":["opencode","--auto","--server","` + o.URL + `/","--session","ses_fork"]}` + "\n"
	if got != (result{0, want, ""}) {
		t.Errorf("run = %+v", got)
	}
	if calls := fake.Calls(); len(calls) != 1 {
		t.Errorf("calls = %q, want only hc get", calls)
	}
	if want := []call{forkCall("ses_a"), waitCall("ses_a", "Herdr terminal t1")}; !slices.Equal(o.calls, want) {
		t.Errorf("OpenCode calls = %q\nwant %q", o.calls, want)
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
		o := promptFails(t)
		_, e := herdrTerminal(t, []string{"opencode"}, report("opencode", "--session", "ses_a"))
		o.writeService(t, e.Getenv("XDG_STATE_HOME"))
		got := runWith(e, "fork", "--json", "--terminal", "t1")
		if got.code != 1 || got.stdout != "Forked OpenCode session: ses_fork\n" || got.stderr == "" {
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
	block, err := rex.ParseBlock("block:anchor", []byte(rexPane(t, "zsh")))
	if err != nil {
		t.Fatal(err)
	}
	notified := false
	_, err = forkFrom(context.Background(), block, rexEnv(t, "", ""), func(string) error {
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
		o := promptFails(t)
		e := rexEnv(t, rexPane(t, "opencode", "opencode", "--session", "ses_a"), o.stateHome(t))
		var stderr bytes.Buffer
		code := run(context.Background(), []string{"fork", "--json", "--rex-block", "block:anchor"}, e, failingWriter{}, &stderr)
		// The fork exists, so its ID must still reach the user.
		if code != 1 || !strings.Contains(stderr.String(), "ses_fork") || !strings.Contains(stderr.String(), "stdout closed") {
			t.Errorf("run = %d, stderr %q", code, stderr.String())
		}
		// The wait message is not sent once the fork's ID cannot be shown.
		if want := []call{forkCall("ses_a")}; !slices.Equal(o.calls, want) {
			t.Errorf("OpenCode calls = %q", o.calls)
		}
	})
}

func TestRunFailsBeforeReadingThePane(t *testing.T) {
	tests := []struct {
		name string
		args []string
		pane string
		want result
	}{
		{"no replies, JSON", []string{"new", "--json", "--rex-block", "b"}, "",
			result{1, `{"error":"MUX_SPLIT_REX_PANE is not set; rex/mux_split.lua passes the block's replies in it"}` + "\n", ""}},
		{"no replies", []string{"fork", "--rex-block", "b"}, "",
			result{1, "", "mux-split-go: MUX_SPLIT_REX_PANE is not set; rex/mux_split.lua passes the block's replies in it\n"}},
		{"replies without process", []string{"new", "--rex-block", "b"}, `{"program_resume_records":{"records":[]}}`,
			result{1, "", "mux-split-go: the Rex replies need program_resume_records and process\n"}},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			if got := runWith(rexEnv(t, tt.pane, ""), tt.args...); got != tt.want {
				t.Errorf("run = %+v, want %+v", got, tt.want)
			}
		})
	}
	t.Run("fork without a local service", func(t *testing.T) {
		got := runWith(rexEnv(t, rexPane(t, "opencode", "opencode", "--session", "ses_a"), t.TempDir()), "fork", "--json", "--rex-block", "b")
		if got.code != 1 || len(jsonLines(t, got.stdout)) != 1 || !strings.Contains(got.stdout, "cannot read OpenCode's local service file") {
			t.Errorf("run = %+v", got)
		}
	})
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
			got := runWith(testEnv(fake, map[string]string{rexPaneVariable: rexPane(t, "zsh")}), tt.args...)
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
	o := newOpenCode(b, map[string]string{
		"/api/session/ses_a/fork":      forkReply("/work"),
		"/api/session/ses_fork/prompt": `{}`,
	})
	e := rexEnv(b, rexPane(b, "opencode", "opencode", "--auto", "--session", "ses_a"), o.stateHome(b))
	for b.Loop() {
		if got := runWith(e, "fork", "--json", "--rex-block", "block:anchor"); got.code != 0 {
			b.Fatal(got)
		}
	}
}
