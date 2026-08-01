# Multi-stage build for the React/Vite frontend.
# Build the static assets, then serve them with a minimal static server.
# No nginx: a single `serve -s` container is enough for local deployment.

# ---- build stage ----
FROM node:20-alpine AS build
WORKDIR /app

# Backend runs on host port 8000 (mapped to the container's internal 8080).
# The frontend talks to it cross-origin, so we bake the absolute API base URL
# into the production bundle at build time.
ARG VITE_API_BASE_URL=http://localhost:8000/api
ENV VITE_API_BASE_URL=${VITE_API_BASE_URL}

# Install deps with the lockfile for reproducible builds.
COPY package.json package-lock.json ./
RUN npm ci

# Copy sources and build.
COPY . .
RUN npm run build

# ---- runtime stage ----
FROM node:20-alpine
WORKDIR /app

# `serve` is a tiny zero-config static file server.
RUN npm install -g serve@14

# Copy the built assets from the build stage.
COPY --from=build /app/dist ./dist

EXPOSE 3000

# -s enables SPA fallback to index.html for client-side routing.
CMD ["serve", "-s", "dist", "-l", "3000"]
