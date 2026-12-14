// Package runner is the one way mux-split-go starts a process.
package runner

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"os/exec"
	"strings"
)

// Result is a finished command's output and exit status.
type Result struct {
	Stdout   string
	Stderr   string
	ExitCode int
}

// Runner runs a command to completion. A command that runs and exits non-zero is a
// Result, not an error; the error is for a command that could not run at all.
type Runner interface {
	Run(ctx context.Context, argv []string) (Result, error)
}

// Exec runs commands as child processes, finding argv[0] on PATH.
type Exec struct{}

func (Exec) Run(ctx context.Context, argv []string) (Result, error) {
	var stdout, stderr bytes.Buffer
	cmd := exec.CommandContext(ctx, argv[0], argv[1:]...)
	cmd.Stdout = &stdout
	cmd.Stderr = &stderr
	err := cmd.Run()
	result := Result{Stdout: stdout.String(), Stderr: stderr.String()}
	if exitErr, ok := errors.AsType[*exec.ExitError](err); ok && ctx.Err() == nil {
		result.ExitCode = exitErr.ExitCode()
		return result, nil
	}
	if err != nil {
		return Result{}, err
	}
	return result, nil
}

// JSON decodes a command's stdout into v. A failed command's error is its trimmed
// stderr, else its stdout, else "<program> failed".
func JSON(ctx context.Context, r Runner, argv []string, v any) error {
	result, err := r.Run(ctx, argv)
	if err != nil {
		return err
	}
	if result.ExitCode != 0 {
		for _, output := range []string{result.Stderr, result.Stdout} {
			if message := strings.TrimSpace(output); message != "" {
				return errors.New(message)
			}
		}
		return fmt.Errorf("%s failed", argv[0])
	}
	return json.Unmarshal([]byte(result.Stdout), v)
}
