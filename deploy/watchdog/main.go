// Command watchdog restarts the sites' servers when they stop answering (sites-watchdog.timer, root, every minute).
//
// It asks each server for /robots.txt (the cheapest page; the VM's Caddy is not in the way). Three failed minutes
// in a row and that server is restarted with `systemctl restart`. A server that just started (startup takes up to
// about 45 s on the small VM), or a deploy in progress (sites-update.service running), is left alone and the count
// starts again. At most RestartsPerHour restarts an hour, so a server that does not come back (a broken push) is not
// restarted forever; the external check (.github/workflows/uptime.yml) then says so. Caddy is started again if it
// stopped.
//
// What it did goes to the journal (journalctl -u sites-watchdog) and to state/watchdog.json, which diag.py includes
// in /_ops. Every answer (or the lack of one) is also counted per JST day in state/uptime.json, with the outages of
// two minutes and more: the public /status page (homepage/health.py) reads it.
//
// Go, not Python (2026-12-17): it runs 1,440 times a day on a VM with an eighth of a CPU, and each run used to start
// Python and call systemctl about 13 times. Now it is one small binary and one `systemctl show` for every unit.
// The binaries in deploy/bin/ are built by CI from this source (deploy/watchdog/build.sh); the VM never builds.
package main

import (
	"bufio"
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"math"
	"net"
	"os"
	"os/exec"
	"path/filepath"
	"slices"
	"strconv"
	"strings"
	"syscall"
	"time"
)

// Paths and limits; the same names as the Python watchdog it replaces.
var (
	State  = "/srv/sites/state/watchdog.json"
	Uptime = "/srv/sites/state/uptime.json"
)

const (
	// KeepDays of counts are kept in the uptime file (the page shows 90), and KeepOutages outages.
	KeepDays    = 92
	KeepOutages = 30
	// OutageFails failed checks in a row (one a minute) make an outage.
	OutageFails = 2
	// Fails failed checks in a row (one a minute) before a restart.
	Fails = 3
	// Grace: a server younger than this (seconds) is still starting: not checked.
	Grace           = 180
	RestartsPerHour = 3
	Main            = "homepage.service"
	MainURL         = "http://127.0.0.1:5000/robots.txt"
)

// Timeout of one check. The VM stalls for a few seconds now and then; that is not "down".
var Timeout = 20 * time.Second

// Sites are the sites' own processes (homepage/split.py) and where each answers; checked the same way, each on its own.
var Sites = [][2]string{
	{"homepage-news.service", "http://127.0.0.1:5001/robots.txt"},
	{"homepage-val.service", "http://127.0.0.1:5002/robots.txt"},
	{"homepage-y2.service", "http://127.0.0.1:5003/robots.txt"},
}

var jst = time.FixedZone("JST", 9*3600)

// Answers is "" when the server answered with a page, otherwise why not ("HTTP 502", "TimeoutError: timed out",
// "ConnectionRefusedError": the words homepage/health.py turns into plain language). url is http://host:port/path;
// a plain HTTP/1.0 request is all it takes (net/http would make the binary three times as big).
func Answers(url string) string {
	hostPath := strings.TrimPrefix(url, "http://")
	host, path, _ := strings.Cut(hostPath, "/")
	deadline := time.Now().Add(Timeout)
	conn, err := net.DialTimeout("tcp", host, Timeout)
	if err != nil {
		return why(err)
	}
	defer conn.Close()
	conn.SetDeadline(deadline)
	if _, err := fmt.Fprintf(conn, "GET /%s HTTP/1.0\r\nHost: %s\r\nUser-Agent: sites-watchdog\r\n\r\n", path, host); err != nil {
		return why(err)
	}
	head, err := bufio.NewReader(conn).ReadString('\n')
	if err != nil {
		return why(err)
	}
	// "HTTP/1.1 200 OK"
	fields := strings.Fields(head)
	if len(fields) < 2 || !strings.HasPrefix(fields[0], "HTTP/") {
		return "BadStatusLine: " + limit(strings.TrimSpace(head), 100)
	}
	if fields[1] != "200" {
		return "HTTP " + fields[1]
	}
	return ""
}

func why(err error) string {
	var ne net.Error
	switch {
	case errors.As(err, &ne) && ne.Timeout():
		return "TimeoutError: timed out"
	case errors.Is(err, syscall.ECONNREFUSED):
		return "ConnectionRefusedError"
	case errors.Is(err, io.EOF):
		return "RemoteDisconnected: the server closed the connection"
	default:
		return limit("URLError: "+err.Error(), 200)
	}
}

func limit(s string, n int) string {
	if len(s) <= n {
		return s
	}
	return strings.ToValidUTF8(s[:n], "")
}

// Unit is what systemd says about one unit.
type Unit struct {
	Active  string  // ActiveState: active, activating, inactive, failed...
	Since   float64 // when it became active (epoch seconds), 0 when unknown
	Enabled string  // UnitFileState: enabled, disabled, "" when there is no such unit
}

// Age is the seconds since the unit became active, or nil when it is not active.
func (u Unit) Age(now float64) *float64 {
	if u.Active != "active" || u.Since == 0 {
		return nil
	}
	age := now - u.Since
	return &age
}

// ParseShow reads `systemctl show --timestamp=unix -p Id,ActiveState,ActiveEnterTimestamp,UnitFileState a b...`:
// one block of KEY=value lines per unit, blocks parted by an empty line.
func ParseShow(out string) map[string]Unit {
	units := map[string]Unit{}
	var id string
	var u Unit
	flush := func() {
		if id != "" {
			units[id] = u
		}
		id, u = "", Unit{}
	}
	sc := bufio.NewScanner(strings.NewReader(out))
	for sc.Scan() {
		line := sc.Text()
		if line == "" {
			flush()
			continue
		}
		key, value, _ := strings.Cut(line, "=")
		switch key {
		case "Id":
			id = value
		case "ActiveState":
			u.Active = value
		case "UnitFileState":
			u.Enabled = value
		case "ActiveEnterTimestamp":
			if t, err := strconv.ParseFloat(strings.TrimPrefix(value, "@"), 64); err == nil {
				u.Since = t
			}
		}
	}
	flush()
	return units
}

// Systemctl runs systemctl (a variable, for the tests).
var Systemctl = func(args ...string) string {
	out, _ := exec.Command("systemctl", args...).Output()
	return strings.TrimSpace(string(out))
}

func show(names ...string) map[string]Unit {
	args := append([]string{"show", "--timestamp=unix", "-p", "Id,ActiveState,ActiveEnterTimestamp,UnitFileState"}, names...)
	return ParseShow(Systemctl(args...) + "\n")
}

// Load reads a JSON object; anything else (no file, broken file) is an empty one.
func Load(path string) map[string]any {
	data, err := os.ReadFile(path)
	if err != nil {
		return map[string]any{}
	}
	var state map[string]any
	if json.Unmarshal(data, &state) != nil || state == nil {
		return map[string]any{}
	}
	return state
}

// Save writes the file whole (a reader never sees half of it), readable by the sites' account (this runs as root).
func Save(state map[string]any, path string, indent bool) error {
	var buf bytes.Buffer
	enc := json.NewEncoder(&buf)
	enc.SetEscapeHTML(false)
	if indent {
		enc.SetIndent("", " ")
	}
	if err := enc.Encode(state); err != nil {
		return err
	}
	tmp := strings.TrimSuffix(path, filepath.Ext(path)) + ".tmp"
	if err := os.WriteFile(tmp, bytes.TrimRight(buf.Bytes(), "\n"), 0o644); err != nil {
		return err
	}
	if err := os.Chmod(tmp, 0o644); err != nil {
		return err
	}
	return os.Rename(tmp, path)
}

func dict(v any) map[string]any {
	if m, ok := v.(map[string]any); ok {
		return m
	}
	return map[string]any{}
}

func num(v any) float64 {
	switch x := v.(type) {
	case float64:
		return x
	case int:
		return float64(x)
	case bool:
		if x {
			return 1
		}
	}
	return 0
}

// round is Python's round() for the epochs kept (half to even).
func round(x float64) float64 { return math.RoundToEven(x) }

// Record counts one check of unit in data (state/uptime.json):
//
//	{"units": {unit: {"days": {"2026-12-07": [answered, checks, total ms of the answered]},
//	                  "last": {"t", "ok", "ms", "why"}, "fails": n, "since": t}},
//	 "outages": [{"unit", "start", "end" (null while it lasts), "why"}]}
//
// problem is "" for an answer; ms is nil when there was none.
func Record(data map[string]any, unit string, now float64, problem string, ms *int) map[string]any {
	units := dict(data["units"])
	data["units"] = units
	item := dict(units[unit])
	units[unit] = item
	days := dict(item["days"])
	item["days"] = days
	day := time.Unix(int64(math.Floor(now)), 0).In(jst).Format("2006-01-02")
	counts := []float64{0, 0, 0}
	if old, ok := days[day].([]any); ok {
		for i := 0; i < 3 && i < len(old); i++ {
			counts[i] = num(old[i])
		}
	}
	ok := problem == ""
	if ok {
		counts[0]++
		if ms != nil {
			counts[2] += float64(*ms)
		}
	}
	counts[1]++
	days[day] = []any{counts[0], counts[1], counts[2]}
	keys := make([]string, 0, len(days))
	for k := range days {
		keys = append(keys, k)
	}
	slices.Sort(keys)
	for _, old := range keys[:max(0, len(keys)-KeepDays)] {
		delete(days, old)
	}
	var why, msv any
	if !ok {
		why = problem
	} else if ms != nil {
		msv = *ms
	}
	item["last"] = map[string]any{"t": round(now), "ok": ok, "ms": msv, "why": why}
	outages, _ := data["outages"].([]any)
	var open map[string]any
	for i := len(outages) - 1; i >= 0; i-- {
		if o := dict(outages[i]); o["unit"] == unit && o["end"] == nil {
			open = o
			break
		}
	}
	if ok {
		item["fails"] = 0
		delete(item, "since")
		if open != nil {
			open["end"] = round(now)
		}
	} else {
		item["fails"] = num(item["fails"]) + 1
		if _, has := item["since"]; !has {
			item["since"] = round(now)
		}
		if num(item["fails"]) >= OutageFails && open == nil {
			outages = append(outages, map[string]any{"unit": unit, "start": item["since"], "end": nil, "why": problem})
		}
	}
	if len(outages) > KeepOutages {
		outages = outages[len(outages)-KeepOutages:]
	}
	if outages == nil {
		outages = []any{}
	}
	data["outages"] = outages
	return data
}

// Step gives the next state and what to do: "ok", "wait", "count" or "restart".
// age is nil when the unit is not active; problem is "" when it answered.
func Step(old map[string]any, now float64, age *float64, deploying bool, problem string) (map[string]any, string) {
	state := map[string]any{}
	for k, v := range old {
		state[k] = v
	}
	state["checked"] = now
	restarts := []any{}
	if list, ok := old["restarts"].([]any); ok {
		for _, t := range list {
			switch t.(type) {
			case float64, int:
				if f := num(t); now-f < 3600 {
					restarts = append(restarts, f)
				}
			}
		}
	}
	state["restarts"] = restarts
	if deploying || age == nil || *age < Grace {
		// 起動中・更新中・停止中（停止は systemd の Restart=always に任せる）は数えない
		state["fails"] = 0
		return state, "wait"
	}
	if problem == "" {
		state["fails"] = 0
		delete(state, "problem")
		return state, "ok"
	}
	state["fails"] = num(state["fails"]) + 1
	state["problem"] = problem
	if num(state["fails"]) < Fails {
		return state, "count"
	}
	if len(restarts) >= RestartsPerHour {
		return state, "count" // 再起動しても戻らない: 何度も繰り返さない（外からの監視が知らせる）
	}
	state["fails"] = 0
	state["restarts"] = append(restarts, now)
	state["last_restart"] = map[string]any{
		"at":  time.Unix(int64(now), 0).Local().Format("2006-01-02T15:04:05-0700"),
		"why": problem,
	}
	return state, "restart"
}

func epoch() float64 { return float64(time.Now().UnixNano()) / 1e9 }

func check(name, url string, unit Unit, state map[string]any, deploying bool, uptime map[string]any) map[string]any {
	age := unit.Age(epoch())
	eligible := age != nil && *age >= Grace && !deploying
	started := time.Now()
	problem := "inactive"
	if age != nil {
		problem = Answers(url)
	}
	ms := int(math.Round(float64(time.Since(started).Microseconds()) / 1000))
	if eligible || problem == "" || (age == nil && !deploying) {
		// 起動中・更新中に答えないのは数えない（訪問者から見て止まっているのは、止まった・答えないとき）
		Record(uptime, name, epoch(), problem, &ms)
	}
	seen := ""
	if eligible {
		seen = problem
	}
	state, action := Step(state, epoch(), age, deploying, seen)
	switch action {
	case "count":
		fmt.Printf("%s が答えません（%v 回目）: %s\n", name, state["fails"], problem)
	case "restart":
		fmt.Printf("%s が %d 分続けて答えないので再起動します: %s\n", name, Fails, problem)
		Systemctl("restart", name)
	}
	return state
}

func run() error {
	names := []string{"caddy.service", "sites-update.service", Main}
	for _, s := range Sites {
		names = append(names, s[0])
	}
	units := show(names...)
	if a := units["caddy.service"].Active; a != "active" && a != "activating" && a != "reloading" {
		fmt.Println("Caddy が止まっていたので起動します")
		Systemctl("start", "caddy.service")
	}
	a := units["sites-update.service"].Active
	deploying := a == "active" || a == "activating"
	state := Load(State)
	uptime := Load(Uptime)
	sites := dict(state["sites"])
	delete(state, "sites")
	state = check(Main, MainURL, units[Main], state, deploying, uptime)
	checked := map[string]any{}
	for _, s := range Sites {
		if units[s[0]].Enabled == "enabled" {
			checked[s[0]] = check(s[0], s[1], units[s[0]], dict(sites[s[0]]), deploying, uptime)
		}
	}
	state["sites"] = checked
	if err := Save(state, State, true); err != nil {
		return err
	}
	return Save(uptime, Uptime, false)
}

func main() {
	if len(os.Args) > 1 && os.Args[1] == "--version" {
		fmt.Println("watchdog (Go)")
		return
	}
	if err := run(); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
