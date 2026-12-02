# syntax=docker/dockerfile:1
# Zweistufig: Node nur zur Build-Zeit (Next.js als Build-Tooling, Konzept 8),
# das Laufzeit-Image enthält keinen Node-Prozess - reiner statischer Export,
# ausgeliefert über nginx. Identisches Muster wie apps/user-ui, siehe ADR 0006.
# Das Repo-Layout (apps/admin-ui/, libs/dms-ui/) wird im Build-Stage 1:1
# gespiegelt (Phase 49 Session 3, ADR 0168) - der relative `@import` in
# globals.css zur geteilten libs/dms-ui/tokens.css funktioniert damit
# identisch zu einem lokalen `npm run build`, ohne Sonderfall-Pfade.
# The runtime base, one stage for both uses (P103-S4, ADR 0282): nginx stable on
# Alpine 3.24 with the security updates published since the image was built.
# The components file reads its Alpine packages from here, so it describes
# exactly what ships (it used to read a separate, older nginx image).
FROM nginx:1.30-alpine AS runtime
RUN apk upgrade --no-cache

FROM node:22-alpine AS build
WORKDIR /repo
COPY apps/admin-ui/package.json apps/admin-ui/package-lock.json* apps/admin-ui/
RUN npm install --prefix apps/admin-ui
COPY apps/admin-ui/ apps/admin-ui/
COPY libs/dms-ui/ libs/dms-ui/
# Login illustration (P83-S3, ADR 0237): same mirrored-layout principle, the
# relative import in src/components/LoginIllustration.tsx resolves unchanged.
COPY libs/dms-showcase/ libs/dms-showcase/
# Accessibility statement and help (P105-S25, ADR 0286): shared parts.
COPY libs/dms-a11y/ libs/dms-a11y/
ARG NEXT_PUBLIC_GATEWAY_BASE_URL=http://localhost:8009
ENV NEXT_PUBLIC_GATEWAY_BASE_URL=$NEXT_PUBLIC_GATEWAY_BASE_URL
# Federation Hub (Phase 40 Session 3) - reached directly, not through the
# gateway above, see lib/config.ts.
ARG NEXT_PUBLIC_FEDERATION_HUB_BASE_URL=http://localhost:8018
ENV NEXT_PUBLIC_FEDERATION_HUB_BASE_URL=$NEXT_PUBLIC_FEDERATION_HUB_BASE_URL
# Fleet Management (P67-S1) - reached directly, same reasoning as
# Federation Hub above, see lib/config.ts.
ARG NEXT_PUBLIC_FLEET_MANAGEMENT_SERVICE_BASE_URL=http://localhost:8031
ENV NEXT_PUBLIC_FLEET_MANAGEMENT_SERVICE_BASE_URL=$NEXT_PUBLIC_FLEET_MANAGEMENT_SERVICE_BASE_URL
RUN npm run build --prefix apps/admin-ui
# Components file (P100-S1, ADR 0271): npm production dependencies plus the
# runtime image's Alpine packages (copied in from it), kept in the image for
# scanners; the npm part alone is also served (it ships to browsers anyway).
COPY scripts/frontend-components.mjs scripts/
COPY --from=runtime /lib/apk/db/installed /tmp/runtime-apk-installed
COPY --from=runtime /etc/os-release /tmp/runtime-os-release
RUN node scripts/frontend-components.mjs admin-ui apps/admin-ui/package-lock.json /repo/components /tmp/runtime-apk-installed /tmp/runtime-os-release

FROM runtime
COPY apps/admin-ui/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /repo/apps/admin-ui/out /usr/share/nginx/html
COPY --from=build /repo/components/components.cdx.json /app/META-INF/components.cdx.json
COPY --from=build /repo/components/components-npm.cdx.json /usr/share/nginx/html/META-INF/components.cdx.json
LABEL org.opencontainers.image.title="admin-ui" \
      dms.components="/app/META-INF/components.cdx.json"
EXPOSE 80
# Internal components port (P100-S3): never published, see nginx.conf.
EXPOSE 8081
