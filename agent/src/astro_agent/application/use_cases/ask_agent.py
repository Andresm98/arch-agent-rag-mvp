"""Caso de uso principal: un turno de conversación Agentic RAG, orquestado con un grafo LangGraph.

El AGENTE orquesta (memoria, planner, herramientas, result check) y el SERVICIO RAG ejecuta R · A · G.
Cada paso es un NODO del grafo (visible en LangSmith y en GET /api/agent/graph):

    start → memory_load → planner ──tool_calls──► tools ──┐
                             ▲  └──listo──► result_check   │
                             └────────── refine & retry ◄──┘ (máx. max_retries)
                                         │ suficiente / sin presupuesto
                                         ▼
          rag_augment → rag_generate → rag_live_ingest → memory_write → memory_archive → END

Los nodos solo llaman puertos (hexagonal): LangGraph es el motor de orquestación, no la lógica.
Cada nodo emite AgentEvent por el stream "custom" de LangGraph (front: "Arquitectura en vivo").
"""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field

from astro_agent.application.ports import (
    Augmented,
    ConversationRepository,
    EmbeddingsPort,
    InteractionArchivePort,
    LLMPort,
    PlannerSession,
    PlannerStep,
    RagPort,
    ScientificSearchPort,
    Tracer,
    UserMemoryRepository,
)
from astro_agent.application.prompts import PLANNER_SYSTEM, RESULT_CHECK_SYSTEM, personalization_block
from astro_agent.application.use_cases.agent_tools import TOOL_SOURCES, ToolExecutor, build_tool_specs
from astro_agent.domain.models import AgentEvent, ChatTurn, Evidence, Phase, ResultCheck

log = logging.getLogger("agent")

Learner = Callable[[str, str, str], Awaitable[dict[str, Any]]]


class _ResultCheckSchema(BaseModel):
    sufficient: bool
    missing: list[str] = Field(default_factory=list)
    next_queries: list[str] = Field(default_factory=list)


@dataclass(frozen=True)
class AskAgentCommand:
    user_id: str
    conversation_id: str
    question: str
    channel: str = "web"  # canal de entrada (web, teams…): solo metadata de trazas, no cambia el turno


class TurnInput(TypedDict, total=False):
    """Entrada del grafo. En LangGraph Studio basta con `question`; usuario y conversación son opcionales."""

    question: str
    user_id: str
    conversation_id: str


class TurnState(TypedDict, total=False):
    """Estado del grafo (lo que fluye entre nodos y se ve en LangSmith)."""

    question: str
    user_id: str
    conversation_id: str
    turn: int
    history: list[ChatTurn]
    style: str
    iterations: int
    retries: int
    route: str  # decisión del último nodo de control: tools | check | retry | answer | stop
    check: dict[str, Any]
    answer: str
    citations: list[dict[str, Any]]
    live: dict[str, Any]
    learned: dict[str, Any]


@dataclass
class _Runtime:
    """Objetos de la ejecución que no son estado serializable (sesión del planner, herramientas, reloj)."""

    started: float = field(default_factory=time.perf_counter)
    started_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())
    run_id: str = field(default_factory=lambda: str(uuid.uuid4()))  # id del run raíz en LangSmith (feedback)
    session: PlannerSession | None = None
    tools: ToolExecutor | None = None
    step: PlannerStep | None = None
    augmented: Augmented | None = None
    tool_log: list[dict[str, Any]] = field(default_factory=list)
    answer_message_id: int | None = None

    def ms(self) -> int:
        return int((time.perf_counter() - self.started) * 1000)


def _rt(config: RunnableConfig) -> _Runtime:
    return config["configurable"]["runtime"]


class AskAgentUseCase:
    def __init__(
        self,
        llm: LLMPort,
        embeddings: EmbeddingsPort,
        rag: RagPort,
        memory: UserMemoryRepository,
        conversations: ConversationRepository,
        science: ScientificSearchPort,
        archive: InteractionArchivePort,
        tracer: Tracer,
        learner: Learner,
        max_iterations: int = 5,
        max_retries: int = 1,
        history_turns: int = 8,
        default_user_id: str | None = None,
    ) -> None:
        self._llm = llm
        self._embeddings = embeddings
        self._rag = rag
        self._memory = memory
        self._conversations = conversations
        self._science = science
        self._archive = archive
        self._tracer = tracer
        self._learner = learner
        self._max_iterations = max_iterations
        self._max_retries = max_retries  # tope de refine & retry por turno (latencia acotada)
        self._history_turns = history_turns
        self._default_user_id = default_user_id  # usuario para ejecuciones sin usuario (LangGraph Studio)
        self._graph = self._build_graph()

    # ─────────────────────────────── grafo ───────────────────────────────

    def _build_graph(self):
        g = StateGraph(TurnState, input_schema=TurnInput)
        g.add_node("start", self._n_start)
        g.add_node("memory_load", self._n_memory_load)
        g.add_node("planner", self._n_planner)
        g.add_node("tools", self._n_tools)
        g.add_node("result_check", self._n_result_check)
        g.add_node("rag_augment", self._n_rag_augment)
        g.add_node("rag_generate", self._n_rag_generate)
        g.add_node("rag_live_ingest", self._n_rag_live_ingest)
        g.add_node("memory_write", self._n_memory_write)
        g.add_node("memory_archive", self._n_memory_archive)

        g.add_edge(START, "start")
        g.add_edge("start", "memory_load")
        g.add_edge("memory_load", "planner")
        g.add_conditional_edges(
            "planner", lambda s: s["route"], {"tools": "tools", "check": "result_check", "stop": END}
        )
        g.add_conditional_edges("tools", lambda s: s["route"], {"retry": "planner", "answer": "rag_augment"})
        g.add_conditional_edges("result_check", lambda s: s["route"], {"retry": "planner", "answer": "rag_augment"})
        g.add_edge("rag_augment", "rag_generate")
        g.add_edge("rag_generate", "rag_live_ingest")
        g.add_edge("rag_live_ingest", "memory_write")
        g.add_edge("memory_write", "memory_archive")
        g.add_edge("memory_archive", END)
        return g.compile()

    def graph_for_run(self):
        """Grafo listo para ejecutarse fuera de la API (LangGraph Studio): con su runtime propio."""
        return self._graph.with_config(configurable={"runtime": _Runtime()})

    def graph_mermaid(self) -> str:
        """Diagrama del grafo generado por LangGraph (lo muestra el front)."""
        return self._graph.get_graph().draw_mermaid()

    async def execute(self, cmd: AskAgentCommand) -> AsyncIterator[AgentEvent]:
        runtime = _Runtime()
        initial: TurnState = {
            "question": cmd.question,
            "user_id": cmd.user_id,
            "conversation_id": cmd.conversation_id,
            "iterations": 0,
            "retries": 0,
        }
        config: RunnableConfig = {
            "configurable": {"runtime": runtime},
            "run_name": "agent.turn",
            "metadata": {"conversation_id": cmd.conversation_id, "channel": cmd.channel},
            "recursion_limit": 4 * self._max_iterations + 20,
        }
        async with self._tracer.span(
            "agent.turn",
            "chain",
            {"question": cmd.question},
            run_id=runtime.run_id,
            metadata={"conversation_id": cmd.conversation_id, "channel": cmd.channel},
        ) as span:
            answer = ""
            report: list[dict[str, Any]] = []  # informe del turno: todo el ciclo salvo los tokens
            async for event in self._graph.astream(initial, config, stream_mode="custom"):
                if event.type == "citations":
                    answer = event.data.get("answer", "")
                if event.type != "token":
                    report.append(
                        {"type": event.type, "phase": event.phase.value if event.phase else None, "data": event.data}
                    )
                yield event
            span.end({"answer": answer})
        if runtime.answer_message_id is not None:
            try:
                await self._conversations.save_report(
                    runtime.answer_message_id, {"question": cmd.question, "events": report}
                )
            except Exception:
                log.exception("no se pudo guardar el informe del turno")

    # ─────────────────────────────── emisión ───────────────────────────────

    @staticmethod
    def _emit(config: RunnableConfig, node: str, type_: str, phase: Phase, **data: Any) -> None:
        if type_ != "token":
            log.info("[rag:%s] %s/%s %s", phase.value, node, type_, {k: v for k, v in data.items() if k != "answer"})
            data = {**data, "t_ms": _rt(config).ms(), "node": node}
        get_stream_writer()(AgentEvent(type_, data, phase))

    # ─────────────────────────────── nodos ───────────────────────────────

    async def _n_start(self, s: TurnState, config: RunnableConfig) -> TurnState:
        """USER: conversación multiturno (historial + número de turno)."""
        user_id = s.get("user_id") or self._default_user_id
        if not user_id:
            raise ValueError("Falta user_id (o STUDIO_USER_ID para ejecuciones desde LangGraph Studio)")
        conversation_id = s.get("conversation_id") or str(uuid.uuid4())
        await self._conversations.ensure(conversation_id, user_id, title=s["question"][:80])
        history = await self._conversations.recent_turns(conversation_id, self._history_turns)
        turn = await self._conversations.count_turns(conversation_id) + 1
        await self._conversations.append(conversation_id, "user", {"text": s["question"]})
        self._emit(config, "start", "start", Phase.USER, question=s["question"], turn=turn, history_turns=len(history))
        return {
            "user_id": user_id,
            "conversation_id": conversation_id,
            "history": history,
            "turn": turn,
            "iterations": s.get("iterations", 0),
            "retries": s.get("retries", 0),
        }

    async def _n_memory_load(self, s: TurnState, config: RunnableConfig) -> TurnState:
        """MEMORY (lectura): estilo del usuario + recuerdos relevantes."""
        profile = await self._memory.get_profile(s["user_id"])
        [q_vec] = await self._embeddings.embed([s["question"]], kind="query")
        memories = await self._memory.search_memories(s["user_id"], q_vec, 3)
        self._emit(
            config,
            "memory_load",
            "memory_load",
            Phase.MEMORY,
            nivel=profile.nivel,
            tono=profile.tono,
            jerga=profile.jerga,
            memories=memories,
            history_turns=len(s["history"]),
        )
        rt = _rt(config)
        rt.tools = ToolExecutor(
            s["user_id"], s["conversation_id"], self._rag, self._embeddings, self._memory, self._science
        )
        specs = build_tool_specs(await self._rag.list_stances())
        rt.session = self._llm.start_planning(PLANNER_SYSTEM, s["history"], s["question"], specs)
        return {"style": personalization_block(profile, memories)}

    async def _n_planner(self, s: TurnState, config: RunnableConfig) -> TurnState:
        """PLANNER: el LLM decide la siguiente herramienta (o que ya terminó)."""
        rt = _rt(config)
        iteration = s["iterations"] + 1
        self._emit(
            config, "planner", "planning", Phase.PLANNER, iteration=iteration, max_iterations=self._max_iterations
        )
        rt.step = await rt.session.next_step()  # type: ignore[union-attr]
        if rt.step.refused:
            self._emit(config, "planner", "error", Phase.PLANNER, message="El modelo rechazó la solicitud.")
            return {"iterations": iteration, "route": "stop"}
        return {"iterations": iteration, "route": "check" if rt.step.done else "tools"}

    async def _n_tools(self, s: TurnState, config: RunnableConfig) -> TurnState:
        """TOOLS & SOURCES: RAG (search_kb), MCP (OpenAlex, ADS), memoria. Emite el Retrieval de cada una."""
        rt = _rt(config)
        tools, step = rt.tools, rt.step
        assert tools and step and rt.session
        for c in step.tool_calls:
            self._emit(
                config, "tools", "tool_call", Phase.TOOLS,
                id=c.id, tool=c.name, source=TOOL_SOURCES.get(c.name, "other"), args=c.arguments,
            )  # fmt: skip
        before = len(tools.evidence)
        outcomes = await tools.run_all(step.tool_calls)
        rt.session.add_tool_outcomes(outcomes)

        for c in step.tool_calls:
            trace = tools.trace.get(c.id)
            if trace is None:
                continue
            rt.tool_log.append(
                {"tool": c.name, "args": c.arguments, "status": trace.status, "results": len(trace.found)}
            )
            self._emit(
                config,
                "tools",
                "retrieval",
                Phase.RETRIEVAL,
                id=c.id,
                tool=c.name,
                source=TOOL_SOURCES.get(c.name, "other"),
                service="rag" if c.name == "search_kb" else "mcp",
                query=c.arguments.get("query", ""),
                filters={k: v for k, v in c.arguments.items() if k != "query"},
                results=[_evidence_view(e) for e in trace.found],
                status=trace.status,
                error=trace.error,
                fallback_used=trace.fallback_used,
            )
        self._emit(
            config, "tools", "tool_result", Phase.TOOLS,
            new_evidence=len(tools.evidence) - before, total_evidence=len(tools.evidence),
        )  # fmt: skip
        exhausted = s["iterations"] >= self._max_iterations
        return {"route": "answer" if exhausted else "retry"}

    async def _n_result_check(self, s: TurnState, config: RunnableConfig) -> TurnState:
        """RESULT CHECK: ¿alcanza? Si no y queda presupuesto → refine & retry (vuelve al planner)."""
        rt = _rt(config)
        evidence = list(rt.tools.evidence.values())  # type: ignore[union-attr]
        check = await self._result_check(s["question"], evidence)
        budget_left = s["retries"] < self._max_retries and s["iterations"] < self._max_iterations
        retry = not check.sufficient and budget_left
        self._emit(
            config,
            "result_check",
            "check",
            Phase.CHECK,
            iteration=s["iterations"],
            sufficient=check.sufficient,
            missing=check.missing,
            next_queries=check.next_queries,
            evidence=len(evidence),
            retry=retry,
        )
        if retry:
            rt.session.add_feedback(  # type: ignore[union-attr]
                "Result check: la evidencia NO alcanza. Falta: "
                + "; ".join(check.missing)
                + ". Busca con: "
                + "; ".join(check.next_queries)
            )
            return {"check": check.__dict__, "retries": s["retries"] + 1, "route": "retry"}
        return {"check": check.__dict__, "route": "answer"}

    async def _n_rag_augment(self, s: TurnState, config: RunnableConfig) -> TurnState:
        """[RAG] A · AUGMENTATION: el servicio RAG arma el prompt."""
        rt = _rt(config)
        check = s.get("check") or {}
        caveat = "; ".join(check.get("missing", [])) if check and not check.get("sufficient", True) else ""
        evidence = list(rt.tools.evidence.values())  # type: ignore[union-attr]
        rt.augmented = await self._rag.augment(s["question"], evidence, s["history"], s["style"], caveat)
        self._emit(config, "rag_augment", "augment", Phase.AUGMENTATION, service="rag", **rt.augmented.view)
        return {}

    async def _n_rag_generate(self, s: TurnState, config: RunnableConfig) -> TurnState:
        """[RAG] G · GENERATION: streaming de tokens + citas validadas por el RAG."""
        rt = _rt(config)
        assert rt.augmented and rt.tools
        parts: list[str] = []
        citations: list[dict[str, Any]] = []
        async for g in self._rag.generate(rt.augmented.system, rt.augmented.prompt, list(rt.tools.evidence.values())):
            if g.type == "generation_start":
                self._emit(config, "rag_generate", "generation_start", Phase.GENERATION, service="rag", **g.data)
            elif g.type == "token":
                parts.append(g.data["text"])
                self._emit(config, "rag_generate", "token", Phase.GENERATION, **g.data)
            elif g.type == "citations":
                citations = g.data.get("items", [])
        answer = "".join(parts)
        self._emit(config, "rag_generate", "citations", Phase.RESPONSE, items=citations, answer=answer)
        rt.answer_message_id = await self._conversations.append(
            s["conversation_id"], "assistant", {"text": answer, "citations": citations, "turn": s["turn"]}
        )
        return {"answer": answer, "citations": citations}

    async def _n_rag_live_ingest(self, s: TurnState, config: RunnableConfig) -> TurnState:
        """[RAG] Ingesta en vivo con alcance de sesión: los siguientes turnos ya lo recuperan."""
        rt = _rt(config)
        self._emit(config, "rag_live_ingest", "live_ingest_start", Phase.LIVE_INGEST, service="rag")
        try:
            live = await self._rag.ingest_live(
                s["conversation_id"],
                s["question"],
                s["answer"],
                s["turn"],
                rt.tools.external_evidence,  # type: ignore[union-attr]
            )
            live = {"ok": True, **live}
        except Exception as exc:  # el aprendizaje en vivo nunca rompe la respuesta
            log.exception("live ingest failed")
            live = {"ok": False, "error": str(exc)[:200]}
        self._emit(config, "rag_live_ingest", "live_ingest", Phase.LIVE_INGEST, service="rag", **live)
        return {"live": live}

    async def _n_memory_write(self, s: TurnState, config: RunnableConfig) -> TurnState:
        """MEMORY (escritura): aprender el estilo del usuario (Supabase)."""
        self._emit(config, "memory_write", "memory_write_start", Phase.MEMORY)
        learned = await self._learner(s["user_id"], s["question"], s["answer"])
        self._emit(config, "memory_write", "memory_write", Phase.MEMORY, **learned)
        return {"learned": learned}

    async def _n_memory_archive(self, s: TurnState, config: RunnableConfig) -> TurnState:
        """MEMORY (episódica): el turno completo a S3 interactions/<user>/<conversación>.json."""
        rt = _rt(config)
        evidence = list(rt.tools.evidence.values()) if rt.tools else []
        record = {
            "turn": s["turn"],
            "started_at": rt.started_at,
            "duration_ms": rt.ms(),
            "question": s["question"],
            "answer": s["answer"],
            "citations": s["citations"],
            "iterations": s["iterations"],
            "retries": s["retries"],
            "tool_calls": rt.tool_log,
            "evidence_refs": sorted({e.ref for e in evidence}),
            "augmentation": {"approx_tokens": rt.augmented.view.get("approx_tokens") if rt.augmented else None},
            "live_ingest": s.get("live"),
            "learned": s.get("learned"),
        }
        try:
            key = await self._archive.append_turn(s["user_id"], s["conversation_id"], record)
            self._emit(config, "memory_archive", "archive", Phase.MEMORY, ok=True, key=key)
        except Exception as exc:
            log.exception("archive failed")
            self._emit(config, "memory_archive", "archive", Phase.MEMORY, ok=False, error=str(exc)[:200])

        self._emit(
            config,
            "memory_archive",
            "done",
            Phase.RESPONSE,
            turn=s["turn"],
            iterations=s["iterations"],
            retries=s["retries"],
            tool_calls=len(rt.tool_log),
            evidence=len(evidence),
            citations=len(s["citations"]),
            answer_chars=len(s["answer"]),
            run_id=rt.run_id,
        )
        return {}

    # ─────────────────────────────── helpers ───────────────────────────────

    async def _result_check(self, question: str, evidence: list[Evidence]) -> ResultCheck:
        summary = (
            "\n".join(
                f"- [{e.ref}] {e.title} | origin={e.origin} year={e.year} "
                f"type={e.source_type or '?'} stance={e.stance or '?'}\n"
                f"  {' '.join(e.content.split())[:300]}"  # el contenido: sin él no puede juzgar si alcanza
                for e in evidence
            )
            or "(sin evidencia)"
        )
        out = await self._llm.structured(
            RESULT_CHECK_SYSTEM,
            f"Pregunta: {question}\n\nEvidencia reunida:\n{summary}",
            _ResultCheckSchema,
        )
        return ResultCheck(out.sufficient, out.missing, out.next_queries)


def _evidence_view(e: Evidence) -> dict[str, Any]:
    return {
        "ref": e.ref,
        "title": e.title,
        "origin": e.origin,
        "scope": e.scope,
        "stance": e.stance,
        "year": e.year,
        "score": e.score,
        "snippet": e.content[:240],
    }
