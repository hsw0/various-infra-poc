package io.syscall.identity.keycloak;

import org.keycloak.models.ClientSessionContext;
import org.keycloak.models.KeycloakSession;
import org.keycloak.models.ProtocolMapperModel;
import org.keycloak.models.UserSessionModel;
import org.keycloak.protocol.oidc.mappers.FullNameMapper;
import org.keycloak.representations.IDToken;

public final class DirectoryFullNameMapper extends FullNameMapper {
    // Reuse the profile scope's mapper ID and token settings, with one writer for name.
    @Override
    public int order() {
        return 1;
    }

    @Override
    protected void setClaim(IDToken token, ProtocolMapperModel mapper, UserSessionModel userSession,
                            KeycloakSession session, ClientSessionContext context) {
        var user = userSession.getUser();
        // The only user federation provider in world is read-only AD.
        if ("world".equals(userSession.getRealm().getName()) && user.isFederated() && !user.isServiceAccount()) {
            String displayName = user.getFirstAttribute("displayName");
            if (displayName != null && !displayName.isBlank()) {
                token.getOtherClaims().put(IDToken.NAME, displayName);
                return;
            }
        }
        super.setClaim(token, mapper, userSession, session, context);
    }
}
