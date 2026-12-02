<script setup lang="ts">
import type { PipelineRun } from '~/composables/useAgent'
import { describeEvent, PHASE_COLORS, type NodeId, type PipelineView } from '~/composables/usePipeline'

const props = defineProps<{ node: NodeId; view: PipelineView; run: PipelineRun | null; stats: any }>()

const INFO: Record<NodeId, { title: string; what: string; code: string }> = {
  index: { title: 'RAG · Indexado offline', what: 'rag-ingest-worker: S3 docs/ → extracción → metadatos (LLM) → chunks → embeddings → pgvector. Sincroniza por ETag.', code: 'rag_service · sync_knowledge_base.py · ingest_document.py' },
  user: { title: 'Usuario', what: 'La pregunta entra al agente. La conversación es multiturno: el historial viaja al planner y al RAG.', code: 'agent · entrypoints/api/main.py → AskAgentUseCase' },
  memory: { title: 'Memory (agente)', what: 'Supabase: perfil de estilo + recuerdos (lectura al inicio, escritura al final). Solo aprende como jerga lo que escribiste literalmente.', code: 'agent · learn_from_turn.py · prompts.personalization_block' },
  archive: { title: 'Memoria episódica · S3', what: 'Cada turno completo (pregunta, herramientas, evidencia, respuesta, aprendizaje) se archiva en un JSON por conversación.', code: 'agent · infrastructure/archive/s3_interactions.py' },
  planner: { title: 'Planning Agent', what: 'El LLM decide con tool calling qué fuente consultar. Bucle hasta reunir evidencia suficiente.', code: 'agent · ask_agent.py · PlannerSession.next_step' },
  rag_search: { title: 'RAG · search_kb', what: 'Herramienta del agente que llama al servicio RAG (/retrieve): búsqueda vectorial en la base global + lo aprendido en esta conversación.', code: 'agent · http_rag_client.py → rag_service · retrieve.py' },
  mcp_openalex: { title: 'MCP · OpenAlex', what: 'Servidor MCP independiente: literatura reciente (incluye preprints de arXiv). Lo que trae alimenta el RAG en vivo.', code: 'mcp_server · server.py · search_openalex' },
  mcp_ads: { title: 'MCP · NASA ADS', what: 'Servidor MCP: papers revisados por pares. Sin ADS_API_TOKEN aparece como no configurada (no es un error).', code: 'mcp_server · server.py · search_ads' },
  memory_recall: { title: 'Memory recall', what: 'Herramienta para que el planner recupere recuerdos del usuario.', code: 'agent · agent_tools.py · recall_user' },
  check: { title: 'Result Check', what: '¿La evidencia responde la pregunta y cubre las posturas? Si NO y queda presupuesto: refine & retry (máx. 1 por turno).', code: 'agent · ask_agent.py · _result_check' },
  retrieval: { title: 'RAG · R · Retrieval', what: 'Toda la evidencia recuperada (base global, sesión y fuentes MCP), con su score de similitud.', code: 'rag_service · retrieve.py · match_knowledge_chunks_scoped (SQL)' },
  augmentation: { title: 'RAG · A · Augmentation', what: 'El servicio RAG arma el prompt: reglas de síntesis + estilo del usuario (lo aporta el agente) + historial + evidencia + pregunta.', code: 'rag_service · augment.py (POST /augment)' },
  generation: { title: 'RAG · G · Generation', what: 'El servicio RAG genera en streaming y valida las citas contra la evidencia.', code: 'rag_service · generate.py (POST /generate, SSE)' },
  live_ingest: { title: 'RAG · Ingesta en vivo', what: 'Al cerrar el turno, el RAG indexa las fuentes externas descubiertas y el propio turno con alcance de sesión: los siguientes turnos ya lo recuperan, sin contaminar la base global.', code: 'rag_service · ingest_live.py (POST /ingest/live)' },
  response: { title: 'Response', what: 'Respuesta final + citas validadas (se descartan las inventadas y los turnos de conversación).', code: 'rag_service · generate.validate_citations' },
}

const info = computed(() => INFO[props.node])
const events = computed(() => props.view.byNode[props.node] ?? [])
// Datos del último evento de ese tipo en este nodo (any: la forma depende del tipo de evento).
const last = (type: string): any => [...events.value].reverse().find((e) => e.type === type)?.data
const retrievals = computed(() => events.value.filter((e) => e.type === 'retrieval'))
const tokensPerSec = computed(() => {
  const r = props.run
  if (!r?.generationStartedAt || !r.tokens) return null
  const end = r.generationEndedAt ?? performance.now()
  return (r.tokens / Math.max((end - r.generationStartedAt) / 1000, 0.1)).toFixed(0)
})
const maxBlock = computed(() => Math.max(1, ...(last('augment')?.blocks ?? []).map((b: any) => b.chars)))
const reportOpen = ref(false)
const timeline = computed(() => [...(props.run?.events ?? [])].reverse())
</script>

<template>
  <div class="space-y-4 min-w-0 break-words">
    <UCard :ui="{ body: 'p-4 space-y-3' }">
      <div>
        <h3 class="font-semibold">{{ info.title }}</h3>
        <p class="text-xs text-muted mt-1">{{ info.what }}</p>
        <p class="text-[11px] mt-1 font-mono text-dimmed"><UIcon name="i-lucide-code" class="size-3 align-middle" /> {{ info.code }}</p>
      </div>

      <!-- Índice offline -->
      <template v-if="node === 'index' && stats">
        <div class="grid grid-cols-3 gap-2 text-center">
          <div class="rounded-lg bg-elevated p-2"><p class="text-lg font-semibold">{{ stats.index.documents }}</p><p class="text-[11px] text-muted">documentos</p></div>
          <div class="rounded-lg bg-elevated p-2"><p class="text-lg font-semibold">{{ stats.index.chunks }}</p><p class="text-[11px] text-muted">chunks</p></div>
          <div class="rounded-lg bg-elevated p-2"><p class="text-lg font-semibold">{{ stats.models.dimensions }}</p><p class="text-[11px] text-muted">dimensiones</p></div>
        </div>
        <div class="flex flex-wrap gap-1">
          <UBadge v-for="(n, st) in stats.index.by_stance" :key="st" color="neutral" variant="soft" size="sm">{{ st }}: {{ n }}</UBadge>
        </div>
        <ul class="text-xs space-y-1 max-h-48 overflow-y-auto">
          <li v-for="d in stats.index.items" :key="d.key" class="flex gap-2"><span class="truncate flex-1">{{ d.title || d.key }}</span><span class="text-muted shrink-0">{{ d.chunks }} ch</span></li>
        </ul>
      </template>

      <!-- Memoria -->
      <template v-else-if="node === 'memory'">
        <div v-if="last('memory_load')" class="text-xs space-y-1">
          <p class="font-medium text-amber-400">Lectura</p>
          <p>Nivel: <b>{{ last('memory_load').nivel }}</b> · Tono: {{ last('memory_load').tono || '—' }}</p>
          <p>Jerga: {{ last('memory_load').jerga?.join(', ') || '—' }}</p>
          <p>Recuerdos: {{ last('memory_load').memories?.join(' | ') || '—' }}</p>
        </div>
        <div v-if="last('memory_write')" class="text-xs space-y-1">
          <p class="font-medium text-amber-400">Escritura (lo que aprendió ahora)</p>
          <p>+ Jerga: {{ last('memory_write').new_jerga?.join(', ') || '—' }}</p>
          <p>+ Temas: {{ last('memory_write').new_temas?.join(', ') || '—' }}</p>
          <p>+ Preferencias: {{ last('memory_write').new_preferencias?.join(', ') || '—' }}</p>
          <p>+ Recuerdos: {{ last('memory_write').new_memories?.join(' | ') || '—' }}</p>
        </div>
        <p v-if="last('archive')?.key" class="text-[11px] font-mono text-muted break-all">Archivo: {{ last('archive').key }}</p>
      </template>

      <!-- Ingesta en vivo -->
      <template v-else-if="node === 'live_ingest'">
        <div v-if="last('live_ingest')" class="text-xs space-y-1">
          <p>Alcance: <span class="font-mono">{{ last('live_ingest').scope }}</span></p>
          <p>{{ last('live_ingest').external }} fuentes externas + el turno · {{ last('live_ingest').chunks }} chunks</p>
          <ul class="space-y-0.5">
            <li v-for="i in last('live_ingest').indexed" :key="i.ref" class="text-muted">
              <UIcon :name="i.kind === 'conversation' ? 'i-lucide-message-square' : 'i-lucide-file-text'" class="size-3" /> {{ i.title }} <span class="font-mono">[{{ i.ref }}]</span>
            </li>
          </ul>
        </div>
        <p v-if="stats?.index?.session" class="text-xs text-muted">Esta conversación ya aportó {{ stats.index.session.documents }} documentos ({{ stats.index.session.chunks }} chunks) al RAG.</p>
      </template>

      <!-- Archivo S3 -->
      <template v-else-if="node === 'archive'">
        <p v-if="last('archive')" class="text-xs font-mono break-all">{{ last('archive').key || last('archive').error }}</p>
        <p class="text-xs text-muted">Formato: <span class="font-mono">astro-agent/interaction@1</span> · un JSON por conversación con todos sus turnos.</p>
      </template>

      <!-- Planner -->
      <template v-else-if="node === 'planner'">
        <ol class="text-xs space-y-1">
          <li v-for="(e, i) in events" :key="i" :class="e.type === 'planning' ? 'font-medium mt-2' : 'pl-3 text-muted font-mono'">
            {{ describeEvent(e) }}
          </li>
        </ol>
      </template>

      <!-- Herramientas y Retrieval: resultados con score -->
      <template v-else-if="['rag_search', 'mcp_openalex', 'mcp_ads', 'memory_recall', 'retrieval'].includes(node)">
        <p v-if="!retrievals.length" class="text-xs text-dimmed">Sin llamadas todavía.</p>
        <div class="max-h-[60vh] overflow-y-auto space-y-3 pr-1">
        <div v-for="(r, i) in retrievals" :key="i" class="space-y-1.5">
          <p class="text-xs font-mono text-emerald-400 break-all">{{ r.data.tool }}(“{{ r.data.query }}”) <span v-if="Object.keys(r.data.filters || {}).length" class="text-muted">{{ r.data.filters }}</span></p>
          <p v-if="r.data.status === 'not_configured'" class="text-xs text-dimmed">No configurada: {{ r.data.error }}</p>
          <p v-else-if="r.data.error" class="text-xs text-error break-all">{{ r.data.error }}</p>
          <div v-for="(x, j) in r.data.results" :key="j" class="rounded-md bg-elevated/60 p-2 text-[11px]">
            <div class="flex items-center gap-2">
              <span class="font-medium truncate flex-1 min-w-0">{{ x.title }}</span>
              <span v-if="x.score !== null" class="font-mono text-emerald-400">{{ x.score.toFixed(3) }}</span>
            </div>
            <div v-if="x.score !== null" class="h-1 rounded bg-accented mt-1"><div class="h-1 rounded bg-emerald-400" :style="{ width: `${Math.max(0, x.score) * 100}%` }" /></div>
            <p class="text-muted mt-1">[{{ x.ref }}] · {{ x.stance || '—' }} · {{ x.year || '—' }} · {{ x.origin }}<UBadge v-if="x.scope && x.scope !== 'global'" size="sm" color="info" variant="soft" class="ml-1">sesión</UBadge></p>
            <p class="text-dimmed line-clamp-2 mt-0.5">{{ x.snippet }}</p>
          </div>
        </div>
        </div>
      </template>

      <!-- Result Check -->
      <template v-else-if="node === 'check'">
        <div v-for="(e, i) in events" :key="i" class="rounded-md p-2 text-xs" :class="e.data.sufficient ? 'bg-success/10' : 'bg-warning/10'">
          <p class="font-medium">Iteración {{ e.data.iteration }}: {{ e.data.sufficient ? 'SÍ alcanza' : 'NO alcanza → refine & retry' }} ({{ e.data.evidence }} evidencias)</p>
          <p v-if="e.data.missing?.length" class="mt-1">Falta: {{ e.data.missing.join('; ') }}</p>
          <p v-if="e.data.next_queries?.length" class="mt-1 font-mono text-muted">→ {{ e.data.next_queries.join(' · ') }}</p>
        </div>
      </template>

      <!-- Augmentation -->
      <template v-else-if="node === 'augmentation' && last('augment')">
        <p class="text-xs">~<b>{{ last('augment').approx_tokens }}</b> tokens · {{ last('augment').total_chars }} caracteres</p>
        <div v-for="b in last('augment').blocks" :key="b.name" class="text-[11px]">
          <div class="flex justify-between"><span>{{ b.name }}</span><span class="font-mono text-muted">{{ b.chars }}</span></div>
          <div class="h-1.5 rounded bg-accented"><div class="h-1.5 rounded bg-cyan-400" :style="{ width: `${(b.chars / maxBlock) * 100}%` }" /></div>
        </div>
        <div class="flex flex-wrap gap-1">
          <UBadge v-for="(n, o) in last('augment').by_stance" :key="o" color="neutral" variant="soft" size="sm">{{ o }}: {{ n }}</UBadge>
        </div>
        <details class="text-[11px]">
          <summary class="cursor-pointer text-muted">Ver prompt aumentado (inicio)</summary>
          <pre class="mt-1 whitespace-pre-wrap max-h-64 overflow-y-auto rounded bg-elevated p-2">{{ last('augment').style_preview }}

{{ last('augment').prompt_preview }}</pre>
        </details>
      </template>

      <!-- Generation -->
      <template v-else-if="node === 'generation'">
        <p class="text-xs">Modelo: <b>{{ last('generation_start')?.model || '—' }}</b></p>
        <p class="text-xs">Fragmentos: <b>{{ run?.tokens ?? 0 }}</b><span v-if="tokensPerSec"> · ~{{ tokensPerSec }}/s</span></p>
        <pre class="text-[11px] whitespace-pre-wrap max-h-64 overflow-y-auto rounded bg-elevated p-2">{{ run?.answer || '…' }}</pre>
      </template>

      <!-- Response: informe completo del turno -->
      <template v-else-if="node === 'response'">
        <UButton size="xs" variant="soft" icon="i-lucide-maximize-2" :disabled="!run" @click="reportOpen = true">Ver informe a pantalla completa</UButton>
        <PipelineTurnReport :run="run" />
        <UModal v-model:open="reportOpen" fullscreen title="Informe del turno" description="Respuesta, fuentes del RAG, memoria y proceso">
          <template #body>
            <div class="max-w-4xl mx-auto"><PipelineTurnReport :run="run" /></div>
          </template>
        </UModal>
      </template>

      <!-- User -->
      <template v-else-if="node === 'user'">
        <p class="text-sm">{{ run?.question || 'Haz una pregunta para iniciar el ciclo.' }}</p>
      </template>
    </UCard>

    <!-- Línea de tiempo -->
    <UCard :ui="{ body: 'p-3' }">
      <p class="text-xs font-medium text-muted mb-2">Línea de tiempo · {{ run?.events.length ?? 0 }} eventos</p>
      <ol class="space-y-1 max-h-80 overflow-y-auto text-[11px] font-mono">
        <li v-for="(e, i) in timeline" :key="i" class="flex gap-2">
          <span class="text-dimmed w-12 shrink-0 text-right">{{ (e.t_ms / 1000).toFixed(1) }}s</span>
          <span class="w-20 shrink-0" :class="PHASE_COLORS[e.phase ?? ''] ?? 'text-muted'">{{ e.phase }}</span>
          <span class="text-toned">{{ describeEvent(e) }}</span>
        </li>
      </ol>
    </UCard>
  </div>
</template>
