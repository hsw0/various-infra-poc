package main

import (
	"encoding/json"
	"net/http/httptest"
	"os"
	"testing"
	"time"

	metrics "k8s.io/metrics/pkg/apis/metrics/v1beta1"
)

func TestVirtualMetrics(t *testing.T) {
	dir := t.TempDir()
	write := func(file, value string) {
		t.Helper()
		if err := os.WriteFile(dir+"/"+file, []byte(value), 0600); err != nil {
			t.Fatal(err)
		}
	}
	write("pool.json", `{"cluster":"demo","pods":{"origin-a":"a","origin-b":"b"}}`)
	h := handler(dir)
	const url = "/clusters/demo/apis/metrics.k8s.io/v1beta1/namespaces/poc/pods"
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
			if len(list.Items) != 2 || list.Items[0].UID != "a" || list.Items[1].UID != "b" {
				t.Fatal(list)
			}
		}
		return list
	}
	request("PATCH", 405)
	if _, err := sample(dir, "another", time.Now()); err == nil {
		t.Fatal("wrong cluster")
	}
	for mode, want := range map[string][2]int64{"": {0, 0}, "full": {500, 1000}, "frozen": {350, 1000}} {
		write("load", mode)
		list := request("GET", 200)
		for i, item := range list.Items {
			if item.Containers[0].Usage.Cpu().MilliValue() != want[i] || item.Window.Duration != time.Second {
				t.Fatal(item)
			}
		}
		later, err := sample(dir, "demo", time.Now().Add(time.Minute))
		if err != nil {
			t.Fatal(err)
		}
		if (list.Items[0].Timestamp.Unix() == later.Items[0].Timestamp.Unix()) != (mode == "frozen") {
			t.Fatal(mode)
		}
	}
}
