// Package quota implements fixed-window limits for app.poc.localhost.
package quota

import (
	"context"
	"crypto/sha256"
	_ "embed"
	"fmt"
	"net/netip"
	"strconv"

	core "github.com/envoyproxy/go-control-plane/envoy/config/core/v3"
	rls "github.com/envoyproxy/go-control-plane/envoy/service/ratelimit/v3"
	"github.com/mediocregopher/radix/v4"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"
)

type key struct {
	route           string
	network         netip.Prefix
	tenant, subject string
}

type charge struct {
	key   key
	limit int // Zero counts accepted traffic without enforcing this key.
}

type quota struct {
	rls.UnimplementedRateLimitServiceServer
	client radix.Client
}

func New(client radix.Client) *quota { return &quota{client: client} }

func (k key) counter() string {
	prefix := "poc:quota:{" + k.route + "}:"
	if k.network.IsValid() {
		return prefix + "ip:" + k.network.String()
	}
	// Keep raw claims out of Valkey keys. The length separates arbitrary claim pairs.
	id := strconv.Itoa(len(k.tenant)) + ":" + k.tenant + k.subject
	return fmt.Sprintf("%sidentity:%x", prefix, sha256.Sum256([]byte(id)))
}

//go:embed admit.lua
var script string

var admission = radix.NewEvalScript(script)

func (q *quota) admit(ctx context.Context, charges []charge) (bool, error) {
	if q.client == nil {
		return false, status.Error(codes.Unavailable, "quota store not configured")
	}
	keys, limits := make([]string, len(charges)), make([]string, len(charges))
	for i, c := range charges {
		keys[i], limits[i] = c.key.counter(), strconv.Itoa(c.limit)
	}
	var allowed int
	if err := q.client.Do(ctx, admission.Cmd(&allowed, keys, limits...)); err != nil {
		return false, status.Error(codes.Unavailable, "quota store unavailable")
	}
	return allowed == 1, nil
}

func chargesFor(r *rls.RateLimitRequest) ([]charge, error) {
	invalid := status.Error(codes.InvalidArgument, "invalid quota descriptor")
	if r.Domain != "app-quota" || len(r.Descriptors) != 1 {
		return nil, invalid
	}
	fields := map[string]string{}
	for _, e := range r.Descriptors[0].GetEntries() {
		if e.GetValue() == "" || fields[e.Key] != "" {
			return nil, invalid
		}
		fields[e.Key] = e.Value
	}
	route := fields["route"]
	addr, err := netip.ParseAddr(fields["remote_address"])
	if err != nil || addr.Zone() != "" {
		return nil, invalid
	}
	addr = addr.Unmap()
	if route == "app-static" && len(fields) == 2 {
		prefixes := []int{32, 25, 24}
		if addr.Is6() {
			prefixes = []int{128, 64, 56, 48}
		}
		charges := make([]charge, 0, len(prefixes))
		for i, bits := range prefixes {
			network := netip.PrefixFrom(addr, bits).Masked()
			charges = append(charges, charge{key{route: route, network: network}, 1000 << i})
		}
		return charges, nil
	}
	if route != "app-quota" {
		return nil, invalid
	}
	ip := key{route: route, network: netip.PrefixFrom(addr, addr.BitLen())}
	if len(fields) == 2 {
		return []charge{{ip, 5}}, nil
	}
	tenant, sub := fields["tenant_id"], fields["sub"]
	if len(fields) != 4 || tenant == "" || sub == "" {
		return nil, invalid
	}
	return []charge{
		{ip, 0},
		{key{route: route, tenant: tenant}, 10},
		{key{route: route, tenant: tenant, subject: sub}, 3},
	}, nil
}

func (q *quota) ShouldRateLimit(ctx context.Context, r *rls.RateLimitRequest) (*rls.RateLimitResponse, error) {
	charges, err := chargesFor(r)
	if err != nil {
		return nil, err
	}
	allowed, err := q.admit(ctx, charges)
	if err != nil {
		return nil, err
	}
	code := rls.RateLimitResponse_OK
	if !allowed {
		code = rls.RateLimitResponse_OVER_LIMIT
	}
	out := &rls.RateLimitResponse{OverallCode: code, Statuses: []*rls.RateLimitResponse_DescriptorStatus{{Code: code}}}
	if code == rls.RateLimitResponse_OVER_LIMIT {
		out.ResponseHeadersToAdd = []*core.HeaderValue{{Key: "retry-after", Value: "1"}}
	}
	return out, nil
}
