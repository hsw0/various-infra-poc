package main

import (
	"context"
	"io"
	"log"
	"math/rand"
	"net/http"
	"os"
	"os/signal"
	"syscall"
	"time"

	"github.com/coocood/freecache"
	rls "github.com/envoyproxy/go-control-plane/envoy/service/ratelimit/v3"
	backend "github.com/envoyproxy/ratelimit/src/limiter"
	"github.com/envoyproxy/ratelimit/src/memcached"
	"github.com/envoyproxy/ratelimit/src/metrics"
	"github.com/envoyproxy/ratelimit/src/redis"
	"github.com/envoyproxy/ratelimit/src/server"
	reference "github.com/envoyproxy/ratelimit/src/service"
	"github.com/envoyproxy/ratelimit/src/service_cmd/runner"
	"github.com/envoyproxy/ratelimit/src/settings"
	"github.com/envoyproxy/ratelimit/src/stats"
	"github.com/envoyproxy/ratelimit/src/trace"
	"github.com/envoyproxy/ratelimit/src/utils"
	"github.com/hsw0/envoygateway-standalone-poc/loadshed/quota"
	"github.com/mediocregopher/radix/v4"
)

// Use the same components as envoyproxy/ratelimit's runner. Its Run method
// registers the reference service directly, so compose the handlers here.
func main() {
	ctx, cancel := signal.NotifyContext(context.Background(), syscall.SIGINT, syscall.SIGTERM, syscall.SIGHUP)
	defer cancel()
	s := settings.NewSettings()
	r := runner.NewRunner(s)
	store := r.GetStatsStore()
	manager := stats.NewStatManager(store, s)
	if s.TracingEnabled {
		tp := trace.InitProductionTraceProvider(s.TracingExporterProtocol, s.TracingServiceName, s.TracingServiceNamespace, s.TracingServiceInstanceId, s.TracingSamplingRate)
		defer func() {
			shutdown, stop := context.WithTimeout(context.Background(), 5*time.Second)
			defer stop()
			if err := tp.Shutdown(shutdown); err != nil {
				log.Print(err)
			}
		}()
	}
	var local *freecache.Cache
	if s.LocalCacheSizeInBytes != 0 {
		local = freecache.NewCache(s.LocalCacheSizeInBytes)
	}
	reporter := metrics.NewServerReporter(store.ScopeWithTags("ratelimit_server", s.ExtraTags))
	srv := server.NewServer(s, "ratelimit", manager, local, settings.GrpcUnaryInterceptor(reporter.UnaryServerInterceptor()))
	clock := utils.NewTimeSourceImpl()
	var cache backend.RateLimitCache
	switch s.BackendType {
	case "", "redis":
		var closer io.Closer
		cache, closer = redis.NewRateLimiterCacheImplFromSettings(ctx, s, local, srv, clock, rand.New(utils.NewLockedSource(time.Now().Unix())), s.ExpirationJitterMaxSeconds, manager)
		defer closer.Close()
	case "memcache":
		cache = memcached.NewRateLimitCacheImplFromSettings(s, clock, rand.New(utils.NewLockedSource(time.Now().Unix())), local, srv.Scope(), manager)
	default:
		log.Fatalf("unsupported backend %q", s.BackendType)
	}
	base := reference.NewService(cache, srv.Provider(), manager, srv.HealthChecker(), clock, s.GlobalShadowMode, s.ForceStartWithoutInitialConfig, s.HealthyWithAtLeastOneConfigLoaded)
	srv.AddDebugHttpEndpoint("/rlconfig", "Show the current rate limit configuration", func(w http.ResponseWriter, _ *http.Request) {
		if config, _, _ := base.GetCurrentConfig(); config != nil {
			io.WriteString(w, config.Dump())
		}
	})
	var counters radix.Client
	if addr := os.Getenv("QUOTA_VALKEY_ADDR"); addr != "" {
		client, err := (radix.PoolConfig{}).New(ctx, "tcp", addr)
		if err != nil {
			log.Fatalf("connect quota store: %v", err)
		}
		defer client.Close()
		counters = client
	}
	handler := &dispatcher{RateLimitServiceServer: base, quota: quota.New(counters)}
	if err := handler.serveExperiments(ctx); err != nil {
		log.Fatal(err)
	}
	srv.AddJsonHandler(handler)
	rls.RegisterRateLimitServiceServer(srv.GrpcServer(), handler)
	srv.Start(ctx)
}
