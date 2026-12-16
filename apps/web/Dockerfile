# syntax=docker/dockerfile:1.7
# The investigator app: Vite build served by nginx, which also proxies /api to the API service
# (same origin, as CloudFront will in M8). Build context: apps/web.
FROM node:26-alpine AS build
WORKDIR /web
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .
RUN npm run build

FROM nginx:1.29-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /web/dist /usr/share/nginx/html
EXPOSE 80
