<script setup lang="ts">
import { marked } from 'marked'
import type { PipelineEvent, PipelineRun } from '~/composables/useAgent'
import { describeEvent, PHASE_COLORS } from '~/composables/usePipeline'

/**
 * Informe de un turno: qué respondió el agente y cómo llegó ahí.
 * `only` muestra una sola sección (lo usan los botones del chat); sin `only`, el informe completo.
 */
export type ReportSection = 'answer' | 'process' | 'rag' | 'mcp' | 'memory'
const props = defineProps<{ run: PipelineRun | null | undefined; only?: ReportSection }>()
const show = (s: ReportSection) => !props.only || props.only === s

const events = computed<PipelineEvent[]>(() => props.run?.events ?? [])
const find = (type: string): any => [...events.value].reverse().find((e) => e.type === type)
const data = (type: string): any => find(type)?.data

const answerHtml = computed(() => {
  const text = props.run?.answer || data('citations')?.answer || ''
  const safe = text.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
  return marked.parse(safe, { async: false }) as string
})
const citations = computed<any[]>(() => data('citations')?.items ?? [])
const citedRefs = computed(() => new Set(citations.value.map((c) => c.ref)))

const ORIGIN: Record<string, { label: string; color: 'primary' | 'info' | 'success' | 'warning' | 'neutral' }> = {
  knowledge_base: { label: 'Base global (S3)', color: 'primary' },
  live: { label: 'Aprendido en esta sesión', color: 'info' },
  conversation: { label: 'Turno anterior', color: 'neutral' },
  openalex: { label: 'OpenAlex (MCP)', color: 'success' },
  ads: { label: 'NASA ADS (MCP)', color: 'warning' },
}
const originOf = (o: string) => ORIGIN[o] ?? { label: o, color: 'neutral' as const }
const MCP_ORIGINS = new Set(['openalex', 'ads'])

/** Evidencia única (por ref): mejor score, fragmentos aportados y si terminó citada. */
const evidence = computed(() => {
  const byRef = new Map<string, any>()
  for (const e of events.value) {
    if (e.type !== 'retrieval') continue
    for (const r of e.data.results ?? []) {
      const cur = byRef.get(r.ref)
      if (cur) {
        cur.chunks += 1
        if ((r.score ?? -1) > (cur.score ?? -1)) cur.score = r.score
      } else byRef.set(r.ref, { ...r, chunks: 1, tool: e.data.tool })
    }
  }
  return [...byRef.values()]
    .map((x) => ({ ...x, cited: citedRefs.value.has(x.ref) }))
    .sort((a, b) => Number(b.cited) - Number(a.cited) || (b.score ?? 0) - (a.score ?? 0))
})
const ragEvidence = computed(() => evidence.value.filter((e) => !MCP_ORIGINS.has(e.origin)))
const mcpEvidence = computed(() => evidence.value.filter((e) => MCP_ORIGINS.has(e.origin)))
const countBy = (xs: any[]) => xs.reduce<Record<string, number>>((acc, x) => ((acc[x.origin] = (acc[x.origin] ?? 0) + 1), acc), {})

const retrievals = computed(() => events.value.filter((e) => e.type === 'retrieval'))
const ragCalls = computed(() => retrievals.value.filter((e) => e.data.service === 'rag'))
const mcpCalls = computed(() => retrievals.value.filter((e) => e.data.service === 'mcp'))
const toolCalls = computed(() => events.value.filter((e) => e.type === 'tool_call'))
const checks = computed(() => events.value.filter((e) => e.type === 'check'))
const timeline = computed(() => events.value.filter((e) => !['tool_result', 'memory_write_start', 'live_ingest_start'].includes(e.type)))
const memoryLoad = computed(() => data('memory_load'))
const learned = computed(() => data('memory_write'))
const live = computed(() => data('live_ingest'))
const archive = computed(() => data('archive'))
const augment = computed(() => data('augment'))
const done = computed(() => data('done'))
const secs = (t?: number) => (typeof t === 'number' ? (t / 1000).toFixed(1) : '—')
const list = (xs?: string[]) => (xs?.length ? xs.join(', ') : '—')
</script>

<template>
  <div v-if="run" class="space-y-6 text-sm">
    <!-- ─────────── Respuesta + fuentes citadas ─────────── -->
    <section v-if="show('answer')">
      <h4 class="report-title"><UIcon name="i-lucide-message-square-quote" class="size-3.5" /> Respuesta del agente</h4>
      <p class="text-xs text-dimmed mb-2">Pregunta: “{{ run.question }}”</p>
      <div v-if="answerHtml" class="prose-answer rounded-lg bg-elevated/50 p-3 leading-relaxed" v-html="answerHtml" />
      <h5 class="report-sub">Fuentes citadas ({{ citations.length }})</h5>
      <ul class="space-y-1.5">
        <li v-for="c in citations" :key="c.ref" class="flex items-start gap-2">
          <UBadge :color="originOf(c.origin).color" variant="soft" size="sm" class="shrink-0">{{ originOf(c.origin).label }}</UBadge>
          <span class="min-w-0">
            <a v-if="c.url" :href="c.url" target="_blank" class="hover:underline">{{ c.title }}</a>
            <span v-else>{{ c.title }}</span>
            <span class="text-dimmed font-mono text-xs"> [{{ c.ref }}]{{ c.year ? ` · ${c.year}` : '' }}</span>
          </span>
        </li>
        <li v-if="!citations.length" class="text-dimmed text-xs">La respuesta no citó fuentes.</li>
      </ul>
    </section>

    <!-- ─────────── Proceso del agente ─────────── -->
    <section v-if="show('process')">
      <h4 class="report-title"><UIcon name="i-lucide-workflow" class="size-3.5" /> Proceso del agente (grafo LangGraph)</h4>
      <div class="grid grid-cols-4 gap-2 text-center text-xs mb-3">
        <div class="rounded bg-elevated p-2"><b>{{ secs(done?.t_ms) }}s</b><p class="text-muted">total</p></div>
        <div class="rounded bg-elevated p-2"><b>{{ done?.iterations ?? '—' }}</b><p class="text-muted">iteraciones</p></div>
        <div class="rounded bg-elevated p-2"><b>{{ toolCalls.length }}</b><p class="text-muted">tool calls</p></div>
        <div class="rounded bg-elevated p-2"><b>{{ done?.retries ?? '—' }}</b><p class="text-muted">reintentos</p></div>
      </div>
      <ul class="text-xs space-y-1 mb-3">
        <li v-for="(c, i) in checks" :key="i" :class="c.data.sufficient ? 'text-success' : 'text-warning'">
          Result Check #{{ i + 1 }}: {{ c.data.sufficient ? 'la evidencia alcanza' : c.data.retry ? 'no alcanza → refine & retry' : 'no alcanza → responde declarando la limitación' }}
          <span v-if="!c.data.sufficient && c.data.missing?.length" class="text-dimmed"> — falta: {{ c.data.missing.join('; ') }}</span>
        </li>
      </ul>
      <h5 class="report-sub">Paso a paso</h5>
      <ol class="text-[11px] font-mono space-y-0.5 max-h-80 overflow-y-auto">
        <li v-for="(e, i) in timeline" :key="i" class="flex gap-2">
          <span class="text-dimmed w-11 shrink-0 text-right">{{ secs(e.data?.t_ms) }}s</span>
          <span class="w-24 shrink-0 truncate" :class="PHASE_COLORS[e.phase ?? ''] ?? 'text-muted'">{{ e.data?.node ?? e.phase }}</span>
          <span class="text-toned break-words min-w-0">{{ describeEvent(e) }}</span>
        </li>
      </ol>
    </section>

    <!-- ─────────── RAG ─────────── -->
    <section v-if="show('rag')">
      <h4 class="report-title"><UIcon name="i-lucide-library" class="size-3.5" /> Servicio RAG (Retrieval · Augmentation · Generation)</h4>
      <div class="flex flex-wrap gap-1 mb-2">
        <UBadge v-for="(n, o) in countBy(ragEvidence)" :key="o" :color="originOf(String(o)).color" variant="subtle" size="sm">{{ originOf(String(o)).label }}: {{ n }}</UBadge>
      </div>
      <p class="text-xs text-muted">
        <b>R</b> · {{ ragCalls.length }} búsquedas (search_kb) en la base global + la sesión ·
        <b>A</b> · prompt de ~{{ augment?.approx_tokens ?? '—' }} tokens con {{ augment?.refs?.length ?? 0 }} fuentes ·
        <b>G</b> · {{ data('generation_start')?.model ?? '—' }} · {{ citations.length }} citas validadas
      </p>
      <h5 class="report-sub">Consultas al RAG</h5>
      <ul class="text-[11px] font-mono space-y-0.5 mb-2">
        <li v-for="(r, i) in ragCalls" :key="i" class="break-words">
          “{{ r.data.query }}” <span class="text-muted">{{ Object.keys(r.data.filters || {}).length ? JSON.stringify(r.data.filters) : '' }}</span>
          → {{ r.data.results?.length ?? 0 }} chunks<span v-if="r.data.fallback_used" class="text-warning"> (sin filtros)</span>
        </li>
      </ul>
      <h5 class="report-sub">Evidencia recuperada ({{ ragEvidence.length }})</h5>
      <div class="space-y-1 max-h-72 overflow-y-auto pr-1">
        <div v-for="e in ragEvidence" :key="e.ref" class="rounded-md px-2 py-1.5 text-xs" :class="e.cited ? 'bg-success/10' : 'bg-elevated/40'">
          <div class="flex items-center gap-2">
            <UIcon :name="e.cited ? 'i-lucide-circle-check' : 'i-lucide-circle-dashed'" class="size-3.5 shrink-0" :class="e.cited ? 'text-success' : 'text-dimmed'" />
            <span class="truncate flex-1 min-w-0">{{ e.title }}</span>
            <span v-if="e.score != null" class="font-mono text-emerald-400 shrink-0">{{ Number(e.score).toFixed(3) }}</span>
          </div>
          <p class="text-dimmed pl-5">[{{ e.ref }}] · {{ originOf(e.origin).label }}{{ e.stance ? ` · ${e.stance}` : '' }}{{ e.year ? ` · ${e.year}` : '' }} · {{ e.chunks }} fragmento{{ e.chunks > 1 ? 's' : '' }}{{ e.cited ? ' · CITADA' : '' }}</p>
        </div>
        <p v-if="!ragEvidence.length" class="text-xs text-dimmed">El RAG no aportó evidencia en este turno.</p>
      </div>
      <h5 class="report-sub">Ingesta en vivo</h5>
      <p class="text-xs">
        <template v-if="live">{{ live.ok === false ? `Error: ${live.error}` : `Indexó ${live.external} fuentes externas + el turno en ${live.scope}: las próximas preguntas de esta conversación ya lo recuperan.` }}</template>
        <span v-else class="text-dimmed">—</span>
      </p>
      <details v-if="augment?.prompt_preview" class="text-[11px] mt-2">
        <summary class="cursor-pointer text-muted">Ver el prompt aumentado (inicio)</summary>
        <pre class="mt-1 whitespace-pre-wrap max-h-64 overflow-y-auto rounded bg-elevated p-2">{{ augment.prompt_preview }}</pre>
      </details>
    </section>

    <!-- ─────────── MCP ─────────── -->
    <section v-if="show('mcp')">
      <h4 class="report-title"><UIcon name="i-lucide-plug" class="size-3.5" /> Fuentes externas por MCP (OpenAlex · NASA ADS)</h4>
      <ul class="text-xs space-y-1.5 mb-2">
        <li v-for="(r, i) in mcpCalls" :key="i" class="rounded-md bg-elevated/40 px-2 py-1.5">
          <div class="flex items-center gap-2">
            <UBadge :color="r.data.status === 'ok' ? 'success' : r.data.status === 'not_configured' ? 'neutral' : 'error'" variant="soft" size="sm">
              {{ r.data.status === 'ok' ? 'ok' : r.data.status === 'not_configured' ? 'no configurada' : 'error' }}
            </UBadge>
            <span class="font-mono">{{ r.data.tool }}</span>
            <span class="text-muted truncate min-w-0">“{{ r.data.query }}”</span>
            <span class="ml-auto shrink-0">{{ r.data.results?.length ?? 0 }} resultados</span>
          </div>
          <p v-if="r.data.error" class="text-dimmed mt-0.5 break-all">{{ r.data.error }}</p>
        </li>
        <li v-if="!mcpCalls.length" class="text-dimmed">El agente no consultó fuentes externas en este turno.</li>
      </ul>
      <h5 class="report-sub">Papers aportados ({{ mcpEvidence.length }})</h5>
      <div class="space-y-1 max-h-72 overflow-y-auto pr-1">
        <div v-for="e in mcpEvidence" :key="e.ref" class="rounded-md px-2 py-1.5 text-xs" :class="e.cited ? 'bg-success/10' : 'bg-elevated/40'">
          <div class="flex items-center gap-2">
            <UIcon :name="e.cited ? 'i-lucide-circle-check' : 'i-lucide-circle-dashed'" class="size-3.5 shrink-0" :class="e.cited ? 'text-success' : 'text-dimmed'" />
            <span class="truncate flex-1 min-w-0">{{ e.title }}</span>
            <UBadge :color="originOf(e.origin).color" variant="soft" size="sm" class="shrink-0">{{ originOf(e.origin).label }}</UBadge>
          </div>
          <p class="text-dimmed pl-5">[{{ e.ref }}]{{ e.year ? ` · ${e.year}` : '' }}{{ e.cited ? ' · CITADO en la respuesta' : '' }}</p>
        </div>
      </div>
    </section>

    <!-- ─────────── Memoria ─────────── -->
    <section v-if="show('memory')">
      <h4 class="report-title"><UIcon name="i-lucide-brain" class="size-3.5" /> Memoria del agente</h4>
      <div class="grid sm:grid-cols-2 gap-2 text-xs">
        <div class="rounded-md bg-elevated/40 p-2 space-y-0.5">
          <p class="font-medium text-amber-400">Lo que usó (Supabase)</p>
          <p>Nivel: {{ memoryLoad?.nivel ?? '—' }}</p>
          <p>Tono: {{ memoryLoad?.tono || '—' }}</p>
          <p>Jerga: {{ list(memoryLoad?.jerga) }}</p>
          <p>Recuerdos: {{ memoryLoad?.memories?.length ? memoryLoad.memories.join(' | ') : '—' }}</p>
          <p>Historial de la conversación: {{ memoryLoad?.history_turns ?? 0 }} mensajes</p>
        </div>
        <div class="rounded-md bg-elevated/40 p-2 space-y-0.5">
          <p class="font-medium text-amber-400">Lo que aprendió en este turno</p>
          <template v-if="learned">
            <p>+ Jerga: {{ list(learned.new_jerga) }}</p>
            <p>+ Temas: {{ list(learned.new_temas) }}</p>
            <p>+ Preferencias: {{ list(learned.new_preferencias) }}</p>
            <p>+ Recuerdos: {{ list(learned.new_memories) }}</p>
          </template>
          <p v-else class="text-dimmed">{{ run.running ? 'Pendiente…' : '—' }}</p>
        </div>
      </div>
      <p v-if="augment?.style_preview" class="text-[11px] text-muted mt-2">El estilo se aplicó a la respuesta a través del prompt del RAG.</p>
      <p v-if="archive" class="text-[11px] mt-2 break-all">
        Memoria episódica (S3): <span class="font-mono">{{ archive.key || archive.error }}</span>
      </p>
    </section>
  </div>
  <p v-else class="text-sm text-dimmed">Esta respuesta no tiene recorrido guardado (es anterior a esta función).</p>
</template>

<style scoped>
.report-title {
  display: flex;
  align-items: center;
  gap: 0.375rem;
  margin-bottom: 0.5rem;
  font-size: 0.75rem;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.04em;
  color: var(--ui-text-muted);
}
.report-sub {
  margin: 0.75rem 0 0.375rem;
  font-size: 0.7rem;
  font-weight: 600;
  color: var(--ui-text-toned);
}
</style>
