package main

import (
	"context"
	"encoding/json"
	"net/http"
	"strings"
	"sync"
	"time"

	core "github.com/envoyproxy/go-control-plane/envoy/config/core/v3"
	rls "github.com/envoyproxy/go-control-plane/envoy/service/ratelimit/v3"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"
)

type limiter struct {
	rls.UnimplementedRateLimitServiceServer
	mu             sync.Mutex
	p              *policy
	collector      *collector
	ctx            context.Context
	startCollector sync.Once
	lastCompletion [][2]string
}

func (l *limiter) ShouldRateLimit(_ context.Context, r *rls.RateLimitRequest) (*rls.RateLimitResponse, error) {
	if (r.Domain != "poc/example/load" && r.Domain != "poc/example/http") || len(r.Descriptors) != 1 {
		return nil, status.Error(codes.InvalidArgument, "unexpected domain or descriptors")
	}
	d := r.Descriptors[0]
	e := d.GetEntries()
	complete := d.GetHitsAddend() != nil
	if len(e) != 2 && !(complete && len(e) == 3 && e[2].Key == "orca") {
		return nil, status.Error(codes.InvalidArgument, "unexpected descriptor entries")
	}
	path := strings.Split(e[0].Value, "/")
	if e[0].Key != e[0].Value || len(path) < 4 || path[0] != "httproute" || path[1] != "poc" || e[1].Key != "rule-0-match-0" {
		return nil, status.Error(codes.InvalidArgument, "unexpected route or selector")
	}
	k := key{path[2], e[1].Value}
	l.mu.Lock()
	defer l.mu.Unlock()
	now := time.Now()
	code := rls.RateLimitResponse_OK
	if complete {
		l.p.record(now, k, traffic{Bytes: int64(d.HitsAddend.Value)})
		l.lastCompletion = l.lastCompletion[:0]
		for _, entry := range e {
			l.lastCompletion = append(l.lastCompletion, [2]string{entry.Key, entry.Value})
		}
		if l.collector == nil && len(e) == 3 {
			if cpu, ok := reportedCPU(e[2].Value); ok {
				l.p.sample(now, cpu)
			}
		}
	} else {
		l.p.expire(now)
		l.p.record(now, k, traffic{Requests: 1})
		if l.collector != nil {
			l.startCollector.Do(func() { go l.collector.run(l) })
		}
		if l.p.blocked[k] {
			code = rls.RateLimitResponse_OVER_LIMIT
		}
	}
	out := &rls.RateLimitResponse{OverallCode: code, Statuses: []*rls.RateLimitResponse_DescriptorStatus{{Code: code}}}
	if code == rls.RateLimitResponse_OVER_LIMIT {
		out.ResponseHeadersToAdd = []*core.HeaderValue{{Key: "retry-after", Value: "2"}}
	}
	return out, nil
}

// The integration harness reads this snapshot between requests.
func (l *limiter) snapshot(w http.ResponseWriter, _ *http.Request) {
	l.mu.Lock()
	defer l.mu.Unlock()
	current, previous := l.p.totals(time.Now())
	for k, t := range previous {
		current.add(k, t)
	}
	type row struct {
		key
		traffic
		Blocked bool
	}
	rows := make([]row, 0, len(current))
	for k, t := range current {
		rows = append(rows, row{k, t, l.p.blocked[k]})
	}
	var cpu *float64
	if !l.p.report.IsZero() {
		cpu = &l.p.cpu
	}
	json.NewEncoder(w).Encode(map[string]any{"traffic": rows, "cpu": cpu, "completion": l.lastCompletion})
}
