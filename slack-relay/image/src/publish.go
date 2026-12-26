package main

import (
  "context"
  "crypto/hmac"
  "crypto/sha256"
  "database/sql"
  "encoding/hex"
  "encoding/json"
  "errors"
  "log"
  "net"
  "net/http"
  "net/url"
  "os"
  "time"

  amqp "github.com/rabbitmq/amqp091-go"
)

func portalPoller(db *sql.DB, key []byte) http.HandlerFunc {
  return func(w http.ResponseWriter, r *http.Request) {
    if r.Header.Get("Ce-Specversion") != "1.0" || r.Header.Get("Ce-Type") != "dev.knative.sources.ping" ||
      r.Header.Get("Ce-Source") != "/apis/v1/namespaces/portal/pingsources/portal-notifications" {
      http.Error(w, "Expected a portal timer event", http.StatusBadRequest)
      return
    }
    // A timer only wakes the poller. All event data comes from the database.
    if err := publishPending(r.Context(), db, key); err != nil {
      log.Printf("Could not publish pending workflow notifications: %v", err)
      http.Error(w, "Portal publisher unavailable", http.StatusServiceUnavailable)
      return
    }
    w.WriteHeader(http.StatusNoContent)
  }
}

func publishPending(ctx context.Context, db *sql.DB, key []byte) error {
  ctx, cancel := context.WithTimeout(ctx, 12*time.Second)
  defer cancel()
  tx, err := db.BeginTx(ctx, nil)
  if err != nil {
    return err
  }
  defer tx.Rollback()
  var locked bool
  if err := tx.QueryRowContext(ctx, `SELECT pg_try_advisory_xact_lock(576319042)`).Scan(&locked); err != nil || !locked {
    return err
  }
  rows, err := tx.QueryContext(ctx, `SELECT id, action, recipient FROM relay.portal_pending_notifications
    GROUP BY id, action, recipient ORDER BY min(published_at) NULLS FIRST, id, action, recipient LIMIT 50`)
  if err != nil {
    return err
  }
  defer rows.Close()
  var events []workflowEvent
  for rows.Next() {
    var event workflowEvent
    if err := rows.Scan(&event.ID, &event.Action, &event.Recipient); err != nil {
      return err
    }
    events = append(events, event)
  }
  if err := rows.Err(); err != nil || len(events) == 0 {
    return err
  }

  gatewayTLS, err := gatewayTLSConfig()
  if err != nil {
    return err
  }
  broker := url.URL{Scheme: "amqps", Host: "rabbitmq.rabbitmq.svc.cluster.local:5671", Path: "/world",
    User: url.UserPassword(os.Getenv("PORTAL_RABBITMQ_username"), os.Getenv("PORTAL_RABBITMQ_password"))}
  conn, err := amqp.DialConfig(broker.String(), amqp.Config{TLSClientConfig: gatewayTLS, Dial: func(network, addr string) (net.Conn, error) {
    socket, err := (&net.Dialer{Timeout: 4 * time.Second}).DialContext(ctx, network, addr)
    if err == nil {
      context.AfterFunc(ctx, func() { socket.Close() })
    }
    return socket, err
  }})
  if err != nil {
    return err
  }
  defer conn.CloseDeadline(time.Now().Add(12 * time.Second))
  channel, err := conn.Channel()
  if err != nil {
    return err
  }
  returns := channel.NotifyReturn(make(chan amqp.Return, 1))
  if err := channel.Confirm(false); err != nil {
    return err
  }
  send := func(event workflowEvent) error {
    return publishWorkflow(ctx, channel, returns, key, event)
  }
  record := func(event workflowEvent) error {
    _, err := tx.ExecContext(ctx, `INSERT INTO relay.portal_notification_publications (id, action, recipient, published_at)
      VALUES ($1, $2, $3, statement_timestamp()) ON CONFLICT (id, action, recipient)
      DO UPDATE SET published_at = excluded.published_at`, event.ID, event.Action, event.Recipient)
    return err
  }
  return publishBatch(events, send, record, tx.Commit)
}

func publishBatch(events []workflowEvent, send, record func(workflowEvent) error, commit func() error) error {
  for _, event := range events {
    if err := send(event); err != nil {
      // A later rejection cannot undo messages already confirmed by the broker.
      return errors.Join(err, commit())
    }
    if err := record(event); err != nil {
      return err
    }
  }
  return commit()
}

func publishWorkflow(ctx context.Context, channel *amqp.Channel, returns <-chan amqp.Return, key []byte, event workflowEvent) error {
  payload, err := json.Marshal(event)
  if err != nil {
    return err
  }
  mac := hmac.New(sha256.New, key)
  mac.Write([]byte(portalStream + "\x00"))
  mac.Write(payload)
  body, err := json.Marshal(map[string]any{"payload": payload, "signature": hex.EncodeToString(mac.Sum(nil))})
  if err != nil {
    return err
  }
  confirmation, err := channel.PublishWithDeferredConfirmWithContext(ctx, portalStream, "workflow.changed", true, false,
    amqp.Publishing{ContentType: "application/json", DeliveryMode: amqp.Persistent, Body: body})
  if err != nil {
    return err
  }
  ack, err := confirmation.WaitContext(ctx)
  if err != nil {
    return err
  }
  if !ack {
    return errors.New("RabbitMQ rejected workflow notification")
  }
  select {
  case <-returns:
    return errors.New("Workflow notification has no bound queue")
  default:
    return nil
  }
}
