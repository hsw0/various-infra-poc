package main

import (
	"context"
	"errors"
	"log"
	"net"
	"net/http"
	"os"
	"strings"
	"sync"
	"time"

	rls "github.com/envoyproxy/go-control-plane/envoy/service/ratelimit/v3"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"
)

type dispatcher struct {
	rls.RateLimitServiceServer
	quota      rls.RateLimitServiceServer
	mu         sync.RWMutex
	experiment *limiter
	stop       context.CancelFunc
}

func (d *dispatcher) ShouldRateLimit(ctx context.Context, r *rls.RateLimitRequest) (*rls.RateLimitResponse, error) {
	switch {
	case r.Domain == "app-quota":
		return d.quota.ShouldRateLimit(ctx, r)
	case isExperiment(r):
		d.mu.RLock()
		l := d.experiment
		d.mu.RUnlock()
		if l == nil {
			return nil, status.Error(codes.Unavailable, "adaptive experiment is inactive")
		}
		return l.ShouldRateLimit(ctx, r)
	default:
		return d.RateLimitServiceServer.ShouldRateLimit(ctx, r)
	}
}

const gatewayNamespace = "poc-gateway"

func isGatewayDomain(domain string) bool {
	return domain == gatewayNamespace+"/example/http" || domain == gatewayNamespace+"/example/https"
}

// Both listener domains also contain ordinary routes managed by EG.
func isExperiment(r *rls.RateLimitRequest) bool {
	if !isGatewayDomain(r.Domain) {
		return false
	}
	for _, desc := range r.Descriptors {
		for _, entry := range desc.GetEntries() {
			key := entry.GetKey()
			if strings.HasPrefix(key, "httproute/"+gatewayNamespace+"/ingest/") || strings.HasPrefix(key, "httproute/"+gatewayNamespace+"/profile/") {
				return true
			}
		}
	}
	return false
}

func (d *dispatcher) replace(ctx context.Context, l *limiter) {
	d.mu.Lock()
	defer d.mu.Unlock()
	if d.stop != nil {
		d.stop()
		d.stop = nil
	}
	if l != nil {
		l.ctx, d.stop = context.WithCancel(ctx)
	}
	d.experiment = l
}

// Experiment control is restricted to a Unix socket on the PoC volume.
func (d *dispatcher) serveExperiments(ctx context.Context) error {
	path := os.Getenv("SHEDDING_CONTROL_SOCKET")
	if path == "" {
		return nil
	}
	if fi, err := os.Lstat(path); err == nil && fi.Mode()&os.ModeSocket != 0 {
		if err := os.Remove(path); err != nil {
			return err
		}
	}
	listener, err := net.Listen("unix", path)
	if err != nil {
		return err
	}
	mux := http.NewServeMux()
	mux.HandleFunc("PUT /orca", func(w http.ResponseWriter, r *http.Request) {
		d.replace(ctx, &limiter{p: newPolicy(time.Now(), 10)})
		w.WriteHeader(http.StatusNoContent)
	})
	mux.HandleFunc("PUT /pod-cpu", func(w http.ResponseWriter, r *http.Request) {
		c, err := newCollector()
		if err != nil {
			http.Error(w, err.Error(), 500)
			return
		}
		d.replace(ctx, &limiter{p: newPolicy(time.Now(), 60), collector: c})
		w.WriteHeader(http.StatusNoContent)
	})
	mux.HandleFunc("DELETE /", func(w http.ResponseWriter, r *http.Request) { d.replace(ctx, nil); w.WriteHeader(http.StatusNoContent) })
	mux.HandleFunc("GET /", func(w http.ResponseWriter, r *http.Request) {
		d.mu.RLock()
		l := d.experiment
		d.mu.RUnlock()
		if l == nil {
			http.NotFound(w, r)
			return
		}
		l.snapshot(w, r)
	})
	s := &http.Server{Handler: mux, ReadHeaderTimeout: 2 * time.Second}
	go func() { <-ctx.Done(); s.Close() }()
	go func() {
		if err := s.Serve(listener); err != nil && !errors.Is(err, http.ErrServerClosed) {
			log.Print(err)
		}
	}()
	return nil
}
