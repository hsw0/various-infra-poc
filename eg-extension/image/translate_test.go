package main

import (
	"context"
	"errors"
	"testing"

	pb "github.com/envoyproxy/gateway/proto/extension"
	listener "github.com/envoyproxy/go-control-plane/envoy/config/listener/v3"
	matching "github.com/envoyproxy/go-control-plane/envoy/extensions/common/matching/v3"
	lua "github.com/envoyproxy/go-control-plane/envoy/extensions/filters/http/lua/v3"
	hcm "github.com/envoyproxy/go-control-plane/envoy/extensions/filters/network/http_connection_manager/v3"
	"google.golang.org/protobuf/proto"
	"google.golang.org/protobuf/types/known/anypb"
)

func fixture(t *testing.T) *pb.PostTranslateModifyRequest {
	t.Helper()
	chain := func() *listener.FilterChain {
		typed, err := anypb.New(&hcm.HttpConnectionManager{
			StatPrefix:     "original",
			RouteSpecifier: &hcm.HttpConnectionManager_Rds{Rds: &hcm.Rds{RouteConfigName: "app"}},
			HttpFilters:    []*hcm.HttpFilter{{Name: "router"}},
		})
		if err != nil {
			t.Fatal(err)
		}
		return &listener.FilterChain{Filters: []*listener.Filter{{Name: "hcm", ConfigType: &listener.Filter_TypedConfig{TypedConfig: typed}}}}
	}
	ref := &pb.ExtensionResource{UnstructuredBytes: []byte(`{"apiVersion":"extension.envoygateway.syscall.io/v1alpha1","kind":"GatewayErrorPolicy","metadata":{"namespace":"poc-gateway","name":"gateway-errors"},"spec":{"lua":{"configMapRef":{"name":"gateway-errors","key":"errors.lua"}}}}`)}
	return &pb.PostTranslateModifyRequest{
		PostTranslateContext: &pb.PostTranslateExtensionContext{ExtensionResources: []*pb.ExtensionResource{ref}},
		Listeners: []*listener.Listener{
			{Name: "arbitrary", FilterChains: []*listener.FilterChain{chain()}, DefaultFilterChain: chain()},
			{Name: "tcp", FilterChains: []*listener.FilterChain{{Filters: []*listener.Filter{{Name: "tcp_proxy"}}}}},
		},
	}
}

func TestTranslation(t *testing.T) {
	source := "function envoy_on_response(h) end"
	s := server{source: func(key string) (string, error) {
		if key != "errors.lua" {
			t.Fatal(key)
		}
		return source, nil
	}}
	req := fixture(t)
	before := proto.Clone(req.Listeners[1])
	res, err := s.PostTranslateModify(context.Background(), req)
	if err != nil {
		t.Fatal(err)
	}
	if !proto.Equal(before, res.Listeners[1]) {
		t.Fatal("TCP listener changed")
	}
	l := res.Listeners[0]
	for _, chain := range []*listener.FilterChain{l.DefaultFilterChain, l.FilterChains[0]} {
		manager := new(hcm.HttpConnectionManager)
		if err := chain.Filters[0].GetTypedConfig().UnmarshalTo(manager); err != nil {
			t.Fatal(err)
		}
		if manager.StatPrefix != "original" || manager.LocalReplyConfig == nil || len(manager.HttpFilters) != 3 || manager.HttpFilters[2].Name != "router" {
			t.Fatal(manager)
		}
		wrapper := new(matching.ExtensionWithMatcher)
		if err := manager.HttpFilters[1].GetTypedConfig().UnmarshalTo(wrapper); err != nil {
			t.Fatal(err)
		}
		code := new(lua.Lua)
		if err := wrapper.ExtensionConfig.TypedConfig.UnmarshalTo(code); err != nil {
			t.Fatal(err)
		}
		if code.DefaultSourceCode.GetInlineString() != source {
			t.Fatal("missing inline code")
		}
	}
	if _, err := s.PostTranslateModify(context.Background(), req); err == nil {
		t.Fatal("duplicate installation accepted")
	}
}

func TestPolicyScope(t *testing.T) {
	s := server{source: func(string) (string, error) { return "", errors.New("missing source") }}
	req := fixture(t)
	if _, err := s.PostTranslateModify(context.Background(), req); err == nil {
		t.Fatal("missing source accepted")
	}
	req.PostTranslateContext = nil
	before := proto.Clone(req.Listeners[0])
	res, err := s.PostTranslateModify(context.Background(), req)
	if err != nil || !proto.Equal(before, res.Listeners[0]) {
		t.Fatal("unexpected changes without policy", err)
	}
}
