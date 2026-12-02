export interface Citation {
  ref: string
  title: string
  url: string | null
  year: number | null
}

export interface AgentStep {
  type: 'planning' | 'tool_call' | 'tool_result' | 'check'
  label: string
  ok?: boolean
}

export interface ConversationSummary {
  id: string
  title: string
  updated_at: string
  messages: number
}

export interface ChatMessage {
  role: 'user' | 'assistant'
  text: string
  steps: AgentStep[]
  citations: Citation[]
  pending: boolean
  error?: string
  /** Recorrido completo que llevó a esta respuesta (proceso, RAG, MCP, memoria). */
  run?: PipelineRun
}

/** Evento del ciclo de vida tal como lo emite el backend (SSE). */
export interface PipelineEvent {
  type: string
  phase: string | null
  t_ms: number
  data: Record<string, any>
}

/** Ejecución en curso o última ejecución: lo que pinta la pestaña "Arquitectura en vivo". */
export interface PipelineRun {
  question: string
  events: PipelineEvent[]
  running: boolean
  answer: string
  tokens: number
  generationStartedAt: number | null
  generationEndedAt: number | null
  startedAt: number
  error?: string
}

const TOOL_LABELS: Record<string, string> = {
  search_kb: 'Servicio RAG',
  search_openalex: 'OpenAlex',
  search_ads: 'NASA ADS',
  recall_user: 'Tu memoria',
}

/** Cliente SSE del agente (fetch + ReadableStream, porque EventSource no admite POST ni headers). */
export function useAgent() {
  const messages = useState<ChatMessage[]>('messages', () => [])
  const conversationId = useState<string | null>('conversation-id', () => null)
  const pipeline = useState<PipelineRun | null>('pipeline', () => null)
  const busy = useState('agent-busy', () => false)
  const conversations = useState<ConversationSummary[]>('conversations', () => [])
  const { apiBase } = useRuntimeConfig().public
  const { session } = useSession()

  async function ask(question: string) {
    if (busy.value || !question.trim()) return
    busy.value = true
    messages.value.push({ role: 'user', text: question, steps: [], citations: [], pending: false })
    messages.value.push({ role: 'assistant', text: '', steps: [], citations: [], pending: true })
    const msg = messages.value[messages.value.length - 1]!
    pipeline.value = {
      question,
      events: [],
      running: true,
      answer: '',
      tokens: 0,
      generationStartedAt: null,
      generationEndedAt: null,
      startedAt: performance.now(),
    }
    const run = pipeline.value
    msg.run = run

    try {
      const res = await fetch(`${apiBase}/api/chat`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${session.value?.access_token ?? ''}`,
        },
        body: JSON.stringify({ question, conversation_id: conversationId.value }),
      })
      if (!res.ok || !res.body) throw new Error(res.status === 429 ? 'Demasiadas consultas, espera un minuto.' : `Error ${res.status}`)

      const reader = res.body.pipeThrough(new TextDecoderStream()).getReader()
      let buffer = ''
      while (true) {
        const { value, done } = await reader.read()
        if (done) break
        buffer += value
        const frames = buffer.split('\n\n')
        buffer = frames.pop() ?? ''
        for (const frame of frames) handleFrame(frame, msg, run)
      }
    } catch (e) {
      msg.error = e instanceof Error ? e.message : 'Error de red'
      run.error = msg.error
    } finally {
      msg.pending = false
      busy.value = false
      run.running = false
      run.generationEndedAt ??= performance.now()
      loadConversations()
    }
  }

  const authHeaders = () => ({ Authorization: `Bearer ${session.value?.access_token ?? ''}` })

  /** Historial de chats del usuario (más reciente primero). */
  async function loadConversations() {
    if (!session.value) return
    const res = await $fetch<{ items: ConversationSummary[] }>(`${apiBase}/api/conversations`, { headers: authHeaders() }).catch(() => null)
    if (res) conversations.value = res.items
  }

  /** Abre una conversación anterior para seguirla (multiturno: el agente recibe el historial). */
  async function openConversation(id: string) {
    if (busy.value) return
    const res = await $fetch<{
      messages: { role: 'user' | 'assistant'; text: string; citations: Citation[]; report?: { question: string; events: any[] } | null }[]
    }>(
      `${apiBase}/api/conversations/${id}`,
      { headers: authHeaders() },
    )
    conversationId.value = id
    pipeline.value = null
    messages.value = res.messages.map((m) => ({
      role: m.role,
      text: m.text,
      citations: m.citations ?? [],
      steps: [],
      pending: false,
      run: m.report ? runFromReport(m.report, m.text) : undefined,
    }))
  }

  async function deleteConversation(id: string) {
    await $fetch(`${apiBase}/api/conversations/${id}`, { method: 'DELETE', headers: authHeaders() })
    if (conversationId.value === id) newConversation()
    await loadConversations()
  }

  function handleFrame(frame: string, msg: ChatMessage, run: PipelineRun) {
    const event = frame.match(/^event: (.+)$/m)?.[1]
    const raw = frame.match(/^data: (.+)$/m)?.[1]
    if (!event || !raw) return
    const { phase = null, ...data } = JSON.parse(raw)
    const t_ms: number = data.t_ms ?? 0 // se conserva también en data (lo usan los inspectores)

    // Tokens: no se guardan como eventos (serían miles); se acumulan en la ejecución.
    if (event === 'token') {
      msg.text += data.text
      run.answer += data.text
      run.tokens += 1
      run.generationStartedAt ??= performance.now()
      return
    }
    if (event !== 'conversation') run.events.push({ type: event, phase, t_ms, data })

    switch (event) {
      case 'conversation':
        conversationId.value = data.conversation_id
        break
      case 'planning':
        msg.steps.push({ type: 'planning', label: `Planificando (iteración ${data.iteration})` })
        break
      case 'tool_call':
        msg.steps.push({ type: 'tool_call', label: `Consultando ${TOOL_LABELS[data.tool] ?? data.tool}: “${data.args.query ?? ''}”` })
        break
      case 'tool_result':
        msg.steps.push({ type: 'tool_result', label: `+${data.new_evidence} evidencias (total ${data.total_evidence})` })
        break
      case 'check':
        msg.steps.push({
          type: 'check',
          ok: data.sufficient,
          label: data.sufficient ? 'Evidencia suficiente' : `Falta: ${data.missing.join('; ')}`,
        })
        break
      case 'citations':
        msg.citations = data.items
        run.generationEndedAt = performance.now()
        break
      case 'error':
        msg.error = data.message
        run.error = data.message
        break
    }
  }

  function newConversation() {
    messages.value = []
    conversationId.value = null
    pipeline.value = null
  }

  return { messages, busy, pipeline, conversationId, conversations, ask, newConversation, loadConversations, openConversation, deleteConversation }
}

/** Reconstruye el recorrido de una respuesta guardada (informe del turno persistido por el agente). */
function runFromReport(report: { question: string; events: any[] }, answer: string): PipelineRun {
  return {
    question: report.question,
    events: report.events.map((e) => ({ type: e.type, phase: e.phase, t_ms: e.data?.t_ms ?? 0, data: e.data ?? {} })),
    running: false,
    answer,
    tokens: 0,
    generationStartedAt: null,
    generationEndedAt: null,
    startedAt: 0,
  }
}
