// Serve the PoC's virtual PodMetrics resource on kcp's loopback interface.
package main

import (
	"encoding/json"
	"errors"
	"log"
	"net/http"
	"os"
	"time"

	core "k8s.io/api/core/v1"
	"k8s.io/apimachinery/pkg/api/resource"
	meta "k8s.io/apimachinery/pkg/apis/meta/v1"
	"k8s.io/apimachinery/pkg/types"
	metrics "k8s.io/metrics/pkg/apis/metrics/v1beta1"
)

const version = "metrics.k8s.io/v1beta1"

type pool struct {
	Cluster string
	Pods    map[string]types.UID
}

func sample(dir, cluster string, now time.Time) (metrics.PodMetricsList, error) {
	list := metrics.PodMetricsList{TypeMeta: meta.TypeMeta{Kind: "PodMetricsList", APIVersion: version}}
	var p pool
	data, err := os.ReadFile(dir + "/pool.json")
	if err != nil {
		return list, err
	}
	if err := json.Unmarshal(data, &p); err != nil {
		return list, err
	}
	if p.Cluster != cluster || p.Pods["origin-a"] == "" || p.Pods["origin-b"] == "" {
		return list, errors.New("pool not ready")
	}
	mode, err := os.ReadFile(dir + "/load")
	if err != nil && !errors.Is(err, os.ErrNotExist) {
		return list, err
	}
	usage := [2]string{"0", "0"}
	switch string(mode) {
	case "frozen":
		// Replay a single observation to simulate a stalled source.
		info, err := os.Stat(dir + "/load")
		if err != nil {
			return list, err
		}
		now = info.ModTime()
		usage = [2]string{"350m", "1"}
	case "full":
		usage = [2]string{"500m", "1"}
	case "":
	default:
		return list, errors.New("unknown load")
	}
	for i, name := range []string{"origin-a", "origin-b"} {
		list.Items = append(list.Items, metrics.PodMetrics{
			ObjectMeta: meta.ObjectMeta{Name: name, Namespace: "poc", UID: p.Pods[name]},
			Timestamp:  meta.NewTime(now.UTC()), Window: meta.Duration{Duration: time.Second},
			Containers: []metrics.ContainerMetrics{{Name: "app", Usage: core.ResourceList{core.ResourceCPU: resource.MustParse(usage[i])}}},
		})
	}
	return list, nil
}

func handler(dir string) http.Handler {
	mux := http.NewServeMux()
	const base = "/clusters/{cluster}/apis/" + version
	mux.HandleFunc("GET "+base, func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		json.NewEncoder(w).Encode(meta.APIResourceList{
			TypeMeta: meta.TypeMeta{APIVersion: "v1", Kind: "APIResourceList"}, GroupVersion: version,
			APIResources: []meta.APIResource{{Name: "pods", Kind: "PodMetrics", Namespaced: true, Verbs: meta.Verbs{"list"}}},
		})
	})
	mux.HandleFunc("GET "+base+"/namespaces/poc/pods", func(w http.ResponseWriter, r *http.Request) {
		list, err := sample(dir, r.PathValue("cluster"), time.Now())
		if err != nil {
			http.Error(w, "metrics unavailable", 503)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		w.Header().Set("Cache-Control", "no-store")
		json.NewEncoder(w).Encode(list)
	})
	return mux
}

func main() {
	server := http.Server{Addr: "127.0.0.1:19081", Handler: handler("/metrics"), ReadHeaderTimeout: 3 * time.Second}
	log.Fatal(server.ListenAndServe())
}
