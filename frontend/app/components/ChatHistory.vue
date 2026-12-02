<script setup lang="ts">
const { conversations, conversationId, busy, openConversation, deleteConversation, newConversation, loadConversations } = useAgent()

onMounted(loadConversations)

function relative(iso: string) {
  const diff = (Date.now() - new Date(iso).getTime()) / 1000
  if (diff < 60) return 'ahora'
  if (diff < 3600) return `hace ${Math.floor(diff / 60)} min`
  if (diff < 86400) return `hace ${Math.floor(diff / 3600)} h`
  return new Date(iso).toLocaleDateString()
}
</script>

<template>
  <aside class="w-64 shrink-0 border-r border-default flex flex-col bg-elevated/20">
    <div class="p-3">
      <UButton block icon="i-lucide-plus" variant="soft" :disabled="busy" @click="newConversation">Nueva conversación</UButton>
    </div>
    <p class="px-3 pb-1 text-[11px] uppercase tracking-wide text-muted">Historial</p>
    <nav class="flex-1 overflow-y-auto px-2 pb-3 space-y-0.5">
      <p v-if="!conversations.length" class="px-2 py-3 text-xs text-dimmed">Todavía no hay conversaciones.</p>
      <div
        v-for="c in conversations"
        :key="c.id"
        class="group flex items-center gap-1 rounded-lg px-2 py-1.5 cursor-pointer text-sm transition-colors"
        :class="c.id === conversationId ? 'bg-primary/15 text-highlighted' : 'hover:bg-elevated text-toned'"
        @click="openConversation(c.id)"
      >
        <UIcon name="i-lucide-message-square" class="size-3.5 shrink-0 text-muted" />
        <div class="min-w-0 flex-1">
          <p class="truncate">{{ c.title }}</p>
          <p class="text-[11px] text-dimmed">{{ Math.ceil(c.messages / 2) }} turnos · {{ relative(c.updated_at) }}</p>
        </div>
        <UButton
          icon="i-lucide-trash-2"
          size="xs"
          color="neutral"
          variant="ghost"
          class="opacity-0 group-hover:opacity-100"
          :disabled="busy"
          @click.stop="deleteConversation(c.id)"
        />
      </div>
    </nav>
  </aside>
</template>
