# Accessibility in operation („Barrierefreiheit")

For operators who publish OG Doc to public-sector users and must meet BITV 2.0 / EN 301 549. Background:
[ADR 0286](../adr/0286-accessibility-en-301-549-wcag-21-aa-scoping.md). What OG Doc meets is in the
[self-assessment](../accessibility/selbstbewertung.md). How to test it is in the
[test guide](../accessibility/pruefanleitung.md) (German, for test bodies and buyers).

**Not a certification.** The self-assessment is the vendor's. An independent BITV / EN 301 549 test of
the installation is the operator's (or the buyer's) to commission. Until one exists, the statement says
„teilweise vereinbar".

## 1. What the operator does

| Task | Where |
|---|---|
| Fill in the operator's part of the statement: publishing body, feedback contact (e-mail and/or form URL), conciliation body, date of the last review | admin-ui → Compliance → „Barrierefreiheit" (`admin.object_config`), or `PUT /installation/accessibility` at registry-service. Exported with the configuration (`accessibility_config`) |
| Publish the statement | Every app shows it at `/barrierefreiheit/`, without signing in. Link it from the authority's website as well. `docs/accessibility/erklaerung.md` is the same text as a template |
| Answer feedback | The contact on the statement goes to the operator, who answers within the deadline the applicable federal or Land law sets |
| Name the conciliation body | Federal bodies: the Schlichtungsstelle nach § 16 BGG; otherwise the Land's |
| Session length (WCAG 2.2.1) | Keycloak realm `dms` → Realm settings → Sessions → „SSO Session Max". The default is 10 hours; set it to at least 20 hours to meet 2.2.1 fully. The apps renew the sign-in in the background while a page is open |
| Re-test per release, where a buyer requires it | `scripts/a11y-check.sh` (below) plus the independent test |

## 2. What OG Doc does by itself

- **The statement's product part** is generated from the criteria catalogue
  (`docs/accessibility/criteria.json`) and ships with each release.
- **Help** is in every app at `/hilfe/`, and as a tagged PDF at `/hilfe.pdf`. Both are linked under the
  login form and in the account menu.
- **Keycloak's sign-in page** (SSO) is German by default and titled „Anmeldung bei OG Doc".
  auth-service sets this only where the realm has no language or display name of its own.
- **Generated PDFs** are tagged with language and title: export history sheet, folder table of
  contents, separator sheet, reports, form letters and conversions. Check them with veraPDF
  (ADR 0236) if a buyer asks for PDF/UA evidence.
- **Uploaded documents** are the users' content. OG Doc warns on export when a PDF isn't tagged.

## 3. Test environment for buyers and test bodies

```
cd infra
docker compose up -d
docker compose --profile a11y-demo run --rm a11y-demo-seed
```

The seed adds:
- the accounts `demo.sachbearbeitung`, `demo.lesen`, `demo.pruefung` and `demo.verwaltung` (password
  `A11Y_DEMO_PASSWORD`, default `Demo-1234!`);
- the roles „Demo: Lesen", „Demo: Bearbeiten" and „Demo: Vorgänge", granted on the demo folder only;
- the folder „Barrierefreiheit-Demo" with documents, versions and an annotation;
- the process „Demo: Prüfung und Freigabe" with a waiting case;
- the statement's contact, if none is set.

It is idempotent. It needs an account with `admin.user_management`: `A11Y_DEMO_ADMIN_USER` /
`A11Y_DEMO_ADMIN_PASSWORD`, default `users-admin`. When four-eyes approval is on for role assignments,
the seed stops and names what waits for approval. **Test data only: don't run it on a production
installation.**

To remove it:
- delete the demo accounts in admin-ui (Nutzende & Rollen);
- delete the three „Demo: …" roles and the folder „Barrierefreiheit-Demo" (Papierkorb, then purge);
- delete the process definition „Demo: Prüfung und Freigabe".

## 4. The automated check

```
A11Y_USER=demo.verwaltung A11Y_PASSWORD='Demo-1234!' scripts/a11y-check.sh [--app <app>] [--quick]
```

- **What it runs:** axe-core (WCAG 2.0–2.2 A/AA) in light, dark and high-contrast at 1400 px and at
  320 px, a keyboard walk (focus order, visible focus, traps), reflow at 320 px, 200 % zoom, text
  spacing and obscured focus, over every view of every app. With `demo.verwaltung` it covers every
  admin page.
- **Results:** the report goes to `.test-results/a11y/`. The exit code is 1 on a failure.
- **Known findings:** list them in `docs/accessibility/known-findings.json`, with the session or ticket
  that fixes them.

## 5. After changing help or the catalogue

```
cd tools/a11y-check && npm run generate   # statement, self-assessment, help
scripts/build-help-pdf.sh                 # the tagged help PDFs (needs rendering-service running)
```

Then rebuild the app images. `npm test` in `tools/a11y-check` fails while a generated file is stale.
