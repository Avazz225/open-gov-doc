# Connecting AD/ADFS („Anbindung an AD/ADFS")

For operators who connect OG Doc to an Active Directory (or another LDAP directory), to ADFS (or another
SAML 2.0 identity provider) and to Windows sign-in via Kerberos. OG Doc never talks to these systems
itself: auth-service configures **Keycloak**, which does the LDAP, SAML and Kerberos work. Background:
[ADR 0284](../adr/0284-identity-completion-directory-saml-kerberos-scoping.md).

Everything here can be done in the admin UI („Verzeichnis (AD/LDAP)", „Anmeldung über SAML") or with the
CLI (`dms directory …`, `dms saml …`). It needs the role „Nutzer-/Rechteverwaltung"
(`admin.user_management`). Changes can require four-eyes approval (`auth.directory_config.update`,
`auth.saml_idp.update`), switched on per action type in „Vier-Augen-Einstellungen".

## 1. What the operator provides

| Item | Where it goes |
|---|---|
| `DMS_DIRECTORY_CREDENTIALS_KEY` — base64 of 32 random bytes | auth-service; encrypts the bind password. **Set your own**; compose and Helm carry a demo value |
| `DMS_DIRECTORY_ALLOWED_NETWORKS` — the internal networks/host names of the domain controllers, e.g. `["10.20.0.0/16"]` | auth-service; public addresses are always allowed, link-local never |
| `DMS_SAML_ALLOWED_NETWORKS` — the same for an internal ADFS metadata address | auth-service |
| `DMS_KEYCLOAK_PUBLIC_BASE_URL` — Keycloak's address as browsers reach it | auth-service **and** gateway-service, the same value. Tokens from browser sign-ins carry it as issuer |
| A read-only service account in AD (e.g. `svc-ogdoc`), **outside** the users OU | the bind account |
| For Kerberos: an SPN and a keytab for Keycloak, mounted into Keycloak, plus `/etc/krb5.conf` there | see section 5 |

## 2. Directory (users)

1. **Admin UI „Verzeichnis (AD/LDAP)":**
   - **Address:** use `ldaps://dc.example.org`, or `ldap://` with StartTLS. Plain LDAP is refused
     unless „unverschlüsselt erlauben" is ticked, which is only for test directories.
   - **Service account:** the bind DN (`svc-ogdoc@example.org`) and its password (write-only).
   - **Users DN** (`OU=Benutzer,DC=example,DC=org`), and an optional LDAP filter.
   - **Groups DN** if AD groups should be used.
   - **Intervals:** Keycloak syncs changed users every 5 minutes and everything daily by default.
2. **Verbindung testen.** Keycloak itself opens the connection. A refusal names the reason (wrong
   password, unreachable, address not allowed).
3. **Save with „Verzeichnis einschalten"**, then **„Vollständig abgleichen".** The status shows how many
   users came and how many are locked.

**Behaviour:**
- Users sign in with their AD username (`sAMAccountName`) and AD password, checked by an LDAP bind.
- **Nothing is written to AD.** The federation is read-only.
- **A user disabled in AD** is disabled by Keycloak at the next sync. OG Doc then ends their sessions, so
  no refresh token works any more, and records the lock (`auth.directory.user_locked` in the audit
  trail).
  - „Promptly" means the sync interval plus the token lifetime (5 minutes). A manual sync shortens it.
  - Enabled again in AD, the user is unlocked at the next sync.
- **A user deleted in AD** is removed from Keycloak by Keycloak itself at the next sync. OG Doc keeps the
  name and id as „removed". Documents, audit trail and assignments stay; nothing is deleted in OG Doc.
- **Local technical accounts** (`users-admin`, superuser, …) stay local and are never replaced by a
  directory user.

## 3. AD groups

Two ways, usable together:
- **Roles:** the token carries the user's AD groups. „AD-Gruppen-Zuordnung" maps group → role (simple
  or composite rules, a default role). This works without any further switch.
- **Rights on folders and documents (the mirror):** on „Verzeichnis (AD/LDAP)", tick „Verzeichnisgruppen
  als OG-Doc-Gruppen übernehmen". Optionally list only some groups (names, or `Präfix*`).
  - **Where they show:** the groups appear in „Nutzende & Rollen → Gruppen" marked „Verzeichnis" and can
    be granted roles on folders like any group.
  - **Members follow AD** every 5 minutes and after each sync. Locked accounts don't count. The groups
    are read-only in OG Doc.
  - **A group that leaves AD or the list** loses its members. It stays as „nicht mehr im Verzeichnis"
    while assignments point at it.
  - **Name clashes:** an OG Doc group of the same name keeps its name; the AD group becomes
    „<Name> (Verzeichnis)".
  - **Identity:** groups are matched by their AD `objectGUID`, so a rename in AD keeps the assignments.

## 4. ADFS / SAML 2.0 sign-in

1. **Admin UI „Anmeldung über SAML" → „Anmeldedienst hinzufügen":**
   - **Kürzel** (in addresses, e.g. `adfs`) and the button text.
   - **Metadata:** ADFS publishes them at
     `https://<adfs>/FederationMetadata/2007-06/FederationMetadata.xml`. Give the address (Keycloak reads
     it) or paste the XML. The signing certificate must be in it (signed assertions are required by
     default).
   - **Who is who:** the NameID (unspecified, i.e. the username, by default), or a username attribute
     such as the UPN claim. Then the attribute names for email, first name, last name.
   - **First sign-in:** with „vorhandenes Konto verknüpfen" (default), the first SAML sign-in of
     `anna.amt` logs into the existing account `anna.amt`, for example the directory user. Without it, a
     new account is created and a duplicate is refused. Linking trusts the IdP about who someone is;
     only use it for your own IdP.
   - **Groups:** the attribute that carries them, and the group names to take over. A user whose
     assertion names such a group becomes a member of the Keycloak group of that name at every sign-in,
     and leaves it the same way. Grant roles for it under „AD-Gruppen-Zuordnung". AD groups from the
     directory are refused here: AD decides those.
2. **Save.** The card shows what the ADFS operator needs:
   - **OG Doc's entity id:** `https://<keycloak>/realms/dms`;
   - **the assertion consumer URL:** `…/realms/dms/broker/<kürzel>/endpoint`;
   - **OG Doc's metadata:** `…/broker/<kürzel>/endpoint/descriptor`.
3. **In ADFS:** add a relying party trust from OG Doc's metadata URL (or by hand with the entity id and
   ACS URL). Claim rules:
   - NameID: the sAMAccountName (or UPN, with the username attribute set accordingly);
   - `email`, `givenName`, `surname`, or rename them in OG Doc's form;
   - groups (for example „Send Group Membership as a Claim", or the token-groups rule) as `groups`.
4. **Sign-in:** the user interface's login page now shows „Anmelden über <name>". With SSO switched on
   („SSO/automatischer Login") and exactly one IdP, the login page goes straight to it.

Deleting an IdP keeps the accounts it created or linked; they sign in by other means.

## 5. Windows sign-in without a password (Kerberos/SPNEGO)

For domain-joined Windows machines: the browser presents the user's Kerberos ticket and Keycloak checks
it. It works for **directory users**: Keycloak finds them by their `userPrincipalName`.

1. **In AD:** a service account for Keycloak (e.g. `svc-keycloak`) with the SPN of the address browsers
   use for Keycloak (`setspn -S HTTP/sso.example.org svc-keycloak`). Allow AES:
   `msDS-SupportedEncryptionTypes` = 24, and set the password again afterwards. Current Java refuses RC4,
   so a keytab with only RC4 keys fails.
2. **Keytab:**
   `ktpass /princ HTTP/sso.example.org@EXAMPLE.ORG /mapuser svc-keycloak /crypto AES256-SHA1 /ptype KRB5_NT_PRINCIPAL /pass * /out keycloak.keytab`.
   Mount it into the Keycloak container (read-only, e.g. `/opt/keycloak/kerberos/keycloak.keytab`),
   together with an `/etc/krb5.conf` that names the realm and its KDCs.
3. **„Verzeichnis (AD/LDAP)" → „Windows-Anmeldung (Kerberos)":** the realm (`EXAMPLE.ORG`), the service
   principal (`HTTP/sso.example.org@EXAMPLE.ORG`) and the keytab path. Saving switches Keycloak's browser
   sign-in to „SPNEGO or form".
4. **SSO/automatischer Login on** (admin UI), so the login page hands over to Keycloak at once.
5. **Browsers** must be allowed to use Negotiate for that address:
   - Edge/IE: the intranet zone, by group policy;
   - Chrome/Edge: the policy `AuthServerAllowlist`;
   - Firefox: `network.negotiate-auth.trusted-uris`.

**Behaviour:**
- With a valid ticket, the user is in OG Doc without any form.
- Without one (outside the domain, a browser not configured), Keycloak shows its sign-in form, so nobody
  is locked out.
- A disabled AD account gets no ticket from the KDC.

Installations **without** a directory can still use the Kerberos federation of ADR 0062 (`DMS_KERBEROS_*`
settings). It creates users from tickets.

## 6. Troubleshooting

| Symptom | Cause |
|---|---|
| Test: „Verbindung oder Anmeldung abgelehnt: AuthenticationFailure" | wrong bind DN/password |
| „… löst zu … auf - solche Adressen sind gesperrt" | the domain controller's / ADFS's network isn't in `DMS_DIRECTORY_ALLOWED_NETWORKS` / `DMS_SAML_ALLOWED_NETWORKS` |
| The service account shows up as a user | it lies inside the users DN; move it out or filter it |
| SSO sign-in ends with „Unbekannter Issuer" | `DMS_KEYCLOAK_PUBLIC_BASE_URL` differs between auth-service and the gateway, or doesn't match the address browsers use |
| SAML: „Diese Gruppen kommen aus dem Verzeichnis" | a group taken over from SAML is an AD group; leave it to the directory |
| SAML first sign-in fails for directory users, Keycloak log „Federated storage is not writable" | a custom IdP mapper writes to the read-only directory user; OG Doc's own mappers only import on first sign-in |
| Kerberos: the form appears despite a ticket | the browser isn't allowed Negotiate for the address; the SPN doesn't match the address; or the keytab holds only RC4 keys, or an old key version after a password change (export it again) |
| Kerberos: the client asks for `HTTP/<host>.<search domain>` | a single-label host name gets qualified by newer krb5 clients; use the FQDN browsers use |
| „Keycloak meldet keine Verzeichnisbenutzer mehr - Sperrabgleich ausgesetzt" | the directory answered with no users at all; OG Doc changed nothing. Check the connection |

## 7. Test environment (development only)

- `docker compose --profile directory up -d samba-dc samba-dc-seed` brings up a Samba AD domain
  controller:
  - realm `OGDOC.TEST`, users anna.amt, bernd.bau, carla.chef, dora.dienst and a disabled
    emil.ehemalig (password `Probe-1234!`);
  - groups Bauamt/Amtsleitung/Kaemmerei and the bind account `svc-ogdoc@ogdoc.test`;
  - `svc-keycloak` with SPNs `HTTP/localhost` and `HTTP/keycloak.ogdoc.test`, its keytab exported into
    the volume Keycloak mounts.
  - Rerunning `samba-dc-seed` restores that state.
- `docker compose --profile saml run --rm saml-idp-seed` adds the realm `ogdoc-idp` in the same Keycloak,
  an ADFS stand-in. Metadata: `http://localhost:8080/realms/ogdoc-idp/protocol/saml/descriptor`.

## Tenant on the platform's shared Keycloak (P105-S44)

A tenant installation on a platform with a shared Keycloak realm
([ADR 0288](../adr/0288-multi-tenancy-tenant-installations-on-a-shared-platform-scoping.md)) configures
its AD/LDAP directory and its SAML providers on the same pages. The platform applies them, because
Keycloak needs realm-wide rights for both:
- after saving, the page shows „wartet auf die Plattform", and „Verbindung testen" and „Jetzt
  abgleichen" are the platform's;
- give the ADFS operator the service-provider details the page shows. They carry the tenant
  (`…/tenants/<tenant>`, `…/broker/<tenant>-<alias>/endpoint`);
- Kerberos is switched by the platform for the whole realm;
- the directory's usernames must be unique across the platform's tenants.

The platform's side is in `infra/platform/README.md`.

