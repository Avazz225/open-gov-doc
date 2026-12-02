# Accessibility statement and feedback contact („Barrierefreiheit")

**Example:** "Trag unsere Kontaktadresse für Barrieren ein" / "Ist OG Doc barrierefrei?"
**Role:** domain-admin-config (`admin.object_config`)

1. **Read:** `dms -o json config export --category accessibility_config`. The fields are `publisher`,
   `contact_email`, `contact_url`, `conciliation_body`, `conciliation_url` and `reviewed_on`
   (YYYY-MM-DD).
2. **Change:** put the new values in a fragment. An e-mail address or a form URL is needed. Federal
   bodies name the Schlichtungsstelle nach § 16 BGG; otherwise ask the admin for the Land's.
3. **Preview:** `scripts/preview-package.sh fragment.json`.
4. After a yes: `dms config import fragment.json`.
5. **Verify:** export again. Every app shows the values at `/barrierefreiheit/`, also without signing
   in.

**Answering "ist OG Doc barrierefrei / BITV-zertifiziert?":**
- OG Doc targets EN 301 549 / WCAG 2.1 AA. The vendor's self-assessment says „teilweise vereinbar".
- The known limitations are listed on the „Barrierefreiheit" page and in
  `docs/accessibility/selbstbewertung.md`.
- There is no certification; an independent test is the operator's to commission.
- Never claim conformance or a certificate.

**Note:**
- **Session length:** the session ends after Keycloak's „SSO Session Max" (default 10 h, WCAG 2.2.1).
  It is a Keycloak realm setting, not a `dms` command; point the admin to
  `docs/operations/accessibility.md`.
- **Test environment:** the demo accounts and content come from
  `docs/operations/accessibility.md` (compose profile `a11y-demo`). Don't seed them on a production
  installation.
