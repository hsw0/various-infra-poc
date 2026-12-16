package main

import (
  "bytes"
  "encoding/json"
  "fmt"
  "io"
  "log"
  "net/http"
  "os"
  "strconv"
  "sync"
  "time"
)

type event struct {
  SequenceNumber string
  EventType      string
  GroupName      string
  SubjectId      string
  SourceId       string
  MembershipType string
  FieldName      string
}

type relay struct {
  token, channel string
  client         *http.Client
  mu             sync.Mutex
  lastSequence   int64
  retryAfter     time.Time
}

func (s *relay) ServeHTTP(w http.ResponseWriter, r *http.Request) {
  var payload struct{ EsbEvent []event }
  body, err := io.ReadAll(http.MaxBytesReader(w, r.Body, 256000))
  if err != nil || json.Unmarshal(body, &payload) != nil || len(payload.EsbEvent) != 1 {
    http.Error(w, "Expected one Grouper ESB event", http.StatusBadRequest)
    return
  }
  e := payload.EsbEvent[0]
  seq, err := strconv.ParseInt(e.SequenceNumber, 10, 64)
  if err != nil || seq <= 0 || e.SubjectId == "" {
    http.Error(w, "Missing sequence or subject", http.StatusBadRequest)
    return
  }
  groupAllowed := e.GroupName == "access:VPN" || e.GroupName == "access:Reporting" ||
    e.GroupName == "access:RoomAAccess" || e.GroupName == "access:ExpenseAccess"
  if !groupAllowed || e.FieldName != "members" || e.MembershipType != "flattened" || e.SourceId != "ad" {
    return
  }
  var text string
  switch e.EventType {
  case "MEMBERSHIP_ADD":
    text = fmt.Sprintf("%s 그룹에 %s 추가", e.GroupName, e.SubjectId)
  case "MEMBERSHIP_DELETE":
    text = fmt.Sprintf("%s 그룹에서 %s 제거", e.GroupName, e.SubjectId)
  default:
    return
  }

  // A Grouper consumer delivers change log entries in sequence order.
  s.mu.Lock()
  defer s.mu.Unlock()
  if seq <= s.lastSequence {
    return
  }
  if s.token != "" {
    if time.Now().Before(s.retryAfter) {
      http.Error(w, "Slack rate limit", http.StatusServiceUnavailable)
      return
    }
    if err := s.post(r, text); err != nil {
      log.Printf("Grouper event %d: %v", seq, err)
      http.Error(w, "Slack delivery failed", http.StatusBadGateway)
      return
    }
  }
  s.lastSequence = seq
  log.Printf("Grouper event %d: %s", seq, text)
  w.WriteHeader(http.StatusOK)
}

func (s *relay) post(r *http.Request, text string) error {
  data, err := json.Marshal(map[string]any{"channel": s.channel, "text": text, "mrkdwn": false})
  if err != nil {
    return err
  }
  req, err := http.NewRequestWithContext(r.Context(), http.MethodPost,
    "https://slack.com/api/chat.postMessage", bytes.NewReader(data))
  if err != nil {
    return err
  }
  req.Header.Set("Authorization", "Bearer "+s.token)
  req.Header.Set("Content-Type", "application/json")
  res, err := s.client.Do(req)
  if err != nil {
    return err
  }
  defer res.Body.Close()
  if res.StatusCode == http.StatusTooManyRequests {
    if seconds, err := strconv.Atoi(res.Header.Get("Retry-After")); err == nil && seconds > 0 {
      s.retryAfter = time.Now().Add(time.Duration(seconds) * time.Second)
    }
  }
  if res.StatusCode != http.StatusOK {
    return fmt.Errorf("Slack returned HTTP %d", res.StatusCode)
  }
  var result struct {
    OK    bool
    Error string
  }
  if err := json.NewDecoder(io.LimitReader(res.Body, 1<<20)).Decode(&result); err != nil {
    return err
  }
  if !result.OK {
    return fmt.Errorf("Slack rejected message: %q", result.Error)
  }
  return nil
}

func main() {
  s := &relay{
    token: os.Getenv("SLACK_BOT_TOKEN"), channel: os.Getenv("SLACK_CHANNEL_ID"),
    client: &http.Client{Timeout: 4 * time.Second},
  }
  if (s.token == "") != (s.channel == "") {
    log.Fatal("Set SLACK_BOT_TOKEN and SLACK_CHANNEL_ID together")
  }
  http.Handle("POST /grouper", s)
  server := &http.Server{Addr: ":8080", ReadHeaderTimeout: 5 * time.Second}
  log.Fatal(server.ListenAndServe())
}
