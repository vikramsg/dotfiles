// Package rex reads what a Rex block shows, from Rex's Program Resume API and its process
// tree, and places a new block right of it.
package rex

import (
	"context"
	"errors"
	"fmt"
	"net/url"
	"path"
	"strings"

	"mux_split_go/internal/pane"
	"mux_split_go/internal/runner"
)

// Server is a local Rex server's Unix socket endpoint, pinned for every read and placement.
type Server struct{ endpoint string }

// ParseServer accepts only `unix://` with no host and an absolute path, so the key acts
// on the pane's own machine. The endpoint is passed to rex as written.
func ParseServer(raw string) (Server, error) {
	u, err := url.Parse(raw)
	if err != nil || u.Scheme != "unix" || u.Host != "" || u.Opaque != "" || !strings.HasPrefix(u.Path, "/") {
		return Server{}, errors.New("REX_SERVER must be this machine's Rex server as a unix:///<path> socket")
	}
	return Server{endpoint: raw}, nil
}

// Block is a Rex block on Server, by its ID.
type Block struct {
	Runner runner.Runner
	Server Server
	ID     string
}

func (b Block) String() string { return "Rex block " + b.ID }

func (b Block) command(args ...string) []string {
	return append([]string{"rex", "--autostart=false", "-S", b.Server.endpoint}, args...)
}

// State is what the block shows. The report is read before the foreground, so a program
// that exits in between leaves a report no live process owns.
func (b Block) State(ctx context.Context) (pane.State, error) {
	var records resumeRecords
	if err := runner.JSON(ctx, b.Runner, b.command("block", "call", "-b", b.ID, "program_resume_records"), &records); err != nil {
		return nil, err
	}
	if err := records.check(); err != nil {
		return nil, err
	}
	var proc process
	if err := runner.JSON(ctx, b.Runner, b.command("block", "call", "-b", b.ID, "process"), &proc); err != nil {
		return nil, err
	}
	if err := proc.check(); err != nil {
		return nil, err
	}
	foreground, err := proc.process(b.ID)
	if err != nil {
		return nil, err
	}
	live, err := records.live(proc, b.ID)
	if err != nil {
		return nil, err
	}
	return foreground.State(live)
}

// Placement is the block a split created and the block it is right of.
type Placement struct {
	New    string `json:"new"`
	Anchor string `json:"anchor"`
}

func (p Placement) String() string { return fmt.Sprintf("Placed %s right of %s", p.New, p.Anchor) }

// Split opens launch in a new block right of this one. Rex starts the command in the
// pane machine's login shell, so its PATH finds the osc7577 wrappers and mise's tools,
// which the Rex server's own PATH lacks.
func (b Block) Split(ctx context.Context, launch pane.Launch, focus, keepOpen bool) (Placement, error) {
	argv := b.command("split", "--json", "-b", b.ID, "--split", "right", fmt.Sprintf("--focus=%t", focus))
	if keepOpen {
		argv = append(argv, "--keep-open")
	}
	if launch.Cwd != "" {
		argv = append(argv, "--cwd", launch.Cwd)
	}
	if len(launch.Argv) > 0 {
		argv = append(append(argv, "--"), launch.Argv...)
	}
	var reply struct {
		BlockIDs []string `json:"block_ids"`
	}
	if err := runner.JSON(ctx, b.Runner, argv, &reply); err != nil {
		return Placement{}, err
	}
	if len(reply.BlockIDs) == 0 || reply.BlockIDs[0] == "" {
		return Placement{}, errors.New("rex split named no new block")
	}
	return Placement{New: reply.BlockIDs[0], Anchor: b.ID}, nil
}

// --- Rex's replies ------------------------------------------------------------------------

type identity struct {
	PID  *int    `json:"pid"`
	Name *string `json:"name"`
}

func (i identity) valid() bool { return i.PID != nil && i.Name != nil }

func (i identity) same(other identity) bool {
	return *i.PID == *other.PID && *i.Name == *other.Name
}

type foreground struct {
	identity
	Path        string `json:"path"`
	InvokedPath string `json:"invoked_path"`
	Argv0       string `json:"argv0"`
	// Script is Rex's own finding of the script an interpreter runs.
	Script string `json:"script"`
	Cwd    string `json:"cwd"`
}

type process struct {
	Foreground *foreground `json:"foreground"`
	// Ancestors are the foreground's parent first, up to the block's first process; absent
	// when the foreground is that first process.
	Ancestors []identity `json:"ancestors"`
	// Child is the block's first process, usually its shell.
	Child *struct {
		Cwd string `json:"cwd"`
	} `json:"child"`
}

func (p process) check() error {
	if p.Foreground != nil && !p.Foreground.valid() {
		return errors.New("Rex's process reply has a foreground without pid or name")
	}
	for _, a := range p.Ancestors {
		if !a.valid() {
			return errors.New("Rex's process reply has an ancestor without pid or name")
		}
	}
	return nil
}

// owns says whether the record's owner runs the foreground job: it is the foreground, as
// OpenCode is, or above it, as the agy wrapper is. A program that exited is in neither;
// one suspended with Ctrl-Z is below the shell that is foreground again.
func (p process) owns(r record) bool {
	if p.Foreground != nil && r.Owner.same(p.Foreground.identity) {
		return true
	}
	for _, a := range p.Ancestors {
		if r.Owner.same(a) {
			return true
		}
	}
	return false
}

func (p process) process(blockID string) (pane.Process, error) {
	fg := p.Foreground
	if fg == nil {
		return pane.Process{}, fmt.Errorf("nothing runs in Rex block %s", blockID)
	}
	var names []string
	for _, word := range []string{*fg.Name, fg.Path, fg.InvokedPath, fg.Argv0, fg.Script} {
		if word != "" {
			names = append(names, path.Base(word))
		}
	}
	cwd := fg.Cwd
	if cwd == "" && p.Child != nil {
		cwd = p.Child.Cwd
	}
	return pane.Process{Program: *fg.Name, Names: names, Script: fg.Script, Cwd: cwd}, nil
}

type record struct {
	Owner *identity `json:"owner"`
	// Source is null for a program's own report; Rex fills it for commands it detected.
	Source  *string  `json:"source"`
	Command []string `json:"command"`
	// ReportedCommand is the raw report, when Rex's restart policy rewrote Command.
	ReportedCommand *[]string `json:"reported_command"`
	Cwd             *string   `json:"cwd"`
}

func (r record) reported() pane.Report {
	argv := r.Command
	if r.ReportedCommand != nil {
		argv = *r.ReportedCommand
	}
	return pane.Report{Argv: argv, Cwd: *r.Cwd}
}

type resumeRecords struct {
	Records []record `json:"records"`
}

func (rs resumeRecords) check() error {
	if rs.Records == nil {
		return errors.New("Rex's program_resume_records reply has no records")
	}
	for _, r := range rs.Records {
		if r.Owner == nil || !r.Owner.valid() || r.Command == nil || r.Cwd == nil {
			return errors.New("Rex's program_resume_records reply has a record without owner, command or cwd")
		}
	}
	return nil
}

// live is the program's own report from the foreground job, or nil. Detected launch
// commands and the restart policy's choice never stand in for it.
func (rs resumeRecords) live(p process, blockID string) (*pane.Report, error) {
	var owned []record
	for _, r := range rs.Records {
		if r.Source == nil && p.owns(r) {
			owned = append(owned, r)
		}
	}
	switch len(owned) {
	case 0:
		return nil, nil
	case 1:
		report := owned[0].reported()
		return &report, nil
	}
	return nil, fmt.Errorf("Rex block %s has more than one OSC 7577 report from its foreground", blockID)
}
