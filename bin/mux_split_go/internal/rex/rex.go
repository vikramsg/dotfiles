// Package rex reads what a Rex block shows from Rex's Program Resume API and its process
// tree, as rex/mux_split.lua passes both replies in.
package rex

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"path"

	"mux_split_go/internal/pane"
)

// Block is a Rex block, by its ID, with its program_resume_records and process replies.
type Block struct {
	ID      string
	records resumeRecords
	process process
}

func (b Block) String() string { return "Rex block " + b.ID }

// ParseBlock reads the block's two replies from payload, which is
// `{"program_resume_records": <reply>, "process": <reply>}`. rex/mux_split.lua reads the
// records before the process, so a program that exits in between leaves a report no live
// process owns.
func ParseBlock(id string, payload []byte) (Block, error) {
	var replies struct {
		Records *resumeRecords `json:"program_resume_records"`
		Process *process       `json:"process"`
	}
	if err := json.Unmarshal(payload, &replies); err != nil {
		return Block{}, fmt.Errorf("the Rex replies for block %s cannot be read: %w", id, err)
	}
	if replies.Records == nil || replies.Process == nil {
		return Block{}, errors.New("the Rex replies need program_resume_records and process")
	}
	if err := replies.Records.check(); err != nil {
		return Block{}, err
	}
	if err := replies.Process.check(); err != nil {
		return Block{}, err
	}
	return Block{ID: id, records: *replies.Records, process: *replies.Process}, nil
}

// State is what the block shows.
func (b Block) State(context.Context) (pane.State, error) {
	foreground, err := b.process.process(b.ID)
	if err != nil {
		return nil, err
	}
	live, err := b.records.live(b.process, b.ID)
	if err != nil {
		return nil, err
	}
	return foreground.State(live)
}

// list is a JSON array that rex.json.encode wrote: it writes an empty Lua table, and so an
// empty array, as {}.
type list[T any] []T

func (l *list[T]) UnmarshalJSON(data []byte) error {
	if string(data) == "{}" {
		*l = list[T]{}
		return nil
	}
	return json.Unmarshal(data, (*[]T)(l))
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
	Ancestors list[identity] `json:"ancestors"`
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
// opencode-native is, or above it, as the agy wrapper is. A program that exited is in neither;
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
	Source  *string      `json:"source"`
	Command list[string] `json:"command"`
	// ReportedCommand is the raw report, when Rex's restart policy rewrote Command.
	ReportedCommand *list[string] `json:"reported_command"`
	Cwd             *string       `json:"cwd"`
}

func (r record) reported() pane.Report {
	argv := r.Command
	if r.ReportedCommand != nil {
		argv = *r.ReportedCommand
	}
	return pane.Report{Argv: argv, Cwd: *r.Cwd}
}

type resumeRecords struct {
	Records list[record] `json:"records"`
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
