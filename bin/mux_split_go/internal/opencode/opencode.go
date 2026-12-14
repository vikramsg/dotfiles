// Package opencode is OpenCode's API as mux-split-go uses it: forking a session and adding
// a message to the fork. Every call goes through `opencode api`.
package opencode

import (
	"context"
	"encoding/json"
	"errors"
	"net/url"
	"strings"

	"mux_split_go/internal/pane"
	"mux_split_go/internal/runner"
)

// Client calls `opencode api` with Program, on Server or, when nil, the shared local
// service.
type Client struct {
	Runner  runner.Runner
	Program string
	Server  *url.URL
}

func (c Client) post(ctx context.Context, apiPath, body string, reply any) error {
	argv := []string{c.Program}
	if c.Server != nil {
		argv = append(argv, "--server", c.Server.String())
	}
	argv = append(argv, "api", "post", apiPath, "--data", body)
	return runner.JSON(ctx, c.Runner, argv, reply)
}

// Fork forks all of the session.
func (c Client) Fork(ctx context.Context, parentID string) (pane.Fork, error) {
	var reply struct {
		Data struct {
			ID       string `json:"id"`
			Location struct {
				Directory string `json:"directory"`
			} `json:"location"`
		} `json:"data"`
	}
	if err := c.post(ctx, "/api/session/"+escape(parentID)+"/fork", "{}", &reply); err != nil {
		return pane.Fork{}, err
	}
	if reply.Data.ID == "" || reply.Data.Location.Directory == "" {
		return pane.Fork{}, errors.New("opencode's fork reply has no session ID or directory")
	}
	return pane.Fork{ID: reply.Data.ID, Directory: reply.Data.Location.Directory}, nil
}

// Admit adds a user message to the fork and starts its turn. OpenCode admits it and
// returns without waiting for a reply.
func (c Client) Admit(ctx context.Context, forkID, text string) error {
	var body strings.Builder
	encoder := json.NewEncoder(&body)
	encoder.SetEscapeHTML(false)
	if err := encoder.Encode(struct {
		Text   string `json:"text"`
		Resume bool   `json:"resume"`
	}{text, true}); err != nil {
		return err
	}
	var reply json.RawMessage
	return c.post(ctx, "/api/session/"+escape(forkID)+"/prompt", strings.TrimSuffix(body.String(), "\n"), &reply)
}

// escape percent-encodes every byte of a path segment except A-Z, a-z, 0-9 and `_.-~`.
func escape(segment string) string {
	var b strings.Builder
	const hex = "0123456789ABCDEF"
	for i := 0; i < len(segment); i++ {
		c := segment[i]
		if c >= 'a' && c <= 'z' || c >= 'A' && c <= 'Z' || c >= '0' && c <= '9' || strings.IndexByte("_.-~", c) >= 0 {
			b.WriteByte(c)
			continue
		}
		b.WriteByte('%')
		b.WriteByte(hex[c>>4])
		b.WriteByte(hex[c&15])
	}
	return b.String()
}
