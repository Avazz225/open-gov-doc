# 0282 — Versioning: SemVer per component, a product release on top; closing CVEs as a release

**Status:** accepted (P103-S4)
**Context:** the user asked for a session that closes the open CVEs, minding the versioning. Until
then there were no versioning rules:
- every service, library, tool and frontend, and the Helm chart, said `0.1.0`;
- 30 services wrote `version="0.1.0"` by hand into their registry registration;
- the Helm values pulled `latest`;
- there was no changelog.

Only the configuration packages (`packages/*/config.json`) and the Office add-in manifests carried
real versions. OG Doc's own vulnerability scan (ADR 0272) found 654 vulnerabilities, 340 of them
fixable.

User decisions this session:
- SemVer per component plus a product version;
- the state before this session becomes 1.0.0;
- a dependency may jump a major version for a CVE fix when its current major has none, after a check
  of the breaking changes.

## Decision 1 — The scheme

- **Components:** every service, library, tool, frontend and add-in manifest carries its own SemVer
  version, in the file that builds it (`pyproject.toml`, `package.json`, the manifest). It is raised
  only when that component changes:
  - **patch** for fixes, dependency and base-image updates;
  - **minor** for new functions that keep compatibility;
  - **major** for breaking changes to an API, event or data format.
- **The product:** a release has its own SemVer version (`VERSION`) and a manifest
  (`releases/<version>.json`) listing every component's version at that point. Its number follows the
  largest change visible to users and operators: a security release is a patch release even when an
  internal library gains a function.
- **Unchanged:** configuration packages keep their own versions (`manifest.version`), because they are
  applied separately.
- **One source:** a component never writes its version anywhere else. `dms_common.version.
  component_version()` reads the installed distribution for the registry registration, the CMIS
  `productVersion` and the CycloneDX file of each image (`metadata.component.version`).
- **Helm:** a release sets the chart's `version`/`appVersion` to the product version and each
  `image.tag` of an OG Doc image to that component's version. Frontend images are built per
  environment (the gateway address is compiled in, ADR 0102), so their tag is
  `<version>-<environment>` by convention; the values say so on the line.
- **The tool:** `scripts/versions.py` (standard library only):
  - `list`;
  - `bump patch|minor|major <names…>`;
  - `set-all`, used once for the 1.0.0 baseline;
  - `release <version> --notes`, which writes `VERSION`, the manifest, the chart and the tags and
    never overwrites an existing release;
  - `check`: SemVer everywhere, `VERSION` = chart = latest manifest, no component older than in the
    release.
- **The changelog:** `CHANGELOG.md` (Keep a Changelog), one section per product release. Security
  entries name the CVE ids and the components.

## Decision 2 — How CVEs are closed

1. **Find:** OG Doc's own scan, online via OSV (`dms vulnerabilities scan`) over everything the
   running images contain. `npm audit` cross-checks the frontends; it also covers development
   dependencies, which the images don't contain.
2. **Python:** raise the affected packages in `uv.lock` to their first fixed version
   (`uv lock --upgrade-package`).
   - **Stay within the major** where a fix exists there: `pypdf` was resolved to 7.2.0 at first and
     held at 6.21.4 with `<7`.
   - **Raise the floor** of a direct dependency to the fixed version (`Pillow>=13.0.0`,
     `cryptography>=50.0.2`, `pypdf>=6.21.4,<7`, …), so a later resolution can't fall below it.
3. **npm:** raise the direct dependency (`next ^15.5.29`). Packages that only come with it get npm
   `overrides`: `postcss`, which next pins to 8.4.31; `sharp`; `source-map-js`.
4. **Operating system:** frontends move to `nginx:1.30-alpine` (nginx 1.30.8, the current stable line;
   Alpine 3.24). Every image updates its distribution packages at build time (`apt-get -y upgrade` /
   `apk upgrade --no-cache`) and is built with `--pull`.
   - **nginx itself:** the official image installs it from nginx.org, so `apk upgrade` doesn't touch
     it. 1.28 was chosen first and still carried twelve 2026 advisories; nginx.org's advisories put
     the fixes in 1.30.8/1.31.10 only.
   - **One runtime stage:** the frontend Dockerfiles build their components file from the same
     runtime stage that ships. It used to read a separate `nginx:1.27-alpine`, so the inventory
     described an older image than the one running.
   - **Why:** a slim base image lags behind the distribution's security fixes.
   - **Trade-off:** builds are less reproducible to the byte, which is acceptable for security
     updates. The CycloneDX file of each image (ADR 0271) records exactly what went in.
5. **Major jumps** only where the current major has no fix, with the breaking changes checked and the
   affected suites run:
   - **Pillow 12 → 13**, 43 CVEs (ocr, rendering, reporting);
   - **cryptography 49 → 50**, one CVE; its users include archival, auth, signature, federation-hub and
     the license tool;
   - **soupsieve 2 → 4**, one of its CVEs is first fixed in 4.0.0 (document-service via
     BeautifulSoup);
   - **oauthlib 3 → 4** (plugin-orchestration, via requests-oauthlib);
   - **sharp 0.34 → 0.35** (next's image optimizer, unused by the static export).
6. **Unmaintained packages are replaced, not waited for:** `python-jose` (CVE-2024-33663, no fix
   upstream) and its `ecdsa` (CVE-2024-23342, won't be fixed) were not exploitable in OG Doc: the
   algorithm is fixed to RS256 or taken from the server's JWKS, never from the token, and `ecdsa` is
   unused with the `cryptography` backend.
   - **Replaced anyway** (user decision): with PyJWT 2.15.1 in dms-auth-client, auth-service's local
     token issuer, license-service and license-tool; `rsa` and `pyasn1` went with it.
   - **Checked:** their suites, plus a live login with Keycloak and local tokens through the gateway
     (`/me`, refresh, a tampered token refused).
7. **What stays open is written down with its reason, not hidden:**
   - CVEs without a fix in the distribution (Debian „unfixed");
   - development-only findings of `npm audit` (vite/vitest/playwright), which aren't in the images;
     they are a follow-up. *Closed in P107-S5 (ADR 0291) except Playwright, which stays pinned to the
     cached browser build (its finding concerns only the browser download).*
8. **Verify:** scan again; the full regression runs at the round's close (P103-S5).
9. **Release:** bump the changed components (`versions.py changed` lists them since P107-S5: files
   changed since the release commit, or a workspace library they use; tests and documents don't count),
   write the changelog with the closed CVE ids, then `versions.py release`, which records the commit.

## Consequences

- **Release 1.0.0** is the baseline (`releases/1.0.0.json`, 53 components). This session is
  **release 1.0.1**: 42 components patched (`dms-auth-client` too), `dms-common` 1.1.0.
- **The scan:**
  - before: 654 vulnerabilities, 340 fixable;
  - after: 327, none fixable. 327 vulnerability ids were closed, and none appeared.
  - What remains is Debian 13 packages without a fix in Debian.
- **Image builds** pull and upgrade on every build, so they take longer and need the distribution
  mirrors.
- **Not covered:**
  - publishing images to a registry with these tags (no CI pipeline in this repository);
  - signing releases;
  - a check that a component changed since the last release was bumped (possible later from the git
    history).
