package pane

import (
	"errors"
	"fmt"
	"strings"
)

// AgySession is `agy <persistent flags> --conversation <id>`. agy takes Go flags: one or
// two dashes, with the value after `=` or as the next word; Flags keep their spelling.
type AgySession struct {
	ConversationID string
	Flags          []string
	Cwd            string
}

// New is a new agy with the same persistent flags, in the reported directory.
func (s AgySession) New() Launch {
	return Launch{Cwd: s.Cwd, Argv: append([]string{string(Agy)}, s.Flags...)}
}

func (AgySession) Forkable() (Forkable, error) {
	return Forkable{}, refusal("agy does not support forking conversations")
}

func (AgySession) session() {}

// agyFlag says whether name is a flag the osc7577 agy wrapper
// (bin/osc7577/plugins/agy/models.js) keeps in a report, the persistent ones and the
// conversation, and whether it takes a value.
func agyFlag(name string) (known, takesValue bool) {
	switch name {
	case "model", "effort", "mode", "agent", "add-dir", "project", "conversation":
		return true, true
	case "sandbox", "dangerously-skip-permissions", "remote-agent", "remote-control":
		return true, false
	}
	return false, false
}

// agyFlagSpelling splits `-name`, `--name`, `-name=value` or `--name=value`, where name
// is lower-case letters and dashes.
func agyFlagSpelling(word string) (written, name, value string, equals, ok bool) {
	written, value, equals = strings.Cut(word, "=")
	switch {
	case strings.HasPrefix(written, "--"):
		name = written[2:]
	case strings.HasPrefix(written, "-"):
		name = written[1:]
	}
	if name == "" || strings.TrimLeft(name, "abcdefghijklmnopqrstuvwxyz-") != "" {
		return "", "", "", false, false
	}
	return written, name, value, equals, true
}

func parseAgyReport(r Report) (AgySession, error) {
	var conversation string
	var flags []string
	words := r.Argv[1:]
	for i := 0; i < len(words); i++ {
		word := words[i]
		written, name, value, equals, ok := agyFlagSpelling(word)
		if !ok {
			// Not echoed: a word that is no flag may be a prompt.
			return AgySession{}, errors.New("the agy report has an argument that is not a flag")
		}
		known, takesValue := agyFlag(name)
		if !known {
			return AgySession{}, fmt.Errorf("the agy report has an unsupported argument %s", written)
		}
		spelled := []string{word}
		if takesValue && !equals {
			value = ""
			if i+1 < len(words) {
				i++
				value = words[i]
			}
			spelled = append(spelled, value)
		}
		if takesValue && value == "" {
			return AgySession{}, fmt.Errorf("the agy report has no value for %s", written)
		}
		if name == "conversation" {
			if conversation != "" {
				return AgySession{}, errors.New("the agy report has more than one conversation")
			}
			conversation = value
		} else {
			flags = append(flags, spelled...)
		}
	}
	if conversation == "" {
		return AgySession{}, errors.New("the agy report names no conversation")
	}
	return AgySession{ConversationID: conversation, Flags: flags, Cwd: r.Cwd}, nil
}
