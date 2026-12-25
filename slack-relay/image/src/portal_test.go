package main

import (
  "context"
  "encoding/json"
  "errors"
  "io"
  "net/http"
  "net/http/httptest"
  "strings"
  "testing"
)

func TestPartialPortalPublish(t *testing.T) {
  rejected := errors.New("rejected")
  failed := errors.New("commit failed")
  events := []workflowEvent{{ID: "first"}, {ID: "rejected"}, {ID: "later"}}
  for _, commitErr := range []error{nil, failed} {
    var attempts, commits int
    var recorded []string
    err := publishBatch(events, func(e workflowEvent) error {
      attempts++
      if e.ID == "rejected" {
        return rejected
      }
      return nil
    }, func(e workflowEvent) error {
      recorded = append(recorded, e.ID)
      return nil
    }, func() error {
      commits++
      return commitErr
    })
    if attempts != 2 || commits != 1 || len(recorded) != 1 || recorded[0] != "first" {
      t.Fatalf("attempts=%d commits=%d recorded=%v", attempts, commits, recorded)
    }
    if !errors.Is(err, rejected) || errors.Is(err, failed) != (commitErr != nil) {
      t.Fatalf("lost publisher or database error: %v", err)
    }
  }
}

func TestPortalNotification(t *testing.T) {
  const tokenEndpoint = "https://issuer.example.test/token"
  const notificationsEndpoint = "https://portal.example.test/notify"
  t.Setenv("TOKEN_ENDPOINT", tokenEndpoint)
  t.Setenv("NOTIFICATIONS_ENDPOINT", notificationsEndpoint)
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
  if _, err := postPortal(t.Context(), client, "http://issuer.example.test/token", "application/json", "secret", nil); err == nil || calls != 0 {
    t.Fatal("insecure token endpoint accepted")
  }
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
