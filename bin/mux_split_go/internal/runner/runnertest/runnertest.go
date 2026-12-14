// Package runnertest provides a fake runner.Runner for tests.
package runnertest

import (
	"context"
	"fmt"
	"slices"
	"strings"
	"sync"
	"testing"

	"mux_split_go/internal/runner"
)

// Fake answers each command with its queued results, in order, and records every call.
// A command with nothing queued fails the test and returns an error.
type Fake struct {
	t      testing.TB
	mu     sync.Mutex
	queued map[string][]runner.Result
	calls  [][]string
}

func New(t testing.TB) *Fake {
	return &Fake{t: t, queued: map[string][]runner.Result{}}
}

// Out is a successful run printing stdout.
func Out(stdout string) runner.Result { return runner.Result{Stdout: stdout} }

// Fail is a run exiting 1 with stderr.
func Fail(stderr string) runner.Result { return runner.Result{Stderr: stderr, ExitCode: 1} }

// On queues results for argv, after any already queued for it.
func (f *Fake) On(argv []string, results ...runner.Result) *Fake {
	f.mu.Lock()
	defer f.mu.Unlock()
	key := keyOf(argv)
	f.queued[key] = append(f.queued[key], results...)
	return f
}

func (f *Fake) Run(_ context.Context, argv []string) (runner.Result, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.calls = append(f.calls, slices.Clone(argv))
	key := keyOf(argv)
	queue := f.queued[key]
	if len(queue) == 0 {
		f.t.Errorf("unexpected command: %q", argv)
		return runner.Result{}, fmt.Errorf("unexpected command: %q", argv)
	}
	f.queued[key] = queue[1:]
	return queue[0], nil
}

// Calls is every command run so far, in order.
func (f *Fake) Calls() [][]string {
	f.mu.Lock()
	defer f.mu.Unlock()
	return slices.Clone(f.calls)
}

func keyOf(argv []string) string { return strings.Join(argv, "\x00") }

// Replies answers every run of a command with the same result and records nothing, so a
// benchmark measures the code under test rather than the fake's bookkeeping.
type Replies map[string]runner.Result

// Reply sets the result for argv.
func (r Replies) Reply(argv []string, result runner.Result) Replies {
	r[keyOf(argv)] = result
	return r
}

func (r Replies) Run(_ context.Context, argv []string) (runner.Result, error) {
	result, ok := r[keyOf(argv)]
	if !ok {
		return runner.Result{}, fmt.Errorf("unexpected command: %q", argv)
	}
	return result, nil
}
