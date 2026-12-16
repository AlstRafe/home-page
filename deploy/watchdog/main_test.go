package main

import (
	"encoding/json"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"testing"
	"time"
)

func ptr(f float64) *float64 { return &f }
func ms(n int) *int          { return &n }

// The same cases as the Python watchdog's tests (tests/test_deploy.py WatchdogTest) had.
func TestThreeFailedMinutesInARowRestartTheServerOnce(t *testing.T) {
	state, now := map[string]any{}, 1_000_000.0
	var actions []string
	for minute := range 4 {
		var action string
		state, action = Step(state, now+60*float64(minute), ptr(600), false, "TimeoutError")
		actions = append(actions, action)
	}
	if got := actions; len(got) != 4 || got[0] != "count" || got[1] != "count" || got[2] != "restart" || got[3] != "count" {
		t.Fatalf("actions %v", got)
	}
	if n := len(state["restarts"].([]any)); n != 1 {
		t.Fatalf("restarts %d", n)
	}
	if why := state["last_restart"].(map[string]any)["why"]; why != "TimeoutError" {
		t.Fatalf("why %v", why)
	}
	state, action := Step(state, now+300, ptr(600), false, "")
	if action != "ok" || num(state["fails"]) != 0 {
		t.Fatalf("%s %v", action, state["fails"])
	}
	if _, has := state["problem"]; has {
		t.Fatal("problem kept")
	}
}

func TestAStartingServerOrADeployIsLeftAlone(t *testing.T) {
	state := map[string]any{"fails": 2.0}
	if _, a := Step(state, 1, ptr(30), false, "x"); a != "wait" {
		t.Fatal("still starting:", a)
	}
	if _, a := Step(state, 1, ptr(600), true, "x"); a != "wait" {
		t.Fatal("sites-update running:", a)
	}
	next, a := Step(state, 1, nil, false, "x") // stopped: systemd starts it
	if a != "wait" || num(next["fails"]) != 0 {
		t.Fatal("stopped:", a, next["fails"])
	}
	if num(state["fails"]) != 2 {
		t.Fatal("the old state was changed")
	}
}

func TestNoMoreThanThreeRestartsAnHour(t *testing.T) {
	now := 10_000.0
	state := map[string]any{"fails": 2.0, "restarts": []any{now - 3000, now - 2000, now - 1000}}
	if _, a := Step(state, now, ptr(600), false, "x"); a != "count" {
		t.Fatal(a)
	}
	state = map[string]any{"fails": 2.0, "restarts": []any{now - 4000, now - 2000, now - 1000}} // the oldest is over an hour ago
	if _, a := Step(state, now, ptr(600), false, "x"); a != "restart" {
		t.Fatal(a)
	}
}

func TestEveryAnswerButAPageIsAProblem(t *testing.T) {
	ok := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { w.Write([]byte("User-agent: *")) }))
	defer ok.Close()
	if p := Answers(ok.URL); p != "" {
		t.Fatal(p)
	}
	bad := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { w.WriteHeader(502) }))
	defer bad.Close()
	if p := Answers(bad.URL); p != "HTTP 502" {
		t.Fatal(p)
	}
	slow := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { time.Sleep(300 * time.Millisecond) }))
	defer slow.Close()
	old := Timeout
	Timeout = 50 * time.Millisecond
	defer func() { Timeout = old }()
	if p := Answers(slow.URL); p != "TimeoutError: timed out" {
		t.Fatal(p)
	}
	l, _ := net.Listen("tcp", "127.0.0.1:0")
	addr := l.Addr().String()
	l.Close()
	if p := Answers("http://" + addr + "/robots.txt"); p != "ConnectionRefusedError" {
		t.Fatal(p)
	}
}

// The same cases as tests/test_health.py RecordTests had: what /status reads.
var NOW = float64(time.Date(2026, 12, 7, 12, 0, 0, 0, jst).Unix())

const VAL = "homepage-val.service"

func history(minutes int, downFrom int) map[string]any {
	data := map[string]any{}
	for back := minutes; back > 0; back-- {
		if downFrom >= 0 && back <= downFrom {
			Record(data, VAL, NOW-float64(back*60), "TimeoutError: timed out", nil)
		} else {
			Record(data, VAL, NOW-float64(back*60), "", ms(20))
		}
	}
	return data
}

func asJSON(v any) string {
	b, _ := json.Marshal(v)
	return string(b)
}

func TestCountsPerJSTDayAndOpensAnOutageAfterTwoFailedMinutes(t *testing.T) {
	data := history(10, 3)
	item := data["units"].(map[string]any)[VAL].(map[string]any)
	if got := asJSON(item["days"]); got != `{"2026-12-07":[7,10,140]}` {
		t.Fatal(got)
	}
	want := asJSON(map[string]any{"t": NOW - 60, "ok": false, "ms": nil, "why": "TimeoutError: timed out"})
	if got := asJSON(item["last"]); got != want {
		t.Fatal(got)
	}
	outages := data["outages"].([]any)
	if len(outages) != 1 || outages[0].(map[string]any)["end"] != nil || outages[0].(map[string]any)["start"] != NOW-180 {
		t.Fatal(asJSON(outages)) // from the first failed minute
	}
	Record(data, VAL, NOW, "", ms(15))
	if outages[0].(map[string]any)["end"] != NOW {
		t.Fatal(asJSON(outages))
	}
	if _, has := item["since"]; has {
		t.Fatal("since kept")
	}
}

func TestOneFailedMinuteIsNoOutageAndOldDaysGo(t *testing.T) {
	data := history(5, 1)
	Record(data, VAL, NOW, "", ms(10))
	if got := asJSON(data["outages"]); got != "[]" {
		t.Fatal(got)
	}
	for day := range 100 {
		Record(data, VAL, NOW-float64(day*86400), "", ms(10))
	}
	if n := len(data["units"].(map[string]any)[VAL].(map[string]any)["days"].(map[string]any)); n != KeepDays {
		t.Fatal(n)
	}
}

func TestTheFilesAreReadableByTheSitesAccountAndSurviveARoundTrip(t *testing.T) {
	path := filepath.Join(t.TempDir(), "uptime.json")
	data := history(4, 2)
	if err := Save(data, path, false); err != nil {
		t.Fatal(err)
	}
	info, _ := os.Stat(path)
	if info.Mode().Perm()&0o044 != 0o044 {
		t.Fatal(info.Mode())
	}
	if got, want := asJSON(Load(path)), asJSON(data); got != want {
		t.Fatalf("%s\n%s", got, want)
	}
	os.WriteFile(path, []byte("[1, 2"), 0o644)
	if len(Load(path)) != 0 {
		t.Fatal("a broken file is an empty state")
	}
}

func TestParseShow(t *testing.T) {
	out := "Id=caddy.service\nActiveState=active\nActiveEnterTimestamp=@1797437278\nUnitFileState=enabled\n\n" +
		"Id=homepage-y2.service\nActiveState=inactive\nActiveEnterTimestamp=\nUnitFileState=disabled\n"
	units := ParseShow(out)
	c := units["caddy.service"]
	if c.Active != "active" || c.Since != 1797437278 || c.Enabled != "enabled" {
		t.Fatalf("%+v", c)
	}
	if age := c.Age(1797437278 + 30); age == nil || *age != 30 {
		t.Fatal(age)
	}
	if units["homepage-y2.service"].Age(1e9) != nil {
		t.Fatal("an inactive unit has no age")
	}
}

// One run end to end with a made-up systemd and servers: what the files say afterwards.
func TestRun(t *testing.T) {
	dir := t.TempDir()
	State, Uptime = filepath.Join(dir, "watchdog.json"), filepath.Join(dir, "uptime.json")
	up := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {}))
	defer up.Close()
	oldSites, oldCtl := Sites, Systemctl
	defer func() { Sites, Systemctl = oldSites, oldCtl }()
	Sites = [][2]string{{VAL, up.URL}, {"homepage-y2.service", up.URL}}
	var calls [][]string
	started := float64(time.Now().Unix() - 600)
	Systemctl = func(args ...string) string {
		calls = append(calls, args)
		if args[0] != "show" {
			return ""
		}
		return "Id=caddy.service\nActiveState=failed\n\nId=sites-update.service\nActiveState=inactive\n\n" +
			"Id=homepage.service\nActiveState=active\nActiveEnterTimestamp=@" + itoa(started) + "\n\n" +
			"Id=" + VAL + "\nActiveState=active\nActiveEnterTimestamp=@" + itoa(started) + "\nUnitFileState=enabled\n\n" +
			"Id=homepage-y2.service\nActiveState=inactive\nUnitFileState=disabled\n"
	}
	if err := run(); err != nil {
		t.Fatal(err)
	}
	if len(calls) != 2 || calls[1][0] != "start" || calls[1][1] != "caddy.service" {
		t.Fatalf("one show for every unit, then Caddy started again: %v", calls)
	}
	state := Load(State)
	sites := state["sites"].(map[string]any)
	if _, has := sites["homepage-y2.service"]; has || sites[VAL] == nil {
		t.Fatal("only enabled sites are checked:", asJSON(sites))
	}
	units := Load(Uptime)["units"].(map[string]any)
	if units[VAL] == nil || units[Main] == nil {
		t.Fatal(asJSON(units))
	}
	if last := units[VAL].(map[string]any)["last"].(map[string]any); last["ok"] != true {
		t.Fatal(asJSON(last))
	}
}

func itoa(f float64) string { b, _ := json.Marshal(int64(f)); return string(b) }
