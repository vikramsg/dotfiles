// Package herdr reads what a Herdr terminal shows, from herdr-core's saved OSC 7577
// reports and its live foreground. The Herdr app places the new pane itself.
//
// A program reports what it shows with OSC 7577 (Program Resume), on every switch, and
// herdr-core keeps the report in its state file. `hc get` leaves the report out, so the
// file is read: herdr-core's own format, not a public API, and a part that does not match
// is an error rather than a guess.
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

	"mux_split_go/internal/pane"
	"mux_split_go/internal/runner"
)

// TerminalsFile is where herdr-core keeps its terminals:
// <stateHome>/herdr-core/<session>/terminals.json.
func TerminalsFile(stateHome, session string) string {
	return filepath.Join(stateHome, "herdr-core", session, "terminals.json")
}

// Terminal is a Herdr terminal on this machine, such as t3, and the herdr-core state file
// that holds its reports.
type Terminal struct {
	Runner        runner.Runner
	ID            string
	TerminalsFile string
}

func (t Terminal) String() string { return "Herdr terminal " + t.ID }

// State is what the terminal shows.
func (t Terminal) State(ctx context.Context) (pane.State, error) {
	var live struct {
		Foreground *foreground `json:"foreground"`
	}
	if err := runner.JSON(ctx, t.Runner, []string{"hc", "get", "--json", t.ID}, &live); err != nil {
		return nil, err
	}
	if live.Foreground == nil {
		return nil, fmt.Errorf("nothing runs in Herdr terminal %s", t.ID)
	}
	if err := live.Foreground.check(); err != nil {
		return nil, err
	}
	data, err := os.ReadFile(t.TerminalsFile)
	if err != nil {
		return nil, err
	}
	var saved savedTerminals
	if err := json.Unmarshal(data, &saved); err != nil {
		return nil, fmt.Errorf("herdr-core's terminals file: %w", err)
	}
	if err := saved.check(); err != nil {
		return nil, err
	}
	terminal, err := saved.find(t.ID)
	if err != nil {
		return nil, err
	}
	var report *pane.Report
	if terminal.Resume != nil {
		if r := terminal.Resume.shownBy(*live.Foreground.PID); r != nil {
			report = &pane.Report{Argv: r.Argv, Cwd: *r.ReportedCwd}
		}
	}
	return live.Foreground.process().State(report)
}

// --- hc get ------------------------------------------------------------------------------

type foreground struct {
	PID  *int     `json:"pid"`
	Name *string  `json:"name"`
	Argv []string `json:"argv"`
	Cwd  string   `json:"cwd"`
}

func (f foreground) check() error {
	if f.PID == nil || f.Name == nil || f.Argv == nil {
		return errors.New("hc get's foreground has no pid, name or argv")
	}
	return nil
}

func (f foreground) process() pane.Process {
	p := pane.Process{Program: *f.Name, Names: []string{*f.Name}, Cwd: f.Cwd}
	if len(f.Argv) > 0 {
		p.Names = append(p.Names, path.Base(f.Argv[0]))
	}
	if len(f.Argv) > 1 {
		p.Script = f.Argv[1]
	}
	return p
}

// --- terminals.json ----------------------------------------------------------------------

// identity is a process by its pid and start time, which herdr-core always writes both of.
type identity struct {
	PID   int
	Start int
}

func (i *identity) UnmarshalJSON(data []byte) error {
	var wire struct {
		PID   *int `json:"pid"`
		Start *int `json:"start"`
	}
	if err := json.Unmarshal(data, &wire); err != nil {
		return err
	}
	if wire.PID == nil || wire.Start == nil {
		return errors.New("herdr-core's terminals file has a process without pid or start")
	}
	*i = identity{PID: *wire.PID, Start: *wire.Start}
	return nil
}

type record struct {
	Owner       *identity  `json:"owner"`
	Ancestors   []identity `json:"ancestors"`
	Argv        []string   `json:"argv"`
	ReportedCwd *string    `json:"reported_cwd"`
}

type resumeWord struct {
	Offset *int    `json:"offset"`
	Record *record `json:"record"`
}

type terminalResume struct {
	// Root is the terminal's first process, usually its shell.
	Root  *identity             `json:"root"`
	Words map[string]resumeWord `json:"words"`
}

type savedTerminal struct {
	Address *string `json:"address"`
	// Resume is absent for a terminal started before herdr-core supported OSC 7577: it has
	// no reports, so only its foreground says what it shows.
	Resume *terminalResume `json:"resume"`
}

type savedTerminals struct {
	Terminals map[string]savedTerminal `json:"terminals"`
}

func (s savedTerminals) check() error {
	if s.Terminals == nil {
		return errors.New("herdr-core's terminals file has no terminals")
	}
	for _, t := range s.Terminals {
		if t.Address == nil {
			return errors.New("herdr-core's terminals file has a terminal without an address")
		}
		if t.Resume == nil {
			continue
		}
		for _, w := range t.Resume.Words {
			if w.Offset == nil {
				return errors.New("herdr-core's terminals file has a report without an offset")
			}
			if r := w.Record; r != nil && (r.Owner == nil || r.Ancestors == nil || r.Argv == nil || r.ReportedCwd == nil) {
				return errors.New("herdr-core's terminals file has a report without owner, ancestors, argv or reported_cwd")
			}
		}
	}
	return nil
}

func (s savedTerminals) find(address string) (savedTerminal, error) {
	for _, t := range s.Terminals {
		if *t.Address == address {
			return t, nil
		}
	}
	return savedTerminal{}, fmt.Errorf("herdr-core has no terminal %s", address)
}

// shownBy is the reported record, if the terminal's foreground job runs it: the foreground
// process is the reporting program, as opencode-native and the agy wrapper (which leads its
// job) are, or one it runs under, such as `zsh -c`, other than the terminal's shell, which
// is in the foreground again once the program has exited.
func (r terminalResume) shownBy(foregroundPID int) *record {
	rec := r.reported()
	if rec == nil {
		return nil
	}
	if foregroundPID == rec.Owner.PID {
		return rec
	}
	for _, a := range rec.Ancestors {
		if a.PID == foregroundPID && (r.Root == nil || a.PID != r.Root.PID) {
			return rec
		}
	}
	return nil
}

// reported is the command herdr-core would resume: among the reporting programs that run
// inside no other one, the latest report. Equal offsets, which herdr-core does not write,
// are broken by the word's key so the choice does not depend on map order.
func (r terminalResume) reported() *record {
	keys := make([]string, 0, len(r.Words))
	owners := map[identity]bool{}
	for key, w := range r.Words {
		if w.Record != nil {
			keys = append(keys, key)
			owners[*w.Record.Owner] = true
		}
	}
	slices.Sort(keys)
	var latest *record
	var latestOffset int
	for _, key := range keys {
		w := r.Words[key]
		if slices.ContainsFunc(w.Record.Ancestors, func(a identity) bool { return owners[a] }) {
			continue
		}
		if latest == nil || *w.Offset > latestOffset {
			latest, latestOffset = w.Record, *w.Offset
		}
	}
	return latest
}
