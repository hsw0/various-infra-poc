package main

import rls "github.com/envoyproxy/go-control-plane/envoy/service/ratelimit/v3"

type dispatcher struct {
	rls.RateLimitServiceServer
}
