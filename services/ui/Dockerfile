FROM node:24.15.0-bookworm-slim@sha256:4e6b70dd6cbfc88c8157ba19aa3d9f9cce6ba4703576d55459e45efcbc9c5f5d AS build
WORKDIR /app
COPY services/ui/package.json services/ui/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY services/ui/ ./
RUN npm run lint && npm test && npm run build

FROM nginx:1.30-alpine@sha256:8eb04fe3b385090e9aa02961f77398ad09b6bf33ab07f6669a5bb7acce22c0d3
# Apply fixes flagged by the hosted Alpine runtime scan.
RUN apk add --no-cache \
    busybox=1.37.0-r32 ssl_client=1.37.0-r32 \
    libcrypto3=3.5.10-r0 libssl3=3.5.10-r0 libxml2=2.13.9-r5
COPY services/ui/nginx.conf /etc/nginx/ideaxis.conf
COPY --from=build /app/dist/ /usr/share/ideaxis/
USER 10001:10001
EXPOSE 8000
ENTRYPOINT ["nginx", "-c", "/etc/nginx/ideaxis.conf", "-g", "daemon off;"]
