<script setup lang="ts">
import type { NodeId, PipelineView } from '~/composables/usePipeline'

const props = defineProps<{ view: PipelineView; selected: NodeId; stats: any; running: boolean; tokens: number }>()
const emit = defineEmits<{ select: [NodeId] }>()

const s = computed(() => props.view.status)
const c = computed(() => props.view.counts)
const edge = (id: string) => props.running && props.view.activeEdge === id
const pick = (id: NodeId) => emit('select', id)

const memorySubtitle = computed(() => {
  const load = props.view.byNode.memory?.find((e) => e.type === 'memory_load')?.data
  return load ? `Nivel ${load.nivel}${load.jerga?.length ? ` · ${load.jerga.slice(0, 2).join(', ')}` : ''}` : 'Perfil + recuerdos (Supabase)'
})
const liveSubtitle = computed(() => {
  const live = props.view.byNode.live_ingest?.at(-1)?.data
  if (live?.ok) return `+${live.external ?? 0} fuentes + turno · ${live.scope}`
  const session = props.stats?.index?.session
  return session?.documents ? `${session.documents} docs aprendidos en esta conversación` : 'Indexa lo descubierto, solo para esta sesión'
})
const sourceStatus = (id: NodeId, label: string) => (s.value[id] === 'skipped' ? `${label} · no configurada` : label)
</script>

<template>
  <div class="space-y-3">
    <!-- ═══════════════════ SERVICIO: agent/ (orquesta) ═══════════════════ -->
    <div class="rounded-2xl border border-default bg-elevated/20 p-4 space-y-1">
      <div class="flex items-center gap-2 text-xs text-muted mb-2">
        <UIcon name="i-lucide-bot" class="size-4" />
        <span class="font-medium uppercase tracking-wide">Agente · agent/</span>
        <span class="ml-auto">orquesta: memoria, planner, herramientas, result check</span>
      </div>

      <div class="max-w-xs mx-auto">
        <PipelineNode title="Usuario" icon="i-lucide-user-round" :status="s.user" subtitle="Pregunta (multiturno)" :selected="selected === 'user'" @select="pick('user')" />
      </div>
      <PipelineArrow :step="1" label="Task" :active="edge('task')" />

      <!-- Memoria (+ archivo S3) ⇄ Planning Agent -->
      <div class="grid grid-cols-[1fr_auto_1.3fr] items-stretch gap-2">
        <div class="space-y-1.5">
          <PipelineNode title="Memory" icon="i-lucide-brain" :status="s.memory" :subtitle="memorySubtitle" :selected="selected === 'memory'" @select="pick('memory')" />
          <PipelineNode compact title="Archivo S3 interactions/" icon="i-lucide-archive" :status="s.archive" subtitle="JSON por conversación" :selected="selected === 'archive'" @select="pick('archive')" />
        </div>
        <div class="flex items-center text-dimmed">
          <UIcon name="i-lucide-arrow-left-right" class="size-4" :class="edge('learn') && 'text-primary animate-pulse'" />
        </div>
        <PipelineNode
          title="Planning Agent"
          icon="i-lucide-network"
          :status="s.planner"
          :subtitle="c.iterations ? `Iteración ${c.iterations}/${c.maxIterations} · tool use` : 'Decide qué herramienta usar'"
          :badge="c.iterations || null"
          :selected="selected === 'planner'"
          @select="pick('planner')"
        />
      </div>

      <div class="grid grid-cols-2">
        <PipelineArrow :step="2" label="Select tools" :active="edge('select_tools')" />
        <PipelineArrow :step="3" label="Retrieved results" direction="up" :active="edge('retrieved')" />
      </div>

      <!-- Tools & Sources -->
      <div class="rounded-xl border border-default p-3">
        <p class="text-xs font-medium text-muted mb-2">Tools &amp; Sources</p>
        <div class="grid grid-cols-2 lg:grid-cols-4 gap-2">
          <PipelineNode compact title="RAG · search_kb" icon="i-lucide-database" :status="s.rag_search" subtitle="→ rag-service /retrieve" :badge="c.toolCalls.rag_search" :selected="selected === 'rag_search'" @select="pick('rag_search')" />
          <PipelineNode compact title="MCP · OpenAlex" icon="i-lucide-plug" :status="s.mcp_openalex" :subtitle="sourceStatus('mcp_openalex', 'incluye arXiv')" :badge="c.toolCalls.mcp_openalex" :selected="selected === 'mcp_openalex'" @select="pick('mcp_openalex')" />
          <PipelineNode compact title="MCP · NASA ADS" icon="i-lucide-plug-zap" :status="s.mcp_ads" :subtitle="sourceStatus('mcp_ads', 'papers revisados')" :badge="c.toolCalls.mcp_ads" :selected="selected === 'mcp_ads'" @select="pick('mcp_ads')" />
          <PipelineNode compact title="Memory recall" icon="i-lucide-history" :status="s.memory_recall" subtitle="recall_user" :badge="c.toolCalls.memory_recall" :selected="selected === 'memory_recall'" @select="pick('memory_recall')" />
        </div>
      </div>

      <PipelineArrow :step="4" label="Check results" :active="edge('check_results') || edge('retry')" />

      <div class="grid grid-cols-[1.4fr_1fr] items-center gap-3">
        <PipelineNode title="Result Check" icon="i-lucide-list-checks" :status="s.check" subtitle="¿La evidencia responde la pregunta?" :selected="selected === 'check'" @select="pick('check')" />
        <div
          class="rounded-lg border border-dashed px-3 py-2 text-[11px] transition-colors"
          :class="edge('retry') ? 'border-warning text-warning animate-pulse' : c.retries ? 'border-warning/60 text-warning' : 'border-default text-muted'"
        >
          <div class="flex items-center gap-1.5 font-medium"><UIcon name="i-lucide-refresh-ccw" class="size-3.5" /> NO → refine &amp; retry</div>
          <div>Reintentos: {{ c.retries }} · vuelve al planner</div>
        </div>
      </div>
    </div>

    <PipelineArrow :step="5" label="Task + results → rag-service" :active="edge('augment')" />

    <!-- ═══════════════════ SERVICIO: rag_service/ (conocimiento) ═══════════════════ -->
    <div class="rounded-2xl border-2 border-primary/40 bg-primary/5 p-4 space-y-3">
      <div class="flex items-center gap-2 text-xs">
        <UIcon name="i-lucide-library" class="size-4 text-primary" />
        <span class="font-semibold uppercase tracking-wide text-primary">Servicio RAG · rag_service/</span>
        <span class="ml-auto text-muted">dueño del conocimiento · API interna</span>
      </div>

      <PipelineNode
        compact
        title="Indexado offline: S3 docs/ → chunks → embeddings → pgvector"
        icon="i-lucide-layers"
        :status="s.index"
        :subtitle="stats ? `${stats.index.documents} documentos · ${stats.index.chunks} chunks · ${stats.models.embeddings} (${stats.models.dimensions}d)` : 'rag-ingest-worker'"
        :selected="selected === 'index'"
        @select="pick('index')"
      />

      <div class="grid grid-cols-[1fr_auto_1fr_auto_1fr] items-center gap-1.5">
        <PipelineNode compact title="R · Retrieval" icon="i-lucide-search" :status="s.retrieval" :subtitle="`${c.evidence} chunks · global + sesión`" :selected="selected === 'retrieval'" @select="pick('retrieval')" />
        <UIcon name="i-lucide-chevron-right" class="size-4" :class="edge('augment') ? 'text-primary' : 'text-dimmed'" />
        <PipelineNode compact title="A · Augmentation" icon="i-lucide-file-plus-2" :status="s.augmentation" subtitle="reglas + estilo + historial + evidencia" :selected="selected === 'augmentation'" @select="pick('augmentation')" />
        <UIcon name="i-lucide-chevron-right" class="size-4" :class="edge('generate') ? 'text-primary' : 'text-dimmed'" />
        <PipelineNode compact title="G · Generation" icon="i-lucide-sparkles" :status="s.generation" :subtitle="tokens ? `${tokens} fragmentos en streaming` : 'LLM · streaming + citas'" :selected="selected === 'generation'" @select="pick('generation')" />
      </div>

      <PipelineNode
        compact
        title="Ingesta en vivo · alcance de sesión"
        icon="i-lucide-radio"
        :status="s.live_ingest"
        :subtitle="liveSubtitle"
        :selected="selected === 'live_ingest'"
        @select="pick('live_ingest')"
      />
    </div>

    <PipelineArrow :step="6" label="Answer" :active="edge('answer') || edge('generate')" />

    <div class="max-w-xs mx-auto">
      <PipelineNode title="Response" icon="i-lucide-message-square-quote" :status="s.response" subtitle="Respuesta + citas validadas" :selected="selected === 'response'" @select="pick('response')" />
    </div>
  </div>
</template>
