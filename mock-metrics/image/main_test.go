package main

import (
	"context"
	"encoding/json"
	"errors"
	"net/http/httptest"
	"os"
	"testing"
	"time"

	core "k8s.io/api/core/v1"
	meta "k8s.io/apimachinery/pkg/apis/meta/v1"
	metrics "k8s.io/metrics/pkg/apis/metrics/v1beta1"
)

func TestAggregatedMetrics(t *testing.T) {
	dir := t.TempDir()
	write := func(file, value string) {
		t.Helper()
		if err := os.WriteFile(dir+"/"+file, []byte(value), 0600); err != nil {
			t.Fatal(err)
		}
	}
	const instance = "app.kubernetes.io/instance"
	pods := core.PodList{Items: []core.Pod{
		{ObjectMeta: meta.ObjectMeta{Name: "origin-b-abc-1", UID: "b", Labels: map[string]string{instance: "origin-b"}}},
		{ObjectMeta: meta.ObjectMeta{Name: "origin-a-def-2", UID: "a", Labels: map[string]string{instance: "origin-a"}}},
	}}
	var lookupErr error
	h := handler(dir, func(_ context.Context, options meta.ListOptions) (*core.PodList, error) {
		if options.LabelSelector != "app.kubernetes.io/name=shedding-origin" {
			t.Fatal(options)
		}
		return &pods, lookupErr
	})
	const url = "/apis/metrics.k8s.io/v1beta1/namespaces/mock-metrics/pods"
	request := func(method string, code int) metrics.PodMetricsList {
		t.Helper()
		out := httptest.NewRecorder()
		h.ServeHTTP(out, httptest.NewRequest(method, url, nil))
		if out.Code != code {
			t.Fatal(out.Code)
		}
		var list metrics.PodMetricsList
		if code == 200 {
			if err := json.Unmarshal(out.Body.Bytes(), &list); err != nil {
				t.Fatal(err)
			}
			if len(list.Items) != 2 || list.Items[1].UID != "b" {
				t.Fatal(list)
			}
		}
		return list
	}
	request("PATCH", 405)
	lookupErr = errors.New("API unavailable")
	request("GET", 503)
	lookupErr = nil
	for mode, want := range map[string][2]int64{"": {0, 0}, "full": {500, 1000}, "frozen": {350, 1000}} {
		write("load", mode)
		list := request("GET", 200)
		for i, item := range list.Items {
			if item.Containers[0].Usage.Cpu().MilliValue() != want[i] || item.Window.Duration != time.Second {
				t.Fatal(item)
			}
		}
		later, err := sample(dir, pods.Items, time.Now().Add(time.Minute))
		if err != nil {
			t.Fatal(err)
		}
		if (list.Items[0].Timestamp.Unix() == later.Items[0].Timestamp.Unix()) != (mode == "frozen") {
			t.Fatal(mode)
		}
	}
	if first := request("GET", 200).Items[0]; first.Name != "origin-a-def-2" || first.UID != "a" {
		t.Fatal(first)
	}
	now := meta.Now()
	pods.Items[1].DeletionTimestamp = &now
	request("GET", 503)
	replacement := core.Pod{ObjectMeta: meta.ObjectMeta{Name: "origin-a-ghi-3", UID: "new", Labels: map[string]string{instance: "origin-a"}}}
	pods.Items = append([]core.Pod{replacement}, pods.Items...)
	if next := request("GET", 200).Items[0]; next.Name != replacement.Name || next.UID != replacement.UID {
		t.Fatal(next)
	}
	pods.Items[2].DeletionTimestamp = nil
	request("GET", 503)
}
