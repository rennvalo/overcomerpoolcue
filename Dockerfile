# ── Stage 1: Build ──────────────────────────────────────────────────────────
FROM node:24.24.0-alpine AS builder

WORKDIR /app

# Copy dependency manifests first for layer caching
COPY package.json package-lock.json ./

# Reproducible install from the lockfile
RUN npm ci --no-audit --no-fund

# Copy the rest of the source
COPY . .

# Build the production Vite bundle
RUN npm run build

# ── Stage 2: Serve ───────────────────────────────────────────────────────────
FROM nginx:1.31.11-alpine

# Remove default nginx config
RUN rm /etc/nginx/conf.d/default.conf

# Copy our nginx config
COPY nginx.conf /etc/nginx/nginx.conf
COPY nginx-security-headers.conf /etc/nginx/security-headers.conf

# Copy the built SPA from the builder stage
COPY --from=builder /app/dist /usr/share/nginx/html

EXPOSE 8432

CMD ["nginx", "-g", "daemon off;"]
