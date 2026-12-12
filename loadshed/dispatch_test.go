package main

import (
	"context"
	"testing"

	descriptor "github.com/envoyproxy/go-control-plane/envoy/extensions/common/ratelimit/v3"
	rls "github.com/envoyproxy/go-control-plane/envoy/service/ratelimit/v3"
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
	d := &dispatcher{RateLimitServiceServer: base}
	for _, tc := range []struct {
		domain, route string
		want          *recordingService
	}{
		{"poc/example/https", "app-ingest", base},
		{"poc/example/http", "ingest-extra", base},
		{"poc/example/load", "other", base},
		{"other", "profile", base},
	} {
		id := "httproute/poc/" + tc.route + "/rule/0"
		r := &rls.RateLimitRequest{Domain: tc.domain, HitsAddend: 7, Descriptors: []*descriptor.RateLimitDescriptor{{Entries: []*descriptor.RateLimitDescriptor_Entry{{Key: id, Value: id}}}}}
		out, err := d.ShouldRateLimit(t.Context(), r)
		if err != nil || tc.want.got != r || out != tc.want.reply {
			t.Fatal(tc, err)
		}
	}
}
