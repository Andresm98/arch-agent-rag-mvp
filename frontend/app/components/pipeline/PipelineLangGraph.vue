<script setup lang="ts">
import type { PipelineRun } from '~/composables/useAgent'

/**
 * Grafo LangGraph del agente, tal como lo genera LangGraph (`draw_mermaid`) en el backend.
 * Resalta en vivo el nodo en ejecución y los nodos ya recorridos en este turno.
 */
const props = defineProps<{ run: PipelineRun | null; running: boolean }>()

const { apiBase } = useRuntimeConfig().public
const { session } = useSession()
const container = ref<HTMLElement | null>(null)
const mermaidSource = ref<string>('')
const tracing = ref<string>('off')
const error = ref<string | null>(null)

const visited = computed(() => {
  const counts: Record<string, number> = {}
  for (const e of props.run?.events ?? []) {
    const n = e.data?.node
    if (n) counts[n] = (counts[n] ?? 0) + (['start', 'memory_load', 'planning', 'tool_result', 'check', 'augment', 'generation_start', 'live_ingest', 'memory_write', 'archive'].includes(e.type) ? 1 : 0)
  }
  return counts
})
const activeNode = computed(() => (props.running ? props.run?.events.at(-1)?.data?.node ?? null : null))

async function load() {
  if (!session.value) return
  try {
    const res = await $fetch<{ mermaid: string; tracing: string }>(`${apiBase}/api/agent/graph`, {
      headers: { Authorization: `Bearer ${session.value.access_token}` },
    })
    mermaidSource.value = res.mermaid
    tracing.value = res.tracing
    await render()
  } catch (e) {
    error.value = e instanceof Error ? e.message : 'No se pudo cargar el grafo'
  }
}

async function render() {
  if (!container.value || !mermaidSource.value) return
  const mermaid = (await import('mermaid')).default
  mermaid.initialize({
    startOnLoad: false,
    theme: 'dark',
    securityLevel: 'strict',
    flowchart: { curve: 'basis', htmlLabels: true },
    themeVariables: { fontSize: '13px' },
  })
  // Quitamos los estilos claros de LangGraph para que use el tema oscuro.
  const source = mermaidSource.value.replace(/\n\s*classDef[^\n]*/g, '')
  const { svg } = await mermaid.render(`lg-${Date.now()}`, source)
  container.value.innerHTML = svg
  highlight()
}

/** Mermaid nombra los nodos como `flowchart-<nombre>-<n>`. */
function highlight() {
  const root = container.value
  if (!root) return
  root.querySelectorAll<SVGGElement>('g.node').forEach((g) => {
    const name = g.id.replace(/^.*flowchart-/, '').replace(/-\d+$/, '')
    g.classList.toggle('lg-active', name === activeNode.value)
    g.classList.toggle('lg-visited', !!visited.value[name] && name !== activeNode.value)
    const badge = g.querySelector('.lg-count')
    badge?.remove()
    const count = visited.value[name]
    if (count && count > 1) {
      const box = g.getBBox()
      const t = document.createElementNS('http://www.w3.org/2000/svg', 'text')
      t.setAttribute('class', 'lg-count')
      t.setAttribute('x', String(box.x + box.width - 4))
      t.setAttribute('y', String(box.y + 10))
      t.textContent = `×${count}`
      g.appendChild(t)
    }
  })
}

watch([activeNode, visited], highlight, { deep: true })
watch(session, load, { immediate: true })
</script>

<template>
  <div class="rounded-2xl border border-default bg-elevated/20 p-4">
    <div class="flex items-center gap-2 text-xs text-muted mb-3">
      <UIcon name="i-lucide-git-fork" class="size-4" />
      <span class="font-medium uppercase tracking-wide">Grafo LangGraph · agent/</span>
      <span class="ml-auto">StateGraph compilado · generado por LangGraph</span>
    </div>
    <p v-if="error" class="text-xs text-error">{{ error }}</p>
    <div ref="container" class="langgraph flex justify-center overflow-x-auto" />
    <div class="mt-3 flex flex-wrap items-center gap-3 text-[11px] text-muted">
      <span class="flex items-center gap-1"><span class="size-2.5 rounded-sm bg-primary" /> en ejecución</span>
      <span class="flex items-center gap-1"><span class="size-2.5 rounded-sm bg-success/70" /> recorrido en este turno (×N = veces)</span>
      <span class="flex items-center gap-1"><span class="w-4 border-t border-dashed border-muted" /> arista condicional</span>
      <span class="ml-auto">
        Trazas:
        <UBadge size="sm" :color="tracing === 'langsmith' ? 'success' : 'neutral'" variant="soft">{{ tracing === 'langsmith' ? 'LangSmith activo' : 'LangSmith desactivado' }}</UBadge>
      </span>
    </div>
  </div>
</template>

<style scoped>
.langgraph :deep(svg) {
  max-width: 100%;
  height: auto;
}
.langgraph :deep(g.node rect),
.langgraph :deep(g.node polygon),
.langgraph :deep(g.node circle) {
  transition: fill 0.25s, stroke 0.25s;
}
.langgraph :deep(g.lg-visited rect),
.langgraph :deep(g.lg-visited polygon) {
  fill: color-mix(in oklab, var(--ui-success) 22%, transparent) !important;
  stroke: var(--ui-success) !important;
}
.langgraph :deep(g.lg-active rect),
.langgraph :deep(g.lg-active polygon) {
  fill: color-mix(in oklab, var(--ui-primary) 35%, transparent) !important;
  stroke: var(--ui-primary) !important;
  stroke-width: 2.5px !important;
  animation: lg-pulse 1.2s ease-in-out infinite;
}
.langgraph :deep(.lg-count) {
  fill: var(--ui-success);
  font-size: 10px;
  font-weight: 700;
  text-anchor: end;
}
@keyframes lg-pulse {
  50% { stroke-opacity: 0.35; }
}
</style>
