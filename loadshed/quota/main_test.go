package quota

import (
	"strconv"
	"sync"
	"testing"
	"time"

	"github.com/alicebob/miniredis/v2"
	descriptor "github.com/envoyproxy/go-control-plane/envoy/extensions/common/ratelimit/v3"
	rls "github.com/envoyproxy/go-control-plane/envoy/service/ratelimit/v3"
	"github.com/mediocregopher/radix/v4"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"
)

func request(route, addr, tenant, subject string) *rls.RateLimitRequest {
	d := &descriptor.RateLimitDescriptor{}
	for k, v := range map[string]string{"route": route, "remote_address": addr, "tenant_id": tenant, "sub": subject} {
		if v != "" {
			d.Entries = append(d.Entries, &descriptor.RateLimitDescriptor_Entry{Key: k, Value: v})
		}
	}
	return &rls.RateLimitRequest{Domain: "app-quota", Descriptors: []*descriptor.RateLimitDescriptor{d}}
}

func instance(t *testing.T, addr string) *quota {
	t.Helper()
	client, err := (radix.PoolConfig{}).New(t.Context(), "tcp", addr)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { client.Close() })
	return New(client)
}

func TestAdmission(t *testing.T) {
	db := miniredis.RunT(t)
	db.SetTime(time.Unix(1234567890, 250000000))
	replicas := []*quota{instance(t, db.Addr()), instance(t, db.Addr())}
	burst := func(tenant string, subject func(int) string, want int) {
		var wg sync.WaitGroup
		allowed := make(chan bool, 100)
		for i := range 100 {
			wg.Go(func() {
				out, err := replicas[i%2].ShouldRateLimit(t.Context(), request("app-quota", "192.0.2.1", tenant, subject(i)))
				if err != nil {
					t.Error(err)
					return
				}
				if out.OverallCode == rls.RateLimitResponse_OK {
					allowed <- true
				} else if len(out.ResponseHeadersToAdd) != 1 || out.ResponseHeadersToAdd[0].Value != "1" {
					t.Error("missing retry-after")
				}
			})
		}
		wg.Wait()
		if len(allowed) != want {
			t.Fatalf("allowed %d, want %d", len(allowed), want)
		}
	}
	burst("a", func(int) string { return "one" }, 3)
	burst("", func(int) string { return "" }, 2)
	burst("a", strconv.Itoa, 7)
	charges, _ := chargesFor(request("app-quota", "192.0.2.1", "a", "one"))
	for i, want := range []string{"12", "10", "3"} {
		name := charges[i].key.counter()
		if got, err := db.Get(name); err != nil || got != want || db.TTL(name) != 750*time.Millisecond {
			t.Fatalf("counter %d: got %s, ttl %s, err %v", i, got, db.TTL(name), err)
		}
	}
	replicas[0] = instance(t, db.Addr())
	burst("", func(int) string { return "" }, 0)
	burst("b", func(int) string { return "one" }, 3)
	db.FastForward(750 * time.Millisecond)
	burst("", func(int) string { return "" }, 5)
}

func TestStoreFailure(t *testing.T) {
	db := miniredis.RunT(t)
	q := instance(t, db.Addr())
	q.client.Close()
	_, err := q.ShouldRateLimit(t.Context(), request("app-quota", "192.0.2.1", "", ""))
	if status.Code(err) != codes.Unavailable {
		t.Fatal(err)
	}
}

func TestInvalidDescriptor(t *testing.T) {
	q := New(nil)
	r := request("app-quota", "192.0.2.1", "tenant", "user")
	d := r.Descriptors[0]
	d.Entries = append(d.Entries, d.Entries[0])
	for _, bad := range []*rls.RateLimitRequest{r, request("app-quota", "192.0.2.1", "tenant", ""), request("app-quota", "invalid", "", ""), request("other", "192.0.2.1", "", "")} {
		if _, err := q.ShouldRateLimit(t.Context(), bad); status.Code(err) != codes.InvalidArgument {
			t.Fatal(err)
		}
	}
}
