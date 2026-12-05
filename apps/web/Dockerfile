FROM node:22.23.4-alpine3.24 AS builder
ARG MYKHAYA_VERSION=unknown
ARG MYKHAYA_COMMIT_SHA=unknown
ARG MYKHAYA_BUILD_TIME=unknown
ARG MYKHAYA_BUILD_CHANNEL=development
RUN corepack enable && corepack prepare pnpm@10.14.0 --activate
WORKDIR /workspace
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml tsconfig.json .prettierignore ./
COPY packages ./packages
COPY apps/web ./apps/web
ENV MYKHAYA_VERSION=$MYKHAYA_VERSION MYKHAYA_COMMIT_SHA=$MYKHAYA_COMMIT_SHA MYKHAYA_BUILD_TIME=$MYKHAYA_BUILD_TIME MYKHAYA_BUILD_CHANNEL=$MYKHAYA_BUILD_CHANNEL
RUN pnpm install --frozen-lockfile
RUN pnpm --filter @mykhaya/web build

FROM builder AS check
RUN pnpm --filter @mykhaya/web lint && pnpm --filter @mykhaya/web typecheck && pnpm --filter @mykhaya/web test

FROM mcr.microsoft.com/playwright:v1.55.1-noble AS e2e
WORKDIR /workspace
COPY --from=builder --chown=pwuser:pwuser /workspace /workspace
WORKDIR /workspace/apps/web
# pwuser is the non-root account Microsoft's Playwright image ships specifically
# for this — browser sandboxing keeps working under it (unlike an arbitrary
# non-root user, which typically needs --no-sandbox or extra capabilities).
USER pwuser
CMD ["./node_modules/.bin/playwright", "test"]

FROM node:22.23.4-alpine3.24 AS runtime
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 HOSTNAME=0.0.0.0 PORT=3000
ARG MYKHAYA_VERSION=unknown
ARG MYKHAYA_COMMIT_SHA=unknown
ARG MYKHAYA_BUILD_TIME=unknown
ARG MYKHAYA_BUILD_CHANNEL=development
LABEL org.opencontainers.image.title="MyKhaya Web" \
	org.opencontainers.image.description="MyKhaya Next.js web and control centre frontend" \
	org.opencontainers.image.version="$MYKHAYA_VERSION" \
	org.opencontainers.image.revision="$MYKHAYA_COMMIT_SHA" \
	org.opencontainers.image.created="$MYKHAYA_BUILD_TIME" \
	org.opencontainers.image.source="https://github.com"
RUN addgroup -S -g 10001 mykhaya && adduser -S -u 10001 -G mykhaya mykhaya
# The runtime only runs `node server.js`. The base image's bundled npm, npx and
# corepack (package-manager tooling, used in the builder stage only) carried
# every fixable finding in the image scan, so they aren't shipped.
RUN rm -rf /usr/local/lib/node_modules/npm /usr/local/lib/node_modules/corepack \
	/usr/local/bin/npm /usr/local/bin/npx /usr/local/bin/corepack
# Alpine security updates newer than the pinned base image: BusyBox
# CVE-2026-140044 (busybox, busybox-binsh, ssl_client) and OpenSSL
# CVE-2026-107494 / CVE-2026-124709 (libcrypto3, libssl3). Minimum versions,
# not a blanket upgrade: the build fails closed if they are unavailable. Drop
# these once the node base image ships them.
RUN apk add --no-cache \
	'busybox>=1.37.0-r32' 'busybox-binsh>=1.37.0-r32' 'ssl_client>=1.37.0-r32' \
	'libcrypto3>=3.5.10-r0' 'libssl3>=3.5.10-r0'
WORKDIR /app
COPY --from=builder --chown=mykhaya:mykhaya /workspace/apps/web/.next/standalone ./
COPY --from=builder --chown=mykhaya:mykhaya /workspace/apps/web/.next/static ./apps/web/.next/static
# Next.js standalone output does NOT include public/ automatically — without this,
# every file under apps/web/public (notably sw.js, the service worker) 404s in the
# deployed container even though it works under `next dev`, where public/ is served
# directly. This silently broke the service worker/PWA install path in every
# deployment of this image until now.
COPY --from=builder --chown=mykhaya:mykhaya /workspace/apps/web/public ./apps/web/public
ENV MYKHAYA_VERSION=$MYKHAYA_VERSION MYKHAYA_COMMIT_SHA=$MYKHAYA_COMMIT_SHA MYKHAYA_BUILD_TIME=$MYKHAYA_BUILD_TIME MYKHAYA_BUILD_CHANNEL=$MYKHAYA_BUILD_CHANNEL
USER 10001:10001
EXPOSE 3000
HEALTHCHECK --interval=30s --timeout=3s --start-period=15s --retries=3 CMD wget -q -O /dev/null http://127.0.0.1:3000/
CMD ["node","apps/web/server.js"]
