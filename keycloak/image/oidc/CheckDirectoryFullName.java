import java.lang.reflect.Proxy;
import java.util.ServiceLoader;
import java.util.function.Function;

import io.syscall.identity.keycloak.DirectoryFullNameMapper;
import org.keycloak.models.RealmModel;
import org.keycloak.models.UserModel;
import org.keycloak.models.UserSessionModel;
import org.keycloak.protocol.ProtocolMapper;
import org.keycloak.protocol.oidc.mappers.FullNameMapper;
import org.keycloak.representations.IDToken;

// Exercise the packaged mapper and Keycloak's fallback without a running server.
class CheckDirectoryFullName {
    private static <T> T model(Class<T> type, Function<String, Object> call) {
        return type.cast(Proxy.newProxyInstance(type.getClassLoader(), new Class<?>[]{type},
                (self, method, args) -> call.apply(method.getName())));
    }

    private static Object name(String realm, boolean federated, boolean service, String displayName) {
        var user = model(UserModel.class, method -> switch (method) {
            case "isFederated" -> federated;
            case "isServiceAccount" -> service;
            case "getFirstAttribute" -> displayName;
            case "getFirstName" -> "Minji";
            case "getLastName" -> "Kim";
            default -> throw new AssertionError(method);
        });
        var session = model(UserSessionModel.class, method -> switch (method) {
            case "getUser" -> user;
            case "getRealm" -> model(RealmModel.class, ignored -> realm);
            default -> throw new AssertionError(method);
        });
        var mapper = FullNameMapper.create("full name", true, true, true, true);
        var token = new DirectoryFullNameMapper().transformIDToken(new IDToken(), mapper, null, session, null);
        return token.getOtherClaims().get(IDToken.NAME);
    }

    public static void main(String[] args) {
        assert ServiceLoader.load(ProtocolMapper.class).stream().anyMatch(p -> p.type() == DirectoryFullNameMapper.class);
        assert new DirectoryFullNameMapper().order() > new FullNameMapper().order();
        assert "김민지".equals(name("world", true, false, "김민지"));
        assert "Minji Kim".equals(name("world", true, false, null));
        assert "Minji Kim".equals(name("world", true, false, "  "));
        assert "Minji Kim".equals(name("world", false, false, "김민지"));
        assert "Minji Kim".equals(name("world", true, true, "김민지"));
        assert "Minji Kim".equals(name("master", true, false, "김민지"));
    }
}
