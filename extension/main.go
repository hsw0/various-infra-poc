package main

import (
	"context"
	"encoding/json"
	"errors"
	"flag"
	"log"
	"net"
	"os"
	"time"

	pb "github.com/envoyproxy/gateway/proto/extension"
	"google.golang.org/grpc"
	metav1 "k8s.io/apimachinery/pkg/apis/meta/v1"
	"k8s.io/apimachinery/pkg/apis/meta/v1/unstructured"
	"k8s.io/apimachinery/pkg/runtime"
	"k8s.io/apimachinery/pkg/runtime/schema"
	"k8s.io/apimachinery/pkg/types"
	"k8s.io/apimachinery/pkg/watch"
	"k8s.io/client-go/dynamic"
	"k8s.io/client-go/rest"
	"k8s.io/client-go/tools/cache"
	"k8s.io/client-go/util/workqueue"
)

const (
	group     = "extension.envoygateway.syscall.io"
	namespace = "poc"
	name      = "gateway-errors"
	socket    = "/extension/server.sock"
)

// Restrict both list and watch to the resourceNames grant in the PoC Role.
func watchSource(ctx context.Context, client dynamic.Interface) *server {
	maps := client.Resource(schema.GroupVersionResource{Version: "v1", Resource: "configmaps"}).Namespace(namespace)
	policies := client.Resource(schema.GroupVersionResource{Group: group, Version: "v1alpha1", Resource: "gatewayerrorpolicies"}).Namespace(namespace)
	lw := &cache.ListWatch{
		ListWithContextFunc: func(ctx context.Context, opts metav1.ListOptions) (runtime.Object, error) {
			opts.FieldSelector = "metadata.name=" + name
			return maps.List(ctx, opts)
		},
		WatchFuncWithContext: func(ctx context.Context, opts metav1.ListOptions) (watch.Interface, error) {
			opts.FieldSelector = "metadata.name=" + name
			return maps.Watch(ctx, opts)
		},
	}
	q := workqueue.NewTypedRateLimitingQueue(workqueue.DefaultTypedControllerRateLimiter[string]())
	enqueue := func(any) { q.Add(namespace + "/" + name) }
	store, controller := cache.NewInformer(lw, &unstructured.Unstructured{}, 0, cache.ResourceEventHandlerFuncs{
		AddFunc: enqueue, UpdateFunc: func(_, obj any) { enqueue(obj) }, DeleteFunc: enqueue,
	})
	go controller.Run(ctx.Done())
	if !cache.WaitForCacheSync(ctx.Done(), controller.HasSynced) {
		log.Fatal("ConfigMap sync failed")
	}
	// EG watches the policy generation, not arbitrary references in its spec.
	// Patch only the version, never the Lua source, and retry transient kcp failures.
	go func() {
		for {
			key, stop := q.Get()
			if stop {
				return
			}
			obj, exists, err := store.GetByKey(key)
			if err == nil && exists {
				version := obj.(*unstructured.Unstructured).GetResourceVersion()
				patch, _ := json.Marshal(map[string]any{"spec": map[string]string{"configMapVersion": version}})
				_, err = policies.Patch(ctx, name, types.MergePatchType, patch, metav1.PatchOptions{})
			}
			if err != nil {
				log.Printf("sync policy revision: %v", err)
				q.AddRateLimited(key)
			} else {
				q.Forget(key)
			}
			q.Done(key)
		}
	}()
	return &server{source: func(key string) (string, error) {
		obj, exists, err := store.GetByKey(namespace + "/" + name)
		if err != nil {
			return "", err
		}
		if !exists {
			return "", errors.New("gateway-errors ConfigMap missing")
		}
		data, ok, err := unstructured.NestedString(obj.(*unstructured.Unstructured).Object, "data", key)
		if err != nil || !ok {
			return "", errors.New("missing ConfigMap data key")
		}
		return data, nil
	}}
}

func main() {
	check := flag.Bool("check", false, "check the local gRPC socket")
	flag.Parse()
	if *check {
		c, err := net.DialTimeout("unix", socket, time.Second)
		if err != nil {
			log.Fatal(err)
		}
		c.Close()
		return
	}
	client, err := dynamic.NewForConfig(&rest.Config{
		Host:            "https://kcp.poc.svc.cluster.local/clusters/root:gateway",
		TLSClientConfig: rest.TLSClientConfig{CAFile: "/extension-keys/ca.crt", ServerName: "localhost"},
		BearerTokenFile: "/extension-keys/token",
	})
	if err != nil {
		log.Fatal(err)
	}
	srv := watchSource(context.Background(), client)
	if err := os.Remove(socket); err != nil && !os.IsNotExist(err) {
		log.Fatal(err)
	}
	l, err := net.Listen("unix", socket)
	if err != nil {
		log.Fatal(err)
	}
	g := grpc.NewServer()
	pb.RegisterEnvoyGatewayExtensionServer(g, srv)
	log.Print("GatewayErrorPolicy extension ready")
	log.Fatal(g.Serve(l))
}
