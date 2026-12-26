package main

import (
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"regexp"
	"testing"
	"time"
)

func TestPasswordFileWins(t *testing.T) {
	f := filepath.Join(t.TempDir(), "pw")
	if err := os.WriteFile(f, []byte("from-file\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	t.Setenv("DB_PASSWORD", "from-env")
	t.Setenv("DB_PASSWORD_FILE", f)
	c, err := loadConfig()
	if err != nil {
		t.Fatal(err)
	}
	if c.DBPassword != "from-file" {
		t.Fatalf("got %q, want from-file", c.DBPassword)
	}
}

func TestWorkDelay(t *testing.T) {
	t.Setenv("WORK_DELAY_MS", "250")
	c, err := loadConfig()
	if err != nil || c.WorkDelay != 250*time.Millisecond {
		t.Fatalf("got %v, %v", c.WorkDelay, err)
	}
	t.Setenv("WORK_DELAY_MS", "-1")
	if _, err := loadConfig(); err == nil {
		t.Fatal("negative delay must be rejected")
	}
}

func TestTicketCode(t *testing.T) {
	re := regexp.MustCompile(`^T4U-[0-9A-F]{8}$`)
	seen := map[string]bool{}
	for i := 0; i < 1000; i++ {
		c := ticketCode()
		if !re.MatchString(c) {
			t.Fatalf("bad code %q", c)
		}
		seen[c] = true
	}
	if len(seen) < 990 {
		t.Fatalf("codes are not random enough: %d unique of 1000", len(seen))
	}
}

func TestHealthzNeedsNoDependencies(t *testing.T) {
	w := &Worker{cfg: Config{Version: "1.0.0"}}
	rec := httptest.NewRecorder()
	w.routes().ServeHTTP(rec, httptest.NewRequest(http.MethodGet, "/healthz", nil))
	if rec.Code != http.StatusOK {
		t.Fatalf("healthz = %d", rec.Code)
	}
	rec = httptest.NewRecorder()
	w.routes().ServeHTTP(rec, httptest.NewRequest(http.MethodGet, "/version", nil))
	if rec.Body.String() != `{"version":"1.0.0"}` {
		t.Fatalf("version = %s", rec.Body.String())
	}
}
