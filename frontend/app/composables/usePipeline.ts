import type { PipelineEvent, PipelineRun } from './useAgent'

/** Nodos del diagrama Agentic RAG (mismos nombres que las fases del backend). */
export type NodeId =
  | 'index'
  | 'user'
  | 'memory'
  | 'planner'
  | 'rag_search'
  | 'mcp_openalex'
  | 'mcp_ads'
  | 'memory_recall'
  | 'check'
  | 'retrieval'
  | 'augmentation'
  | 'generation'
  | 'response'
  | 'live_ingest'
  | 'archive'

/** skipped = la fuente existe pero no está configurada (p. ej. sin token): no es un error. */
export type NodeStatus = 'idle' | 'active' | 'done' | 'error' | 'skipped'

/** Flechas del diagrama (numeradas como en la imagen de referencia). */
export type EdgeId = 'task' | 'select_tools' | 'retrieved' | 'check_results' | 'retry' | 'augment' | 'generate' | 'answer' | 'learn' | 'live'

const SOURCE_NODE: Record<string, NodeId> = {
  rag: 'rag_search',
  mcp_openalex: 'mcp_openalex',
  mcp_ads: 'mcp_ads',
  memory: 'memory_recall',
}

export interface PipelineView {
  status: Record<NodeId, NodeStatus>
  activeEdge: EdgeId | null
  counts: {
    iterations: number
    maxIterations: number
    retries: number
    toolCalls: Partial<Record<NodeId, number>>
    results: Partial<Record<NodeId, number>>
    evidence: number
  }
  byNode: Partial<Record<NodeId, PipelineEvent[]>>
}

const ALL_NODES: NodeId[] = [
  'index', 'user', 'memory', 'planner', 'rag_search', 'mcp_openalex', 'mcp_ads', 'memory_recall',
  'check', 'retrieval', 'augmentation', 'generation', 'response', 'live_ingest', 'archive',
]

/** Recorre los eventos en orden y reconstruye el estado de cada nodo del diagrama. */
export function buildPipelineView(run: PipelineRun | null): PipelineView {
  const status = Object.fromEntries(ALL_NODES.map((n) => [n, 'idle'])) as Record<NodeId, NodeStatus>
  status.index = 'done' // el índice se construye offline (S3 → pgvector)
  const view: PipelineView = {
    status,
    activeEdge: null,
    counts: { iterations: 0, maxIterations: 5, retries: 0, toolCalls: {}, results: {}, evidence: 0 },
    byNode: {},
  }
  if (!run) return view

  const activate = (...ids: NodeId[]) => {
    for (const n of ALL_NODES) if (status[n] === 'active') status[n] = 'done'
    for (const id of ids) status[id] = 'active'
  }
  const attach = (id: NodeId, e: PipelineEvent) => (view.byNode[id] ??= []).push(e)

  for (const e of run.events) {
    const d = e.data
    switch (e.type) {
      case 'start':
        activate('user'); attach('user', e); view.activeEdge = 'task'
        break
      case 'memory_load':
        activate('memory'); attach('memory', e); view.activeEdge = 'task'
        break
      case 'planning':
        activate('planner'); attach('planner', e)
        view.counts.iterations = d.iteration
        view.counts.maxIterations = d.max_iterations ?? 5
        view.activeEdge = view.counts.retries && d.iteration > 1 ? 'retry' : 'task'
        break
      case 'tool_call': {
        const node = SOURCE_NODE[d.source] ?? 'rag_search'
        if (status.planner === 'active') activate(node)
        else status[node] = 'active'
        attach(node, e); attach('planner', e)
        view.counts.toolCalls[node] = (view.counts.toolCalls[node] ?? 0) + 1
        view.activeEdge = 'select_tools'
        break
      }
      case 'retrieval': {
        const node = SOURCE_NODE[d.source] ?? 'rag_search'
        status[node] = d.status === 'not_configured' ? 'skipped' : d.status === 'error' ? 'error' : 'done'
        status.retrieval = 'active'
        attach(node, e); attach('retrieval', e)
        view.counts.results[node] = (view.counts.results[node] ?? 0) + (d.results?.length ?? 0)
        view.activeEdge = 'retrieved'
        break
      }
      case 'tool_result':
        view.counts.evidence = d.total_evidence
        status.retrieval = 'done'
        break
      case 'check':
        activate('check'); attach('check', e)
        view.counts.evidence = d.evidence ?? view.counts.evidence
        if (!d.sufficient && d.retry !== false) view.counts.retries += 1
        view.activeEdge = !d.sufficient && d.retry !== false ? 'retry' : 'check_results'
        break
      case 'augment':
        status.retrieval = 'done'
        activate('augmentation'); attach('augmentation', e); view.activeEdge = 'augment'
        break
      case 'generation_start':
        activate('generation'); attach('generation', e); view.activeEdge = 'generate'
        break
      case 'citations':
        activate('response'); attach('response', e); view.activeEdge = 'answer'
        break
      case 'live_ingest_start':
        activate('live_ingest'); view.activeEdge = 'live'
        break
      case 'live_ingest':
        status.live_ingest = d.ok === false ? 'error' : 'done'; attach('live_ingest', e)
        break
      case 'memory_write_start':
        status.memory = 'active'; view.activeEdge = 'learn'
        break
      case 'archive':
        status.archive = d.ok === false ? 'error' : 'done'; attach('archive', e); attach('memory', e)
        break
      case 'memory_write':
        status.memory = d.ok === false ? 'error' : 'done'; attach('memory', e)
        break
      case 'done':
        for (const n of ALL_NODES) if (status[n] === 'active') status[n] = 'done'
        status.response = 'done'; attach('response', e); view.activeEdge = null
        break
      case 'error':
        for (const n of ALL_NODES) if (status[n] === 'active') status[n] = 'error'
        view.activeEdge = null
        break
    }
  }
  if (!run.running) view.activeEdge = null
  return view
}

export const PHASE_COLORS: Record<string, string> = {
  user: 'text-sky-400',
  memory: 'text-amber-400',
  planner: 'text-violet-400',
  tools: 'text-emerald-400',
  retrieval: 'text-emerald-300',
  check: 'text-orange-400',
  augmentation: 'text-cyan-400',
  generation: 'text-pink-400',
  response: 'text-lime-400',
  live_ingest: 'text-teal-300',
}

/** Texto corto de cada evento para la línea de tiempo. */
export function describeEvent(e: PipelineEvent): string {
  const d = e.data
  switch (e.type) {
    case 'start': return `Pregunta recibida`
    case 'memory_load': return `Memoria cargada · nivel ${d.nivel}${d.jerga?.length ? ` · jerga: ${d.jerga.slice(0, 3).join(', ')}` : ''}`
    case 'planning': return `Planner · iteración ${d.iteration}/${d.max_iterations}`
    case 'tool_call': return `${d.tool}(“${d.args?.query ?? ''}”${d.args?.stance ? `, stance=${d.args.stance}` : ''})`
    case 'retrieval':
      if (d.status === 'not_configured') return `${d.tool}: no configurada`
      return d.error ? `${d.tool}: error` : `${d.tool} → ${d.results?.length ?? 0} resultados${d.fallback_used ? ' (sin filtros)' : ''}`
    case 'tool_result': return `+${d.new_evidence} evidencias (total ${d.total_evidence})`
    case 'check': return d.sufficient ? 'Result Check: SÍ, alcanza' : d.retry ? 'Result Check: NO → refine & retry' : 'Result Check: NO, sin reintentos → responde con la limitación'
    case 'augment': return `Prompt aumentado · ~${d.approx_tokens} tokens · ${d.refs?.length ?? 0} fuentes`
    case 'generation_start': return `Generando con ${d.model}`
    case 'citations': return `${d.items?.length ?? 0} citas validadas`
    case 'live_ingest_start': return 'RAG: indexando lo aprendido en esta conversación…'
    case 'live_ingest': return d.ok === false ? 'Ingesta en vivo: error' : `RAG en vivo · +${d.external ?? 0} fuentes externas + turno → ${d.scope}`
    case 'archive': return d.ok === false ? 'Archivo S3: error' : `Archivado en ${d.key}`
    case 'memory_write_start': return 'Aprendiendo del usuario…'
    case 'memory_write': return d.ok === false ? 'Memoria: error' : `Memoria actualizada${d.new_jerga?.length ? ` · +jerga: ${d.new_jerga.join(', ')}` : ''}`
    case 'done': return `Fin · ${d.iterations} iteraciones · ${d.tool_calls} tool calls`
    case 'error': return `Error: ${d.message}`
    default: return e.type
  }
}
