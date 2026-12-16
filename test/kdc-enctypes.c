#include <krb5.h>
#include <stdio.h>
#include <string.h>

/* Read the generated samba-admin file on stdin. Use a process-local ticket cache. */
int main(int argc, char **argv) {
  if (argc != 2) return 2;
  krb5_enctype requested;
  if (strcmp(argv[1], "aes128") == 0) requested = ENCTYPE_AES128_CTS_HMAC_SHA1_96;
  else if (strcmp(argv[1], "aes256") == 0) requested = ENCTYPE_AES256_CTS_HMAC_SHA1_96;
  else if (strcmp(argv[1], "rc4") == 0) requested = ENCTYPE_ARCFOUR_HMAC;
  else return 2;

  char username[80], password[200];
  if (scanf("%79s %199s", username, password) != 2 || strcmp(username, "admin") != 0) return 2;
  krb5_context ctx;
  krb5_principal user, server;
  krb5_get_init_creds_opt *opt;
  if (krb5_init_context(&ctx) ||
    krb5_parse_name(ctx, "admin@DIRECTORY.POC.TEST", &user) ||
    krb5_parse_name(ctx, "keycloak/dc.directory.poc.test@DIRECTORY.POC.TEST", &server) ||
    krb5_get_init_creds_opt_alloc(ctx, &opt)) return 1;
  krb5_get_init_creds_opt_set_etype_list(opt, &requested, 1);
  krb5_creds tgt = {0};
  krb5_error_code rc = krb5_get_init_creds_password(ctx, &tgt, user, password, NULL, NULL, 0, NULL, opt);
  if (rc) {
    fprintf(stderr, "AS request (%s): %s\n", argv[1], krb5_get_error_message(ctx, rc));
    return !(requested == ENCTYPE_ARCFOUR_HMAC && rc == KRB5KDC_ERR_ETYPE_NOSUPP);
  }
  if (requested == ENCTYPE_ARCFOUR_HMAC || tgt.keyblock.enctype != requested) return 1;

  krb5_ccache cache;
  krb5_creds req = {0}, *service;
  if (krb5_cc_new_unique(ctx, "MEMORY", NULL, &cache) ||
    krb5_cc_initialize(ctx, cache, user) || krb5_cc_store_cred(ctx, cache, &tgt)) return 1;
  req.client = user;
  req.server = server;
  krb5_ticket *ticket;
  if (krb5_get_credentials(ctx, 0, cache, &req, &service) ||
    krb5_decode_ticket(&service->ticket, &ticket)) return 1;
  krb5_enctype key = service->keyblock.enctype;
  krb5_enctype enc = ticket->enc_part.enctype;
  printf("AS session %d, TGS session %d, service ticket %d\n", tgt.keyblock.enctype, key, enc);
  return !((key == 17 || key == 18) && (enc == 17 || enc == 18));
}
