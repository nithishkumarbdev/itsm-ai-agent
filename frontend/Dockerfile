# syntax=docker/dockerfile:1
#
# Dashboard image. Build context: ./frontend
#   build   - installs dependencies and runs `npm run build` (tsc + vite)
#   runtime - nginx serving only the static files; no Node, no source, no dev dependencies
#
# VITE_API_BASE_URL is the address the BROWSER uses to reach the API (not a Compose service
# name: browsers cannot resolve `backend`). Vite writes it into the public JavaScript bundle,
# so it must never hold a secret.

ARG NODE_VERSION=22
ARG NGINX_VERSION=1.27

FROM node:${NODE_VERSION}-alpine AS build
WORKDIR /app
# package-lock.json is optional only because none is committed yet: with it `npm ci` gives a
# reproducible install, without it `npm install` resolves the ranges in package.json afresh.
COPY package.json package-lock.json* ./
RUN if [ -f package-lock.json ]; then npm ci; else npm install; fi
COPY index.html tsconfig.json vite.config.ts ./
COPY src ./src
ARG VITE_API_BASE_URL=http://localhost:8000
ENV VITE_API_BASE_URL=${VITE_API_BASE_URL}
RUN npm run build


FROM nginxinc/nginx-unprivileged:${NGINX_VERSION}-alpine AS runtime
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
# The unprivileged image runs as a non-root user and listens on 8080.
EXPOSE 8080
