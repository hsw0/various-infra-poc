package main

import (
	"crypto/tls"
	"crypto/x509"
	"encoding/json"
	"fmt"
	"log"
	"maps"
	"net/http"
	"os"
	"strings"
	"time"

	core "k8s.io/api/core/v1"
	discovery "k8s.io/api/discovery/v1"
	"k8s.io/apimachinery/pkg/api/resource"
	"k8s.io/apimachinery/pkg/types"
	metrics "k8s.io/metrics/pkg/apis/metrics/v1beta1"
)

const poolNamespace = "mock-metrics"

type member struct {
	uid   types.UID
	cores float64
}
type collector struct {
	get        func(string, any) error
	members    map[string]member
	timestamps map[string]time.Time
}

func newCollector() (*collector, error) {
	const account = "/var/run/secrets/kubernetes.io/serviceaccount/"
	ca, err := os.ReadFile(account + "ca.crt")
	if err != nil {
		return nil, err
	}
	roots := x509.NewCertPool()
	if !roots.AppendCertsFromPEM(ca) {
		return nil, fmt.Errorf("invalid Kubernetes CA")
	}
	client := http.Client{Timeout: 2 * time.Second, Transport: &http.Transport{TLSClientConfig: &tls.Config{RootCAs: roots}}}
	get := func(path string, dst any) error {
		// Kubelet rotates the projected token while long-running experiments are active.
		token, err := os.ReadFile(account + "token")
		if err != nil {
			return err
		}
		req, err := http.NewRequest("GET", "https://kubernetes.default.svc"+path, nil)
		if err != nil {
			return err
		}
		req.Header.Set("Authorization", "Bearer "+strings.TrimSpace(string(token)))
		resp, err := client.Do(req)
		if err != nil {
			return err
		}
		defer resp.Body.Close()
		if resp.StatusCode != 200 {
			return fmt.Errorf("%s: %s", path, resp.Status)
		}
		return json.NewDecoder(resp.Body).Decode(dst)
	}
	return &collector{get: get}, nil
}

func pool(slices []discovery.EndpointSlice, pods []core.Pod) map[string]member {
	ready := make(map[types.UID]string)
	for _, slice := range slices {
		for _, ep := range slice.Endpoints {
			ref := ep.TargetRef
			if ep.Conditions.Ready != nil && *ep.Conditions.Ready && ref != nil && ref.Kind == "Pod" && (ref.Namespace == "" || ref.Namespace == poolNamespace) && ref.UID != "" {
				ready[ref.UID] = ref.Name
			}
		}
	}
	members := make(map[string]member)
	for _, pod := range pods {
		if ready[pod.UID] != pod.Name {
			continue
		}
		for _, c := range pod.Spec.Containers {
			if c.Name != "app" {
				continue
			}
			budget, ok := c.Resources.Limits[core.ResourceCPU]
			if !ok {
				budget, _ = resource.ParseQuantity(pod.Annotations["poc.localhost/cpu-budget"])
			}
			if budget.Sign() > 0 {
				members[pod.Name] = member{pod.UID, budget.AsApproximateFloat64()}
			}
		}
	}
	return members
}

func (c *collector) poll(l *limiter) error {
	var slices discovery.EndpointSliceList
	var pods core.PodList
	var samples metrics.PodMetricsList
	if err := c.get("/apis/discovery.k8s.io/v1/namespaces/"+poolNamespace+"/endpointslices?labelSelector=kubernetes.io%2Fservice-name%3Dshedding-origin", &slices); err != nil {
		return err
	}
	if err := c.get("/api/v1/namespaces/"+poolNamespace+"/pods", &pods); err != nil {
		return err
	}
	members := pool(slices.Items, pods.Items)
	if !maps.Equal(c.members, members) {
		c.members = members
		c.timestamps = nil
		l.mu.Lock()
		l.p.resetCPU()
		l.mu.Unlock()
	}
	if len(members) == 0 {
		return nil
	}
	if err := c.get("/apis/metrics.k8s.io/v1beta1/namespaces/"+poolNamespace+"/pods", &samples); err != nil {
		return err
	}
	now := time.Now()
	if cpu, stamp, ok := c.read(samples.Items, now); ok {
		l.mu.Lock()
		l.p.sampleAtTime(now, cpu, stamp)
		l.mu.Unlock()
	}
	return nil
}

// Accept only a complete, fresh set. One stalled Pod must not renew the pool's TTL.
func (c *collector) read(items []metrics.PodMetrics, now time.Time) (float64, time.Time, bool) {
	stamps := make(map[string]time.Time)
	oldest := now
	var usage, capacity float64
	for _, m := range items {
		member, ok := c.members[m.Name]
		if !ok || m.UID != member.uid {
			continue
		}
		stamp := m.Timestamp.Time
		if stamp.After(now) || now.Sub(stamp) >= reportTTL || !stamp.After(c.timestamps[m.Name]) || m.Window.Duration <= 0 || m.Window.Duration > reportTTL {
			continue
		}
		for _, container := range m.Containers {
			cpu, ok := container.Usage[core.ResourceCPU]
			if container.Name != "app" || !ok || cpu.Sign() < 0 {
				continue
			}
			if _, dup := stamps[m.Name]; dup {
				return 0, time.Time{}, false
			}
			stamps[m.Name] = stamp
			if stamp.Before(oldest) {
				oldest = stamp
			}
			usage += cpu.AsApproximateFloat64()
			capacity += member.cores
		}
	}
	if len(stamps) != len(c.members) || capacity == 0 {
		return 0, time.Time{}, false
	}
	c.timestamps = stamps
	return min(1, usage/capacity), oldest, true
}

func (c *collector) run(l *limiter) {
	for {
		select {
		case <-l.ctx.Done():
			return
		case <-time.After(time.Second):
		}
		if err := c.poll(l); err != nil {
			log.Printf("Pod CPU unavailable: %v", err)
		}
	}
}
