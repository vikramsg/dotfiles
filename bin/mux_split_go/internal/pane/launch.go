package pane

import (
	"bytes"
	"encoding/json"
	"strings"
)

// Fork is a session OpenCode forked, and its directory.
type Fork struct {
	ID        string
	Directory string
}

// Launch is what a new pane runs. Programs are named, not resolved, so the pane's login
// shell finds them on its PATH, including the osc7577 agy wrapper. An empty Argv starts the
// machine's shell; an empty Cwd leaves the directory to the multiplexer (Herdr: the
// source pane's).
type Launch struct {
	Cwd  string
	Argv []string
}

// MarshalJSON writes `{"cwd": <directory or null>, "argv": [...]}`, the line the Herdr
// mods parse. `<`, `>` and `&` stay as written: an outer encoder does not undo the
// escaping json.Marshal would add here.
func (l Launch) MarshalJSON() ([]byte, error) {
	wire := struct {
		Cwd  *string  `json:"cwd"`
		Argv []string `json:"argv"`
	}{Argv: l.Argv}
	if l.Cwd != "" {
		wire.Cwd = &l.Cwd
	}
	if wire.Argv == nil {
		wire.Argv = []string{}
	}
	var out bytes.Buffer
	encoder := json.NewEncoder(&out)
	encoder.SetEscapeHTML(false)
	if err := encoder.Encode(wire); err != nil {
		return nil, err
	}
	return bytes.TrimSuffix(out.Bytes(), []byte("\n")), nil
}

func (l Launch) String() string {
	program := "a shell"
	if len(l.Argv) > 0 {
		quoted := make([]string, len(l.Argv))
		for i, word := range l.Argv {
			quoted[i] = shellQuote(word)
		}
		program = strings.Join(quoted, " ")
	}
	cwd := l.Cwd
	if cwd == "" {
		cwd = "the default directory"
	}
	return "Open " + program + " in " + cwd
}

// shellQuote quotes word for a POSIX shell as Python's shlex.quote does, for messages.
func shellQuote(word string) string {
	if word == "" {
		return "''"
	}
	safe := func(r rune) bool {
		return r < 128 && (r == '_' || r >= 'a' && r <= 'z' || r >= 'A' && r <= 'Z' || r >= '0' && r <= '9' ||
			strings.ContainsRune("@%+=:,./-", r))
	}
	for _, r := range word {
		if !safe(r) {
			return "'" + strings.ReplaceAll(word, "'", `'"'"'`) + "'"
		}
	}
	return word
}
