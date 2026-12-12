package main

import (
	"math"
	"testing"
	"time"

	core "k8s.io/api/core/v1"
	discovery "k8s.io/api/discovery/v1"
	"k8s.io/apimachinery/pkg/api/resource"
	meta "k8s.io/apimachinery/pkg/apis/meta/v1"
	"k8s.io/apimachinery/pkg/types"
	metrics "k8s.io/metrics/pkg/apis/metrics/v1beta1"
)

func samplePod(name, usage string) metrics.PodMetrics {
	return metrics.PodMetrics{
		ObjectMeta: meta.ObjectMeta{Name: name, UID: types.UID(name)},
		Timestamp:  meta.NewTime(at(100)), Window: meta.Duration{Duration: time.Second},
		Containers: []metrics.ContainerMetrics{
			{Name: "sidecar", Usage: core.ResourceList{core.ResourceCPU: resource.MustParse("2")}},
			{Name: "app", Usage: core.ResourceList{core.ResourceCPU: resource.MustParse(usage)}},
		},
	}
}

func TestPool(t *testing.T) {
	ready := true
	ref := &core.ObjectReference{Name: "a", Kind: "Pod", UID: "a"}
	slice := discovery.EndpointSlice{Endpoints: []discovery.Endpoint{{TargetRef: ref, Conditions: discovery.EndpointConditions{Ready: &ready}}}}
	pod := core.Pod{ObjectMeta: meta.ObjectMeta{Name: "a", UID: "a", Annotations: map[string]string{"poc.localhost/cpu-budget": "1"}}}
	pod.Spec.Containers = []core.Container{{Name: "app", Resources: core.ResourceRequirements{Limits: core.ResourceList{core.ResourceCPU: resource.MustParse("500m")}}}}
	get := func() map[string]member { return pool([]discovery.EndpointSlice{slice, slice}, []core.Pod{pod}) }
	if get()["a"].cores != 0.5 {
		t.Fatal("limit must take precedence")
	}
	pod.Spec.Containers[0].Resources.Limits = nil
	if get()["a"].cores != 1 {
		t.Fatal("annotation missing")
	}
	ready = false
	if len(get()) != 0 {
		t.Fatal("unready pod")
	}
	ready = true
	ref.UID = "new"
	if len(get()) != 0 {
		t.Fatal("stale pod")
	}
}

func TestWeightedSamples(t *testing.T) {
	c := collector{members: map[string]member{"a": {"a", 0.5}, "b": {"b", 1}}}
	samples := []metrics.PodMetrics{samplePod("a", "350000u"), samplePod("b", "1000000000n")}
	cpu, stamp, ok := c.read(samples, at(103))
	if !ok || math.Abs(cpu-0.9) > 1e-9 || !stamp.Equal(at(100)) {
		t.Fatal(cpu, stamp)
	}
	samples[0].Timestamp = meta.NewTime(at(104))
	if _, _, ok := c.read(samples, at(104)); ok {
		t.Fatal("repeated timestamp")
	}
	if _, _, ok := c.read(samples[:1], at(104)); ok {
		t.Fatal("partial observation")
	}
	for _, tc := range []struct{ stamp, window int }{{99, 1}, {106, 1}, {105, 0}, {105, 15}} {
		samples[1].Timestamp = meta.NewTime(at(tc.stamp))
		samples[1].Window.Duration = time.Duration(tc.window) * time.Second
		if _, _, ok := c.read(samples, at(105)); ok {
			t.Fatal(tc)
		}
	}
	samples[1] = samplePod("b", "1")
	samples[1].Timestamp = meta.NewTime(at(105))
	samples[1].UID = "new"
	if _, _, ok := c.read(samples, at(105)); ok {
		t.Fatal("stale UID")
	}
	samples[1].UID = "b"
	if _, stamp, ok := c.read(samples, at(105)); !ok || !stamp.Equal(at(104)) {
		t.Fatal("partial reads advanced timestamps")
	}
}
