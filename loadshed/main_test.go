package main

import (
	"encoding/json"
	"net/http/httptest"
	"testing"
	"time"
)

func TestSnapshotExpiresReportWithoutTraffic(t *testing.T) {
	observedAt := time.Now().Add(-reportTTL)
	p := newPolicy(observedAt, 10)
	tenant := key{Route: "ingest", Tenant: "flash"}
	p.record(observedAt, tenant, traffic{Requests: 1})
	p.sample(observedAt, 0.95)
	if !p.blocked[tenant] {
		t.Fatal("hot sample did not block the tenant")
	}

	response := httptest.NewRecorder()
	l := &limiter{p: p}
	l.snapshot(response, httptest.NewRequest("GET", "/", nil))
	var state struct {
		CPU     *float64
		Traffic []struct {
			Requests int64
			Blocked  bool
		}
	}
	if err := json.Unmarshal(response.Body.Bytes(), &state); err != nil {
		t.Fatal(err)
	}
	if state.CPU != nil || len(state.Traffic) != 1 || state.Traffic[0].Requests != 1 || state.Traffic[0].Blocked {
		t.Fatalf("snapshot should release the tenant and keep its traffic count: %s", response.Body)
	}
}
