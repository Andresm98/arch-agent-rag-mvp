// SPA estática: `nuxt generate` → S3 + CloudFront.
export default defineNuxtConfig({
  compatibilityDate: '2026-12-01',
  ssr: false,
  modules: ['@nuxt/ui'],
  css: ['~/assets/css/main.css'],
  // La UI está diseñada en oscuro: se fija para que no dependa del tema del sistema.
  colorMode: { preference: 'dark', fallback: 'dark' },
  app: {
    head: { title: 'Astro Agent · Controversias de astrofísica' },
  },
  runtimeConfig: {
    public: {
      apiBase: '', // mismo origen (Caddy hace proxy de /api). En `npm run dev`: NUXT_PUBLIC_API_BASE=http://localhost:8000
      supabaseUrl: '', // NUXT_PUBLIC_SUPABASE_URL
      supabaseAnonKey: '', // NUXT_PUBLIC_SUPABASE_ANON_KEY
    },
  },
})
