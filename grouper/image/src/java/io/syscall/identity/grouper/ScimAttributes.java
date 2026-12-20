package io.syscall.identity.grouper;

import edu.internet2.middleware.grouper.GrouperSession;
import edu.internet2.middleware.grouper.cfg.GrouperConfig;
import edu.internet2.middleware.grouper.subj.SubjectCustomizerBase;
import edu.internet2.middleware.grouper.util.GrouperUtil;
import edu.internet2.middleware.grouperClient.jdbc.GcDbAccess;
import edu.internet2.middleware.subject.Subject;
import java.util.Collection;
import java.util.HashMap;
import java.util.HashSet;
import java.util.Map;
import java.util.Set;
import java.util.TreeSet;
import java.util.stream.Collectors;

/** Use the same last-known SCIM data for Grouper profiles, Web Services and the staff portal. */
public final class ScimAttributes extends SubjectCustomizerBase {
  private static final System.Logger LOG = System.getLogger(ScimAttributes.class.getName());

  // WsSubject invokes its decorator once per person. Fetch all directories together.
  // A retained account can still be in_target after the last group was returned.
  public static Map<String, Map<String, String>> profiles(Subject subject) {
    var profiles = new HashMap<String, Map<String, String>>();
    if (!"ad".equals(subject.getSourceId())) return profiles;
    var invalid = new HashSet<String>();
    var rows = new GcDbAccess().sql("""
        select provisioner_name, member_id, target_user_id, attribute_name, value_string, value_integer
        from grouper_prov_user_attr_v
        where subject_source_id = 'ad' and subject_id = ? and in_target = 'T'
        """).bindVars(subject.getId()).selectListMap();
    for (var row : rows) {
      String directory = row.getString("provisioner_name");
      if (invalid.contains(directory)) continue;
      var fields = profiles.computeIfAbsent(directory, key -> new HashMap<>());
      String id = row.getString("target_user_id");
      String previous = fields.put("id", id);
      String key = row.getString("attribute_name");
      String value = row.getString("value_string");
      if (value == null) value = row.getString("value_integer");
      boolean link = "externalId".equals(key);
      if (id == null || id.isBlank() || (previous != null && !previous.equals(id))
          || (link && value != null && !value.equals(row.getString("member_id")))) {
        // Never display an ambiguous link or let one directory hide the others.
        invalid.add(directory);
        profiles.remove(directory);
        LOG.log(System.Logger.Level.WARNING, "Inconsistent SCIM link for {0}", directory);
      } else if (!link && key != null && !"id".equals(key) && value != null) {
        fields.put(key, value);
      }
    }
    return profiles;
  }

  private static Set<String> accounts(Subject subject) {
    var values = new TreeSet<String>();
    var profiles = profiles(subject);
    if (profiles.isEmpty()) return values;
    String catalog = GrouperConfig.retrieveConfig().propertyValueStringRequired("portal.syscall.catalog");
    var directories = GrouperUtil.jsonConvertFrom(catalog, com.fasterxml.jackson.databind.JsonNode.class).path("directories");
    profiles.forEach((key, fields) -> {
      if (directories.has(key)) values.add(directories.path(key).path("name").asText() + " · " + fields.get("id"));
    });
    return values;
  }

  public static String accountsHtml(Subject subject) {
    try {
      var entries = accounts(subject);
      return entries.isEmpty() ? "—" : entries.stream().map(v -> GrouperUtil.escapeHtml(v, true))
          .collect(Collectors.joining("<br>"));
    } catch (RuntimeException failure) {
      LOG.log(System.Logger.Level.WARNING, "Profile lookup failed ({0})", failure.getClass().getSimpleName());
      return "일시적으로 조회할 수 없습니다.";
    }
  }

  @Override
  public Set<Subject> decorateSubjects(GrouperSession session, Set<Subject> subjects, Collection<String> attributes) {
    if (attributes != null && attributes.contains("serviceAccounts")) {
      for (Subject subject : subjects) {
        if ("ad".equals(subject.getSourceId())) {
          subject.getAttributes(false).put("serviceAccounts", accounts(subject));
        }
      }
    }
    return subjects;
  }
}
