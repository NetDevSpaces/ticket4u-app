# syntax=docker/dockerfile:1
# EN: ticket4u web. Vite builds static files; unprivileged nginx serves them on port 8080.
# FR: Web ticket4u. Vite construit les fichiers statiques ; nginx non privilégié les sert sur le port 8080.

FROM --platform=$BUILDPLATFORM node:26.15.1-trixie-slim AS build
WORKDIR /src
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY index.html ./
COPY src ./src
ARG APP_VERSION=dev
ENV VITE_APP_VERSION=${APP_VERSION}
RUN npm run build

FROM ghcr.io/nginx/nginx-unprivileged:1.30.9-alpine
ARG APP_VERSION=dev
# EN: API address (host:port). Compose default; set a full DNS name in Kubernetes.
# FR: Adresse de l'API (hôte:port). Valeur pour Compose ; mettez un nom DNS complet dans Kubernetes.
ENV API_UPSTREAM=api:8000 \
    NGINX_ENTRYPOINT_LOCAL_RESOLVERS=1 \
    APP_VERSION=${APP_VERSION}
COPY nginx/default.conf.template /etc/nginx/templates/default.conf.template
COPY --from=build /src/dist /usr/share/nginx/html
# EN: the base image already runs as UID 101 (nginx). FR: l'image de base tourne déjà avec l'UID 101 (nginx).
USER 101:101
EXPOSE 8080
