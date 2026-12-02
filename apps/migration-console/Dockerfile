# syntax=docker/dockerfile:1
# Zweistufig: Node nur zur Build-Zeit (Next.js als Build-Tooling, Konzept 8),
# das Laufzeit-Image enthält keinen Node-Prozess - reiner statischer Export,
# ausgeliefert über nginx. Das Repo-Layout (apps/migration-console/,
# libs/dms-ui/) wird im Build-Stage 1:1 gespiegelt (Phase 49 Session 1,
# ADR 0168) - der relative `@import` in globals.css zur geteilten
# libs/dms-ui/tokens.css funktioniert damit identisch zu einem lokalen
# `npm run build`, ohne Sonderfall-Pfade.
# The runtime base, one stage for both uses (P103-S4, ADR 0282): nginx stable on
# Alpine 3.24 with the security updates published since the image was built.
# The components file reads its Alpine packages from here, so it describes
# exactly what ships (it used to read a separate, older nginx image).
FROM nginx:1.30-alpine AS runtime
RUN apk upgrade --no-cache

FROM node:22-alpine AS build
WORKDIR /repo
COPY apps/migration-console/package.json apps/migration-console/package-lock.json* apps/migration-console/
RUN npm install --prefix apps/migration-console
COPY apps/migration-console/ apps/migration-console/
COPY libs/dms-ui/ libs/dms-ui/
# Login illustration (P83-S3, ADR 0237): same mirrored-layout principle, the
# relative import in src/components/LoginIllustration.tsx resolves unchanged.
COPY libs/dms-showcase/ libs/dms-showcase/
# Accessibility statement and help (P105-S25, ADR 0286): shared parts.
COPY libs/dms-a11y/ libs/dms-a11y/
# Gateway-Adresse zur Build-Zeit fest einbrennen (kein Server, der es später
# nachladen könnte) - überschreibbar über einen Build-Arg.
ARG NEXT_PUBLIC_GATEWAY_BASE_URL=http://localhost:8009
ENV NEXT_PUBLIC_GATEWAY_BASE_URL=$NEXT_PUBLIC_GATEWAY_BASE_URL
RUN npm run build --prefix apps/migration-console
# Components file (P100-S1, ADR 0271): npm production dependencies plus the
# runtime image's Alpine packages (copied in from it), kept in the image for
# scanners; the npm part alone is also served (it ships to browsers anyway).
COPY scripts/frontend-components.mjs scripts/
COPY --from=runtime /lib/apk/db/installed /tmp/runtime-apk-installed
COPY --from=runtime /etc/os-release /tmp/runtime-os-release
RUN node scripts/frontend-components.mjs migration-console apps/migration-console/package-lock.json /repo/components /tmp/runtime-apk-installed /tmp/runtime-os-release

FROM runtime
COPY apps/migration-console/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /repo/apps/migration-console/out /usr/share/nginx/html
COPY --from=build /repo/components/components.cdx.json /app/META-INF/components.cdx.json
COPY --from=build /repo/components/components-npm.cdx.json /usr/share/nginx/html/META-INF/components.cdx.json
LABEL org.opencontainers.image.title="migration-console" \
      dms.components="/app/META-INF/components.cdx.json"
EXPOSE 80
# Internal components port (P100-S3): never published, see nginx.conf.
EXPOSE 8081
