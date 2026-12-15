package pane

import (
	"fmt"
	"strings"
)

// OpenCodeTui is what an opencode-native report says besides its session: whether it runs
// --standalone and the directory it runs in. opencode-native reports
// `opencode-native [--session <id>] [--standalone]`, without --session on its Home, and
// reports nothing under --server.
type OpenCodeTui struct {
	Standalone bool
	Cwd        string
}

// New is a new TUI with the same --standalone, in the reported directory.
func (t OpenCodeTui) New() Launch {
	argv := []string{string(OpenCodeNative)}
	if t.Standalone {
		argv = append(argv, "--standalone")
	}
	return Launch{Cwd: t.Cwd, Argv: argv}
}

// OpenCodeSession is the session an opencode-native report shows, and the TUI that shows it.
type OpenCodeSession struct {
	TUI OpenCodeTui
	// ID starts with "ses", as only OpenCode's session IDs do; --session can create one
	// by any other name.
	ID string
}

func (s OpenCodeSession) New() Launch { return s.TUI.New() }

func (s OpenCodeSession) Forkable() (Forkable, error) {
	if s.TUI.Standalone {
		return Forkable{}, refusal("this OpenCode runs --standalone; its private server cannot be reached to fork the session")
	}
	return Forkable{SessionID: s.ID}, nil
}

func (OpenCodeSession) state() {}

// Forkable is an OpenCode session on the shared local service.
type Forkable struct {
	SessionID string
}

// Launch is opencode-native on the fork, in the fork's directory.
func (f Forkable) Launch(fork Fork) Launch {
	return Launch{Cwd: fork.Directory, Argv: []string{string(OpenCodeNative), "--session", fork.ID}}
}

// parseOpenCodeNativeReport is the reported session, or opencode-native without one when
// the report names none. Errors name flags, never a value, since a value may be a prompt
// or secret.
func parseOpenCodeNativeReport(r Report) (State, error) {
	var session string
	var standalone bool
	words := r.Argv[1:]
	for i := 0; i < len(words); i++ {
		switch word := words[i]; {
		case word == "--session":
			if i+1 >= len(words) || words[i+1] == "" || strings.HasPrefix(words[i+1], "-") {
				return nil, fmt.Errorf("the %s report has no value for --session", OpenCodeNative)
			}
			if session != "" {
				return nil, fmt.Errorf("the %s report has more than one session", OpenCodeNative)
			}
			i++
			session = words[i]
		case word == "--standalone":
			standalone = true
		case !strings.HasPrefix(word, "-"):
			return nil, fmt.Errorf("the %s report has an argument that is not a flag", OpenCodeNative)
		default:
			flag, _, _ := strings.Cut(word, "=")
			return nil, fmt.Errorf("the %s report has an unsupported argument %s", OpenCodeNative, flag)
		}
	}
	tui := OpenCodeTui{Standalone: standalone, Cwd: r.Cwd}
	if session == "" {
		return AppWithoutSession{App: OpenCodeNative, Launch: tui.New()}, nil
	}
	if !strings.HasPrefix(session, "ses") {
		return nil, fmt.Errorf("the %s report's session is not an OpenCode session ID", OpenCodeNative)
	}
	return OpenCodeSession{TUI: tui, ID: session}, nil
}
