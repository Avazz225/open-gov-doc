# Directory, SAML sign-in and Windows sign-in (AD/ADFS)

**Example:** "Bind unser Active Directory an" / "Warum ist Frau X gesperrt?" / "Die AD-Gruppe Bauamt soll
den Ordner Y lesen dürfen" / "Anmeldung über ADFS einrichten" / "Windows-Anmeldung ohne Passwort"
**Role:** domain-admin-users (`admin.user_management`). A change may need a second person (four-eyes:
`auth.directory_config.update`, `auth.saml_idp.update`).

OG Doc doesn't read the directory itself: auth-service configures Keycloak (LDAP federation, SAML
brokering, Kerberos). See ADR 0284 and the operator guide `docs/operations/ad-adfs.md`. The admin UI
pages are „Verzeichnis (AD/LDAP)" and „Anmeldung über SAML".

**Secrets:** the bind password is write-only. Never ask for it in the chat. The admin puts it in the file
themselves, or uses `dms directory set FILE --password` / `test --password`, which prompt.

## Connect the directory
1. **Ask:**
   - the address (`ldaps://` preferred; `ldap://` only with StartTLS);
   - the service account (bind DN, e.g. `svc-ogdoc@example.org`);
   - the users DN and the groups DN;
   - whether AD groups should get rights on folders (the mirror) or only roles.
2. **Test** before saving. Write a JSON with the fields (`connection_url`, `bind_dn`, `users_dn`,
   `groups_dn`, …), then run `dms directory test FILE --password`. A refusal names the reason:
   - `AuthenticationFailure`: wrong account or password;
   - `SocketReset` or a timeout: not reachable;
   - `DMS_DIRECTORY_ALLOWED_NETWORKS`: the operator must list the internal network;
   - „Unverschlüsseltes LDAP": use ldaps/StartTLS.
3. **Save** after a yes: `dms directory set FILE --password` with `"enabled": true`. On
   `pending_approval`, report it and stop.
4. **Sync** with `dms directory sync --full`, then `dms directory status`, and tell the admin:
   - how many users came;
   - how many are locked (disabled in AD).

## Locked accounts ("warum ist X gesperrt?")
- **Check:** `dms directory status` lists the locked directory accounts with their reason:
  - `disabled`: the account is disabled in AD;
  - `removed`: it is gone from AD.
- **Unlocking happens only in AD.** After the next sync (`dms directory sync`) the account is open again.
  OG Doc never unlocks or deletes on its own; never suggest a workaround.

## AD groups
- **Roles from AD groups:** the AD group mapping (`recipes/01-user-and-role.md`, admin UI „AD-Gruppen-
  Zuordnung").
- **Rights on folders for an AD group** (the mirror):
  1. Switch it on with `groups_mirror: true` and, when the admin names groups, `groups_allow` (names, or
     `Präfix*`). Use `dms directory set FILE`; only the changed fields are needed.
  2. `dms directory sync`, then `dms group list` shows the groups with `source=directory`.
  3. Grant the right to the group as usual (`recipes/02-group-membership.md` for assignments).
- **Mirrored groups are read-only.** Adding or removing a member answers 409: tell the admin to change it
  in AD.

## SAML sign-in (ADFS)
1. **Ask** for the metadata address of the IdP (ADFS:
   `https://<adfs>/FederationMetadata/2007-06/FederationMetadata.xml`) or the XML file, and the button
   name.
2. **Write** a JSON: `display_name`, `metadata_url` (or `--metadata-file`), `groups` if groups should be
   taken over, `link_existing`.
3. **Linking:** with `link_existing` true (the default), the first SAML sign-in logs into the existing
   account of the same name. Say this plainly; it trusts the IdP with every account. Ask before keeping
   it on.
4. **Save:** `dms saml set ALIAS FILE`. A directory group in `groups` is refused (the directory decides
   those).
5. **Hand over:** `dms saml list` shows what the ADFS operator needs: OG Doc's entity id, the ACS URL and
   the metadata URL. Give them to the admin for the relying party trust.

## Windows sign-in without a password (Kerberos)
This needs the operator: an SPN and a keytab for Keycloak, and the keytab mounted at Keycloak (operator
guide, „Kerberos"). Once they say where the keytab lies:
1. **Set it:** `dms directory set FILE` with `kerberos_enabled: true`, `kerberos_realm`,
   `kerberos_server_principal` (`HTTP/<Keycloak host>@REALM`) and `kerberos_keytab` (the path at
   Keycloak).
2. **SSO:** the admin switches it on in the admin UI. Browsers need the address allowed for Negotiate
   (group policy).
3. **Without a ticket** the sign-in form appears; nobody is locked out.
