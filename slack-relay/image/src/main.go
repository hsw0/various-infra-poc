package main

import (
  "bytes"
  "encoding/json"
  "fmt"
  "io"
  "log"
  "net/http"
  "os"
  "regexp"
  "strconv"
  "strings"
  "sync"
  "time"
  "unicode"
)

type event struct {
  SequenceNumber    string
  EventType         string
  GroupName         string
  SubjectId         string
  SubjectAttributes [][]string
  SourceId          string
  MembershipType    string
  FieldName         string
}

func (e event) subjectLabel() string {
  var name, login string
  // EsbConsumer sends [key, value] pairs only for attributes it can still resolve.
  for _, pair := range e.SubjectAttributes {
    if len(pair) != 2 {
      continue
    }
    value := strings.Join(strings.FieldsFunc(pair[1], func(r rune) bool {
      return r == ' ' || !unicode.IsPrint(r)
    }), " ")
    if value == "" || strings.EqualFold(value, e.SubjectId) {
      continue
    }
    switch pair[0] {
    case "displayName":
      name = value
    case "sAMAccountName":
      login = value
    }
  }
  switch {
  case name != "" && login != "":
    return name + " (" + login + ")"
  case name != "":
    return name
  case login != "":
    return login
  default:
    return "조회할 수 없는 사용자"
  }
}

type relay struct {
  token, channel string
  groupsFile     string
  client         *http.Client
  mu             sync.Mutex
  lastSequence   int64
  retryAfter     time.Time
}

var applicationGroup = regexp.MustCompile("^access:[A-Za-z][A-Za-z0-9]{0,47}$")
var slackEscape = strings.NewReplacer("&", "&amp;", "<", "&lt;", ">", "&gt;")

func (s *relay) allows(group string) (bool, error) {
  // The policy publisher atomically replaces the file. Read and validate the whole snapshot.
  data, err := os.ReadFile(s.groupsFile)
  if err != nil {
    return false, err
  }
  var groups []string
  if json.Unmarshal(data, &groups) != nil || groups == nil {
    return false, fmt.Errorf("expected a JSON array of application groups")
  }
  allowed := false
  for _, name := range groups {
    if !applicationGroup.MatchString(name) {
      return false, fmt.Errorf("invalid application group")
    }
    allowed = allowed || name == group
  }
  return allowed, nil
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
  if e.FieldName != "members" || e.MembershipType != "flattened" || e.SourceId != "ad" ||
    !applicationGroup.MatchString(e.GroupName) {
    return
  }
  var text string
  switch e.EventType {
  case "MEMBERSHIP_ADD":
    text = fmt.Sprintf("%s 그룹에 %s 추가", e.GroupName, e.subjectLabel())
  case "MEMBERSHIP_DELETE":
    text = fmt.Sprintf("%s 그룹에서 %s 제거", e.GroupName, e.subjectLabel())
  default:
    return
  }

  // A Grouper consumer delivers change log entries in sequence order.
  s.mu.Lock()
  defer s.mu.Unlock()
  if seq <= s.lastSequence {
    return
  }
  allowed, err := s.allows(e.GroupName)
  if err != nil {
    log.Printf("Grouper event %d: notification policy: %v", seq, err)
    http.Error(w, "Notification policy unavailable", http.StatusServiceUnavailable)
    return
  }
  if !allowed {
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
  log.Printf("Grouper event %d: %s (subjectId=%q)", seq, text, e.SubjectId)
  w.WriteHeader(http.StatusOK)
}

func (s *relay) post(r *http.Request, text string) error {
  data, err := json.Marshal(map[string]any{
    "channel": s.channel, "text": slackEscape.Replace(text), "mrkdwn": false, "parse": "none",
  })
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
    groupsFile: "/run/configmaps/notifications/groups.json",
    client: &http.Client{Timeout: 4 * time.Second},
  }
  if (s.token == "") != (s.channel == "") {
    log.Fatal("Set SLACK_BOT_TOKEN and SLACK_CHANNEL_ID together")
  }
  http.Handle("POST /grouper", s)
  http.HandleFunc("GET /healthz", func(w http.ResponseWriter, _ *http.Request) {
    w.WriteHeader(http.StatusOK)
  })
  server := &http.Server{Addr: ":8080", ReadHeaderTimeout: 5 * time.Second}
  log.Fatal(server.ListenAndServe())
}
