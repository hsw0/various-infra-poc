import java.lang.reflect.Proxy;
import java.util.List;
import java.util.function.BiFunction;
import java.util.stream.Stream;

import org.keycloak.component.ComponentModel;
import org.keycloak.models.GroupModel;
import org.keycloak.models.GroupProvider;
import org.keycloak.models.KeycloakSession;
import org.keycloak.models.ModelDuplicateException;
import org.keycloak.models.ModelException;
import org.keycloak.models.RealmModel;
import org.keycloak.storage.ldap.LDAPConfig;
import org.keycloak.storage.ldap.LDAPStorageProvider;
import org.keycloak.storage.ldap.idm.model.LDAPObject;
import org.keycloak.storage.ldap.idm.query.internal.EqualCondition;
import org.keycloak.storage.ldap.idm.query.internal.LDAPQuery;
import org.keycloak.storage.ldap.idm.store.ldap.LDAPIdentityStore;
import org.keycloak.storage.ldap.mappers.membership.group.GroupLDAPStorageMapper;

// Exercise user lookups and the read-only group mapper without external services.
class CheckAdGroups extends GroupLDAPStorageMapper {
    private static final String GUID = "550e8400-e29b-41d4-a716-446655440000";
    private static final String OTHER = "550e8400-e29b-41d4-a716-446655440001";
    private static final String KEY = "mS-DS-ConsistencyGuid";
    private static List<LDAPObject> directory;
    private String name;

    private static <T> T model(Class<T> type, BiFunction<String, Object[], Object> call) {
        return type.cast(Proxy.newProxyInstance(type.getClassLoader(), new Class<?>[]{type},
                (self, method, args) -> call.apply(method.getName(), args)));
    }

    private final GroupModel parent = model(GroupModel.class, (method, args) -> "ldap");
    private final GroupModel saved = model(GroupModel.class, (method, args) -> switch (method) {
        case "getId" -> GUID;
        case "getName" -> name;
        case "setName" -> name = (String) args[0];
        case "getParentId" -> parent.getId();
        case "getType" -> GroupModel.Type.REALM;
        default -> throw new AssertionError(method);
    });
    private final RealmModel realm = model(RealmModel.class, (method, args) -> switch (method) {
        case "getComponentsStream" -> Stream.empty();
        case "getGroupById" -> name != null && GUID.equals(args[0]) ? saved : null;
        case "createGroup" -> {
            assert name == null && GUID.equals(args[0]) && args[2] == parent;
            name = (String) args[1];
            yield saved;
        }
        default -> throw new AssertionError(method);
    });

    @Override
    protected KeycloakSession getSession() {
        GroupProvider provider = model(GroupProvider.class, (method, args) -> args[2].equals(name) ? saved : null);
        return model(KeycloakSession.class, (method, args) -> provider);
    }

    private static LDAPStorageProvider provider() {
        ComponentModel ldap = new ComponentModel();
        ldap.put("vendor", "ad");
        ldap.put("usersDn", "ou=Users,dc=example,dc=org");
        ldap.put("uuidLDAPAttribute", KEY);
        var store = new LDAPIdentityStore(null, new LDAPConfig(ldap.getConfig())) {
            public List<LDAPObject> fetchQueryResults(LDAPQuery query) {
                // Bare UUID equality bypasses the normal LDAP search and returns only the first hit.
                assert query.getConditions().stream().anyMatch(c -> !(c instanceof EqualCondition)
                        && c.toFilter().contains(KEY + "=\\00\\84\\0e\\55"));
                return directory;
            }
        };
        return new LDAPStorageProvider(null, null, ldap, store);
    }

    private CheckAdGroups() {
        super(new ComponentModel(), provider(), null);
        mapperModel.put("mode", "READ_ONLY");
        mapperModel.put("groups.path", "/ldap");
        mapperModel.put("groups.dn", "ou=Groups,dc=example,dc=org");
        mapperModel.put("groups.ldap.filter", "(" + KEY + "=*)");
    }

    private static LDAPObject entry(String id, String cn) {
        LDAPObject group = new LDAPObject();
        group.setUuid(id);
        group.setSingleAttribute("cn", cn);
        return group;
    }

    private GroupModel resolve(LDAPObject source) {
        return findKcGroupOrSyncFromLDAP(realm, parent, source, null);
    }

    public static void main(String[] args) {
        var mapper = new CheckAdGroups();
        var users = provider();
        directory = List.of();
        assert users.loadLDAPUserByUuid(mapper.realm, GUID) == null;
        directory = List.of(entry(GUID, "One"));
        assert users.loadLDAPUserByUuid(mapper.realm, GUID) == directory.get(0);
        directory = List.of(directory.get(0), entry(GUID, "Two"));
        try {
            users.loadLDAPUserByUuid(mapper.realm, GUID);
            throw new AssertionError("Selected the first user with a duplicate GUID");
        } catch (ModelDuplicateException expected) {
            // The caller must resolve the conflicting users before login.
        }

        assert mapper.resolve(entry(GUID, "Original")) == mapper.saved;
        var renamed = entry(GUID, "Renamed");
        directory = List.of(renamed);
        assert mapper.resolve(renamed) == mapper.saved && "Renamed".equals(mapper.name);
        var duplicate = entry(GUID, "Duplicate");
        directory = List.of(renamed, duplicate);
        for (var rejected : List.of(entry(null, "Missing"), entry(OTHER, "Renamed"), duplicate)) {
            try {
                mapper.resolve(rejected);
                throw new AssertionError("Accepted missing or conflicting group identity");
            } catch (ModelException expected) {
                assert "Renamed".equals(mapper.name);
            }
        }
        // Leave the upstream naming policy alone outside the managed subtree.
        mapper.mapperModel.put("groups.path", "/other");
        assert mapper.resolve(entry(OTHER, "Renamed")) == mapper.saved;
    }
}
