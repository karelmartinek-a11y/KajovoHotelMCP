FROM node:20.18.1-alpine3.20 AS builder

WORKDIR /workspace

RUN npm install -g pnpm@10.34.4

COPY package.json pnpm-workspace.yaml tsconfig.base.json cml-release.json /workspace/
COPY apps/kajovo-hotel-admin/package.json /workspace/apps/kajovo-hotel-admin/package.json
COPY packages/shared/package.json /workspace/packages/shared/package.json
COPY packages/ui/package.json /workspace/packages/ui/package.json

COPY pnpm-lock.yaml /workspace/pnpm-lock.yaml

RUN pnpm install --frozen-lockfile --filter @kajovo/kajovo-hotel-admin... --filter @kajovo/shared --filter @kajovo/ui

COPY apps/kajovo-hotel-admin /workspace/apps/kajovo-hotel-admin
COPY packages/shared /workspace/packages/shared
COPY packages/ui /workspace/packages/ui
COPY apps/kajovo-hotel /workspace/apps/kajovo-hotel

RUN pnpm --filter @kajovo/kajovo-hotel-admin build

FROM nginx:1.27.2-alpine3.20 AS runtime

COPY apps/kajovo-hotel-admin/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=builder /workspace/apps/kajovo-hotel-admin/dist /usr/share/nginx/html

# The legacy origin retains only the local service-worker retirement artifact.
COPY infra/cml-web-retirement/service-worker.js /usr/share/nginx/html/cml-retire-worker.js

# Deployment archives are private; the Nginx worker must still read public assets.
RUN chmod -R a+rX /usr/share/nginx/html

COPY kajovo-governance.json /kajovo-governance.json

EXPOSE 80

CMD ["nginx", "-g", "daemon off;"]
