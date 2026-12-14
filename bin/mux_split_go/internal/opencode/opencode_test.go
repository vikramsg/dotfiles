package opencode

import (
	"context"
	"net/url"
	"slices"
	"testing"

	"mux_split_go/internal/pane"
	"mux_split_go/internal/runner/runnertest"
)

func TestForkAndAdmitCallOpenCodeAPI(t *testing.T) {
	remote, _ := url.Parse("http://host:1234/")
	tests := []struct {
		name   string
		server *url.URL
		prefix []string
	}{
		{"shared", nil, []string{"/bin/opencode"}},
		{"remote", remote, []string{"/bin/opencode", "--server", "http://host:1234/"}},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			api := append(slices.Clone(tt.prefix), "api", "post")
			forkCall := append(slices.Clone(api), "/api/session/ses%20a%2F..%3Fx/fork", "--data", "{}")
			admitCall := append(slices.Clone(api), "/api/session/ses_fork/prompt", "--data", `{"text":"wait <here> & \"now\"","resume":true}`)
			fake := runnertest.New(t).
				On(forkCall, runnertest.Out(`{"data":{"id":"ses_fork","location":{"directory":"/work with spaces"}}}`)).
				On(admitCall, runnertest.Out(`{"data":{}}`))
			client := Client{Runner: fake, Program: "/bin/opencode", Server: tt.server}

			fork, err := client.Fork(context.Background(), "ses a/..?x")
			if err != nil || fork != (pane.Fork{ID: "ses_fork", Directory: "/work with spaces"}) {
				t.Fatalf("Fork = %v, %v", fork, err)
			}
			if err := client.Admit(context.Background(), fork.ID, `wait <here> & "now"`); err != nil {
				t.Fatalf("Admit: %v", err)
			}
		})
	}
}

func TestFailuresCarryOpenCodesMessage(t *testing.T) {
	fake := runnertest.New(t).
		On([]string{"oc", "api", "post", "/api/session/ses_a/fork", "--data", "{}"}, runnertest.Fail("HTTP 404")).
		On([]string{"oc", "api", "post", "/api/session/ses_b/fork", "--data", "{}"}, runnertest.Out(`{"data":{"id":"ses_c"}}`))
	client := Client{Runner: fake, Program: "oc"}
	if _, err := client.Fork(context.Background(), "ses_a"); err == nil || err.Error() != "HTTP 404" {
		t.Errorf("Fork error = %v", err)
	}
	if _, err := client.Fork(context.Background(), "ses_b"); err == nil {
		t.Error("Fork accepted a reply without a directory")
	}
}
