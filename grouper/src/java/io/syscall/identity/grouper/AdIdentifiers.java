package io.syscall.identity.grouper;

import edu.internet2.middleware.grouper.ldap.LdapAttribute;
import java.util.Locale;
import org.ldaptive.ad.GlobalIdentifier;
import org.ldaptive.ad.SecurityIdentifier;

/** Decode one binary value without initializing a Grouper subject source or its caches. */
public final class AdIdentifiers {
  private AdIdentifiers() {}

  private static byte[] binary(LdapAttribute attribute) {
    if (attribute == null || !attribute.getStringValues().isEmpty() || attribute.getBinaryValues().size() != 1) {
      throw new IllegalArgumentException("Expected one binary AD identifier");
    }
    byte[] bytes = attribute.getBinaryValues().iterator().next();
    if (bytes == null) throw new IllegalArgumentException("Missing AD identifier");
    return bytes;
  }

  public static String guid(LdapAttribute attribute) {
    byte[] bytes = binary(attribute);
    if (bytes.length != 16) throw new IllegalArgumentException("Expected a 16-byte AD GUID");
    // AD stores only the first three UUID fields in little-endian order.
    return GlobalIdentifier.toString(bytes, false).toLowerCase(Locale.ROOT);
  }

  static String sid(LdapAttribute attribute) {
    byte[] bytes = binary(attribute);
    if (bytes.length < 12 || bytes[0] != 1 || bytes[1] > 15 || bytes.length != 8 + 4 * bytes[1]) {
      throw new IllegalArgumentException("Invalid AD SID");
    }
    return SecurityIdentifier.toString(bytes);
  }
}
