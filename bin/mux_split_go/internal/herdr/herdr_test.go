package herdr

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path"
	"path/filepath"
	"slices"
	"strings"
	"testing"

	"mux_split_go/internal/pane"
	"mux_split_go/internal/runner/runnertest"
)

type obj = map[string]any

// word is a resume word for a report by pid; a string argv is an opencode-native session.
func word(pid int, argv any, offset int, ancestors ...int) obj {
	if session, ok := argv.(string); ok {
		argv = []string{"opencode-native", "--session", session}
	}
	identities := []obj{}
	for _, a := range ancestors {
		identities = append(identities, obj{"pid": a, "start": a * 10})
	}
	return obj{"time": 1, "offset": offset, "record": obj{
		"owner":        obj{"pid": pid, "start": pid * 10},
		"ancestors":    identities,
		"argv":         argv,
		"reported_cwd": "/reported",
		"owner_cwd":    "/work",
		"gone_since":   nil,
	}}
}

func cleared(offset int) obj { return obj{"time": 1, "offset": offset, "record": nil} }

// The osc7577 agy wrapper leads its job, so herdr-core reports it as the foreground.
var agyWrapper = []string{"node", "/me/dotfiles/bin/osc7577/plugins/agy/bin/../runtime/agy"}

func writeJSON(t testing.TB, file string, v any) {
	t.Helper()
	data, err := json.Marshal(v)
	if err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(file, data, 0o600); err != nil {
		t.Fatal(err)
	}
}

// terminalT1 is Herdr terminal t1, saved as terminal and with a foreground pid running
// argv, beside a terminal t9.
func terminalT1(t testing.TB, terminal obj, pid int, argv []string) (Terminal, *runnertest.Fake) {
	t.Helper()
	file := filepath.Join(t.TempDir(), "terminals.json")
	writeJSON(t, file, obj{"terminals": obj{"9": obj{"address": "t9", "resume": obj{"words": obj{}}}, "1": terminal}})
	live := obj{"foreground": obj{"pid": pid, "name": path.Base(argv[0]), "argv": argv, "cwd": "/work/foreground"}}
	data, _ := json.Marshal(live)
	fake := runnertest.New(t).On([]string{"hc", "get", "--json", "t1"}, runnertest.Out(string(data)))
	return Terminal{Runner: fake, ID: "t1", TerminalsFile: file}, fake
}

func resume(root int, words obj) obj {
	r := obj{"words": words}
	if root != 0 {
		r["root"] = obj{"pid": root, "start": root * 10}
	}
	return obj{"address": "t1", "resume": r}
}

func stateOf(t *testing.T, terminal Terminal) pane.State {
	t.Helper()
	state, err := terminal.State(context.Background())
	if err != nil {
		t.Fatalf("State: %v", err)
	}
	return state
}

func sessionOf(t *testing.T, state pane.State) string {
	t.Helper()
	session, ok := state.(pane.OpenCodeSession)
	if !ok {
		t.Fatalf("state = %T, want OpenCodeSession", state)
	}
	return session.ID
}

func sameLaunch(a, b pane.Launch) bool { return a.Cwd == b.Cwd && slices.Equal(a.Argv, b.Argv) }

func TestTheReportedSessionIsShown(t *testing.T) {
	tests := []struct {
		name     string
		terminal obj
		pid      int
		argv     []string
		session  string
	}{
		// Started on ses_a and switched to ses_b in the TUI: the report wins.
		{"latest report over the launch command", resume(0, obj{"100": word(100, "ses_b", 20)}), 100, []string{"/bin/opencode-native", "--session", "ses_a"}, "ses_b"},
		// OpenCode 200 runs in a shell inside OpenCode 100, and reported later.
		{"an inner OpenCode does not take the outer's place",
			resume(0, obj{"100": word(100, "ses_outer", 10), "200": word(200, "ses_inner", 30, 150, 100)}),
			100, []string{"/bin/opencode-native"}, "ses_outer"},
		{"the latest of two outermost reports",
			resume(0, obj{"100": word(100, "ses_old", 10), "a": word(150, "ses_new", 40)}),
			150, []string{"/bin/opencode-native"}, "ses_new"},
		// `zsh -lc 'opencode-native; :'`: the wrapper 150 leads the foreground job, under shell 90.
		{"run under a wrapper", resume(90, obj{"100": word(100, "ses_a", 10, 150, 90)}), 150, []string{"zsh", "-lc", "opencode-native; :"}, "ses_a"},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			terminal, _ := terminalT1(t, tt.terminal, tt.pid, tt.argv)
			if got := sessionOf(t, stateOf(t, terminal)); got != tt.session {
				t.Errorf("session = %q, want %q", got, tt.session)
			}
		})
	}
}

func TestAgyReportedByItsWrapperShowsItsConversation(t *testing.T) {
	argv := []string{"agy", "--model", "m", "-sandbox", "--conversation", "c1"}
	terminal, _ := terminalT1(t, resume(100, obj{"100": word(100, argv, 10)}), 100, agyWrapper)
	state := stateOf(t, terminal)
	if got, want := state.New(), (pane.Launch{Cwd: "/reported", Argv: []string{"agy", "--model", "m", "-sandbox"}}); !sameLaunch(got, want) {
		t.Errorf("New() = %v, want %v", got, want)
	}
	if _, err := state.Forkable(); !errors.Is(err, pane.ErrForkRefused) {
		t.Errorf("Forkable error = %v", err)
	}
}

func TestWithoutALiveAppReportNewOpensTheAppOrAShellAndForkRefuses(t *testing.T) {
	tests := []struct {
		name     string
		terminal obj
		pid      int
		argv     []string
		launch   []string
		refusal  string
	}{
		// OpenCode crashed, so its report stayed; the terminal's shell runs again.
		{"crashed", resume(90, obj{"100": word(100, "ses_old", 10, 90)}), 90, []string{"zsh", "-l"}, nil, "zsh is not opencode-native or agy"},
		// OpenCode quit and cleared its report; the shell runs.
		{"cleared", resume(90, obj{"100": cleared(10)}), 90, []string{"zsh", "-l"}, nil, "zsh is not opencode-native or agy"},
		{"another OpenCode", resume(90, obj{"100": word(100, "ses_old", 10)}), 300, []string{"/bin/opencode-native"}, []string{"opencode-native"}, "opencode-native has no active session"},
		// agy on its home screen: the wrapper cleared its report.
		{"agy home", resume(90, obj{"100": cleared(10)}), 100, agyWrapper, []string{"agy"}, "agy has no active session"},
		{"driverless program", resume(90, obj{"100": word(100, []string{"zed", "--project", "p"}, 10)}), 100, []string{"zed"}, nil, "zed is not opencode-native or agy"},
		{"no reports", resume(90, obj{}), 100, []string{"nvim", "notes.md"}, nil, "nvim is not opencode-native or agy"},
		// Without reports, the launch command's session does not count.
		{"no resume, opencode-native", obj{"address": "t1"}, 100, []string{"/home/me/.local/bin/opencode-native", "--session", "ses_a"}, []string{"opencode-native"}, "opencode-native has no active session"},
		{"no resume, agy", obj{"address": "t1"}, 100, agyWrapper, []string{"agy"}, "agy has no active session"},
		{"no resume, ssh", obj{"address": "t1"}, 100, []string{"ssh", "-s", "subsystem"}, nil, "ssh is not opencode-native or agy"},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			terminal, fake := terminalT1(t, tt.terminal, tt.pid, tt.argv)
			state := stateOf(t, terminal)
			if got, want := state.New(), (pane.Launch{Cwd: "/work/foreground", Argv: tt.launch}); !sameLaunch(got, want) {
				t.Errorf("New() = %v, want %v", got, want)
			}
			if _, err := state.Forkable(); !errors.Is(err, pane.ErrForkRefused) || !strings.Contains(err.Error(), tt.refusal) {
				t.Errorf("Forkable error = %v, want %q", err, tt.refusal)
			}
			if calls := fake.Calls(); len(calls) != 1 {
				t.Errorf("calls = %q, want only hc get", calls)
			}
		})
	}
}

func TestStateFails(t *testing.T) {
	tests := []struct {
		name     string
		terminal obj
		argv     []string
		want     string
	}{
		{"malformed opencode-native", resume(0, obj{"100": word(100, []string{"opencode-native", "--session"}, 10)}), []string{"opencode-native"}, "no value for --session"},
		{"unsupported flag", resume(0, obj{"100": word(100, []string{"opencode-native", "--session", "ses_a", "--bogus"}, 10)}), []string{"opencode-native"}, "unsupported argument --bogus"},
		{"agy without a conversation", resume(0, obj{"100": word(100, []string{"agy", "--model", "m"}, 10)}), agyWrapper, "names no conversation"},
		{"repeated conversation", resume(0, obj{"100": word(100, []string{"agy", "--conversation", "c1", "--conversation", "c2"}, 10)}), agyWrapper, "more than one conversation"},
		{"missing terminal", obj{"address": "t2"}, []string{"zsh"}, "herdr-core has no terminal t1"},
		{"report without argv", resume(0, obj{"100": obj{"offset": 1, "record": obj{"owner": obj{"pid": 1, "start": 1}, "ancestors": []obj{}, "reported_cwd": "/"}}}), []string{"zsh"}, "without owner, ancestors, argv or reported_cwd"},
		{"identity without start", resume(0, obj{"100": obj{"offset": 1, "record": obj{"owner": obj{"pid": 1}, "ancestors": []obj{}, "argv": []string{}, "reported_cwd": "/"}}}), []string{"zsh"}, "without pid or start"},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			terminal, _ := terminalT1(t, tt.terminal, 100, tt.argv)
			_, err := terminal.State(context.Background())
			if err == nil || !strings.Contains(err.Error(), tt.want) {
				t.Errorf("error = %v, want %q", err, tt.want)
			}
		})
	}
}

func TestStateFailsWhenNothingRuns(t *testing.T) {
	fake := runnertest.New(t).On([]string{"hc", "get", "--json", "t1"}, runnertest.Out(`{"foreground":null}`))
	terminal := Terminal{Runner: fake, ID: "t1", TerminalsFile: "/nonexistent"}
	if _, err := terminal.State(context.Background()); err == nil || err.Error() != "nothing runs in Herdr terminal t1" {
		t.Errorf("error = %v", err)
	}
}

func TestTerminalsFile(t *testing.T) {
	if got := TerminalsFile("/state", "s1"); got != "/state/herdr-core/s1/terminals.json" {
		t.Errorf("TerminalsFile = %q", got)
	}
}

func BenchmarkReported(b *testing.B) {
	words := obj{}
	for i := range 200 {
		words[fmt.Sprint(i)] = word(1000+i, fmt.Sprintf("ses_%d", i), i, 1000+i-1)
	}
	words["outer"] = word(999, "ses_outer", 1)
	data, _ := json.Marshal(obj{"words": words})
	var r terminalResume
	if err := json.Unmarshal(data, &r); err != nil {
		b.Fatal(err)
	}
	for b.Loop() {
		if r.reported() == nil {
			b.Fatal("no report")
		}
	}
}
