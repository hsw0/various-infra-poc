package main

import (
	"context"
	"testing"
	"time"

	descriptor "github.com/envoyproxy/go-control-plane/envoy/extensions/common/ratelimit/v3"
	rls "github.com/envoyproxy/go-control-plane/envoy/service/ratelimit/v3"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"
)

type recordingService struct {
	rls.UnimplementedRateLimitServiceServer
	got   *rls.RateLimitRequest
	reply *rls.RateLimitResponse
}

func (s *recordingService) ShouldRateLimit(_ context.Context, r *rls.RateLimitRequest) (*rls.RateLimitResponse, error) {
	s.got = r
	return s.reply, nil
}

func TestDispatch(t *testing.T) {
	base := &recordingService{reply: &rls.RateLimitResponse{OverallCode: rls.RateLimitResponse_OVER_LIMIT}}
	quota := &recordingService{reply: &rls.RateLimitResponse{OverallCode: rls.RateLimitResponse_OK}}
	d := &dispatcher{RateLimitServiceServer: base, quota: quota}
	for _, tc := range []struct {
		domain, route string
		want          *recordingService
	}{
		{"poc-gateway/example/https", "app-ingest", base},
		{"poc-gateway/example/http", "ingest-extra", base},
		{"poc-gateway/example/https", "app-profile", base},
		{"other", "profile", base},
		{"app-quota", "app-static", quota},
	} {
		id := "httproute/poc-gateway/" + tc.route + "/rule/0"
		r := &rls.RateLimitRequest{Domain: tc.domain, HitsAddend: 7, Descriptors: []*descriptor.RateLimitDescriptor{{Entries: []*descriptor.RateLimitDescriptor_Entry{{Key: id, Value: id}}}}}
		out, err := d.ShouldRateLimit(t.Context(), r)
		if err != nil || tc.want.got != r || out != tc.want.reply {
			t.Fatal(tc, err)
		}
	}
	id := "httproute/poc-gateway/ingest/rule/0"
	r := &rls.RateLimitRequest{Domain: "poc-gateway/example/https", Descriptors: []*descriptor.RateLimitDescriptor{{Entries: []*descriptor.RateLimitDescriptor_Entry{{Key: id, Value: id}, {Key: "rule-0-match-0", Value: "flash"}}}}}
	if _, err := d.ShouldRateLimit(t.Context(), r); status.Code(err) != codes.Unavailable {
		t.Fatal(err)
	}
	l := &limiter{p: newPolicy(time.Now(), 60)}
	d.replace(t.Context(), l)
	defer d.replace(t.Context(), nil)
	out, err := d.ShouldRateLimit(t.Context(), r)
	if err != nil || out.OverallCode != rls.RateLimitResponse_OK || len(l.p.buckets) != 1 {
		t.Fatal(out, err)
	}
}
