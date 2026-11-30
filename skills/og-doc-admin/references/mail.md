# Mailboxes (mail room)

- **What it is:** mail-connector polls mailboxes (POP3 or IMAP) into the "Poststelle" inbox. `central`
  mailboxes are open to every mail-room user; `departmental` ones only to a group's members
  (`owning_group_id`).
- **Commands:** `dms mailbox list|test <file>|create <file>|update <id> <file>|delete <id>`. Role needed:
  `domain-admin-mail`.
- **The file:**
  - `id` (lowercase, digits, `-`/`_`), `name`, `kind`, `owning_group_id`;
  - `inbound_protocol`, `host`, `port`, `username`, `password`, `use_tls`, `imap_mailbox`, `enabled`.
- **Passwords:** write-only. `list` never shows them, and `update` without a password keeps the stored
  one. Let the admin write the password into the file; don't echo it.
- **Always `test` first.** It checks the connection without saving. Create or update only after a
  successful test or the admin's explicit wish.
- **Deleting** a mailbox stops polling. The messages already fetched stay. Ask first.
- **Microsoft 365 (Graph):** `inbound_protocol` `"graph"` with `graph_tenant_id`, `graph_client_id`,
  `graph_mailbox` (the mailbox address) and the client secret as `password`; no `host`, `port` or
  `username`.
  - **Before:** the tenant's admin registers an app in Entra ID with the application permissions
    `Mail.Read` (and `Mail.Send` to send from it), gives admin consent and limits the app to this
    mailbox with an Application Access Policy. Ask whether that's done; you can't do it from here.
  - **What it fetches:** only mail from the setup on. Nothing in Microsoft 365 is changed. Changing the
    tenant, app or address starts the sync again from that moment.
  - **`test` errors:** `invalid_client` means a wrong secret or app id; „gibt es das Postfach" means a
    wrong address or tenant; „Application Access Policy" means a missing permission or the policy
    excludes the mailbox.
  - **Sending:** mail-room users can then choose this mailbox as „Absender" in the outbox.
  - **Secrets expire:** remind the admin to note the expiry and update the secret before it runs out.
