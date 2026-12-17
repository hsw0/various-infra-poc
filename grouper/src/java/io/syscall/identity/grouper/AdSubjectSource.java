package io.syscall.identity.grouper;

import edu.internet2.middleware.grouper.SubjectFinder;
import edu.internet2.middleware.grouper.ldap.LdapAttribute;
import edu.internet2.middleware.grouper.ldap.LdapEntry;
import edu.internet2.middleware.grouper.ldap.LdapSearchScope;
import edu.internet2.middleware.grouper.ldap.LdapSessionUtils;
import edu.internet2.middleware.grouper.subj.GrouperLdapSourceAdapter2_5;
import edu.internet2.middleware.subject.SearchPageResult;
import edu.internet2.middleware.subject.SourceUnavailableException;
import edu.internet2.middleware.subject.Subject;
import edu.internet2.middleware.subject.SubjectNotFoundException;
import edu.internet2.middleware.subject.SubjectNotUniqueException;
import java.util.Collection;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.StringJoiner;
import java.util.concurrent.atomic.AtomicLong;
import java.util.regex.Pattern;
import org.ldaptive.FilterTemplate;
import org.ldaptive.ad.GlobalIdentifier;

public final class AdSubjectSource extends GrouperLdapSourceAdapter2_5 {
  private static final String ANCHOR = "mS-DS-ConsistencyGuid";
  private static final Pattern GUID = Pattern.compile("(?i)[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}");
  private static final AtomicLong invalidSids = new AtomicLong();
  private static final AtomicLong invalidGuids = new AtomicLong();

  private static String canonicalLogin(String value) {
    if (value == null || value.isBlank() || !value.equals(value.strip()) || GUID.matcher(value).matches()
        || value.contains("@") || value.contains(",") || value.contains("*")) {
      throw new IllegalArgumentException("Expected an unambiguous AD login");
    }
    return value.toLowerCase(Locale.ROOT);
  }

  public static String login(Subject subject) {
    if (!"ad".equals(subject.getSourceId())) throw new IllegalArgumentException("Expected an AD subject");
    return canonicalLogin(subject.getAttributeValue("sAMAccountName"));
  }

  public static Subject byLogin(String login) {
    return byLogins(List.of(login)).get(canonicalLogin(login));
  }

  /** Fresh lookup of all required logins, keyed by lowercase sAMAccountName. */
  public static Map<String, Subject> byLogins(Collection<String> logins) {
    Set<String> names = new LinkedHashSet<>();
    for (String name : logins) names.add(canonicalLogin(name));
    if (names.isEmpty()) return Map.of();
    var source = (AdSubjectSource) SubjectFinder.getSource("ad");
    var result = source.lookup(names, false);
    if (!result.keySet().equals(names)) throw new SubjectNotFoundException("Missing AD login in batch");
    source.verifyIds(result.values());
    return result;
  }

  @Override
  public Subject getSubject(String id, boolean required) {
    Subject person = id == null ? null : getSubjectsByIds(List.of(id)).get(id);
    if (required && person == null) throw new SubjectNotFoundException("No AD user with this Consistency GUID");
    return person;
  }

  @Override
  public Map<String, Subject> getSubjectsByIds(Collection<String> ids) {
    Set<String> keys = new LinkedHashSet<>();
    for (String id : ids) {
      if (id != null && GUID.matcher(id).matches()) keys.add(id.toLowerCase(Locale.ROOT));
    }
    var found = lookup(keys, true);
    // Grouper expects the original lookup keys, even when the caller used uppercase.
    Map<String, Subject> result = new LinkedHashMap<>();
    for (String id : ids) {
      Subject person = id == null ? null : found.get(id.toLowerCase(Locale.ROOT));
      if (person != null) result.put(id, person);
    }
    return result;
  }

  // The stock adapter interpolates text and double-escapes binary LDAP assertions.
  private Map<String, Subject> lookup(Set<String> keys, boolean byId) {
    var search = getSearch(byId ? "searchSubject" : "searchSubjectByIdentifier");
    var ordered = List.copyOf(keys);
    Map<String, Subject> result = new LinkedHashMap<>();
    for (int start = 0; start < ordered.size(); start += 100) {
      var batch = ordered.subList(start, Math.min(start + 100, ordered.size()));
      var filter = new StringJoiner("", "(|", ")");
      for (String key : batch) {
        String term = byId ? FilterTemplate.encodeValue(GlobalIdentifier.toBytes(key)) : FilterTemplate.encodeValue(key);
        filter.add(search.getParam("filter").replace("%TERM%", term));
      }
      var entries = LdapSessionUtils.ldapSession().list(getInitParam("ldapServerId"), search.getParam("base"),
          LdapSearchScope.valueOf(search.getParam("scope")), filter.toString(), attributes.toArray(String[]::new), null);
      for (var entry : entries) {
        Subject person = createSubject(entry);
        if (person == null) throw new SourceUnavailableException("Incomplete AD subject");
        String key = byId ? person.getId() : login(person);
        if (!batch.contains(key) || result.putIfAbsent(key, person) != null) {
          throw new SubjectNotUniqueException("Ambiguous AD identity");
        }
      }
    }
    return result;
  }

  // A unique mail address or DN alone cannot prove that the resulting GUID is unique.
  private void verifyIds(Collection<Subject> people) {
    if (people.isEmpty()) return;
    var matches = getSubjectsByIds(people.stream().map(Subject::getId).toList());
    for (Subject person : people) {
      Subject matched = matches.get(person.getId());
      if (matched == null || !login(person).equals(login(matched))) {
        throw new SourceUnavailableException("AD identity changed during lookup");
      }
    }
  }

  @Override
  public Subject getSubjectByIdentifier(String value, boolean required) {
    if (value == null || GUID.matcher(value).matches() || value.contains("*")) {
      if (required) throw new SubjectNotFoundException("Expected an AD login, mail address or DN");
      return null;
    }
    Subject person = super.getSubjectByIdentifier(value, required);
    if (person != null) verifyIds(List.of(person));
    return person;
  }

  @Override
  public Set<Subject> search(String value) {
    var people = super.search(value);
    verifyIds(people);
    return people;
  }

  @Override
  public SearchPageResult searchPage(String value) {
    var page = super.searchPage(value);
    verifyIds(page.getResults());
    return page;
  }

  @Override
  public Subject createSubject(LdapEntry entry) {
    if (entry == null) return null;
    LdapAttribute sid = entry.getAttribute("objectSid");
    LdapAttribute guid = entry.getAttribute("objectGUID");
    LdapAttribute consistencyGuid = entry.getAttribute(ANCHOR);
    if (consistencyGuid == null) return null;
    var account = entry.getAttribute("sAMAccountName");
    if (account == null || account.getStringValues().size() != 1) throw new SourceUnavailableException("Missing AD login");
    canonicalLogin(account.getStringValues().iterator().next());

    // Keep the original binary attributes intact for other LDAP consumers.
    LdapEntry copy = new LdapEntry(entry.getDn());
    for (LdapAttribute attr : entry.getAttributes()) {
      if (attr != sid && attr != guid && attr != consistencyGuid) {
        copy.addAttribute(attr);
        continue;
      }
      try {
        copy.addAttribute(new LdapAttribute(attr.getName(), attr == sid ? AdIdentifiers.sid(attr) : AdIdentifiers.guid(attr)));
      } catch (IllegalArgumentException invalid) {
        if (attr == consistencyGuid) throw new SourceUnavailableException("Invalid AD Consistency GUID");
        AtomicLong counter = attr == sid ? invalidSids : invalidGuids;
        System.getLogger(AdSubjectSource.class.getName()).log(System.Logger.Level.WARNING,
            "Ignored invalid AD {0} (total: {1})", attr.getName(), counter.incrementAndGet());
      }
    }
    return super.createSubject(copy);
  }
}
