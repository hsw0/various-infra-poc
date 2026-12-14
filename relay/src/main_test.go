package main

import (
  "encoding/json"
  "io"
  "net/http"
  "net/http/httptest"
  "strings"
  "testing"
  "time"
)

type transport func(*http.Request) (*http.Response, error)

func (f transport) RoundTrip(r *http.Request) (*http.Response, error) { return f(r) }

func TestSlackDelivery(t *testing.T) {
  const payload = `{"esbEvent":[{"eventType":"MEMBERSHIP_ADD","sequenceNumber":"42","groupName":"access:VPN",` +
    `"fieldName":"members","membershipType":"flattened","sourceId":"ad","subjectId":"alice"}]}`
  calls := 0
  status, response := 200, `{"ok":false,"error":"not_in_channel"}`
  slack := &relay{token: "test-token", channel: "C123", client: &http.Client{Transport: transport(
    func(r *http.Request) (*http.Response, error) {
      calls++
      if r.URL.String() != "https://slack.com/api/chat.postMessage" || r.Method != "POST" ||
        r.Header.Get("Authorization") != "Bearer test-token" {
        t.Fatal("wrong Slack request")
      }
      var msg struct{ Channel, Text string }
      if err := json.NewDecoder(r.Body).Decode(&msg); err != nil || msg.Channel != "C123" ||
        !strings.Contains(msg.Text, "access:VPN") || !strings.Contains(msg.Text, "alice") {
        t.Fatalf("wrong Slack message: %+v", msg)
      }
      return &http.Response{StatusCode: status, Header: http.Header{"Retry-After": {"30"}},
        Body: io.NopCloser(strings.NewReader(response))}, nil
    })}}
  send := func(body string, wantStatus, wantCalls int) {
    t.Helper()
    w := httptest.NewRecorder()
    slack.ServeHTTP(w, httptest.NewRequest("POST", "/grouper", strings.NewReader(body)))
    if w.Code != wantStatus || calls != wantCalls {
      t.Fatalf("got HTTP %d and %d Slack requests, want %d and %d", w.Code, calls, wantStatus, wantCalls)
    }
  }
  send(`{"Subject":"Keycloak email"}`, 400, 0)
  send(strings.ReplaceAll(payload, "access:VPN", "access:org:department-Data"), 200, 0)
  send(payload, 502, 1)
  status = 429
  send(payload, 502, 2)
  send(payload, 503, 2)
  slack.retryAfter = time.Time{}
  status, response = 200, `{"ok":true}`
  send(payload, 200, 3)
  send(payload, 200, 3)
  deleted := strings.NewReplacer("MEMBERSHIP_ADD", "MEMBERSHIP_DELETE", "42", "43").Replace(payload)
  send(deleted, 200, 4)
}
