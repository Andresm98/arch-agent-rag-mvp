<script setup lang="ts">
const supabase = useSupabase()
const route = useRoute()
const { newConversation, busy } = useAgent()
const profileOpen = ref(false)

const tabs = [
  { to: '/', label: 'Chat', icon: 'i-lucide-messages-square' },
  { to: '/arquitectura', label: 'Arquitectura en vivo', icon: 'i-lucide-workflow' },
]
</script>

<template>
  <header class="flex items-center gap-3 px-4 py-2.5 border-b border-default">
    <UIcon name="i-lucide-telescope" class="size-5 text-primary" />
    <span class="font-semibold">Astro Agent</span>
    <UBadge variant="subtle" size="sm">Agentic RAG</UBadge>

    <nav class="flex gap-1 ml-4">
      <UButton
        v-for="t in tabs"
        :key="t.to"
        :to="t.to"
        :icon="t.icon"
        size="sm"
        :variant="route.path === t.to ? 'soft' : 'ghost'"
        :color="route.path === t.to ? 'primary' : 'neutral'"
      >
        {{ t.label }}
        <span v-if="t.to === '/arquitectura' && busy" class="size-2 rounded-full bg-primary animate-pulse" />
      </UButton>
    </nav>

    <div class="ml-auto flex gap-1">
      <UButton icon="i-lucide-plus" variant="ghost" color="neutral" size="sm" :disabled="busy" @click="newConversation">Nueva</UButton>
      <UButton icon="i-lucide-user-round" variant="ghost" color="neutral" size="sm" @click="profileOpen = true">Mi perfil</UButton>
      <UButton icon="i-lucide-log-out" variant="ghost" color="neutral" size="sm" @click="supabase.auth.signOut()" />
    </div>
    <ProfilePanel v-model:open="profileOpen" />
  </header>
</template>
