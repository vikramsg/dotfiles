// Package opencode is OpenCode's HTTP API as mux-split-go uses it: forking a session and
// adding a message to the fork.
package opencode

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"strings"

	"mux_split_go/internal/pane"
)

// Endpoint is an OpenCode server's root URL, with only its scheme and host, and the Basic
// credentials it takes, if any. The API is at the root whatever path, query or fragment
// the server's URL has, as `opencode api --server` calls it.
type Endpoint struct {
	root url.URL
	auth *url.Userinfo
}

// LocalService is OpenCode's shared local service, as the service file under stateHome
// (XDG_STATE_HOME or ~/.local/state) names it. It takes Basic auth as user "opencode".
func LocalService(stateHome string) (Endpoint, error) {
	file := filepath.Join(stateHome, "opencode", "service.json")
	data, err := os.ReadFile(file)
	if err != nil {
		return Endpoint{}, fmt.Errorf("cannot read OpenCode's local service file: %w", err)
	}
	var service struct {
		URL      string `json:"url"`
		Password string `json:"password"`
	}
	if err := json.Unmarshal(data, &service); err != nil {
		return Endpoint{}, fmt.Errorf("OpenCode's local service file %s is not JSON: %w", file, err)
	}
	base, err := url.Parse(service.URL)
	if err != nil || base.Scheme != "http" && base.Scheme != "https" || base.Host == "" || service.Password == "" {
		return Endpoint{}, fmt.Errorf("OpenCode's local service file %s has no http URL or password", file)
	}
	return Endpoint{root: url.URL{Scheme: base.Scheme, Host: base.Host}, auth: url.UserPassword("opencode", service.Password)}, nil
}

// RemoteServer is the server a TUI reaches with --server. Credentials in the URL become
// Basic auth and are left out of the root, so no error quotes them.
func RemoteServer(u *url.URL) Endpoint {
	return Endpoint{root: url.URL{Scheme: u.Scheme, Host: u.Host}, auth: u.User}
}

// Client calls Endpoint's API through HTTP. One HTTP client serves every call, so they
// share a kept-alive connection.
type Client struct {
	HTTP     *http.Client
	Endpoint Endpoint
}

func (c Client) post(ctx context.Context, apiPath string, body []byte, reply any) error {
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, c.Endpoint.root.String()+apiPath, bytes.NewReader(body))
	if err != nil {
		return err
	}
	req.Header.Set("Content-Type", "application/json")
	if c.Endpoint.auth != nil {
		password, _ := c.Endpoint.auth.Password()
		req.SetBasicAuth(c.Endpoint.auth.Username(), password)
	}
	resp, err := c.HTTP.Do(req)
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	// Reading to the end lets the next call reuse the connection.
	data, err := io.ReadAll(resp.Body)
	if err != nil {
		return err
	}
	if resp.StatusCode < 200 || resp.StatusCode > 299 {
		return failure(resp.StatusCode, data)
	}
	// A followed redirect, such as to a login page, answers another request than this one.
	if resp.Request.Method != req.Method || resp.Request.URL.String() != req.URL.String() {
		return fmt.Errorf("OpenCode redirected %s to %s instead of answering it", apiPath, resp.Request.URL.Path)
	}
	if reply == nil {
		return nil
	}
	return json.Unmarshal(data, reply)
}

// failure is OpenCode's message for a failed call, else its reply, else the status alone.
func failure(status int, body []byte) error {
	var reply struct {
		Message string `json:"message"`
	}
	message := strings.TrimSpace(string(body))
	if json.Unmarshal(body, &reply) == nil && reply.Message != "" {
		message = reply.Message
	}
	if message == "" {
		return fmt.Errorf("OpenCode replied HTTP %d", status)
	}
	return fmt.Errorf("%s (OpenCode HTTP %d)", message, status)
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
	if err := c.post(ctx, "/api/session/"+escape(parentID)+"/fork", []byte("{}"), &reply); err != nil {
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
	var body bytes.Buffer
	encoder := json.NewEncoder(&body)
	encoder.SetEscapeHTML(false)
	if err := encoder.Encode(struct {
		Text   string `json:"text"`
		Resume bool   `json:"resume"`
	}{text, true}); err != nil {
		return err
	}
	// Nothing in the reply is used, so its body is not parsed.
	return c.post(ctx, "/api/session/"+escape(forkID)+"/prompt", bytes.TrimSuffix(body.Bytes(), []byte("\n")), nil)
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
