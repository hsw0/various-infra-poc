// Serve synthetic PodMetrics through the Kubernetes aggregation layer.
package main

import (
	"context"
	"crypto/tls"
	"crypto/x509"
	"encoding/json"
	"errors"
	"log"
	"net"
	"net/http"
	"os"
	"slices"
	"time"

	core "k8s.io/api/core/v1"
	"k8s.io/apimachinery/pkg/api/resource"
	meta "k8s.io/apimachinery/pkg/apis/meta/v1"
	coreclient "k8s.io/client-go/kubernetes/typed/core/v1"
	"k8s.io/client-go/rest"
	metrics "k8s.io/metrics/pkg/apis/metrics/v1beta1"
)

const namespace = "mock-metrics"
const version = "metrics.k8s.io/v1beta1"
const certDir = "/run/secrets/mock-metrics/"

func sample(dir string, pods []core.Pod, now time.Time) (metrics.PodMetricsList, error) {
	list := metrics.PodMetricsList{TypeMeta: meta.TypeMeta{Kind: "PodMetricsList", APIVersion: version}}
	// Deployment replacements have new names and UIDs. Never reuse the terminated Pod's identity.
	origins := make(map[string]*core.Pod)
	for i := range pods {
		pod := &pods[i]
		if pod.DeletionTimestamp != nil {
			continue
		}
		instance := pod.Labels["app.kubernetes.io/instance"]
		if origins[instance] != nil {
			return list, errors.New("ambiguous origin")
		}
		origins[instance] = pod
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
		pod := origins[name]
		if pod == nil || pod.UID == "" {
			return list, errors.New("pool not ready")
		}
		list.Items = append(list.Items, metrics.PodMetrics{
			ObjectMeta: meta.ObjectMeta{Name: pod.Name, Namespace: namespace, UID: pod.UID},
			Timestamp:  meta.NewTime(now.UTC()), Window: meta.Duration{Duration: time.Second},
			Containers: []metrics.ContainerMetrics{{Name: "app", Usage: core.ResourceList{core.ResourceCPU: resource.MustParse(usage[i])}}},
		})
	}
	return list, nil
}

func handler(dir string, listPods func(context.Context, meta.ListOptions) (*core.PodList, error)) http.Handler {
	mux := http.NewServeMux()
	const base = "/apis/" + version
	mux.HandleFunc("GET "+base, func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		json.NewEncoder(w).Encode(meta.APIResourceList{
			TypeMeta: meta.TypeMeta{APIVersion: "v1", Kind: "APIResourceList"}, GroupVersion: version,
			APIResources: []meta.APIResource{{Name: "pods", Kind: "PodMetrics", Namespaced: true, Verbs: meta.Verbs{"list"}}},
		})
	})
	mux.HandleFunc("GET "+base+"/namespaces/"+namespace+"/pods", func(w http.ResponseWriter, r *http.Request) {
		pods, err := listPods(r.Context(), meta.ListOptions{LabelSelector: "app.kubernetes.io/name=shedding-origin"})
		if err != nil {
			http.Error(w, "pool not ready", http.StatusServiceUnavailable)
			return
		}
		list, err := sample(dir, pods.Items, time.Now())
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
	config, err := rest.InClusterConfig()
	if err != nil {
		log.Fatal(err)
	}
	config.Timeout = 2 * time.Second
	client, err := coreclient.NewForConfig(config)
	if err != nil {
		log.Fatal(err)
	}
	// Only the authenticated API aggregation proxy may access the synthetic data.
	auth, err := client.ConfigMaps("kube-system").Get(context.Background(), "extension-apiserver-authentication", meta.GetOptions{})
	if err != nil {
		log.Fatal(err)
	}
	pool := x509.NewCertPool()
	if !pool.AppendCertsFromPEM([]byte(auth.Data["requestheader-client-ca-file"])) {
		log.Fatal("invalid request header CA")
	}
	var allowed []string
	if json.Unmarshal([]byte(auth.Data["requestheader-allowed-names"]), &allowed) != nil || len(allowed) == 0 || slices.Contains(allowed, "") {
		log.Fatal("expected the API server's requestheader-allowed-names")
	}
	server := http.Server{
		Addr: ":443", Handler: handler("/metrics", client.Pods(namespace).List), ReadHeaderTimeout: 3 * time.Second,
		TLSConfig: &tls.Config{
			ClientCAs: pool, ClientAuth: tls.RequireAndVerifyClientCert, MinVersion: tls.VersionTLS12,
			// Kubelet updates the mounted Secret when cert-manager renews it.
			GetCertificate: func(*tls.ClientHelloInfo) (*tls.Certificate, error) {
				cert, err := tls.LoadX509KeyPair(certDir+"tls.crt", certDir+"tls.key")
				return &cert, err
			},
			VerifyConnection: func(state tls.ConnectionState) error {
				if !slices.Contains(allowed, state.PeerCertificates[0].Subject.CommonName) {
					return errors.New("expected the cluster's aggregation proxy")
				}
				return nil
			},
		},
	}
	listener, err := net.Listen("tcp", server.Addr)
	if err != nil {
		log.Fatal(err)
	}
	go func() { log.Fatal(server.ServeTLS(listener, "", "")) }()

	// The kubelet reaches a separate listener without access to the metrics API.
	health := http.NewServeMux()
	health.HandleFunc("GET /livez", func(w http.ResponseWriter, _ *http.Request) {
		w.WriteHeader(http.StatusOK)
	})
	health.HandleFunc("GET /readyz", func(w http.ResponseWriter, _ *http.Request) {
		if _, err := tls.LoadX509KeyPair(certDir+"tls.crt", certDir+"tls.key"); err != nil {
			http.Error(w, "metrics certificate unavailable", http.StatusServiceUnavailable)
			return
		}
		w.WriteHeader(http.StatusOK)
	})
	probeServer := http.Server{Addr: ":19082", Handler: health, ReadHeaderTimeout: 3 * time.Second}
	log.Fatal(probeServer.ListenAndServe())
}
