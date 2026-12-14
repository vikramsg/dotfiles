package runner_test

import (
	"context"
	"testing"

	"mux_split_go/internal/runner"
	"mux_split_go/internal/runner/runnertest"
)

func TestJSONFailureNamesStderrThenStdoutThenTheProgram(t *testing.T) {
	tests := []struct {
		name   string
		result runner.Result
		want   string
	}{
		{"stderr", runner.Result{Stdout: "out", Stderr: " err \n", ExitCode: 1}, "err"},
		{"stdout", runner.Result{Stdout: " out\n", Stderr: " \n", ExitCode: 2}, "out"},
		{"neither", runner.Result{ExitCode: 1}, "prog failed"},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			fake := runnertest.New(t).On([]string{"prog", "a"}, tt.result)
			var v any
			err := runner.JSON(context.Background(), fake, []string{"prog", "a"}, &v)
			if err == nil || err.Error() != tt.want {
				t.Errorf("error = %v, want %q", err, tt.want)
			}
		})
	}
}

func TestJSONDecodesStdout(t *testing.T) {
	fake := runnertest.New(t).On([]string{"prog"}, runnertest.Out(`{"a": [1, 2]}`))
	var v struct{ A []int }
	if err := runner.JSON(context.Background(), fake, []string{"prog"}, &v); err != nil || len(v.A) != 2 {
		t.Errorf("JSON = %v, %v", v, err)
	}
}

func TestExecReturnsOutputAndExitStatus(t *testing.T) {
	result, err := runner.Exec{}.Run(context.Background(), []string{"/bin/sh", "-c", "echo out; echo err >&2; exit 3"})
	if err != nil {
		t.Fatalf("Run: %v", err)
	}
	if result != (runner.Result{Stdout: "out\n", Stderr: "err\n", ExitCode: 3}) {
		t.Errorf("Run = %#v", result)
	}
}

func TestExecFailsForAMissingProgram(t *testing.T) {
	if _, err := (runner.Exec{}).Run(context.Background(), []string{"/nonexistent/mux-split-go-test"}); err == nil {
		t.Error("Run succeeded for a missing program")
	}
}

func TestExecFailsWhenTheContextEnds(t *testing.T) {
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	if _, err := (runner.Exec{}).Run(ctx, []string{"/bin/sh", "-c", "exit 1"}); err == nil {
		t.Error("Run succeeded after its context ended")
	}
}
