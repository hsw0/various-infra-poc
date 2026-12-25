ui = true

listener "tcp" {
  address         = "[::]:8200"
  cluster_address = "[::]:8201"
  tls_cert_file   = "/openbao/tls/tls.crt"
  tls_key_file    = "/openbao/tls/tls.key"
  tls_min_version = "tls12"
  tls_auto_reload = true
}

storage "raft" {
  path    = "/openbao/data"
  node_id = "vault-0"
}

seal "static" {
  current_key_id = "kubernetes-v1"
  current_key    = "file:///openbao/seal/key"
}

plugin_directory     = "/openbao/plugins"
plugin_auto_download = false
plugin_auto_register = true

audit "file" "stdout" {
  options {
    file_path = "stdout"
  }
}

plugin "secret" "consul" {
  command = "openbao-plugin-secrets-consul"
  version = "v0.1.2"
}

plugin "secret" "aws" {
  command = "openbao-plugin-secrets-aws"
  version = "v0.3.3"
}

plugin "auth" "aws" {
  command = "openbao-plugin-auth-aws"
  version = "v0.1.2"
}

plugin "secret" "gcp" {
  command = "openbao-plugin-secrets-gcp"
  version = "v0.23.2"
}

plugin "auth" "gcp" {
  command = "openbao-plugin-auth-gcp"
  version = "v0.22.1"
}

initialize "setup" {
  request "audit-accept" {
    operation = "update"
    path      = "sys/config/auditing/request-headers/accept"
    data      = { hmac = false }
  }

  request "audit-content-type" {
    operation = "update"
    path      = "sys/config/auditing/request-headers/content-type"
    data      = { hmac = false }
  }

  request "world" {
    operation = "update"
    path      = "sys/namespaces/world"
    data      = {}
  }

  request "kv" {
    operation = "update"
    path      = "world/sys/mounts/kv"
    data      = { type = "kv", options = { version = "2" } }
  }

  request "transit" {
    operation = "update"
    path      = "world/sys/mounts/transit"
    data      = {
      type = "transit"
      config = {
        # Transit defines these parameters. KV may contain arbitrary keys at any depth.
        audit_non_hmac_request_keys = ["hash_algorithm", "signature_algorithm", "key_version", "prehashed"]
      }
    }
  }

  request "transit-keys" {
    operation = "update"
    path      = "world/transit/config/keys"
    data      = { disable_upsert = true }
  }

  request "user-policy" {
    operation = "update"
    path      = "sys/policies/acl/portal-user"
    data = { policy = <<POLICY
path "world/kv/metadata/private/{{ "{{identity.entity.id}}" }}/*" {
  capabilities = ["read", "list"]
}
path "world/kv/data/private/{{ "{{identity.entity.id}}" }}/*" {
  capabilities = ["create", "update", "patch", "read", "delete"]
}
POLICY
    }
  }

  request "admin-policy" {
    operation = "update"
    path      = "sys/policies/acl/portal-admin"
    data = { policy = <<POLICY
path "*" {
  capabilities = ["create", "update", "patch", "delete", "read", "list", "scan", "sudo"]
}
path "sys/seal" {
  capabilities = ["deny"]
}
POLICY
    }
  }

  request "auth" {
    operation = "update"
    path      = "sys/auth/oidc"
    data      = { type = "oidc", config = { listing_visibility = "unauth" } }
  }

  request "keycloak" {
    operation = "update"
    path      = "auth/oidc/config"
    data = {
      oidc_discovery_url = "https://sso.poc.localhost:8443/realms/world"
      oidc_client_id     = "openbao"
      default_role       = "user"
      oidc_client_secret = { eval_type = "string", eval_source = "file", path = "/openbao/oidc/client-secret" }
      oidc_discovery_ca_pem = { eval_type = "string", eval_source = "file", path = "/openbao/ca/ca.crt" }
    }
  }

  request "user-role" {
    operation = "update"
    path      = "auth/oidc/role/user"
    data = {
      role_type    = "oidc"
      user_claim   = "sub"
      oidc_scopes  = ["email", "profile"]
      bound_audiences = ["openbao"]
      bound_claims = { openbao_roles = ["signin"] }
      token_policies = ["portal-user"]
      token_explicit_max_ttl = "1h"
      allowed_redirect_uris = ["https://openbao.poc.localhost:8443/ui/vault/auth/oidc/oidc/callback", "http://localhost:8250/oidc/callback"]
    }
  }

  request "admin-role" {
    operation = "update"
    path      = "auth/oidc/role/admin"
    data = {
      role_type    = "oidc"
      user_claim   = "sub"
      oidc_scopes  = ["email", "profile"]
      bound_audiences = ["openbao"]
      bound_claims = { openbao_roles = ["administrator"] }
      token_policies = ["portal-admin"]
      token_explicit_max_ttl = "30m"
      allowed_redirect_uris = ["https://openbao.poc.localhost:8443/ui/vault/auth/oidc/oidc/callback", "http://localhost:8250/oidc/callback"]
    }
  }
}
