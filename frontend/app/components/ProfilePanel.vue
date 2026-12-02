<script setup lang="ts">
interface Profile {
  nivel: string
  tono: string | null
  jerga: string[]
  temas: string[]
  preferencias: string[]
}

const open = defineModel<boolean>('open', { default: false })
const { apiBase } = useRuntimeConfig().public
const { session } = useSession()
const toast = useToast()
const profile = ref<Profile | null>(null)

const headers = () => ({ Authorization: `Bearer ${session.value?.access_token ?? ''}` })

watch(open, async (isOpen) => {
  if (!isOpen) return
  profile.value = await $fetch<Profile>(`${apiBase}/api/me/profile`, { headers: headers() })
})

async function forget() {
  await $fetch(`${apiBase}/api/me/memory`, { method: 'DELETE', headers: headers() })
  profile.value = null
  open.value = false
  toast.add({ title: 'Memoria borrada', color: 'success' })
}
</script>

<template>
  <USlideover v-model:open="open" title="Lo que el agente aprendió de ti" description="Solo afecta el estilo de las respuestas, nunca la evidencia científica.">
    <template #body>
      <div v-if="profile" class="space-y-5 text-sm">
        <div><p class="text-muted text-xs mb-1">Nivel</p><UBadge>{{ profile.nivel }}</UBadge></div>
        <div v-if="profile.tono"><p class="text-muted text-xs mb-1">Tono</p>{{ profile.tono }}</div>
        <div v-for="(items, label) in { 'Tu jerga': profile.jerga, 'Temas': profile.temas, 'Preferencias': profile.preferencias }" :key="label">
          <p class="text-muted text-xs mb-1">{{ label }}</p>
          <div v-if="items.length" class="flex flex-wrap gap-1">
            <UBadge v-for="i in items" :key="i" color="neutral" variant="soft">{{ i }}</UBadge>
          </div>
          <p v-else class="text-dimmed">Aún nada</p>
        </div>
      </div>
      <USkeleton v-else class="h-24" />
    </template>
    <template #footer>
      <UButton color="error" variant="soft" icon="i-lucide-trash-2" @click="forget">Borrar mi memoria</UButton>
    </template>
  </USlideover>
</template>
