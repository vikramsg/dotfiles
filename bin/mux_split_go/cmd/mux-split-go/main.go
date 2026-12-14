// Command mux-split-go splits or forks what a Rex block or Herdr terminal shows into a pane
// to its right. It changes nothing when the pane's state does not allow the action.
//
// Inner to outer: runner runs Herdr's command; opencode forks OpenCode sessions over HTTP;
// pane turns a pane's live OSC 7577 report and foreground into a pane.State, which answers
// both keys; rex reads that state from the replies rex/mux_split.lua passes in, herdr from
// hc. Neither places the pane: rex/mux_split.lua and the Herdr app open the launch printed
// here. This file puts those steps in order, and main alone reads the environment and the
// arguments.
package main

import (
	"context"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"os"
	"os/signal"
	"path/filepath"
	"syscall"

	"mux_split_go/internal/herdr"
	"mux_split_go/internal/opencode"
	"mux_split_go/internal/pane"
	"mux_split_go/internal/rex"
	"mux_split_go/internal/runner"
)

const usage = "usage: mux-split-go new|fork (--rex-block ID | --terminal ID) [--json]"

// Target is a pane a key acts on: a rex.Block or a herdr.Terminal. Its String names it
// in the message that tells a fork where it came from.
type Target interface {
	fmt.Stringer
	State(ctx context.Context) (pane.State, error)
}

// rexPaneVariable holds the Rex block's replies that rex/mux_split.lua passes in.
const rexPaneVariable = "MUX_SPLIT_REX_PANE"

// env is what a run reads from outside its arguments. Only main builds it.
type env struct {
	Runner runner.Runner
	// HTTP carries every OpenCode call of a run.
	HTTP    *http.Client
	Getenv  func(string) string
	HomeDir func() (string, error)
}

// key is a parsed command line.
type key struct {
	fork     bool
	rexBlock string
	terminal string
	json     bool
}

func main() {
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	code := run(ctx, os.Args[1:], env{
		Runner:  runner.Exec{},
		HTTP:    &http.Client{},
		Getenv:  os.Getenv,
		HomeDir: os.UserHomeDir,
	}, os.Stdout, os.Stderr)
	stop()
	os.Exit(code)
}

// run is the whole command, returning its exit status: 0 on success and for help, 1 when
// the key fails, 2 for a bad command line.
func run(ctx context.Context, args []string, e env, stdout, stderr io.Writer) int {
	k, err := parseArgs(args, stderr)
	if errors.Is(err, flag.ErrHelp) {
		return 0
	}
	if err != nil {
		fmt.Fprintf(stderr, "mux-split-go: %v\n%s\n", err, usage)
		return 2
	}
	result, err := runKey(ctx, k, e, stdout)
	if err == nil {
		if k.json {
			err = writeJSON(stdout, result)
		} else {
			_, err = fmt.Fprintln(stdout, result)
		}
		if err == nil {
			return 0
		}
	}
	// A Rex --json caller reads the error from stdout; stderr is left for when that fails.
	if !k.json || k.rexBlock == "" || writeJSON(stdout, map[string]string{"error": err.Error()}) != nil {
		fmt.Fprintf(stderr, "mux-split-go: %v\n", err)
	}
	return 1
}

func parseArgs(args []string, stderr io.Writer) (key, error) {
	if len(args) == 0 {
		return key{}, errors.New("missing new or fork")
	}
	var k key
	switch args[0] {
	case "-h", "-help", "--help":
		fmt.Fprintln(stderr, usage)
		return key{}, flag.ErrHelp
	case "new":
	case "fork":
		k.fork = true
	default:
		return key{}, fmt.Errorf("unknown key %q", args[0])
	}
	flags := flag.NewFlagSet("mux-split-go "+args[0], flag.ContinueOnError)
	flags.SetOutput(stderr)
	flags.StringVar(&k.terminal, "terminal", "", "a Herdr terminal on this machine, such as t3")
	flags.StringVar(&k.rexBlock, "rex-block", "", "a Rex block, whose replies "+rexPaneVariable+" holds")
	flags.BoolVar(&k.json, "json", false, `print the launch (cwd, argv) as one JSON line; in Rex, also {"forked": <id>} once a fork exists and {"error": <message>} on failure, one JSON object per line`)
	if err := flags.Parse(args[1:]); err != nil {
		return key{}, err
	}
	if flags.NArg() > 0 {
		return key{}, errors.New("unexpected arguments")
	}
	set := 0
	flags.Visit(func(f *flag.Flag) {
		if f.Name == "terminal" || f.Name == "rex-block" {
			set++
		}
	})
	if set != 1 || k.terminal == "" && k.rexBlock == "" {
		return key{}, errors.New("give exactly one of --terminal and --rex-block, as a non-empty ID")
	}
	return k, nil
}

// runKey runs the key and returns the pane.Launch for rex/mux_split.lua or the Herdr app
// to open.
func runKey(ctx context.Context, k key, e env, stdout io.Writer) (pane.Launch, error) {
	notify := func(id string) error { return forkNotice(stdout, id) }
	var target Target
	if k.rexBlock != "" {
		payload := e.Getenv(rexPaneVariable)
		if payload == "" {
			return pane.Launch{}, errors.New(rexPaneVariable + " is not set; rex/mux_split.lua passes the block's replies in it")
		}
		block, err := rex.ParseBlock(k.rexBlock, []byte(payload))
		if err != nil {
			return pane.Launch{}, err
		}
		target = block
		if k.json {
			notify = func(id string) error { return writeJSON(stdout, map[string]string{"forked": id}) }
		}
	} else {
		file, err := terminalsFile(e)
		if err != nil {
			return pane.Launch{}, err
		}
		target = herdr.Terminal{Runner: e.Runner, ID: k.terminal, TerminalsFile: file}
	}
	if !k.fork {
		return newLaunch(ctx, target)
	}
	return forkFrom(ctx, target, e, notify)
}

// newLaunch is what the target shows, new.
func newLaunch(ctx context.Context, t Target) (pane.Launch, error) {
	state, err := t.State(ctx)
	if err != nil {
		return pane.Launch{}, err
	}
	return state.New(), nil
}

// forkFrom forks all of the session the target shows and tells the fork to wait, and
// returns the fork's launch. A refusal matches pane.ErrForkRefused and comes before
// anything is changed. notify receives the fork's ID as soon as it exists, so the user can
// still open the fork if a later step fails; a notify error stops the fork there.
func forkFrom(ctx context.Context, t Target, e env, notify func(forkID string) error) (pane.Launch, error) {
	state, err := t.State(ctx)
	if err != nil {
		return pane.Launch{}, err
	}
	source, err := state.Forkable()
	if err != nil {
		return pane.Launch{}, err
	}
	endpoint, err := openCodeEndpoint(e, source.Server())
	if err != nil {
		return pane.Launch{}, err
	}
	client := opencode.Client{HTTP: e.HTTP, Endpoint: endpoint}
	fork, err := client.Fork(ctx, source.SessionID)
	if err != nil {
		return pane.Launch{}, err
	}
	if err := notify(fork.ID); err != nil {
		return pane.Launch{}, fmt.Errorf("forked OpenCode session %s, but could not report it: %w", fork.ID, err)
	}
	text := fmt.Sprintf("You were forked from OpenCode session %s in %s. Stop and wait for instructions.", source.SessionID, t)
	if err := client.Admit(ctx, fork.ID, text); err != nil {
		return pane.Launch{}, err
	}
	return source.Launch(fork), nil
}

func forkNotice(w io.Writer, id string) error {
	_, err := fmt.Fprintf(w, "Forked OpenCode session: %s\n", id)
	return err
}

// openCodeEndpoint is server, or OpenCode's shared local service when server is nil.
func openCodeEndpoint(e env, server *url.URL) (opencode.Endpoint, error) {
	if server != nil {
		return opencode.RemoteServer(server), nil
	}
	home, err := stateHome(e)
	if err != nil {
		return opencode.Endpoint{}, err
	}
	return opencode.LocalService(home)
}

// terminalsFile is herdr-core's state file for HC_SESSION (default "default"); an empty
// variable counts as unset.
func terminalsFile(e env) (string, error) {
	session := e.Getenv("HC_SESSION")
	if session == "" {
		session = "default"
	}
	home, err := stateHome(e)
	if err != nil {
		return "", err
	}
	return herdr.TerminalsFile(home, session), nil
}

// stateHome is XDG_STATE_HOME, or ~/.local/state when it is unset or empty.
func stateHome(e env) (string, error) {
	if home := e.Getenv("XDG_STATE_HOME"); home != "" {
		return home, nil
	}
	home, err := e.HomeDir()
	if err != nil {
		return "", err
	}
	return filepath.Join(home, ".local", "state"), nil
}

// writeJSON writes v as one compact JSON line.
func writeJSON(w io.Writer, v any) error {
	encoder := json.NewEncoder(w)
	encoder.SetEscapeHTML(false)
	return encoder.Encode(v)
}
