FROM node:24.22.3-bookworm-slim
WORKDIR /app
COPY package*.json ./
RUN npm ci --ignore-scripts
COPY . .
RUN npm run build && chown -R node:node .next
USER node
CMD ["node_modules/.bin/next", "start", "--hostname", "0.0.0.0"]
