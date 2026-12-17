package main

import (
  "encoding/json"
  "io"
  "net/http"
  "net/http/httptest"
  "os"
  "strings"
  "testing"
  "time"
)

type transport func(*http.Request) (*http.Response, error)

func (f transport) RoundTrip(r *http.Request) (*http.Response, error) { return f(r) }

func TestSlackDelivery(t *testing.T) {
  const attrs = `,"subjectAttributes":[["sAMAccountName","minji.kim"],["displayName","김민지"]]`
  const payload = `{"esbEvent":[{"eventType":"MEMBERSHIP_ADD","sequenceNumber":"42","groupName":"access:VPN",` +
    `"fieldName":"members","membershipType":"flattened","sourceId":"ad",` +
    `"subjectId":"f90a4d67-7df3-4cdd-befa-a95c4b66c02a"` + attrs + `}]}`
  calls := 0
  wantText := "access:VPN 그룹에 김민지 (minji.kim) 추가"
  groupsFile := t.TempDir() + "/groups.json"
  publish := func(groups string) {
    t.Helper()
    if err := os.WriteFile(groupsFile+".new", []byte(groups), 0600); err != nil {
      t.Fatal(err)
    }
    if err := os.Rename(groupsFile+".new", groupsFile); err != nil {
      t.Fatal(err)
    }
  }
  status, response := 200, `{"ok":false,"error":"not_in_channel"}`
  slack := &relay{token: "test-token", channel: "C123", groupsFile: groupsFile, client: &http.Client{Transport: transport(
    func(r *http.Request) (*http.Response, error) {
      calls++
      if r.URL.String() != "https://slack.com/api/chat.postMessage" || r.Method != "POST" ||
        r.Header.Get("Authorization") != "Bearer test-token" {
        t.Fatal("wrong Slack request")
      }
      var msg map[string]any
      if err := json.NewDecoder(r.Body).Decode(&msg); err != nil || msg["channel"] != "C123" ||
        msg["text"] != wantText || msg["mrkdwn"] != false || msg["parse"] != "none" {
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
  send(strings.ReplaceAll(payload, "access:VPN", "access:aws:Billing"), 200, 0)
  send(strings.ReplaceAll(payload, "MEMBERSHIP_ADD", "UNKNOWN"), 200, 0)
  send(strings.ReplaceAll(payload, "flattened", "immediate"), 200, 0)
  send(strings.ReplaceAll(payload, `"members"`, `"admins"`), 200, 0)
  send(strings.ReplaceAll(payload, `"ad"`, `"jdbc"`), 200, 0)
  send(payload, 503, 0) // Missing policy. Retry the same sequence after publication.
  for _, invalid := range []string{`[`, `null`, `{}`, `["access:VPN",null]`, `["access:VPN",3]`,
    `["access:VPN","access:org:Employee"]`, `["access:VPN","access:aws:Billing"]`, `["access:VPN"][]`} {
    publish(invalid)
    send(payload, 503, 0)
  }
  publish(`[]`)
  send(payload, 200, 0)
  publish(`["access:Reporting","access:VPN"]`)
  send(strings.ReplaceAll(payload, "access:VPN", "access:Unknown"), 200, 0)
  send(payload, 502, 1)
  status = 429
  send(payload, 502, 2)
  send(payload, 503, 2)
  slack.retryAfter = time.Time{}
  status, response = 200, `{"ok":true}`
  send(payload, 200, 3)
  send(payload, 200, 3)
  // Offboarding can remove the AD account before Grouper publishes its deletion.
  wantText = "access:VPN 그룹에서 조회할 수 없는 사용자 제거"
  deleted := strings.NewReplacer("MEMBERSHIP_ADD", "MEMBERSHIP_DELETE", "42", "43", attrs, "").Replace(payload)
  send(deleted, 200, 4)

  publish(`null`) // Do not fall back to a previously valid policy.
  send(strings.ReplaceAll(payload, "42", "44"), 503, 4)
  publish(`["access:DataResearch"]`)
  send(strings.ReplaceAll(payload, "42", "44"), 200, 4)
  wantText = "access:DataResearch 그룹에 A &amp; B &lt;!channel&gt; &lt;@U123&gt; *문자* (minji.kim) 추가"
  send(strings.NewReplacer("access:VPN", "access:DataResearch", "42", "45",
    "김민지", `A & B\r\n<!channel> <@U123> *문자*`).Replace(payload), 200, 5)
}

func TestPartialSubjectAttributes(t *testing.T) {
  const guid = "f90a4d67-7df3-4cdd-befa-a95c4b66c02a"
  for _, tt := range []struct {
    pairs [][]string
    want  string
  }{
    {[][]string{{"sAMAccountName", "minji.kim"}, {"displayName", " "}}, "minji.kim"},
    {[][]string{{"displayName", " 김민지 "}, {"sAMAccountName"}}, "김민지"},
    {[][]string{{"displayName", guid}, {"mail", "minji.kim@example.org"}}, "조회할 수 없는 사용자"},
  } {
    e := event{SubjectId: guid, SubjectAttributes: tt.pairs}
    if got := e.subjectLabel(); got != tt.want {
      t.Errorf("label for %q = %q, want %q", tt.pairs, got, tt.want)
    }
  }
}
