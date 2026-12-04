# Tenants of the platform and shares across tenants („Mandanten")

**Example:** "Leg den Mandanten Kreis Nord an" / "Sperr den Mandanten t3" / "Teile die Akte X mit
Frau Süd vom Amt Süd" / "Warum kann der Gast aus Kreis Nord nichts sehen?" / "Was teilen andere
Mandanten mit mir?"
**Role:** two different people.
- **Platform operator** (fleet-management, token in `DMS_FLEET_OPERATOR_TOKEN`): creates, suspends
  and deletes tenants.
- **Installation admin or a person with full access** to the object (`folder.share`, in
  „Vollzugriff"): shares with other tenants.

Background: `docs/operations/mandanten.md`; separation and its limits:
`docs/security/mandantentrennung.md`.

**Creating a tenant** (operator; plan first, each step after a yes):
1. **Ask:** id (a-z, 0-9, -), name, gateway address, which components are shared (default all; a
   higher protection need → `--component keycloak=dedicated`), quotas, a configuration template.
2. **Create:** `dms platform tenant create <id> --name "…" --gateway https://… [--component …]
   [--users N] [--storage-gb N] [--template file.json] --bundle-dir <dir>`.
   - The bundle's passwords appear once, in the files: tell the operator to keep them like a secret.
     Never print them in the chat.
3. **Steps:** show the printed steps and let the operator run them. Database, NATS, bucket and install
   need platform passwords the skill doesn't handle. Afterwards, `template-apply` / `broker-apply` if
   listed.
4. **Verify:** `dms platform tenant show <id>` (status, identity/brokering result).

**Suspend / resume** (operator): `dms platform tenant suspend <id>` after a yes.
- Say what it does: nobody of the tenant signs in any more, and its people aren't guests elsewhere;
  people admitted to another tenant keep that tenant.
- `resume` undoes it.

**Delete** (operator): `dms platform tenant delete <id>` only requests it.
- A **second operator** must approve (`delete-approve`). Never approve with the same token, and never
  push for it.
- Then show the printed removal steps.

**Sharing with another tenant** (installation; each share after a yes):
1. **Ask:** the folder or case (id), the tenant (`dms share tenants`), a person (username and email)
   or a group of that tenant, „Lesen" or „Bearbeiten".
2. **Share:** `dms share create <id> --tenant <t> --username … --email …` or `--group …`, with
   `[--type case] [--role Bearbeiten] [--label "…"]`.
   - `pending_person` means the person hasn't signed in through the platform yet (a tenant with its
     own Keycloak); the share applies at their first sign-in. Say so.
3. **Verify:** `dms share list --resource <id>`.

**Revoke:** `dms share revoke <share-id>` after a yes: access ends at once; their tenant is told.

**Diagnosis** (read-only):
- „Der Gast sieht nichts":
  - `dms share list --resource <id> --all`: revoked? pending? „pending_approval" (four eyes on role
    assignments)?
  - for an existing share, `dms permission explain <guest sub> <id>`.
  - Is the guest's tenant suspended (`dms platform tenant show`)?
- „Was teilen andere mit mir?": `dms share received`.
- „Kommt der Hinweis nicht an?": `dms platform share-relay` (operator) shows `errors` per tenant.

**Don't:**
- share with a person of this tenant (give the right directly) or try a role above „Bearbeiten";
- approve a tenant deletion, or create tenants or run platform steps the operator hasn't agreed to;
- put bundle files, passwords, platform keys or tokens in the chat.
