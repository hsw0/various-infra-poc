package main

import (
  "bytes"
  "context"
  "crypto/hmac"
  "crypto/sha256"
  "database/sql"
  "encoding/hex"
  "encoding/json"
  "errors"
  "flag"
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

  _ "github.com/lib/pq"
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
  signingKey     []byte
  deliverOnce    func(context.Context, int64, func() error) error
  mu             sync.Mutex
  retryAfter     time.Time
}

var applicationGroup = regexp.MustCompile("^access:[A-Za-z][A-Za-z0-9]{0,47}$")
var slackEscape = strings.NewReplacer("&", "&amp;", "<", "&lt;", ">", "&gt;")
var errRateLimited = errors.New("Slack rate limit")
var errSlackDelivery = errors.New("Slack delivery failed")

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

func authenticatedPayload(w http.ResponseWriter, r *http.Request, stream string, key []byte) ([]byte, bool) {
  source := "/apis/v1/namespaces/rabbitmq/rabbitmqsources/" + stream + "#" + stream
  if r.Header.Get("Ce-Specversion") != "1.0" || r.Header.Get("Ce-Type") != "dev.knative.rabbitmq.event" ||
    r.Header.Get("Ce-Source") != source || r.Header.Get("Ce-Id") == "" {
    http.Error(w, "Expected a RabbitMQ CloudEvent", http.StatusBadRequest)
    return nil, false
  }
  body, err := io.ReadAll(http.MaxBytesReader(w, r.Body, 256000))
  var envelope struct {
    Payload   []byte
    Signature string
  }
  if err != nil || json.Unmarshal(body, &envelope) != nil || len(envelope.Payload) == 0 {
    http.Error(w, "Invalid notification envelope", http.StatusBadRequest)
    return nil, false
  }
  signature, err := hex.DecodeString(envelope.Signature)
  mac := hmac.New(sha256.New, key)
  mac.Write([]byte(stream + "\x00"))
  mac.Write(envelope.Payload)
  if err != nil || !hmac.Equal(mac.Sum(nil), signature) {
    http.Error(w, "Invalid notification signature", http.StatusUnauthorized)
    return nil, false
  }
  return envelope.Payload, true
}

func (s *relay) ServeHTTP(w http.ResponseWriter, r *http.Request) {
  body, ok := authenticatedPayload(w, r, "grouper-slack", s.signingKey)
  if !ok {
    return
  }
  var payload struct{ EsbEvent []event }
  if json.Unmarshal(body, &payload) != nil || len(payload.EsbEvent) != 1 {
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

  allowed, err := s.allows(e.GroupName)
  if err != nil {
    log.Printf("Grouper event %d: notification policy: %v", seq, err)
    http.Error(w, "Notification policy unavailable", http.StatusServiceUnavailable)
    return
  }
  if !allowed {
    return
  }
  err = s.deliverOnce(r.Context(), seq, func() error {
    if s.token != "" {
      s.mu.Lock()
      defer s.mu.Unlock()
      if time.Now().Before(s.retryAfter) {
        w.Header().Set("Retry-After", strconv.Itoa(1+int(time.Until(s.retryAfter).Seconds())))
        return errRateLimited
      }
      if err := s.post(r, text); err != nil {
        log.Printf("Grouper event %d: %v", seq, err)
        return errSlackDelivery
      }
    }
    log.Printf("Grouper event %d: %s (subjectId=%q)", seq, text, e.SubjectId)
    return nil
  })
  switch {
  case errors.Is(err, errSlackDelivery):
    http.Error(w, err.Error(), http.StatusBadGateway)
  case errors.Is(err, errRateLimited):
    http.Error(w, err.Error(), http.StatusServiceUnavailable)
  case err != nil:
    log.Printf("Grouper event %d: could not record delivery: %v", seq, err)
    http.Error(w, "Notification storage unavailable", http.StatusServiceUnavailable)
  default:
    w.WriteHeader(http.StatusOK)
  }
}

func recordSlackDelivery(ctx context.Context, db *sql.DB, seq int64, send func() error) error {
  ctx, cancel := context.WithTimeout(ctx, 8*time.Second)
  defer cancel()
  tx, err := db.BeginTx(ctx, nil)
  if err != nil {
    return err
  }
  defer tx.Rollback()
  // The unique key also serializes concurrent deliveries of the same event during a rollout.
  result, err := tx.ExecContext(ctx, `INSERT INTO relay.slack_receipts (sequence_number)
    VALUES ($1) ON CONFLICT DO NOTHING`, seq)
  if err != nil {
    return err
  }
  inserted, err := result.RowsAffected()
  if err != nil || inserted == 0 {
    return err
  }
  if err := send(); err != nil {
    return err
  }
  return tx.Commit()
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
  portal := flag.Bool("portal", false, "receive Backstage workflow notifications")
  flag.Parse()
  key, err := hex.DecodeString(os.Getenv("NOTIFICATION_SIGNING_KEY"))
  if err != nil || len(key) != 32 {
    log.Fatal("Missing notification signing key")
  }
  db, err := sql.Open("postgres", "")
  if err != nil {
    log.Fatal(err)
  }
  defer db.Close()
  db.SetMaxOpenConns(4)
  s := &relay{
    token: os.Getenv("SLACK_BOT_TOKEN"), channel: os.Getenv("SLACK_CHANNEL_ID"),
    groupsFile: "/run/configmaps/notifications/groups.json",
    client: &http.Client{Timeout: 4 * time.Second},
    signingKey: key,
    deliverOnce: func(ctx context.Context, seq int64, send func() error) error {
      return recordSlackDelivery(ctx, db, seq, send)
    },
  }
  if (s.token == "") != (s.channel == "") {
    log.Fatal("Set SLACK_BOT_TOKEN and SLACK_CHANNEL_ID together")
  }
  http.Handle("POST /grouper", s)
  if *portal {
    sink, err := newPortalSink(db, key)
    if err != nil {
      log.Fatal(err)
    }
    http.Handle("POST /workflow", sink)
    http.Handle("POST /workflow/poll", portalPoller(db, key))
  }
  http.HandleFunc("GET /healthz", func(w http.ResponseWriter, _ *http.Request) {
    w.WriteHeader(http.StatusOK)
  })
  server := &http.Server{Addr: ":8080", ReadHeaderTimeout: 5 * time.Second}
  log.Fatal(server.ListenAndServe())
}
