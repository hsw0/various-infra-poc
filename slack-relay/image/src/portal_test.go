package main

import (
  "context"
  "encoding/json"
  "io"
  "net/http"
  "net/http/httptest"
  "strings"
  "testing"
)

func TestPortalNotification(t *testing.T) {
  calls := 0
  client := &http.Client{Transport: transport(func(req *http.Request) (*http.Response, error) {
    calls++
    response := `{"access_token":"service-token"}`
    switch req.URL.String() {
    case tokenEndpoint:
      if err := req.ParseForm(); err != nil || req.Form.Get("client_assertion") != "relay-assertion" ||
        req.Form.Get("client_id") != "grouper-notifications" {
        t.Fatal("incorrect federated token request")
      }
    case notificationsEndpoint:
      var message struct{ Recipients, Payload map[string]string }
      if err := json.NewDecoder(req.Body).Decode(&message); err != nil ||
        req.Header.Get("Authorization") != "Bearer service-token" ||
        message.Recipients["entityRef"] != "user:default/current.reviewer" ||
        message.Payload["scope"] != "workflow:request-1:request" ||
        message.Payload["title"] != "승인 요청 · VPN" || message.Payload["link"] != "/approvals" {
        t.Fatal("incorrect workflow notification")
      }
      response = `[]`
    default:
      t.Fatal("unexpected endpoint")
    }
    return &http.Response{StatusCode: http.StatusOK, Body: io.NopCloser(strings.NewReader(response))}, nil
  })}
  key := []byte("test-key")
  sink := portalSink{signingKey: key, deliver: func(ctx context.Context, event workflowEvent) error {
    return sendPortalNotification(ctx, client, "relay-assertion", event, "current.reviewer", "VPN")
  }}
  body := `{"id":"request-1","action":"request","recipient":"immutable-user-id"}`
  forged := sourceRequest(t, "grouper-slack", "/workflow", body, key)
  forged.Header.Set("Ce-Source", "/apis/v1/namespaces/rabbitmq/rabbitmqsources/grouper-portal#grouper-portal")
  rec := httptest.NewRecorder()
  sink.ServeHTTP(rec, forged)
  if rec.Code != http.StatusUnauthorized || calls != 0 {
    t.Fatal("a membership event crossed into the workflow stream")
  }
  rec = httptest.NewRecorder()
  sink.ServeHTTP(rec, sourceRequest(t, portalStream, "/workflow", body, key))
  if rec.Code != http.StatusOK || calls != 2 {
    t.Fatalf("portal notification returned %d with %d HTTP requests", rec.Code, calls)
  }
}
