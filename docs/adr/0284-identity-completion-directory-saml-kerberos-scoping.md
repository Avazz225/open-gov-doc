# 0284 — Identity completion: AD/LDAP through Keycloak, directory groups, SAML 2.0, live Kerberos — scoping

**Status:** accepted (P105-S7, scoping only; the build is P105-S8 to P105-S11)
**Context:** Phase 105, candidate 2. P103-S5's tender research rated „SSO with AD/ADFS via SAML 2.0;
directory sync" a **blocker that is cheap to close**: NRW literally asks for „AD/ADFS SSO with SAML 2.0
and OAuth", Hessian agencies for directory and SSO, a Swiss tender for SSO proof. Concept 4.4 has asked
for the same from the start:
- LDAP/AD with user and group synchronization;
- a configurable interval;
- deactivation or deletion in AD that „must promptly affect access rights";
- role assignment to local or AD groups;
- SAML 2.0 „via Keycloak, without additional in-house development".

User decisions this session:
- **Test directory: a Samba Active Directory domain controller** in a container. It brings the AD schema
  (`userAccountControl`, `memberOf`, `sAMAccountName`), groups, and a KDC, so Kerberos can finally be
  checked live.
- **AD groups: both ways, configurable per installation.** The role mapping from AD groups (ADR 0093,
  0153) stays as it is. Mirroring directory groups into permission-service, so they can be granted
  rights on folders and documents, can be switched on, and limited to chosen groups.
- **Keycloak's LDAP federation reads the directory.** OG Doc configures it; Keycloak stays the one
  source. No LDAP client of OG Doc's own.
- **A disabled or deleted AD account is locked, never deleted.** The next sync locks the OG Doc
  account, ends its sessions and removes its directory group memberships. Documents, audit trail and
  assignments stay; an OG Doc account is deleted only by hand.

## What exists

- **OIDC through Keycloak 25** (auth-service as a thin adapter, Concept 4.4).
  - **SSO redirect** (`/sso-config`, `/oidc/authorize`, `/oidc/callback`, `/logout`, ADR 0062).
  - **Kerberos/SPNEGO, optional:** auth-service duplicates the browser flow, enables `auth-spnego` and
    creates a Kerberos user-federation component. **Never checked with a real ticket**: there was no KDC.
- **AD group → role mapping** (ADR 0093, 0153, 0171): simple and composite rules, a default role,
  four-eyes, an admin-ui page. Groups come from the token's `groups` claim (a Keycloak group-membership
  mapper). The roles are merged into `GET /me`'s `realm_roles`; there is no sync.
- **Teamspace binding to a Keycloak group** (ADR 0217): `GET /groups/{name}/members` (service-only) and
  a reconciliation loop every 300 s that grants and revokes teamspace membership.
- **permission-service groups** (ADR 0088): created by admins, with their own membership table. Only
  these count for rights on resources (`_collect_effective_roles`); a token's `groups` claim doesn't.
- **Accounts:** Keycloak users, plus local technical accounts (superuser, domain admins, ADR 0063–0065),
  which stay outside any directory.
- **Absent:**
  - LDAP federation configuration, sync, and account locking from AD;
  - directory groups as principals of role assignments;
  - SAML;
  - any test directory or KDC.

## Decision 1 — Keycloak's LDAP federation, configured by auth-service

- **`/directory-config`** in auth-service (singleton, like `SsoConfig`), applied to Keycloak by the
  bootstrap and on every change. Gated by `admin.user_management`, four-eyes optional, audited.
  - **Connection:** URL (`ldaps://` preferred, `ldap://` with StartTLS, plain only with an explicit
    flag), bind DN, bind password, users DN, user filter, vendor `ad`.
  - **The bind password** is write-only and AES-GCM-encrypted, like import-service's CMIS passwords. It is
    sent to Keycloak, never returned by OG Doc.
  - **Groups:** groups DN and filter, membership through `member`/`memberOf`.
  - **Sync:** the interval (full and changed-users) and an „import users" switch.
- **Keycloak components** (`org.keycloak.storage.UserStorageProvider`, provider `ldap`):
  - mappers for username (`sAMAccountName`), names, email;
  - `msad-user-account-control-mapper`: a disabled AD account can't log in;
  - `group-ldap-mapper` (read-only), so AD groups become Keycloak groups and reach the `groups` claim the
    existing role mapping reads.
- **Actions:**
  - `POST /directory-config/test` (connection and bind, through Keycloak's `testLDAPConnection`);
  - `POST /directory-config/sync` (full or changed, now);
  - `GET /directory-config/status` (the last sync: added, updated, removed, failed).
- **Local technical accounts** stay local; a directory user with the same name doesn't replace them.
- **Outbound check:** the LDAP URL follows import-service's rule (ADR 0283, P105-S6). Internal addresses
  must be listed (`DMS_DIRECTORY_ALLOWED_NETWORKS`); link-local is never allowed. Here the check is
  configuration hygiene, since Keycloak makes the connection.

## Decision 2 — Locking promptly, never deleting

After every sync (Keycloak's periodic one, or `…/sync`), auth-service reconciles. Users the directory has
disabled or no longer contains (Keycloak's `federationLink` gone, or `enabled=false` through the MSAD
mapper) get:
- the Keycloak account disabled;
- the user's Keycloak sessions ended (`logout` for the user), so no refresh token works afterwards;
- their directory group memberships removed in permission-service (Decision 3);
- an event `auth.directory.user_locked` for the audit trail.

„Promptly" is then the sync interval plus the access token's lifetime (5 minutes by default), both
named in the docs. A re-enabled AD account is unlocked by the next sync. Nothing is deleted.

## Decision 3 — Directory groups in permission-service, optional

- **`/directory-config` → `groups.mirror`:** `off` (default; AD groups act only through the role
  mapping, as today) or `on`, with an optional allow-list (group names or a prefix).
- **Mirrored groups** are permission-service `Group`s with `source="directory"`, the AD name and the
  LDAP object GUID as `external_id`. Their memberships are kept equal to Keycloak's group members by a
  reconciliation loop in auth-service: `DMS_DIRECTORY_GROUP_SYNC_SECONDS`, 300 s by default, and right
  after every sync.
  - read-only in permission-service and admin-ui: no manual members, no rename, no delete while
    mirrored;
  - a group removed from AD or from the allow-list loses its members. The row stays as long as role
    assignments point at it, marked „nicht mehr im Verzeichnis";
  - usable anywhere a group is today: role assignments on folders and documents, import-service's
    principal mapping (ADR 0283), teamspace membership.
- **Rights changes are audited** the ordinary way (`permission.group.member_*` events, attributed to
  `system:directory-sync`).

## Decision 4 — SAML 2.0 through Keycloak's identity brokering

- **`/saml-idps`** in auth-service, configuring Keycloak identity providers of type `saml`:
  - alias, display name, the IdP's metadata (URL or XML), signing and NameID policy;
  - mappers: groups attribute → Keycloak groups; email, names;
  - first-login behaviour: link to an existing directory user by username or email, else create.
- **Login:** the login pages offer „Anmelden über <name>" (a `kc_idp_hint` on `/oidc/authorize`). With
  SSO on and one IdP, the redirect goes straight to it.
- **Test IdP:** a second Keycloak realm acting as a SAML IdP (the ADFS stand-in), in a compose profile.
  ADFS itself can't run here; the metadata and assertions follow the same standard.
- **OAuth/OIDC** from the tender already exists (OG Doc's own OIDC). A second OIDC IdP (e.g. Entra ID)
  can use the same brokering; it is not built here.

## Decision 5 — A live Kerberos check against the Samba DC

- **Compose profile `directory`:** the Samba AD DC (realm `OGDOC.TEST`), with seed users, groups and a
  disabled user, and a service principal `HTTP/keycloak.ogdoc.test` whose keytab is exported to
  Keycloak.
- **Check:** `kinit` in a client container, then `curl --negotiate` against Keycloak's SPNEGO flow
  through OG Doc's `/oidc/authorize` → login without a password → OG Doc token. Also a headless
  Chromium with `--auth-server-whitelist`, if it can run in the container.
- **Kerberos stays optional** (ADR 0062); the check proves the existing wiring.

## Sessions

- **P105-S8 — Directory.**
  - Samba AD DC in a compose profile with seed data.
  - `/directory-config` with the encrypted bind password, test, sync, status.
  - Keycloak LDAP federation with the MSAD mappers, group mapper and periodic sync.
  - Locking after sync (Decision 2).
  - admin-ui page „Verzeichnis (AD/LDAP)"; CLI `dms directory …`.
  - Live: AD users log in, AD groups reach the role mapping, a disabled AD user is locked.
- **P105-S9 — Directory groups.**
  - permission-service `Group.source`/`external_id` and the read-only rules.
  - The mirror loop and the allow-list.
  - admin-ui (directory groups marked, membership shown read-only); role assignments to them; import
    mapping and teamspace check.
  - Live: a folder right for an AD group; a member removed in AD loses it.
- **P105-S10 — SAML 2.0.**
  - `/saml-idps`; the test IdP realm in compose.
  - IdP buttons on the login pages of the apps that log users in; first-login linking.
  - Groups from the assertion.
  - Live: login through the SAML IdP, roles and directory groups applied.
- **P105-S11 — Kerberos live and close.**
  - Keytab and SPNEGO against the Samba KDC; the live check.
  - Docs (operator guide „Anbindung an AD/ADFS"), skill recipe, full regression; candidate 2 closed.

## Consequences

- The tender blocker turns into a checked feature: AD/LDAP sync, AD groups with rights on Akten, SAML 2.0
  federation, and Kerberos proven with a real ticket.
- Keycloak's LDAP and SAML modules become part of OG Doc's supported surface. Their versions follow
  Keycloak upgrades.
- Mirrored groups add a second kind of group to permission-service; the read-only rules keep the
  directory the source of truth for them.
- The compose stack gains a `directory` profile (Samba DC, test IdP realm). It isn't started by default.
- **Not decided here:**
  - **Multi-domain forests:** one directory per installation in this cut;
  - **nested AD groups:** Keycloak's group mapper handles them per its settings; the mirror takes what
    Keycloak shows;
  - **SCIM provisioning.**

## Built in P105-S8 — the directory

- **auth-service 1.1.0** (`directory.py`):
  - `/directory-config` (GET/PUT; four-eyes optional as `auth.directory_config.update`), `…/test`,
    `…/sync?mode=full|changed`, `…/status`, gated by `admin.user_management`;
  - tables `directory_config` (singleton) and `directory_user` (what the reconciliation last saw);
  - the bind password is encrypted with `DMS_DIRECTORY_CREDENTIALS_KEY`, never returned, and sent to
    Keycloak with every apply, so a rebuilt Keycloak gets the whole configuration back;
  - the LDAP URL follows the shared outbound rule (`DMS_DIRECTORY_ALLOWED_NETWORKS`). Plain `ldap://`
    without StartTLS needs an explicit `allow_insecure`.
- **dms-common 1.2.0:**
  - import-service's SSRF guard moved to `dms_common.outbound`, with the allowed schemes and the
    setting's name as parameters;
  - its AES-GCM helper moved to `dms_common.secret_box`;
  - import-service uses both unchanged.
- **Keycloak components:**
  - `og-doc-directory` (provider `ldap`, `READ_ONLY`, import on); for AD, Keycloak adds the „MSAD
    account controls" mapper itself;
  - with groups on, the read-only `group-ldap-mapper` `og-doc-directory-groups`;
  - switching off disables the component; it is never deleted.
- **A component's `parentId` is the realm's id, not its name.** For a realm created through the Admin
  API that is a UUID. A component parented by name hangs on no realm, and Keycloak answers „realm is
  null" when it is used. The Kerberos bootstrap (`_ensure_kerberos`, ADR 0062) had the same assumption
  and is fixed.
- **Locking (Decision 2) as built:**
  - **When it runs:** after every manual sync, and every `DMS_DIRECTORY_RECONCILE_SECONDS` (300 s), which
    picks up Keycloak's own periodic syncs.
  - **A user disabled in AD:** Keycloak has already disabled them through the MSAD mapper. OG Doc ends
    their sessions and records the lock once (`auth.directory.user_locked`, reason `disabled`).
  - **A user deleted in AD:** Keycloak 25.0.6 removes them from its own database on the next sync. Its
    switch to keep them (`removeInvalidUsersEnabled`) isn't in this version; the probe showed it has no
    effect. OG Doc records them as locked with reason `removed`, and `directory_user` keeps their name
    and id.
  - **A re-enabled user** is unlocked (`auth.directory.user_unlocked`).
  - **An empty user list while users are known** is treated as a fault and changes nothing.
  - **Deviation from the decision text:** „the Keycloak account disabled" happens through the MSAD mapper
    and isn't a separate OG Doc step. Removing directory group memberships follows with the mirror in
    P105-S9.
- **Test directory:**
  - Compose profile `directory`: a Samba AD DC (`nowsci/samba-domain`, pinned by digest, realm
    `OGDOC.TEST`) and `samba-dc-seed` (`infra/directory/seed.sh`, idempotent; rerunning it restores the
    seeded state).
  - The bind account sits outside `OU=Users`, so it isn't imported as a person.
- **admin-ui** page „Verzeichnis (AD/LDAP)"; **CLI** `dms directory show|set|test|sync|status` (`set`
  merges a file into the current configuration).
- **Live check** through the gateway against the Samba DC:
  - the address rule refuses plain LDAP and link-local;
  - the bind test passes with the right password, and gives 502 `AuthenticationFailure` with a wrong one
    and `SocketReset` on a wrong port;
  - a full sync imports 5 users and 3 groups, and the disabled emil.ehemalig is locked;
  - anna.amt logs in through OG Doc's `/login`, and an AD group → role mapping for Bauamt shows up in
    `/me`;
  - for emil, `/login` answers 401 „Account disabled“;
  - when dora.dienst is disabled in AD, a changed sync locks her and her refresh token gets 401; once
    re-enabled she is unlocked and logs in again;
  - bernd.bau, deleted in AD, is locked as `removed`;
  - without any manual sync, the background loop locked a user disabled through Keycloak's own sync
    after 201 s;
  - the events reach the audit trail;
  - the page passes at 1400 and 390 px with no sideways scroll.

## Built in P105-S9 — directory groups

- **permission-service 1.1.0:**
  - **Group columns:** `Group.source` (`local`/`directory`), `external_id` and `in_directory`.
  - **`PUT /directory-groups`**, callable only by auth-service itself: the complete set, in one
    transaction. It creates groups, follows renames by external id and sets members exactly,
    invalidating only the changed principals.
  - **A group leaving the directory or the allow-list** loses its members. It is deleted, or kept as
    „nicht mehr im Verzeichnis" while role assignments point at it.
  - **Name conflicts:** a local group with the same name keeps it; the directory group becomes
    „<Name> (Verzeichnis)".
  - **Read-only:** member changes and deleting a directory group answer `409`; the org-unit flag stays
    settable.
  - **Events:** `permission.group.member_added`/`_removed` for the mirror (`system:directory-sync`) and,
    new, for manual changes too; `permission.group.created`/`deleted`/`left_directory` for the mirror.
- **auth-service:**
  - `groups_mirror` and `groups_allow` (names or `Prefix*`) on `/directory-config`;
  - the mirror runs after every save, after every manual sync and every
    `DMS_DIRECTORY_GROUP_SYNC_SECONDS` (300 s); its result is `last_mirror` in the status;
  - only enabled directory users count as members, which completes Decision 2's „directory memberships
    removed" for a locked account.
- **The external id:**
  - The group mapper maps the directory's object id onto the Keycloak group
    (`mapped.group.attributes`: `objectGUID` for AD, `entryUUID` otherwise). A probe showed Keycloak
    stores AD's `objectGUID` base64-encoded.
  - That attribute is also what marks a Keycloak group as a directory group.
  - **Deviation considered and dropped:** importing under a parent group (`groups.path`) would also have
    marked them, but it would have broken the teamspace lookup by `/<name>`. The groups stay top-level.
- **Usable like any group:**
  - **role assignments;**
  - **import-service's principal mapping** resolves groups by name or id from `GET /groups`, so it needs
    no change; a unit test pins it;
  - **the teamspace binding** already works on the Keycloak group of the same name (live:
    `/groups/Bauamt/members`). The live check showed that lookup still listed the disabled emil: a
    locked account would have kept a teamspace membership through an AD group. `GET
    /groups/{name}/members` now leaves disabled accounts out (also for Keycloak's own groups), and a
    test against the real Keycloak pins it.
- **admin-ui:**
  - **user management:** directory groups are marked („Verzeichnis", „nicht mehr im Verzeichnis") and
    show no delete, add or remove; members are shown by name;
  - **page „Verzeichnis (AD/LDAP)":** the mirror switch, the allow-list and the last mirror.
- **CLI:** `dms group list` shows `source` and `in_directory`; `dms directory set` carries the two new
  fields.
- **Live check** through the gateway against the Samba DC:
  - Mirroring on created Bauamt, Kaemmerei and „Amtsleitung (Verzeichnis)". The dev stack already had a
    local „Amtsleitung", so the conflict rule applied.
  - Bauamt's members were anna and bernd; the disabled emil was left out.
  - A folder got „Lesen" for Bauamt, with inheritance broken: the dev stack's `everyone` role grants
    `folder.read` at the root. anna and bernd may read it; carla and emil may not (403).
  - With anna removed from Bauamt in AD, a changed sync took one member out (`members_removed` 1); her
    read was refused and `GET` on the folder gave 403. Added back, she could read again.
  - A manual member add on the directory group, and deleting it, answered 409.
  - The allow-list `Bau*` deleted the two other groups, which had no assignments.
  - The teamspace lookup of Bauamt answered.
  - The events are in the audit trail.
  - Both pages pass at 1400 and 390 px with no sideways scroll.

## Built in P105-S10 — SAML 2.0

- **auth-service** (`saml.py`):
  - `/saml-idps` (GET, PUT per alias with optional four-eyes `auth.saml_idp.update`, DELETE), plus
    `GET /saml-idps/public` for the login page;
  - Keycloak's `import-config` reads the IdP's metadata (URL or XML). The metadata URL follows the
    outbound rule (`DMS_SAML_ALLOWED_NETWORKS`);
  - OG Doc sets its SP entity id, POST binding, signature checks and the first-login flow;
  - `/oidc/authorize?idp=` adds `kc_idp_hint`;
  - events `auth.saml_idp.updated`/`deleted`.
- **Groups from the assertion — deviation from the obvious build:**
  - **Rejected: a user attribute.** Writing the assertion's groups into a user attribute plus a token
    claim failed on a directory user linked to the IdP: Keycloak refuses every write to a read-only
    LDAP user („Federated storage is not writable"). The probe showed it.
  - **Built:** one `saml-advanced-group-idp-mapper` per group the admin takes over, putting the user
    into the Keycloak group of that name (`FORCE`, leaving included). That is what Decision 4 asked
    for („groups attribute → Keycloak groups").
  - **Directory groups are refused:** a group the directory brings can't be a SAML group, since the
    directory decides those, and joining them would hit the same read-only wall.
  - **Email and names:** imported on first login only (`IMPORT`).
- **First login (Decision 4, „link by username or email, else create"):**
  - OG Doc's flow `og-doc-first-login-link` (create if unique, else automatic link). Linking a directory
    user worked live: same Keycloak id, directory groups and mirrored rights intact;
  - with `link_existing` off, `og-doc-first-login-create`: create only.
- **Two fixes in the compose stack's existing SSO path, found on the way:**
  - **Issuer:** tokens from a browser redirect carry Keycloak's public address as issuer
    (`http://localhost:8080/realms/dms`), but auth-service and the gateway knew only the internal one,
    so `/me` and every proxied call answered „Unbekannter Issuer". New
    `dms_auth_client.keycloak_validators` (dms-auth-client 1.1.0) accepts both, with the keys always
    from the internal address. The gateway has a new setting `DMS_KEYCLOAK_PUBLIC_BASE_URL`.
  - **`GET /sso-config` needed a token at the gateway,** so the login page never started the SSO
    redirect (the error was swallowed). `GET auth-service:sso-config` and
    `GET auth-service:saml-idps/public` are public routes now, also during maintenance.
- **user-ui:**
  - „Anmelden über <name>" per identity provider under the form;
  - with SSO on and exactly one IdP, straight to it.
- **admin-ui** page „Anmeldung über SAML": cards with the SP data for the IdP's operator, and a form;
  **CLI** `dms saml list|set|delete`.
- **Test IdP** (Decision 4): compose profile `saml`, `saml-idp-seed` (`infra/saml-idp/seed.py`,
  standard library only, idempotent). It adds a realm `ogdoc-idp` in the same Keycloak with anna.amt,
  sven.saml, groups Bauamt/Extern and a SAML client for OG Doc.
- **Only user-ui logs users in through the SSO redirect.** admin-ui and the other apps keep the password
  form, mostly for technical accounts, so they got no IdP buttons. This narrows „the login pages of the
  apps that log users in".
- **Live check** through the real user-ui against the test IdP, with the Samba DC as the directory:
  - **Saving the IdP:** with the directory group Bauamt, 422; with a link-local metadata URL, 422; with
    Extern, applied, the IdP entity id and SSO endpoint read from the metadata.
  - **anna.amt** („Anmelden über Test-IdP" → IdP form → back in user-ui) was linked to her directory
    account (same id). Groups: Bauamt from AD, Extern from the assertion. Roles from both mappings:
    quiet-role for Bauamt, dms-poststelle for Extern. The token carries the public issuer and is
    accepted. With the mirror on, she is a member of the directory group Bauamt in permission-service.
  - **sven.saml** was created; Extern gave him dms-poststelle. Removed from Extern at the IdP, his next
    login dropped group and role.
  - **SSO on, one IdP:** `/login` went straight to the IdP.
  - **IdP off:** no button, `idp=` 404, disabled in Keycloak.
  - Both pages pass at 1400 and 390 px with no sideways scroll.

## Built in P105-S11 — Kerberos live, candidate 2 closed

- **Kerberos for directory users goes through the LDAP federation, not ADR 0062's standalone `kerberos`
  component** (deviation from Decision 5's „prove the existing wiring"):
  - **Why:** the standalone provider refuses a ticket whose user another provider (the directory)
    already holds („already exists, but is not linked"), so a directory user can't sign in through it.
  - **Built instead:** `/directory-config` gained `kerberos_enabled`, realm, service principal and
    keytab path. They become the LDAP component's `allowKerberosAuthentication`, `kerberosRealm`,
    `serverPrincipal` and `keyTab`; the ticket's principal is found by `userPrincipalName`.
  - **The browser flow with SPNEGO as an alternative:** `bootstrap.ensure_spnego_browser_flow`, now
    shared, is set while Kerberos is on and reset when it is off and the standalone federation isn't
    configured.
  - ADR 0062's path stays for installations without a directory.
- **Test KDC** (compose profile `directory`):
  - **Accounts:** the seed adds `svc-keycloak` with the SPNs `HTTP/localhost` (browsers on the host)
    and `HTTP/keycloak.ogdoc.test` (inside the network).
  - **AES keys:** it sets `msDS-SupportedEncryptionTypes` = 24 and the password again, so AES keys
    exist. Without that the keytab held only RC4 keys, which current Java refuses.
  - **Keytab:** exported with `samba-tool domain exportkeytab`, which reads the DC's database, so the
    seed mounts the DC's volumes. It goes into the volume `directory-keytab`, which Keycloak mounts at
    `/opt/keycloak/kerberos`.
  - **krb5.conf:** Keycloak gets `infra/directory/krb5.conf`.
- **Live check** with a real ticket:
  - **curl:** a client on the host network (`kinit anna.amt` against the Samba KDC, then
    `curl --negotiate`) through OG Doc's `/oidc/authorize`:
    - without a ticket, 401 Negotiate (the form);
    - with one, a service ticket `HTTP/localhost` and a 302 to the callback with a code;
    - `/oidc/callback` gave the OG Doc token, and `/me` showed anna.amt with her directory id;
    - the disabled emil got no ticket at all („credentials have been revoked").
    - A client finding: krb5 ≥ 1.18 qualifies single-label names (`qualify_shortname`), so the client
      asked for `HTTP/localhost.<search domain>` until that was switched off.
  - **Chromium** (Playwright on the host, using the container's ticket cache, `--auth-server-allowlist`):
    `/login` with SSO on went through Keycloak and the callback to user-ui, signed in as anna, and
    Keycloak's form never appeared. Without a ticket, Keycloak's form appeared as the fallback.
  - The admin page's Kerberos section passes at 1400 and 390 px with no sideways scroll.
- **Operator guide** `docs/operations/ad-adfs.md` („Anbindung an AD/ADFS"): directory, groups, ADFS
  relying party trust and claim rules, SPN/keytab/browser policies, troubleshooting, the test
  environment.
- **Admin skill:** recipe 20 (directory, locks, AD groups, SAML, Kerberos) and scenario T18.
- **Candidate 2 is closed:**
  - **AD/LDAP:** sync with prompt locking, never deleting;
  - **AD groups:** role mapping and, switchable, rights on records;
  - **SAML 2.0:** brokering with account linking and groups;
  - **Kerberos:** shown with a real ticket.
