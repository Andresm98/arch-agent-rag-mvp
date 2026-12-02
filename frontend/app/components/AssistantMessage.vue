<script setup lang="ts">
import { marked } from 'marked'
import type { ChatMessage } from '~/composables/useAgent'

const props = defineProps<{ message: ChatMessage }>()
const showSteps = ref(true)

// Escapamos HTML antes de renderizar Markdown: la respuesta puede reflejar contenido externo no confiable.
const html = computed(() => {
  const safe = props.message.text.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
  return marked.parse(safe, { async: false }) as string
})

const stepIcon = (type: string, ok?: boolean) =>
  ({
    planning: 'i-lucide-brain',
    tool_call: 'i-lucide-search',
    tool_result: 'i-lucide-file-text',
    check: ok ? 'i-lucide-circle-check' : 'i-lucide-refresh-cw',
  })[type] ?? 'i-lucide-dot'

// ---- Recorrido de la respuesta (proceso, RAG, MCP, memoria) en popups ----
type Section = 'process' | 'rag' | 'mcp' | 'memory'
const reportOpen = ref(false)
const section = ref<Section | undefined>()
const ev = (m: ChatMessage, type: string) => (m.run?.events ?? []).filter((e) => e.type === type)
const INSIGHTS: { section: Section; label: string; icon: string; count: (m: ChatMessage) => string | number }[] = [
  { section: 'process', label: 'Proceso', icon: 'i-lucide-workflow', count: (m) => `${ev(m, 'tool_call').length} tools` },
  { section: 'rag', label: 'RAG', icon: 'i-lucide-library', count: (m) => ev(m, 'retrieval').filter((e) => e.data.service === 'rag').length },
  { section: 'mcp', label: 'MCP', icon: 'i-lucide-plug', count: (m) => ev(m, 'retrieval').filter((e) => e.data.service === 'mcp').length },
  { section: 'memory', label: 'Memoria', icon: 'i-lucide-brain', count: () => '' },
]
const TITLES: Record<Section, string> = {
  process: 'Proceso del agente',
  rag: 'Lo que aportó el servicio RAG',
  mcp: 'Fuentes externas consultadas (MCP)',
  memory: 'Memoria del agente',
}
const modalTitle = computed(() => (section.value ? TITLES[section.value] : 'Informe completo de la respuesta'))
function openSection(s: Section | undefined) {
  section.value = s
  reportOpen.value = true
}
</script>

<template>
  <div class="space-y-3">
    <div v-if="message.steps.length" class="rounded-lg border border-default bg-elevated/40 p-3">
      <button class="flex items-center gap-2 text-xs text-muted w-full" @click="showSteps = !showSteps">
        <UIcon :name="message.pending ? 'i-lucide-loader-circle' : 'i-lucide-list-checks'" :class="{ 'animate-spin': message.pending }" />
        <span>Razonamiento del agente · {{ message.steps.length }} pasos</span>
        <UIcon :name="showSteps ? 'i-lucide-chevron-up' : 'i-lucide-chevron-down'" class="ml-auto" />
      </button>
      <ol v-if="showSteps" class="mt-2 space-y-1">
        <li v-for="(s, i) in message.steps" :key="i" class="flex items-start gap-2 text-xs">
          <UIcon :name="stepIcon(s.type, s.ok)" class="mt-0.5 shrink-0" :class="s.type === 'check' ? (s.ok ? 'text-success' : 'text-warning') : 'text-muted'" />
          <span :class="s.type === 'check' && !s.ok ? 'text-warning' : 'text-toned'">{{ s.label }}</span>
        </li>
      </ol>
    </div>

    <div v-if="message.text" class="prose-answer text-sm leading-relaxed" v-html="html" />
    <USkeleton v-else-if="message.pending" class="h-4 w-1/2" />

    <UAlert v-if="message.error" color="error" variant="subtle" :title="message.error" icon="i-lucide-triangle-alert" />

    <div v-if="message.citations.length" class="flex flex-wrap gap-2 pt-1">
      <UButton
        v-for="c in message.citations"
        :key="c.ref"
        :to="c.url ?? undefined"
        target="_blank"
        size="xs"
        color="neutral"
        variant="soft"
        icon="i-lucide-book-open"
        :disabled="!c.url"
      >
        {{ c.ref }}<span v-if="c.year" class="text-muted"> · {{ c.year }}</span>
      </UButton>
    </div>

    <!-- Cómo llegó a esta respuesta: cada botón abre su parte del recorrido -->
    <div v-if="message.run && !message.pending" class="flex flex-wrap items-center gap-1 pt-1 border-t border-default/60">
      <span class="text-[11px] text-dimmed mr-1">Cómo llegó a esta respuesta:</span>
      <UButton
        v-for="b in INSIGHTS"
        :key="b.section"
        size="xs"
        variant="ghost"
        color="neutral"
        :icon="b.icon"
        @click="openSection(b.section)"
      >
        {{ b.label }}<span v-if="b.count(message)" class="text-dimmed"> · {{ b.count(message) }}</span>
      </UButton>
      <UButton size="xs" variant="soft" icon="i-lucide-file-text" @click="openSection(undefined)">Informe completo</UButton>
    </div>

    <UModal v-model:open="reportOpen" :title="modalTitle" :description="message.run?.question" :ui="{ content: 'sm:max-w-3xl' }">
      <template #body>
        <PipelineTurnReport :run="message.run" :only="section" />
      </template>
    </UModal>
  </div>
</template>
