package main

import (
	"slices"
	"strconv"
	"testing"
	"time"
)

func at(sec int) time.Time { return time.Unix(int64(sec), 0) }

func TestGrowth(t *testing.T) {
	p := newPolicy(at(0), 60)
	big, spike := key{"ingest", "steady"}, key{"ingest", "spike"}
	p.record(at(20), big, traffic{100, 10000})
	p.record(at(20), spike, traffic{2, 10})
	p.record(at(80), big, traffic{100, 10000})
	p.record(at(80), spike, traffic{2, 1000})
	for _, tc := range []struct {
		sec  int
		want []key
	}{{80, []key{big, spike}}, {121, []key{spike, big}}, {201, nil}} {
		if got := p.candidates(at(tc.sec)); !slices.Equal(got, tc.want) {
			t.Fatalf("at %d: %v", tc.sec, got)
		}
	}
}

func TestWidenHoldRelease(t *testing.T) {
	p := newPolicy(at(0), 60)
	for n := range 9 {
		p.record(at(0), key{"route", strconv.Itoa(n)}, traffic{Requests: int64(n + 1)})
	}
	for n := range 22 {
		p.sample(at(n), 1)
		if len(p.blocked) != 1<<(n/7) {
			t.Fatalf("at %d: %v", n, p.blocked)
		}
	}
	p.sample(at(22), 0.3)
	if len(p.blocked) != 8 {
		t.Fatal("early release")
	}
	p.sample(at(23), 0.3)
	if len(p.blocked) != 0 || p.next != 1 {
		t.Fatal("failed to release")
	}
}

func TestReportTTL(t *testing.T) {
	p := newPolicy(at(0), 60)
	p.record(at(0), key{"route", "tenant"}, traffic{Requests: 1})
	p.sample(at(0), 1)
	for range 100 {
		p.sample(at(0).Add(200*time.Millisecond), 0)
	}
	p.expire(at(5))
	if p.cpu != 1 || len(p.blocked) != 1 {
		t.Fatal("reports must refresh TTL without oversampling")
	}
	p.expire(at(5).Add(200 * time.Millisecond))
	if !p.report.IsZero() || len(p.blocked) != 0 {
		t.Fatal("expired report")
	}
	p.sample(at(6), 0.1)
	if p.cpu != 0.1 {
		t.Fatal("stale EWMA")
	}
}

func TestORCA(t *testing.T) {
	for _, v := range []string{"0", "0.85", "1", "true", "\"0.5\"", "-1", "1.01", "NaN", "null"} {
		want, err := strconv.ParseFloat(v, 64)
		cpu, ok := reportedCPU(`JSON {"cpu_utilization":` + v + "}")
		if ok != (err == nil && want >= 0 && want <= 1) || (ok && cpu != want) {
			t.Fatal(v)
		}
	}
	for _, v := range []string{"", "JSON []", "JSON {", `JSON {"rps_fractional":1}`, "TEXT cpu_utilization=1"} {
		if _, ok := reportedCPU(v); ok {
			t.Fatal(v)
		}
	}
}
