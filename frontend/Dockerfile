# Servicio web: build estático de Nuxt + Caddy (sirve el SPA y hace proxy de /api a la API).
# Mismo contenedor en local (http://localhost) y en AWS (HTTPS automático con SITE_ADDRESS=<dominio>).

FROM node:22-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --ignore-scripts
COPY . .

# Valores públicos del navegador (se hornean en el build). El API va por el mismo origen (/api).
ARG SUPABASE_PUBLIC_URL
ARG SUPABASE_ANON_KEY
ENV NUXT_PUBLIC_SUPABASE_URL=${SUPABASE_PUBLIC_URL} \
    NUXT_PUBLIC_SUPABASE_ANON_KEY=${SUPABASE_ANON_KEY}
RUN npx nuxt generate

FROM caddy:2-alpine
COPY --from=build /app/.output/public /srv
COPY Caddyfile /etc/caddy/Caddyfile
EXPOSE 80 443
