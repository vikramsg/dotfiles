// Package pane decides what a pane shows, from its foreground process and the OSC 7577
// report its foreground job owns, and what each key opens or forks from it.
//
// A pane is in one of three states, each of which answers both keys itself:
//
//   - ActiveSession: a live report from the pane's foreground names an App session.
//   - AppWithoutSession: an App runs in the foreground and no live report names its
//     session, such as OpenCode Mini, which reports nothing, or opencode-native's Home,
//     whose report names no session.
//   - NoApp: a shell or any other program, including one that reports OSC 7577 for itself.
//
// Rex and Herdr decide which report is live; this package only reads what a live report
// and the foreground process say. Nothing here runs a command.
package pane

import (
	"errors"
	"fmt"
	"path"
	"slices"
	"strings"
)

// ErrForkRefused matches every error saying the pane shows nothing that can be forked.
// Such an error is returned before anything is changed.
var ErrForkRefused = errors.New("the pane shows nothing that can be forked")

// refusal is a fork refusal whose message is the reason alone.
type refusal string

func (r refusal) Error() string { return string(r) }

func (refusal) Is(target error) bool { return target == ErrForkRefused }

// App is a CLI with a driver. Another CLI needs a constant here, its recognition in runs,
// and a parser for its report in reportedState.
type App string

const (
	OpenCode       App = "opencode"
	OpenCodeNative App = "opencode-native"
	Agy            App = "agy"
)

// appsInOrder is every App, in the order a foreground is matched against them.
func appsInOrder() []App { return []App{OpenCode, OpenCodeNative, Agy} }

func appOfProcess(p Process) (App, bool) {
	for _, app := range appsInOrder() {
		if app.runs(p) {
			return app, true
		}
	}
	return "", false
}

func appOfReport(argv []string) (App, bool) {
	if len(argv) == 0 {
		return "", false
	}
	program := path.Base(argv[0])
	for _, app := range appsInOrder() {
		if program == string(app) {
			return app, true
		}
	}
	return "", false
}

func (a App) runs(p Process) bool {
	switch a {
	case OpenCode:
		return p.named("opencode", "opencode.exe")
	case OpenCodeNative:
		return p.named("opencode-native")
	case Agy:
		// Herdr names agy's job leader node; its script identifies the OSC runtime.
		runtime := p.Script != "" && strings.HasSuffix(path.Clean(p.Script), "/osc7577/plugins/agy/runtime/agy")
		return runtime || p.named("agy", "antigravity")
	}
	panic(fmt.Sprintf("unknown app %q", string(a)))
}

// reportedState is what this app's live report shows, or an error for a malformed report.
func (a App) reportedState(r Report) (State, error) {
	switch a {
	case OpenCode, OpenCodeNative:
		return parseOpenCodeReport(a, r)
	case Agy:
		session, err := parseAgyReport(r)
		if err != nil {
			return nil, err
		}
		return ActiveSession{Session: session}, nil
	}
	panic(fmt.Sprintf("unknown app %q", string(a)))
}

func (a App) bare(cwd string) Launch { return Launch{Cwd: cwd, Argv: []string{string(a)}} }

// Process is a pane's foreground process, as the multiplexer reports it.
type Process struct {
	// Program is the name the multiplexer gives it, for messages.
	Program string
	// Names are the basenames it runs as: its name, executable, argv[0] and, where the
	// multiplexer identifies one, its interpreter's script.
	Names []string
	// Script is an interpreter's first argument, such as node's script, or "" when not
	// reported; only the agy wrapper is recognised from it.
	Script string
	// Cwd is its directory, or "" when not known.
	Cwd string
}

func (p Process) named(names ...string) bool {
	return slices.ContainsFunc(p.Names, func(n string) bool { return slices.Contains(names, n) })
}

// State is what the pane shows, from this process and the report its foreground job
// owns, if any (nil when none). A malformed report from an App is an error.
func (p Process) State(live *Report) (State, error) {
	if live != nil {
		if app, ok := appOfReport(live.Argv); ok {
			return app.reportedState(*live)
		}
		// A program mux-split-go has no driver for reports itself: treat it as any other.
		return NoApp{Program: p.Program, Cwd: p.Cwd}, nil
	}
	if app, ok := appOfProcess(p); ok {
		return AppWithoutSession{App: app, Launch: app.bare(p.Cwd)}, nil
	}
	return NoApp{Program: p.Program, Cwd: p.Cwd}, nil
}

// Report is the command an OSC 7577 report says reopens the program, and where.
type Report struct {
	Argv []string
	Cwd  string
}

// State is what a pane shows: ActiveSession, AppWithoutSession or NoApp.
type State interface {
	// New is what the new-split key opens.
	New() Launch
	// Forkable is the session the fork key forks, or an error matching ErrForkRefused.
	Forkable() (Forkable, error)
	state()
}

// Session is a session a live report names: OpenCodeSession or AgySession.
type Session interface {
	New() Launch
	Forkable() (Forkable, error)
	session()
}

type ActiveSession struct{ Session Session }

func (s ActiveSession) New() Launch                 { return s.Session.New() }
func (s ActiveSession) Forkable() (Forkable, error) { return s.Session.Forkable() }
func (ActiveSession) state()                        {}

type AppWithoutSession struct {
	App App
	// Launch is the app, with the persistent flags its report names, if any.
	Launch Launch
}

func (s AppWithoutSession) New() Launch { return s.Launch }
func (s AppWithoutSession) Forkable() (Forkable, error) {
	return Forkable{}, refusal(fmt.Sprintf("%s has no active session to fork", s.App))
}
func (AppWithoutSession) state() {}

type NoApp struct {
	// Program is the foreground program's name, for messages.
	Program string
	Cwd     string
}

func (s NoApp) New() Launch { return Launch{Cwd: s.Cwd} }
func (s NoApp) Forkable() (Forkable, error) {
	return Forkable{}, refusal(fmt.Sprintf("%s is not opencode or agy; there is no session to fork", s.Program))
}
func (NoApp) state() {}
