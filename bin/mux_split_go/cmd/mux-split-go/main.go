// Command mux-split-go splits or forks what a Rex block or Herdr terminal shows into a pane
// to its right. It changes nothing when the pane's state does not allow the action.
//
// Inner to outer: runner runs every command; opencode forks OpenCode sessions; pane turns
// a pane's live OSC 7577 report and foreground into a pane.State, which answers both keys;
// rex reads that state and places blocks, herdr only reads it, as the Herdr app places
// the pane. This file puts those steps in order, and main alone reads the environment,
// the arguments and PATH.
package main

import (
	"context"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"os"
	"os/exec"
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

// env is what a run reads from outside its arguments. Only main builds it.
type env struct {
	Runner runner.Runner
	// OpenCode is the opencode program on PATH, or "" when there is none; only fork needs it.
	OpenCode string
	Getenv   func(string) string
	HomeDir  func() (string, error)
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
	program, _ := exec.LookPath("opencode")
	code := run(ctx, os.Args[1:], env{
		Runner:   runner.Exec{},
		OpenCode: program,
		Getenv:   os.Getenv,
		HomeDir:  os.UserHomeDir,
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
	flags.StringVar(&k.rexBlock, "rex-block", "", "a Rex block on the server REX_SERVER names")
	flags.BoolVar(&k.json, "json", false, `in Rex, print one JSON object per line: {"forked": <id>} once a fork exists, then the placement or {"error": <message>}; in Herdr, print the launch (cwd, argv) as one JSON line`)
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

// runKey runs the key. Rex places the block itself and returns a rex.Placement; for Herdr,
// the pane.Launch is returned for the app to open.
func runKey(ctx context.Context, k key, e env, stdout io.Writer) (fmt.Stringer, error) {
	if k.fork && e.OpenCode == "" {
		return nil, errors.New("opencode is not on PATH")
	}
	if k.rexBlock != "" {
		server, err := rex.ParseServer(e.Getenv("REX_SERVER"))
		if err != nil {
			return nil, err
		}
		block := rex.Block{Runner: e.Runner, Server: server, ID: k.rexBlock}
		if !k.fork {
			launch, err := newLaunch(ctx, block)
			if err != nil {
				return nil, err
			}
			return block.Split(ctx, launch, true, false)
		}
		notify := func(id string) error { return forkNotice(stdout, id) }
		if k.json {
			notify = func(id string) error { return writeJSON(stdout, map[string]string{"forked": id}) }
		}
		launch, err := forkFrom(ctx, block, e, notify)
		if err != nil {
			return nil, err
		}
		// The fork stays open after OpenCode exits, so its pane shows why.
		return block.Split(ctx, launch, false, true)
	}
	file, err := terminalsFile(e)
	if err != nil {
		return nil, err
	}
	terminal := herdr.Terminal{Runner: e.Runner, ID: k.terminal, TerminalsFile: file}
	if !k.fork {
		return newLaunch(ctx, terminal)
	}
	return forkFrom(ctx, terminal, e, func(id string) error { return forkNotice(stdout, id) })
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
	client := opencode.Client{Runner: e.Runner, Program: e.OpenCode, Server: source.Server()}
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

// terminalsFile is herdr-core's state file for HC_SESSION (default "default") under
// XDG_STATE_HOME (default ~/.local/state); an empty variable counts as unset.
func terminalsFile(e env) (string, error) {
	session := e.Getenv("HC_SESSION")
	if session == "" {
		session = "default"
	}
	stateHome := e.Getenv("XDG_STATE_HOME")
	if stateHome == "" {
		home, err := e.HomeDir()
		if err != nil {
			return "", err
		}
		stateHome = filepath.Join(home, ".local", "state")
	}
	return herdr.TerminalsFile(stateHome, session), nil
}

// writeJSON writes v as one compact JSON line.
func writeJSON(w io.Writer, v any) error {
	encoder := json.NewEncoder(w)
	encoder.SetEscapeHTML(false)
	return encoder.Encode(v)
}
