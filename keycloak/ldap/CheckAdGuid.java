import java.util.Base64;
import java.util.HexFormat;

import org.keycloak.common.util.MultivaluedHashMap;
import org.keycloak.component.ComponentModel;
import org.keycloak.models.LDAPConstants;
import org.keycloak.models.ModelException;
import org.keycloak.storage.ldap.LDAPConfig;
import org.keycloak.storage.ldap.LDAPStorageProvider;
import org.keycloak.storage.ldap.idm.model.LDAPObject;
import org.keycloak.storage.ldap.idm.store.ldap.LDAPIdentityStore;
import org.keycloak.storage.ldap.idm.store.ldap.LDAPOperationManager;
import org.keycloak.storage.ldap.mappers.UserAttributeLDAPStorageMapper;
import org.keycloak.storage.ldap.mappers.UserAttributeLDAPStorageMapperFactory;

// Runs against the patched provider JAR during the image build. No LDAP connection.
class CheckAdGuid {
    static LDAPConfig config(String vendor, String attribute) {
        var values = new MultivaluedHashMap<String, String>();
        values.putSingle(LDAPConstants.VENDOR, vendor);
        values.putSingle(LDAPConstants.UUID_LDAP_ATTRIBUTE, attribute);
        return new LDAPConfig(values);
    }

    // The profile mapper and LDAP_ID must agree even when the LDAP key is not named objectGUID.
    static String profileGuid(LDAPConfig config, byte[] raw) {
        String key = "mS-DS-ConsistencyGuid";
        var mapping = new ComponentModel();
        mapping.put("user.model.attribute", key);
        mapping.put("ldap.attribute", key);
        mapping.put("read.only", true);
        mapping.put("always.read.value.from.ldap", true);
        mapping.put("is.binary.attribute", true);
        mapping.put("binary.attribute.decoder", "uuid");
        new UserAttributeLDAPStorageMapperFactory().updateLDAPConfig(config, mapping);
        assert config.getBinaryAttributeNames().contains(key);
        var store = new LDAPIdentityStore(null, config);
        var provider = new LDAPStorageProvider(null, null, new ComponentModel(), store);
        var mapper = new UserAttributeLDAPStorageMapper(mapping, provider);
        var entry = new LDAPObject();
        entry.setSingleAttribute(key, Base64.getEncoder().encodeToString(raw));
        return mapper.proxy(entry, null, null).getFirstAttribute(key);
    }

    public static void main(String[] args) {
        byte[] raw = HexFormat.of().parseHex("00840e559be2d441a716446655440000");
        String uuid = "550e8400-e29b-41d4-a716-446655440000";
        String filterBytes = "\\00\\84\\0e\\55\\9b\\e2\\d4\\41\\a7\\16\\44\\66\\55\\44\\00\\00";
        for (String attribute : new String[]{"mS-DS-ConsistencyGuid", "ms-ds-consistencyguid", "objectGUID"}) {
            LDAPConfig config = config("ad", attribute);
            var ldap = new LDAPOperationManager(null, config, null);
            assert uuid.equals(profileGuid(config, raw)) : "profile UUID with LDAP key " + attribute;
            assert uuid.equals(ldap.decodeEntryUUID(raw)) : "LDAP_ID with LDAP key " + attribute;
            assert ("(" + attribute + "=" + filterBytes + ")").equals(ldap.getFilterById(uuid).toFilter());
            for (int length : new int[]{15, 17}) {
                try {
                    ldap.decodeEntryUUID(new byte[length]);
                    throw new AssertionError("Accepted a " + length + "-byte AD GUID");
                } catch (ModelException expected) {
                    // Invalid values must not yield a subject.
                }
            }
        }
        assert !config("other", "mS-DS-ConsistencyGuid").isObjectGUID();
        assert !config("ad", "entryUUID").isObjectGUID();
        assert config("edirectory", "guid").isEdirectoryGUID();
    }
}
