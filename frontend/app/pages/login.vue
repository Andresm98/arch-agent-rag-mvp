<script setup lang="ts">
const supabase = useSupabase()
const { session } = useSession()
const toast = useToast()

const mode = ref<'signin' | 'signup'>('signin')
const email = ref('')
const password = ref('')
const loading = ref(false)

watchEffect(() => {
  if (session.value) navigateTo('/')
})

async function submit() {
  loading.value = true
  const creds = { email: email.value, password: password.value }
  const { error } = mode.value === 'signin'
    ? await supabase.auth.signInWithPassword(creds)
    : await supabase.auth.signUp(creds)
  loading.value = false

  if (error) toast.add({ title: error.message, color: 'error' })
  else if (mode.value === 'signup') toast.add({ title: 'Cuenta creada. Revisa tu correo si se requiere confirmación.', color: 'success' })
}
</script>

<template>
  <div class="min-h-screen grid place-items-center bg-neutral-950 px-4">
    <UCard class="w-full max-w-sm">
      <template #header>
        <div class="flex items-center gap-2">
          <UIcon name="i-lucide-telescope" class="size-6 text-primary" />
          <h1 class="font-semibold text-lg">Astro Agent</h1>
        </div>
        <p class="text-sm text-muted mt-1">Controversias de astrofísica, con evidencia.</p>
      </template>

      <form class="space-y-4" @submit.prevent="submit">
        <UFormField label="Email">
          <UInput v-model="email" type="email" required class="w-full" />
        </UFormField>
        <UFormField label="Contraseña">
          <UInput v-model="password" type="password" required minlength="6" class="w-full" />
        </UFormField>
        <UButton type="submit" block :loading="loading">
          {{ mode === 'signin' ? 'Entrar' : 'Crear cuenta' }}
        </UButton>
      </form>

      <template #footer>
        <UButton variant="link" size="sm" @click="mode = mode === 'signin' ? 'signup' : 'signin'">
          {{ mode === 'signin' ? '¿No tienes cuenta? Regístrate' : '¿Ya tienes cuenta? Entra' }}
        </UButton>
      </template>
    </UCard>
  </div>
</template>
