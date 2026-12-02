<script setup lang="ts">
import { buildPipelineView, type NodeId } from '~/composables/usePipeline'

const { session, ready } = useSession()
const { pipeline, busy, ask, conversationId } = useAgent()
const { apiBase } = useRuntimeConfig().public

const input = ref('')
const selected = ref<NodeId>('index')
const stats = ref<any>(null)
const followLive = ref(true)
const tab = ref<'services' | 'graph'>('services')

const view = computed(() => buildPipelineView(pipeline.value))

const suggestions = [
  '¿La tensión de Hubble sigue vigente después de JWST?',
  'Compara Planck, SH0ES y CCHP en tres líneas',
  '¿Y cuál de esas mediciones es más confiable?',
]

watchEffect(() => {
  if (ready.value && !session.value) navigateTo('/login')
})

async function loadStats() {
  if (!session.value) return
  stats.value = await $fetch(`${apiBase}/api/rag/stats`, {
    headers: { Authorization: `Bearer ${session.value.access_token}` },
    query: conversationId.value ? { conversation_id: conversationId.value } : undefined,
  }).catch(() => null)
}
watch([session, conversationId], loadStats, { immediate: true })

// Modo "seguir en vivo": el inspector salta al nodo activo.
const PHASE_NODE: Record<string, NodeId> = {
  start: 'user', memory_load: 'memory', planning: 'planner', retrieval: 'retrieval', check: 'check',
  augment: 'augmentation', generation_start: 'generation', citations: 'response',
  live_ingest_start: 'live_ingest', memory_write: 'memory', archive: 'archive', done: 'response',
}
watch(
  () => pipeline.value?.events.length,
  () => {
    const lastEvent = pipeline.value?.events.at(-1)
    if (followLive.value && lastEvent && PHASE_NODE[lastEvent.type]) selected.value = PHASE_NODE[lastEvent.type]!
    if (lastEvent?.type === 'done') loadStats()
  },
)

function send(text = input.value) {
  if (!text.trim() || busy.value) return
  input.value = ''
  followLive.value = true
  ask(text)
}

function select(id: NodeId) {
  selected.value = id
  followLive.value = false
}
</script>

<template>
  <div class="min-h-screen flex flex-col bg-neutral-950">
    <AppHeader />

    <div class="border-b border-default px-4 py-3">
      <form class="max-w-6xl mx-auto flex gap-2 items-center" @submit.prevent="send()">
        <UInput v-model="input" placeholder="Pregunta y mira el ciclo Agentic RAG en vivo…" class="flex-1" :disabled="busy" icon="i-lucide-message-circle-question" />
        <UButton type="submit" icon="i-lucide-play" :loading="busy" :disabled="!input.trim()">Ejecutar</UButton>
        <UButton v-for="s in suggestions" :key="s" size="sm" variant="ghost" color="neutral" class="hidden xl:inline-flex" :disabled="busy" @click="send(s)">{{ s }}</UButton>
      </form>
    </div>

    <main class="flex-1 max-w-6xl w-full mx-auto px-4 py-5 grid lg:grid-cols-[minmax(0,1.35fr)_minmax(0,1fr)] gap-5">
      <section class="min-w-0">
        <div class="flex items-center gap-2 mb-3 text-xs text-muted">
          <span v-if="pipeline" class="truncate">“{{ pipeline.question }}”</span>
          <span v-else>Sin ejecuciones todavía: haz una pregunta (aquí o en el Chat).</span>
          <UBadge v-if="busy" size="sm" variant="soft" class="ml-auto">
            <span class="size-1.5 rounded-full bg-primary animate-pulse mr-1" /> en vivo
          </UBadge>
          <UBadge v-else-if="pipeline?.error" size="sm" color="error" variant="soft" class="ml-auto">error</UBadge>
          <UBadge v-else-if="pipeline" size="sm" color="success" variant="soft" class="ml-auto">completado</UBadge>
        </div>
        <div class="flex gap-1 mb-3">
          <UButton size="xs" :variant="tab === 'services' ? 'soft' : 'ghost'" :color="tab === 'services' ? 'primary' : 'neutral'" icon="i-lucide-boxes" @click="tab = 'services'">Servicios y ciclo RAG</UButton>
          <UButton size="xs" :variant="tab === 'graph' ? 'soft' : 'ghost'" :color="tab === 'graph' ? 'primary' : 'neutral'" icon="i-lucide-git-fork" @click="tab = 'graph'">Grafo LangGraph</UButton>
        </div>
        <PipelineDiagram v-show="tab === 'services'" :view="view" :selected="selected" :stats="stats" :running="busy" :tokens="pipeline?.tokens ?? 0" @select="select" />
        <PipelineLangGraph v-if="tab === 'graph'" :run="pipeline" :running="busy" />
      </section>

      <aside class="lg:sticky lg:top-4 self-start min-w-0">
        <div class="flex items-center justify-between mb-2">
          <p class="text-xs text-muted">Haz clic en un nodo para inspeccionarlo</p>
          <USwitch v-model="followLive" size="xs" label="Seguir en vivo" />
        </div>
        <PipelineInspector :node="selected" :view="view" :run="pipeline" :stats="stats" />
      </aside>
    </main>
  </div>
</template>
