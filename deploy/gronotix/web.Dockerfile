FROM node:24-bookworm-slim AS build
WORKDIR /app
COPY apps/web/package.json apps/web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY apps/web/ ./
ENV NEXT_TELEMETRY_DISABLED=1 WF_DOCKER_BUILD=1 WF_API_ORIGIN=http://backend:18001 NEXT_PUBLIC_API_BASE_URL=/backend NEXT_PUBLIC_API_URL=/backend
RUN npm run build && rm -rf .next/cache

FROM node:24-bookworm-slim
WORKDIR /app
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 WF_API_ORIGIN=http://backend:18001
COPY --from=build --chown=node:node /app /app
USER node
CMD ["node_modules/.bin/next","start","-H","0.0.0.0","-p","3001"]
