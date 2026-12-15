package pane

import (
	"errors"
	"fmt"
	"net/url"
	"slices"
	"strings"
)

// Server is the OpenCode server a TUI uses: SharedServer, StandaloneServer or RemoteServer.
type Server interface {
	flags() []string
}

// SharedServer is OpenCode's shared local service, which `opencode api` reaches by default.
type SharedServer struct{}

// StandaloneServer is a private server only its own TUI can reach, so its sessions
// cannot be forked.
type StandaloneServer struct{}

// RemoteServer is a server reached with --server.
type RemoteServer struct{ URL *url.URL }

func (SharedServer) flags() []string     { return nil }
func (StandaloneServer) flags() []string { return []string{"--standalone"} }
func (s RemoteServer) flags() []string   { return []string{"--server", s.URL.String()} }

// OpenCodeTui is what an OpenCode report says besides its session: the program, its
// persistent flags and the directory it runs in. opencode reports `opencode [--auto]
// [--standalone | --server <url>] --session <id>` only while it runs the osc7577 OpenCode
// plugin, which this repository no longer installs. opencode-native reports for itself
// `opencode-native [--session <id>] [--standalone]`, without --session on its Home, and
// reports nothing under --server. Either shape is read with the same rules.
type OpenCodeTui struct {
	App    App
	Auto   bool
	Server Server
	Cwd    string
}

// New is a new TUI with the same persistent flags, in the reported directory.
func (t OpenCodeTui) New() Launch {
	argv := []string{string(t.App)}
	if t.Auto {
		argv = append(argv, "--auto")
	}
	return Launch{Cwd: t.Cwd, Argv: append(argv, t.Server.flags()...)}
}

// OpenCodeSession is the session an OpenCode report shows, and the TUI that shows it.
type OpenCodeSession struct {
	TUI OpenCodeTui
	// ID starts with "ses", as only OpenCode's session IDs do; --session can create one
	// by any other name.
	ID string
}

func (s OpenCodeSession) New() Launch { return s.TUI.New() }

func (s OpenCodeSession) Forkable() (Forkable, error) {
	source := Forkable{App: s.TUI.App, SessionID: s.ID, Auto: s.TUI.Auto}
	switch server := s.TUI.Server.(type) {
	case StandaloneServer:
		return Forkable{}, refusal("this OpenCode runs --standalone; its private server cannot be reached to fork the session")
	case RemoteServer:
		source.Remote = &RemoteOrigin{URL: server.URL, Cwd: s.TUI.Cwd}
		return source, nil
	case SharedServer:
		return source, nil
	}
	panic(fmt.Sprintf("unknown server %T", s.TUI.Server))
}

func (OpenCodeSession) state() {}

// RemoteOrigin is an OpenCode server reached with --server, and the directory on this
// machine the reported TUI runs in. The server's session directories may be on another
// machine, so a fork opens in this directory, where the report says the TUI runs.
type RemoteOrigin struct {
	URL *url.URL
	Cwd string
}

// Forkable is an OpenCode session on a server `opencode api` can reach: the shared local
// service (Remote nil), or a remote one. opencode-native uses the same servers.
type Forkable struct {
	App       App
	SessionID string
	Auto      bool
	Remote    *RemoteOrigin
}

// Server is the remote server to fork on, or nil for the shared local service.
func (f Forkable) Server() *url.URL {
	if f.Remote == nil {
		return nil
	}
	return f.Remote.URL
}

// Launch is the fork in the source's program with its persistent flags: in the fork's
// directory on the shared service, in the reported directory on a remote one.
func (f Forkable) Launch(fork Fork) Launch {
	argv := []string{string(f.App)}
	if f.Auto {
		argv = append(argv, "--auto")
	}
	cwd := fork.Directory
	if f.Remote != nil {
		argv = append(argv, "--server", f.Remote.URL.String())
		cwd = f.Remote.Cwd
	}
	return Launch{Cwd: cwd, Argv: append(argv, "--session", fork.ID)}
}

// parseOpenCodeReport is the reported session, or the app without one when the report
// names none. Errors name flags, never a value, since a value may be a prompt or secret.
func parseOpenCodeReport(app App, r Report) (State, error) {
	var session, server string
	var standalone, auto bool
	words := r.Argv[1:]
	for i := 0; i < len(words); i++ {
		word := words[i]
		flag, value, equals := strings.Cut(word, "=")
		switch {
		case flag == "--session" || flag == "-s" || flag == "--server":
			argument := value
			if !equals {
				argument = ""
				if i+1 < len(words) {
					i++
					argument = words[i]
				}
			}
			if argument == "" || strings.HasPrefix(argument, "-") {
				return nil, fmt.Errorf("the %s report has no value for %s", app, flag)
			}
			if flag == "--server" {
				if server != "" {
					return nil, fmt.Errorf("the %s report has more than one --server", app)
				}
				server = argument
			} else {
				if session != "" {
					return nil, fmt.Errorf("the %s report has more than one session", app)
				}
				session = argument
			}
		case flag == "--auto" || flag == "--standalone":
			on := !equals || !slices.Contains([]string{"false", "0", "no", "off"}, strings.ToLower(value))
			if flag == "--auto" {
				auto = on
			} else {
				standalone = on
			}
		case (flag == "--no-auto" || flag == "--no-standalone") && !equals:
		case !strings.HasPrefix(word, "-"):
			return nil, fmt.Errorf("the %s report has an argument that is not a flag", app)
		default:
			return nil, fmt.Errorf("the %s report has an unsupported argument %s", app, flag)
		}
	}
	if standalone && server != "" {
		return nil, fmt.Errorf("the %s report has both --standalone and --server", app)
	}
	tui := OpenCodeTui{App: app, Auto: auto, Server: SharedServer{}, Cwd: r.Cwd}
	switch {
	case server != "":
		u, err := parseServerURL(server)
		if err != nil {
			return nil, fmt.Errorf("the %s report's --server %w", app, err)
		}
		tui.Server = RemoteServer{URL: u}
	case standalone:
		tui.Server = StandaloneServer{}
	}
	if session == "" {
		return AppWithoutSession{App: app, Launch: tui.New()}, nil
	}
	if !strings.HasPrefix(session, "ses") {
		return nil, fmt.Errorf("the %s report's session is not an OpenCode session ID", app)
	}
	return OpenCodeSession{TUI: tui, ID: session}, nil
}

// parseServerURL is an http or https URL with a host; an empty path becomes "/", as
// OpenCode's reporter and pydantic's AnyHttpUrl write it. The error never quotes the URL,
// which may hold a password.
func parseServerURL(raw string) (*url.URL, error) {
	u, err := url.Parse(raw)
	if err != nil {
		return nil, errors.New("is not a URL")
	}
	if (u.Scheme != "http" && u.Scheme != "https") || u.Host == "" {
		return nil, errors.New("is not an http or https URL with a host")
	}
	if u.Path == "" {
		u.Path = "/"
	}
	return u, nil
}
