FROM node:24.22.3-bookworm-slim
WORKDIR /app
ENV NEXT_TELEMETRY_DISABLED=1
COPY package*.json ./
RUN --mount=type=secret,id=build_ca_bundle \
    if [ -s /run/secrets/build_ca_bundle ]; then \
      export NODE_EXTRA_CA_CERTS=/run/secrets/build_ca_bundle; \
    fi; \
    npm ci --ignore-scripts --no-audit --no-fund
COPY next.config.ts postcss.config.mjs tsconfig.json ./
COPY public ./public
COPY src ./src
RUN npm run build && chown -R node:node .next
RUN chmod a+r next.config.ts tsconfig.json package*.json && chmod -R a+rX public
USER node
CMD ["node_modules/.bin/next", "start", "--hostname", "0.0.0.0"]
