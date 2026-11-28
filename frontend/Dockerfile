FROM node:22-alpine AS build
WORKDIR /app
# Optional corporate CA certs (see certs/README.md). Empty folder on normal networks = no-op.
COPY --from=certs . /certs/
COPY package.json package-lock.json ./
RUN if ls /certs/*.crt >/dev/null 2>&1; then cat /certs/*.crt > /tmp/extra-ca.pem; export NODE_EXTRA_CA_CERTS=/tmp/extra-ca.pem; fi; \
    npm ci --no-audit --no-fund
COPY . .
RUN npm run build

FROM nginx:1.27-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
