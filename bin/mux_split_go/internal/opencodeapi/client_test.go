package opencodeapi

import (
	"context"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"sync/atomic"
	"testing"

	"mux_split_go/internal/pane"
)

// request is what the test server saw of one call.
type request struct {
	method, path, contentType, body string
	user, password                  string
	auth                            bool
}

// server answers each call with the next reply and records it; connections counts the TCP
// connections it accepted.
type server struct {
	*httptest.Server
	requests    []request
	connections atomic.Int32
}

type reply struct {
	status int
	body   string
}

func newServer(t *testing.T, replies ...reply) *server {
	t.Helper()
	s := &server{}
	s.Server = httptest.NewUnstartedServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		body, _ := io.ReadAll(r.Body)
		user, password, auth := r.BasicAuth()
		s.requests = append(s.requests, request{r.Method, r.URL.EscapedPath(), r.Header.Get("Content-Type"), string(body), user, password, auth})
		next := replies[0]
		replies = replies[1:]
		w.WriteHeader(next.status)
		io.WriteString(w, next.body)
	}))
	s.Config.ConnState = func(_ net.Conn, state http.ConnState) {
		if state == http.StateNew {
			s.connections.Add(1)
		}
	}
	s.Start()
	t.Cleanup(s.Close)
	return s
}

func stateHome(t *testing.T, service string) string {
	t.Helper()
	home := t.TempDir()
	if err := os.MkdirAll(filepath.Join(home, "opencode"), 0o700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(home, "opencode", "service.json"), []byte(service), 0o600); err != nil {
		t.Fatal(err)
	}
	return home
}

const forked = `{"data":{"id":"ses_fork","location":{"directory":"/work with spaces"}}}`

// localService is the endpoint a service file naming serverURL gives.
func localService(t *testing.T, serverURL string) Endpoint {
	t.Helper()
	e, err := LocalService(stateHome(t, `{"id":"x","version":"2","url":"`+serverURL+`","pid":1,"password":"s3cret"}`))
	if err != nil {
		t.Fatal(err)
	}
	return e
}

func TestForkAndAdmitPostToTheServerOnOneConnection(t *testing.T) {
	s := newServer(t, reply{200, forked}, reply{200, ""})
	// The API is at the root, whatever else the service's URL names.
	client := Client{HTTP: s.Client(), Endpoint: localService(t, s.URL+"/base?source=ui")}

	fork, err := client.Fork(context.Background(), "ses a/..?x")
	if err != nil || fork != (pane.Fork{ID: "ses_fork", Directory: "/work with spaces"}) {
		t.Fatalf("Fork = %v, %v", fork, err)
	}
	if err := client.Admit(context.Background(), fork.ID, `wait <here> & "now"`); err != nil {
		t.Fatalf("Admit: %v", err)
	}

	want := []request{
		{"POST", "/api/session/ses%20a%2F..%3Fx/fork", "application/json", "{}", "opencode", "s3cret", true},
		{"POST", "/api/session/ses_fork/prompt", "application/json", `{"text":"wait <here> & \"now\"","resume":true}`, "opencode", "s3cret", true},
	}
	if len(s.requests) != len(want) || s.requests[0] != want[0] || s.requests[1] != want[1] {
		t.Errorf("requests = %+v\nwant %+v", s.requests, want)
	}
	if n := s.connections.Load(); n != 1 {
		t.Errorf("connections = %d, want 1 kept alive for both calls", n)
	}
}

func TestFailuresCarryOpenCodesMessage(t *testing.T) {
	tests := []struct {
		name  string
		reply reply
		want  string
	}{
		{"JSON message", reply{404, `{"_tag":"SessionNotFoundError","message":"Session not found: ses_a"}`}, "Session not found: ses_a (OpenCode HTTP 404)"},
		{"text", reply{415, "Unsupported content-type\n"}, "Unsupported content-type (OpenCode HTTP 415)"},
		{"empty", reply{500, ""}, "OpenCode replied HTTP 500"},
		{"fork without a directory", reply{200, `{"data":{"id":"ses_c"}}`}, "OpenCode's fork reply has no session ID or directory"},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			s := newServer(t, tt.reply)
			client := Client{HTTP: s.Client(), Endpoint: localService(t, s.URL)}
			if _, err := client.Fork(context.Background(), "ses_a"); err == nil || err.Error() != tt.want {
				t.Errorf("Fork error = %v, want %q", err, tt.want)
			}
		})
	}
}

func TestAPromptRedirectedToALoginPageFails(t *testing.T) {
	s := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/api/session/ses_a/fork":
			io.WriteString(w, forked)
		case "/api/session/ses_fork/prompt":
			http.Redirect(w, r, "/login", http.StatusFound)
		default:
			io.WriteString(w, "<html>log in</html>")
		}
	}))
	t.Cleanup(s.Close)
	client := Client{HTTP: s.Client(), Endpoint: localService(t, s.URL)}
	fork, err := client.Fork(context.Background(), "ses_a")
	if err != nil {
		t.Fatalf("Fork: %v", err)
	}
	if err := client.Admit(context.Background(), fork.ID, "wait"); err == nil {
		t.Error("Admit accepted a login page")
	}
}

func TestLocalServiceNeedsAReadableServiceFile(t *testing.T) {
	tests := []struct {
		name    string
		service string
		want    string
	}{
		{"missing", "", "cannot read OpenCode's local service file"},
		{"not JSON", "{", "is not JSON"},
		{"no password", `{"url":"http://127.0.0.1:1"}`, "has no http URL or password"},
		{"no URL", `{"password":"p"}`, "has no http URL or password"},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			home := t.TempDir()
			if tt.service != "" {
				home = stateHome(t, tt.service)
			}
			if _, err := LocalService(home); err == nil || !strings.Contains(err.Error(), tt.want) {
				t.Errorf("LocalService error = %v, want %q", err, tt.want)
			}
		})
	}
}
