package pane

import (
	"bytes"
	"encoding/json"
	"errors"
	"slices"
	"strings"
	"testing"
)

func reported(argv ...string) *Report { return &Report{Argv: argv, Cwd: "/reported"} }

func process(names ...string) Process {
	return Process{Program: names[0], Names: names, Cwd: "/fg"}
}

func sameLaunch(a, b Launch) bool { return a.Cwd == b.Cwd && slices.Equal(a.Argv, b.Argv) }

func mustState(t *testing.T, p Process, live *Report) State {
	t.Helper()
	state, err := p.State(live)
	if err != nil {
		t.Fatalf("State: %v", err)
	}
	return state
}

func TestNewOpenCodeKeepsTheReportedFlagsButNotTheSession(t *testing.T) {
	tests := []struct {
		argv []string
		new  []string
	}{
		{[]string{"opencode", "--session", "ses_a"}, []string{"opencode"}},
		{[]string{"opencode", "--auto", "-s", "ses_a"}, []string{"opencode", "--auto"}},
		{[]string{"opencode", "--standalone", "--session=ses_a"}, []string{"opencode", "--standalone"}},
		{[]string{"opencode", "--server", "http://host:1234", "--session", "ses_a"}, []string{"opencode", "--server", "http://host:1234/"}},
		{[]string{"opencode", "--no-auto", "--standalone=false", "-s", "ses_a"}, []string{"opencode"}},
		{[]string{"opencode", "--auto=OFF", "--standalone=0", "-s", "ses_a"}, []string{"opencode"}},
		{[]string{"/me/bin/opencode", "--session=ses_a"}, []string{"opencode"}},
		{[]string{"opencode-native", "--session", "ses_a"}, []string{"opencode-native"}},
		// A session ID only starts with `ses`: `--session` creates one by any such name.
		{[]string{"opencode-native", "--session", "ses b"}, []string{"opencode-native"}},
		{[]string{"opencode-native", "--session", "ses_a", "--standalone"}, []string{"opencode-native", "--standalone"}},
	}
	for _, tt := range tests {
		t.Run(strings.Join(tt.argv, " "), func(t *testing.T) {
			state := mustState(t, process("opencode"), reported(tt.argv...))
			if _, ok := state.(OpenCodeSession); !ok {
				t.Fatalf("state = %T, want OpenCodeSession", state)
			}
			if got, want := state.New(), (Launch{Cwd: "/reported", Argv: tt.new}); !sameLaunch(got, want) {
				t.Errorf("New() = %v, want %v", got, want)
			}
		})
	}
}

func TestOpenCodeForkOpensWithTheReportedFlagsOnThisMachine(t *testing.T) {
	tests := []struct {
		program string
		flags   []string
		server  string
	}{
		{"opencode", []string{"--auto"}, ""},
		{"opencode", []string{"--auto"}, "http://host:1234/"},
		// opencode-native reports neither --auto nor a --server.
		{"opencode-native", nil, ""},
	}
	for _, tt := range tests {
		t.Run(tt.program+tt.server, func(t *testing.T) {
			var connection []string
			if tt.server != "" {
				connection = []string{"--server", tt.server}
			}
			argv := slices.Concat([]string{tt.program}, tt.flags, connection, []string{"--session", "ses_a"})
			source, err := mustState(t, process(tt.program), reported(argv...)).Forkable()
			if err != nil {
				t.Fatalf("Forkable: %v", err)
			}
			if source.SessionID != "ses_a" {
				t.Errorf("SessionID = %q", source.SessionID)
			}
			gotServer := ""
			if source.Server() != nil {
				gotServer = source.Server().String()
			}
			if gotServer != tt.server {
				t.Errorf("Server() = %q, want %q", gotServer, tt.server)
			}
			// A remote server's fork directory may be on that server's machine.
			cwd := "/fork"
			if tt.server != "" {
				cwd = "/reported"
			}
			want := Launch{Cwd: cwd, Argv: slices.Concat([]string{tt.program}, tt.flags, connection, []string{"--session", "ses_fork"})}
			if got := source.Launch(Fork{ID: "ses_fork", Directory: "/fork"}); !sameLaunch(got, want) {
				t.Errorf("Launch = %v, want %v", got, want)
			}
		})
	}
}

func TestStandaloneOpenCodeCannotBeForked(t *testing.T) {
	for _, program := range []string{"opencode", "opencode-native"} {
		t.Run(program, func(t *testing.T) {
			_, err := mustState(t, process(program), reported(program, "--standalone", "--session", "ses_a")).Forkable()
			if !errors.Is(err, ErrForkRefused) || !strings.Contains(err.Error(), "standalone") {
				t.Errorf("Forkable error = %v, want a standalone refusal", err)
			}
		})
	}
}

func TestSessionLessOpenCodeReportOpensTheAppWithItsFlagsAndCannotFork(t *testing.T) {
	tests := []struct{ argv, new []string }{
		{[]string{"opencode-native"}, []string{"opencode-native"}},
		{[]string{"opencode-native", "--standalone"}, []string{"opencode-native", "--standalone"}},
		{[]string{"opencode", "--auto"}, []string{"opencode", "--auto"}},
	}
	for _, tt := range tests {
		t.Run(strings.Join(tt.argv, " "), func(t *testing.T) {
			state := mustState(t, process(tt.argv[0]), reported(tt.argv...))
			// The reported directory, not the foreground's.
			if got, want := state.New(), (Launch{Cwd: "/reported", Argv: tt.new}); !sameLaunch(got, want) {
				t.Errorf("New() = %v, want %v", got, want)
			}
			if _, err := state.Forkable(); !errors.Is(err, ErrForkRefused) || !strings.Contains(err.Error(), "no active session") {
				t.Errorf("Forkable error = %v", err)
			}
		})
	}
}

func TestNewAgyKeepsEveryPersistentFlagAsSpelledButNotTheConversation(t *testing.T) {
	flags := []string{
		"-model", "m", "--effort=high", "--mode", "plan", "-agent=a", "--add-dir", "/x",
		"--project", "p", "-sandbox", "--dangerously-skip-permissions", "--remote-agent",
		"-remote-control",
	}
	argv := slices.Concat([]string{"agy"}, flags[:5], []string{"--conversation", "c1"}, flags[5:])
	state := mustState(t, process("agy"), reported(argv...))
	session := state.(AgySession)
	if session.ConversationID != "c1" {
		t.Errorf("ConversationID = %q", session.ConversationID)
	}
	if got, want := state.New(), (Launch{Cwd: "/reported", Argv: append([]string{"agy"}, flags...)}); !sameLaunch(got, want) {
		t.Errorf("New() = %v, want %v", got, want)
	}
	if _, err := state.Forkable(); !errors.Is(err, ErrForkRefused) || err.Error() != "agy does not support forking conversations" {
		t.Errorf("Forkable error = %v", err)
	}
}

func TestMalformedAppReportIsAnErrorThatQuotesNoValue(t *testing.T) {
	tests := [][]string{
		{"opencode", "-s"},
		{"opencode", "--session", "--auto"},
		{"opencode", "-s", "../ses_wrong"},
		{"opencode", "-s", "ses_a", "--session", "ses_b"},
		{"opencode", "-s", "ses_a", "--server"},
		{"opencode", "-s", "ses_a", "--server", "file:///not-a-server"},
		{"opencode", "-s", "ses_a", "--server", "http://user:secret-value@[bad"},
		{"opencode", "-s", "ses_a", "--standalone", "--server", "http://one"},
		{"opencode", "-s", "ses_a", "--prompt", "secret-value"},
		{"opencode", "-s", "ses_a", "--prompt=secret-value"},
		{"opencode", "-s", "ses_a", "secret-value"},
		{"opencode", "--no-auto=secret-value", "-s", "ses_a"},
		{"opencode-native", "--prompt", "secret-value"},
		{"opencode-native", "-s"},
		{"opencode-native", "-s", "ses_a", "--session", "ses_b"},
		{"opencode-native", "--server", "http://one", "--server", "http://two"},
		{"opencode-native", "--standalone", "--server", "http://one"},
		{"agy"},
		{"agy", "--model", "m"},
		{"agy", "--conversation"},
		{"agy", "--conversation="},
		{"agy", "--conversation", "c1", "--conversation", "c2"},
		{"agy", "--conversation", "c1", "--model"},
		{"agy", "--conversation", "c1", "--settings", "/tmp/s.json"},
		{"agy", "--conversation", "c1", "---model", "m"},
		{"agy", "--conversation", "c1", "secret-value"},
		{"agy", "--conversation", "c1", "--print=secret-value"},
	}
	for _, argv := range tests {
		t.Run(strings.Join(argv, " "), func(t *testing.T) {
			_, err := process("zsh").State(reported(argv...))
			if err == nil || errors.Is(err, ErrForkRefused) {
				t.Fatalf("error = %v, want a malformed-report error", err)
			}
			if strings.Contains(err.Error(), "secret-value") {
				t.Errorf("error %q quotes a value", err)
			}
		})
	}
}

func TestTheForegroundNamesItsApp(t *testing.T) {
	tests := []struct {
		name   string
		p      Process
		app    App
		hasApp bool
	}{
		{"opencode.exe", process("opencode.exe", "opencode"), OpenCode, true},
		{"bun", process("bun", "opencode"), OpenCode, true},
		{"native", process("opencode-native"), OpenCodeNative, true},
		{"antigravity", process("antigravity", "agy"), Agy, true},
		// herdr-core reports the agy wrapper, which leads agy's job.
		{"wrapper", Process{Program: "node", Names: []string{"node"}, Script: "/me/dotfiles/bin/osc7577/plugins/agy/bin/../runtime/agy"}, Agy, true},
		{"other runtime/agy", Process{Program: "node", Names: []string{"node"}, Script: "/me/project/runtime/agy"}, "", false},
		{"zsh", process("zsh", "-zsh"), "", false},
		{"nvim", process("nvim", "agy.md"), "", false},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			app, ok := appOfProcess(tt.p)
			if app != tt.app || ok != tt.hasApp {
				t.Errorf("appOfProcess = %q, %v; want %q, %v", app, ok, tt.app, tt.hasApp)
			}
		})
	}
}

func TestWithoutALiveReportTheForegroundDecides(t *testing.T) {
	tests := []struct {
		name    string
		p       Process
		launch  Launch
		refusal string
	}{
		{"opencode", process("opencode"), Launch{Cwd: "/fg", Argv: []string{"opencode"}}, "opencode has no active session to fork"},
		{"agy", process("antigravity", "agy"), Launch{Cwd: "/fg", Argv: []string{"agy"}}, "agy has no active session to fork"},
		{"shell", process("zsh"), Launch{Cwd: "/fg"}, "zsh is not opencode or agy; there is no session to fork"},
		{"unknown directory", Process{Program: "zsh", Names: []string{"zsh"}}, Launch{}, "zsh is not opencode or agy; there is no session to fork"},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			state := mustState(t, tt.p, nil)
			if got := state.New(); !sameLaunch(got, tt.launch) {
				t.Errorf("New() = %v, want %v", got, tt.launch)
			}
			if _, err := state.Forkable(); !errors.Is(err, ErrForkRefused) || err.Error() != tt.refusal {
				t.Errorf("Forkable error = %v, want %q", err, tt.refusal)
			}
		})
	}
}

func TestLiveReportFromAProgramWithoutADriverIsAnotherProgram(t *testing.T) {
	state := mustState(t, process("zed"), reported("zed", "--project", "p"))
	if state != (NoApp{Program: "zed", Cwd: "/fg"}) {
		t.Errorf("state = %#v", state)
	}
	if _, err := state.Forkable(); !errors.Is(err, ErrForkRefused) || !strings.Contains(err.Error(), "zed is not opencode or agy") {
		t.Errorf("Forkable error = %v", err)
	}
}

func TestLiveReportNamesTheAppEvenWhenAnotherProgramIsInFront(t *testing.T) {
	// OpenCode opened an editor: the editor is in the foreground, OpenCode owns the job.
	state := mustState(t, process("nvim"), reported("opencode", "--session", "ses_a"))
	if got, want := state.New(), (Launch{Cwd: "/reported", Argv: []string{"opencode"}}); !sameLaunch(got, want) {
		t.Errorf("New() = %v, want %v", got, want)
	}
}

func TestLaunchJSONAndText(t *testing.T) {
	tests := []struct {
		launch Launch
		json   string
		text   string
	}{
		{Launch{}, `{"cwd":null,"argv":[]}`, "Open a shell in the default directory"},
		{Launch{Cwd: "/w x", Argv: []string{"opencode", "--session", "ses it's"}}, `{"cwd":"/w x","argv":["opencode","--session","ses it's"]}`, `Open opencode --session 'ses it'"'"'s' in /w x`},
		{Launch{Argv: []string{"agy", ""}}, `{"cwd":null,"argv":["agy",""]}`, "Open agy '' in the default directory"},
		// Written as Python writes them, not as \u0026, \u003c and \u003e.
		{Launch{Cwd: "/a&b<c>", Argv: []string{"opencode", "--server", "http://h/?a=1&b=<2>"}},
			`{"cwd":"/a&b<c>","argv":["opencode","--server","http://h/?a=1&b=<2>"]}`,
			`Open opencode --server 'http://h/?a=1&b=<2>' in /a&b<c>`},
	}
	for _, tt := range tests {
		got, err := tt.launch.MarshalJSON()
		if err != nil || string(got) != tt.json {
			t.Errorf("MarshalJSON(%v) = %s, %v; want %s", tt.launch, got, err, tt.json)
		}
		// As the CLI writes it: an encoder without HTML escaping keeps the bytes.
		var line bytes.Buffer
		encoder := json.NewEncoder(&line)
		encoder.SetEscapeHTML(false)
		if err := encoder.Encode(tt.launch); err != nil || line.String() != tt.json+"\n" {
			t.Errorf("Encode(%v) = %s, %v; want %s", tt.launch, line.String(), err, tt.json)
		}
		if tt.launch.String() != tt.text {
			t.Errorf("String() = %q, want %q", tt.launch.String(), tt.text)
		}
	}
}

func BenchmarkStateOpenCodeReport(b *testing.B) {
	p := process("opencode.exe", "opencode")
	live := reported("opencode", "--auto", "--server", "http://host:1234", "--session", "ses_a")
	for b.Loop() {
		if _, err := p.State(live); err != nil {
			b.Fatal(err)
		}
	}
}

func BenchmarkStateAgyReport(b *testing.B) {
	p := Process{Program: "node", Names: []string{"node"}, Script: "/me/dotfiles/bin/osc7577/plugins/agy/runtime/agy"}
	live := reported("agy", "-model", "m", "--effort=high", "--add-dir", "/x", "-sandbox", "--conversation", "c1")
	for b.Loop() {
		if _, err := p.State(live); err != nil {
			b.Fatal(err)
		}
	}
}
