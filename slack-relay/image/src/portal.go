package main

import (
  "bytes"
  "context"
  "crypto/tls"
  "crypto/x509"
  "database/sql"
  "encoding/json"
  "errors"
  "fmt"
  "io"
  "log"
  "net/http"
  "net/url"
  "os"
  "strings"
  "time"
)

const portalStream = "grouper-portal"

type workflowEvent struct {
  ID, Action, Recipient string
}

var workflowTitles = map[string]string{"request": "승인 요청", "approve": "신청 승인", "disapprove": "신청 반려"}

type portalSink struct {
  signingKey []byte
  deliver func(context.Context, workflowEvent) error
}

func (s portalSink) ServeHTTP(w http.ResponseWriter, r *http.Request) {
  body, ok := authenticatedPayload(w, r, portalStream, s.signingKey)
  if !ok {
    return
  }
  var event workflowEvent
  if json.Unmarshal(body, &event) != nil || workflowTitles[event.Action] == "" ||
    event.ID == "" || len(event.ID) > 126 || event.Recipient == "" || len(event.Recipient) > 126 {
    http.Error(w, "Invalid workflow notification", http.StatusBadRequest)
    return
  }
  if err := s.deliver(r.Context(), event); err != nil {
    log.Printf("Workflow notification delivery failed: %v", err)
    http.Error(w, "Portal notification unavailable", http.StatusServiceUnavailable)
    return
  }
  w.WriteHeader(http.StatusOK)
}

func recordWorkflowDelivery(ctx context.Context, db *sql.DB, event workflowEvent,
    send func(context.Context, workflowEvent, string, string) error) error {
  ctx, cancel := context.WithTimeout(ctx, 14*time.Second)
  defer cancel()
  tx, err := db.BeginTx(ctx, nil)
  if err != nil {
    return err
  }
  defer tx.Rollback()
  // Serialize redeliveries of the same recipient and action across overlapping revisions.
  key := event.ID + ":" + event.Action + ":" + event.Recipient
  if _, err := tx.ExecContext(ctx, `SELECT pg_advisory_xact_lock(hashtextextended($1, 3187))`, key); err != nil {
    return err
  }
  var login, name string
  err = tx.QueryRowContext(ctx, `SELECT n.recipient_login, COALESCE(n.workflow_name, '')
    FROM relay.portal_workflow_notifications n
    LEFT JOIN relay.portal_notification_receipts r USING (id, action, recipient)
    WHERE (n.id, n.action, n.recipient) = ($1, $2, $3) AND r.id IS NULL`,
    event.ID, event.Action, event.Recipient).Scan(&login, &name)
  if errors.Is(err, sql.ErrNoRows) {
    // The request may have closed or the approver may have changed while queued.
    return nil
  }
  if err != nil {
    return err
  }
  if err := send(ctx, event, login, name); err != nil {
    return err
  }
  if _, err := tx.ExecContext(ctx, `INSERT INTO relay.portal_notification_receipts (id, action, recipient)
    VALUES ($1, $2, $3) ON CONFLICT DO NOTHING`, event.ID, event.Action, event.Recipient); err != nil {
    return err
  }
  return tx.Commit()
}

func postPortal(ctx context.Context, client *http.Client, endpoint, contentType, token string, payload io.Reader) ([]byte, error) {
  req, err := http.NewRequestWithContext(ctx, http.MethodPost, endpoint, payload)
  if err != nil {
    return nil, err
  }
  if req.URL.Scheme != "https" || req.URL.Hostname() == "" || req.URL.User != nil {
    return nil, errors.New("expected an HTTPS endpoint without credentials")
  }
  req.Header.Set("Content-Type", contentType)
  if token != "" {
    req.Header.Set("Authorization", "Bearer " + token)
  }
  res, err := client.Do(req)
  if err != nil {
    return nil, err
  }
  defer res.Body.Close()
  if res.StatusCode != http.StatusOK {
    return nil, fmt.Errorf("%s returned HTTP %d", req.URL.Host, res.StatusCode)
  }
  return io.ReadAll(io.LimitReader(res.Body, 1<<20))
}

func sendPortalNotification(ctx context.Context, client *http.Client, assertion string, event workflowEvent, login, name string) error {
  form := url.Values{
    "client_id": {"grouper-notifications"}, "grant_type": {"client_credentials"},
    "client_assertion_type": {"urn:ietf:params:oauth:client-assertion-type:jwt-bearer"},
    "client_assertion": {assertion},
  }
  body, err := postPortal(ctx, client, os.Getenv("TOKEN_ENDPOINT"), "application/x-www-form-urlencoded", "", strings.NewReader(form.Encode()))
  if err != nil {
    return err
  }
  var grant struct{ AccessToken string `json:"access_token"` }
  if json.Unmarshal(body, &grant) != nil || grant.AccessToken == "" {
    return errors.New("Keycloak response has no service token")
  }
  link := "/my-requests"
  if event.Action == "request" {
    link = "/approvals"
  }
  name = strings.TrimSpace(name)
  if name == "" {
    name = "업무 도구"
  }
  payload, err := json.Marshal(map[string]any{
    "recipients": map[string]string{"type": "entity", "entityRef": "user:default/" + login},
    "payload": map[string]string{
      "title": workflowTitles[event.Action] + " · " + name, "link": link, "topic": "업무 도구",
      "scope": "workflow:" + event.ID + ":" + event.Action, "severity": "normal",
    },
  })
  if err != nil {
    return err
  }
  body, err = postPortal(ctx, client, os.Getenv("NOTIFICATIONS_ENDPOINT"), "application/json", grant.AccessToken, bytes.NewReader(payload))
  if err != nil {
    return err
  }
  var notifications []json.RawMessage
  if json.Unmarshal(body, &notifications) != nil || notifications == nil {
    return errors.New("Backstage response is not a notification list")
  }
  return nil // An empty list also acknowledges a user's notification preferences.
}

func gatewayTLSConfig() (*tls.Config, error) {
  ca, err := os.ReadFile("/run/configmaps/trust/gateway.pem")
  if err != nil {
    return nil, err
  }
  roots := x509.NewCertPool()
  if !roots.AppendCertsFromPEM(ca) {
    return nil, errors.New("Invalid Gateway CA")
  }
  return &tls.Config{RootCAs: roots, MinVersion: tls.VersionTLS12}, nil
}

func newPortalSink(db *sql.DB, key []byte) (portalSink, error) {
  gatewayTLS, err := gatewayTLSConfig()
  if err != nil {
    return portalSink{}, err
  }
  transport := http.DefaultTransport.(*http.Transport).Clone()
  transport.Proxy = nil
  transport.TLSClientConfig = gatewayTLS
  client := &http.Client{Transport: transport, Timeout: 5 * time.Second,
    CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
  return portalSink{signingKey: key, deliver: func(ctx context.Context, event workflowEvent) error {
    return recordWorkflowDelivery(ctx, db, event, func(ctx context.Context, event workflowEvent, login, name string) error {
      assertion, err := os.ReadFile("/run/secrets/keycloak/token")
      if err != nil {
        return err
      }
      return sendPortalNotification(ctx, client, strings.TrimSpace(string(assertion)), event, login, name)
    })
  }}, nil
}
