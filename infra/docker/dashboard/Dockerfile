# TrustOps AI Next.js Dashboard Image (Server-Side API Consumer)
FROM node:24.21.0-slim

ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1

RUN corepack enable && corepack prepare pnpm@11.28.2 --activate

WORKDIR /app

COPY package.json pnpm-workspace.yaml pnpm-lock.yaml .nvmrc ./
COPY apps/dashboard ./apps/dashboard

RUN pnpm install --frozen-lockfile --filter @trustops/dashboard... \
    && pnpm --filter @trustops/dashboard build \
    && chown -R node:node /app

USER node

EXPOSE 3000

CMD ["pnpm", "--filter", "@trustops/dashboard", "start", "--hostname", "0.0.0.0", "--port", "3000"]
