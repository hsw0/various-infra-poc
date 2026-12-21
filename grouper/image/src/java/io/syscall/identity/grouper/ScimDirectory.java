package io.syscall.identity.grouper;

import com.fasterxml.jackson.databind.JsonNode;
import edu.internet2.middleware.grouper.app.externalSystem.WsBearerTokenExternalSystem;
import edu.internet2.middleware.grouper.app.loader.GrouperLoaderConfig;
import edu.internet2.middleware.grouper.util.GrouperHttpClient;
import edu.internet2.middleware.grouper.util.GrouperHttpMethod;
import edu.internet2.middleware.grouper.util.GrouperUtil;
import java.io.IOException;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Set;
import java.util.function.Consumer;
import java.util.function.Function;

/** Live SCIM reads for the portal and account lifecycle. Never infer absence from a failed lookup. */
public final class ScimDirectory {
  private final String configId;
  private final String endpoint;
  private final boolean cursorPaging;

  public ScimDirectory(String service) {
    configId = service.replace('-', '_');
    String key = "grouper.wsBearerToken." + configId + ".";
    var config = GrouperLoaderConfig.retrieveConfig();
    endpoint = GrouperUtil.stripLastSlashIfExists(config.propertyValueStringRequired(key + "endpoint"));
    cursorPaging = config.propertyValueBoolean(key + "scimAwsIdentityCenter", false);
  }

  public record Account(String id, String login, boolean active) {}

  /** Match by immutable Grouper ID. A login can expose a conflict, never authorize a change. */
  public Account account(String memberId, String login) {
    var linked = memberId == null ? List.<JsonNode>of() : search("Users", "externalId", memberId);
    if (linked.size() > 1) throw new IllegalStateException("Ambiguous SCIM externalId");
    var account = linked.isEmpty() ? null : linked.getFirst();
    if (login != null) {
      var names = search("Users", "userName", login);
      if (names.size() > 1 || (!names.isEmpty() && (account == null ||
          !required(names.getFirst(), "id").equals(required(account, "id")) ||
          !memberId.equals(required(names.getFirst(), "externalId")) ||
          !login.equalsIgnoreCase(required(names.getFirst(), "userName"))))) {
        throw new IllegalStateException("SCIM login and externalId identify different accounts");
      }
    }
    if (account == null) return null;
    if (!memberId.equals(required(account, "externalId"))) throw new IllegalStateException("SCIM externalId mismatch");
    return new Account(required(account, "id"), required(account, "userName"), active(account));
  }

  public Set<String> groups(String userId) {
    var names = new HashSet<String>();
    // AWS does not populate Group.members. A user can also retain groups while inactive.
    for (var group : search("Groups", "members.value", userId)) {
      if (!names.add(required(group, "displayName"))) throw new IllegalStateException("Ambiguous SCIM group");
    }
    return names;
  }

  public boolean hasActiveAccounts() {
    return search("Users", null, null).stream().anyMatch(ScimDirectory::active);
  }

  public boolean hasMembers(String groupId, String name) {
    // A retired group may have been renamed. Check both identifiers before releasing its connector.
    for (var group : search("Groups", null, null)) {
      boolean byId = groupId.equals(group.path("externalId").asText());
      boolean byName = name.equals(required(group, "displayName"));
      if (byId != byName) throw new IllegalStateException("SCIM group identity changed for " + name);
      if (byId && !search("Users", "groups.value", required(group, "id")).isEmpty()) return true;
    }
    return false;
  }

  private static boolean active(JsonNode user) {
    if (!user.path("active").isBoolean()) throw new IllegalStateException("SCIM omitted account status");
    return user.get("active").booleanValue();
  }

  private static String required(JsonNode node, String field) {
    String value = node.path(field).textValue();
    if (value == null || value.isBlank()) throw new IllegalStateException("Missing SCIM " + field);
    return value;
  }

  private List<JsonNode> search(String type, String field, String value) {
    String filter = field == null ? "" : "&filter=" + GrouperUtil.escapeUrlEncode(
        field + " eq " + GrouperUtil.objectMapper.getNodeFactory().textNode(value).toString());
    var results = new ArrayList<JsonNode>();
    forEachPage(cursorPaging, 100, query -> {
      var http = new GrouperHttpClient().assignUrl(endpoint + "/" + type + "?" + query + filter)
          .assignGrouperHttpMethod(GrouperHttpMethod.get).assignTimeoutMillies(3000).assignRetries(0);
      http.addHeader("Accept", "application/scim+json");
      WsBearerTokenExternalSystem.attachAuthenticationToHttpClient(http, configId);
      http.executeRequest();
      if (http.getResponseCode() != 200) {
        throw new IllegalStateException("SCIM " + configId + " " + type + " returned " + http.getResponseCode());
      }
      try {
        return GrouperUtil.objectMapper.readTree(http.getResponseBody());
      } catch (IOException invalid) {
        throw new IllegalStateException("Invalid SCIM response for " + configId);
      }
    }, results::add);
    return results;
  }

  /** Shared with Grouper's AWS full sync. Cursor pages can be empty before the final page. */
  public static void forEachPage(boolean cursorPaging, int pageSize, Function<String, JsonNode> fetch,
      Consumer<JsonNode> accept) {
    int count = pageSize < 1 ? 100 : Math.min(pageSize, 100);
    var cursors = new HashSet<String>();
    var ids = new HashSet<String>();
    String cursor = "";
    int start = 1;
    for (int n = 0; n < 10_000_000 / count; n++) {
      String position = cursorPaging ? "cursor=" + GrouperUtil.escapeUrlEncode(cursor) : "startIndex=" + start;
      JsonNode page = fetch.apply(position + "&count=" + count);
      if (page == null || !page.isObject()) throw new IllegalStateException("Invalid SCIM list response");
      var resources = page.path("Resources");
      int total = page.path("totalResults").asInt(-1);
      if (!resources.isArray() && !(resources.isMissingNode() &&
          (total == 0 || (cursorPaging && page.path("itemsPerPage").asInt(-1) == 0)))) {
        throw new IllegalStateException("Missing SCIM Resources array");
      }
      for (var item : resources) {
        if (!ids.add(required(item, "id"))) throw new IllegalStateException("Repeated SCIM resource id");
        accept.accept(item);
      }
      if (cursorPaging) {
        var next = page.get("nextCursor");
        if (next == null || next.isNull() || (next.isTextual() && next.asText().isEmpty())) {
          if (total >= 0 && total != ids.size()) throw new IllegalStateException("Incomplete SCIM result");
          return;
        }
        cursor = required(page, "nextCursor");
        if (!cursors.add(cursor)) throw new IllegalStateException("SCIM returned a repeated cursor");
      } else {
        if (page.path("startIndex").asInt(start) != start || total < ids.size()) {
          throw new IllegalStateException("Inconsistent SCIM result count");
        }
        if (total == ids.size()) return;
        if (resources.isEmpty()) throw new IllegalStateException("Incomplete SCIM result");
        start += resources.size();
      }
    }
    throw new IllegalStateException("SCIM exceeded the page limit");
  }
}
