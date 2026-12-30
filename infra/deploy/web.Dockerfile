# The web app, built and served by Caddy, which also gets the HTTPS certificate
# and passes /api on to the API. Build context is the repository root.

# The API types are generated from the API itself, so they cannot be stale.
FROM zds-api AS schema
RUN python -c "import json; from zds.main import app; print(json.dumps(app.openapi()))" > /tmp/openapi.json

FROM node:22-alpine AS build
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
COPY --from=schema /tmp/openapi.json /tmp/openapi.json
RUN npx openapi-typescript /tmp/openapi.json -o src/api/generated/schema.d.ts \
 && npm run build \
 && find dist -name '*.map' -delete

FROM caddy:2-alpine
COPY infra/deploy/Caddyfile /etc/caddy/Caddyfile
COPY --from=build /web/dist /srv
