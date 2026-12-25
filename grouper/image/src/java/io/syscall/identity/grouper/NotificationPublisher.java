package io.syscall.identity.grouper;

import com.rabbitmq.client.AMQP;
import com.rabbitmq.client.Channel;
import com.rabbitmq.client.Connection;
import com.rabbitmq.client.ConnectionFactory;
import edu.internet2.middleware.grouper.app.loader.GrouperDaemonUtils;
import edu.internet2.middleware.grouper.esb.listener.EsbListenerBase;
import edu.internet2.middleware.grouper.util.GrouperUtil;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.util.Base64;
import java.util.HexFormat;
import java.util.Map;
import java.util.concurrent.TimeoutException;
import java.util.concurrent.atomic.AtomicBoolean;
import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;
import javax.net.ssl.SSLContext;

/** Publish confirmed, authenticated messages through the write-only Grouper account. */
public final class NotificationPublisher implements AutoCloseable {
  private final Connection connection;
  private final Channel channel;
  private final Mac mac;
  private final AtomicBoolean returned = new AtomicBoolean();

  public NotificationPublisher() throws IOException, TimeoutException, GeneralSecurityException {
    mac = Mac.getInstance("HmacSHA256");
    mac.init(new SecretKeySpec(HexFormat.of().parseHex(System.getenv("NOTIFICATION_SIGNING_KEY")), "HmacSHA256"));
    var factory = new ConnectionFactory();
    factory.setHost("rabbitmq.rabbitmq.svc.cluster.local");
    factory.setPort(5671);
    factory.useSslProtocol(SSLContext.getDefault());
    factory.enableHostnameVerification();
    factory.setVirtualHost("world");
    factory.setUsername(System.getenv("GROUPER_RABBITMQ_username"));
    factory.setPassword(System.getenv("GROUPER_RABBITMQ_password"));
    factory.setConnectionTimeout(5000);
    factory.setHandshakeTimeout(5000);
    factory.setChannelRpcTimeout(5000);
    factory.setAutomaticRecoveryEnabled(false);
    connection = factory.newConnection("grouper-notifications");
    try {
      channel = connection.createChannel();
      channel.confirmSelect();
      channel.addReturnListener(message -> returned.set(true));
    } catch (IOException | RuntimeException failure) {
      connection.abort(1000);
      throw failure;
    }
  }

  public void publish(String exchange, String routingKey, String json)
      throws IOException, InterruptedException, TimeoutException {
    byte[] payload = json.getBytes(StandardCharsets.UTF_8);
    // The exchange binds a signed payload to its consumer even on a network without NetworkPolicy.
    mac.update(exchange.getBytes(StandardCharsets.UTF_8));
    mac.update((byte) 0);
    String signature = HexFormat.of().formatHex(mac.doFinal(payload));
    byte[] envelope = GrouperUtil.objectMapper.writeValueAsBytes(Map.of(
        "payload", Base64.getEncoder().encodeToString(payload), "signature", signature));
    var properties = new AMQP.BasicProperties.Builder().contentType("application/json").deliveryMode(2).build();
    returned.set(false);
    channel.basicPublish(exchange, routingKey, true, properties, envelope);
    channel.waitForConfirmsOrDie(5000);
    if (returned.get()) throw new IOException("Notification has no bound queue");
  }

  @Override
  public void close() {
    connection.abort(1000);
  }

  public static final class Membership extends EsbListenerBase {
    private NotificationPublisher publisher;

    @Override
    public boolean dispatchEvent(String eventJson, String consumerName) {
      GrouperDaemonUtils.stopProcessingIfJobPaused();
      try {
        if (publisher == null) publisher = new NotificationPublisher();
        publisher.publish("grouper-slack", "membership.changed", eventJson);
        return true;
      } catch (InterruptedException failure) {
        disconnect();
        Thread.currentThread().interrupt();
        throw new IllegalStateException("Membership publication interrupted", failure);
      } catch (IOException | TimeoutException | GeneralSecurityException failure) {
        disconnect();
        throw new IllegalStateException("Membership publication failed", failure);
      }
    }

    @Override
    public void disconnect() {
      if (publisher != null) publisher.close();
      publisher = null;
    }
  }
}
