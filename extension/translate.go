package main

import (
	"context"
	_ "embed"
	"encoding/json"
	"errors"
	"fmt"
	"slices"
	"strings"

	pb "github.com/envoyproxy/gateway/proto/extension"
	core "github.com/envoyproxy/go-control-plane/envoy/config/core/v3"
	listener "github.com/envoyproxy/go-control-plane/envoy/config/listener/v3"
	matching "github.com/envoyproxy/go-control-plane/envoy/extensions/common/matching/v3"
	_ "github.com/envoyproxy/go-control-plane/envoy/extensions/filters/common/matcher/action/v3"
	_ "github.com/envoyproxy/go-control-plane/envoy/extensions/filters/http/header_to_metadata/v3"
	lua "github.com/envoyproxy/go-control-plane/envoy/extensions/filters/http/lua/v3"
	hcm "github.com/envoyproxy/go-control-plane/envoy/extensions/filters/network/http_connection_manager/v3"
	_ "github.com/envoyproxy/go-control-plane/envoy/type/matcher/v3"
	"google.golang.org/protobuf/encoding/protojson"
	"sigs.k8s.io/yaml"
)

// Only the new filters are decoded from YAML. Keep the original xDS protobufs,
// including unknown fields and opaque Any values from other extensions.
//
//go:embed filters.yaml
var filters []byte

func errorFilters(source string) (*hcm.HttpConnectionManager, error) {
	if strings.TrimSpace(source) == "" {
		return nil, errors.New("empty Lua source")
	}
	raw, err := yaml.YAMLToJSONStrict(filters)
	if err != nil {
		return nil, err
	}
	cfg := new(hcm.HttpConnectionManager)
	if err := protojson.Unmarshal(raw, cfg); err != nil {
		return nil, err
	}
	wrapper := new(matching.ExtensionWithMatcher)
	renderer := cfg.HttpFilters[1].GetTypedConfig()
	if err := renderer.UnmarshalTo(wrapper); err != nil {
		return nil, err
	}
	script := new(lua.Lua)
	typed := wrapper.ExtensionConfig.TypedConfig
	if err := typed.UnmarshalTo(script); err != nil {
		return nil, err
	}
	script.DefaultSourceCode = &core.DataSource{Specifier: &core.DataSource_InlineString{InlineString: source}}
	if err := typed.MarshalFrom(script); err != nil {
		return nil, err
	}
	if err := renderer.MarshalFrom(wrapper); err != nil {
		return nil, err
	}
	return cfg, nil
}

func install(l *listener.Listener, cfg *hcm.HttpConnectionManager) error {
	for _, chain := range append(slices.Clone(l.FilterChains), l.DefaultFilterChain) {
		for _, f := range chain.GetFilters() {
			typed := f.GetTypedConfig()
			manager := new(hcm.HttpConnectionManager)
			if !typed.MessageIs(manager) {
				continue
			}
			if err := typed.UnmarshalTo(manager); err != nil {
				return err
			}
			// Gateway traffic uses RDS. Leave EG's inline readiness route alone.
			if manager.GetRds() == nil {
				continue
			}
			for _, filter := range manager.HttpFilters {
				if filter.Name == "gateway-errors" {
					return fmt.Errorf("duplicate gateway-errors filter on %s", l.Name)
				}
			}
			if manager.LocalReplyConfig != nil {
				return fmt.Errorf("conflicting local_reply_config on %s", l.Name)
			}
			manager.HttpFilters = append(slices.Clone(cfg.HttpFilters), manager.HttpFilters...)
			manager.LocalReplyConfig = cfg.LocalReplyConfig
			if err := typed.MarshalFrom(manager); err != nil {
				return err
			}
		}
	}
	return nil
}

type policy struct {
	APIVersion, Kind string
	Metadata         struct{ Namespace, Name string }
	Spec             struct {
		Lua struct{ ConfigMapRef struct{ Name, Key string } }
	}
}

type server struct {
	pb.UnimplementedEnvoyGatewayExtensionServer
	source func(key string) (string, error)
}

func (s *server) PostTranslateModify(_ context.Context, req *pb.PostTranslateModifyRequest) (*pb.PostTranslateModifyResponse, error) {
	res := &pb.PostTranslateModifyResponse{Listeners: req.Listeners, Clusters: req.Clusters, Routes: req.Routes, Secrets: req.Secrets}
	refs := req.GetPostTranslateContext().GetExtensionResources()
	if len(refs) == 0 {
		return res, nil
	}
	if len(refs) != 1 {
		return nil, errors.New("only one GatewayErrorPolicy can target a Gateway")
	}
	var p policy
	if err := json.Unmarshal(refs[0].GetUnstructuredBytes(), &p); err != nil {
		return nil, err
	}
	ref := p.Spec.Lua.ConfigMapRef
	if p.APIVersion != group+"/v1alpha1" || p.Kind != "GatewayErrorPolicy" || p.Metadata.Namespace != namespace || p.Metadata.Name != name || ref.Name != name {
		return nil, errors.New("policy or ConfigMap outside the authorized scope")
	}
	source, err := s.source(ref.Key)
	if err != nil {
		return nil, err
	}
	cfg, err := errorFilters(source)
	if err != nil {
		return nil, err
	}
	for _, l := range req.Listeners {
		if err := install(l, cfg); err != nil {
			return nil, err
		}
	}
	return res, nil
}
