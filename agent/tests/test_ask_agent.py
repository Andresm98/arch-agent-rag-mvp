from astro_agent.application.ports import PlannerStep
from astro_agent.application.use_cases.ask_agent import AskAgentCommand, AskAgentUseCase
from astro_agent.domain.models import ChatTurn

from .fakes import (
    FakeArchive,
    FakeConversations,
    FakeEmbeddings,
    FakeLLM,
    FakeMemory,
    FakePlanner,
    FakeRag,
    FakeScience,
    FakeTracer,
    call,
    ev,
)


def build(planner, checks, answer, kb, openalex=(), history=None):
    learned: list[tuple] = []

    async def learner(*args):
        learned.append(args)
        return {"ok": True, "new_jerga": []}

    rag = FakeRag(kb, answer)
    convs = FakeConversations(history)
    archive = FakeArchive()
    llm = FakeLLM(planner, checks)
    uc = AskAgentUseCase(
        llm,
        FakeEmbeddings(),
        rag,
        FakeMemory(),
        convs,
        FakeScience(list(openalex)),
        archive,
        FakeTracer(),
        learner=learner,
    )
    return uc, {"rag": rag, "convs": convs, "archive": archive, "learned": learned, "llm": llm}


async def collect(uc, question="¿Sigue la tensión de Hubble?"):
    return [e async for e in uc.execute(AskAgentCommand("u1", "c1", question))]


async def test_refine_and_retry_then_rag_augments_generates_and_learns_live():
    planner = FakePlanner(
        [
            PlannerStep(tool_calls=[call("search_kb", query="hubble tension")]),
            PlannerStep(text="tengo evidencia"),
            PlannerStep(tool_calls=[call("search_openalex", query="JWST TRGB H0")]),
            PlannerStep(text="ahora sí"),
        ]
    )
    checks = [
        {"sufficient": False, "missing": ["postura CCHP"], "next_queries": ["JWST TRGB H0"]},
        {"sufficient": True},
    ]
    kb = [ev("2112.04510", "sh0es")]
    openalex = [ev("2408.06153", None, origin="openalex", year=2024)]
    answer = "SH0ES [2112.04510] frente a CCHP [2408.06153] y uno inventado [9999.99999]."

    uc, f = build(planner, checks, answer, kb, openalex)
    events = await collect(uc)
    types = [e.type for e in events]

    assert types.count("check") == 2 and "CCHP" in planner.feedback[0]
    # El agente delega la búsqueda en el RAG, con el alcance de la sesión
    assert f["rag"].retrieve_calls[0]["session_id"] == "c1"
    # A y G ocurren en el servicio RAG, con estilo del usuario y toda la evidencia
    assert "che" in f["rag"].augmented["style"] and len(f["rag"].augmented["evidence"]) == 2
    citations = next(e for e in events if e.type == "citations").data["items"]
    assert sorted(c["ref"] for c in citations) == ["2112.04510", "2408.06153"]
    # Ingesta en vivo: solo lo descubierto fuera de la base (MCP)
    assert f["rag"].live == [{"session_id": "c1", "turn": 1, "external": ["2408.06153"]}]
    # Memoria: aprendizaje + archivo episódico del turno
    assert f["learned"] and f["archive"].turns[0]["turn"] == 1
    assert next(e for e in events if e.type == "archive").data["ok"] is True
    assert types[-1] == "done"


async def test_follow_up_turn_passes_history_to_planner_and_rag():
    history = [ChatTurn("user", "¿Qué dice Planck?"), ChatTurn("assistant", "67.4 [1807.06209]")]
    uc, f = build(FakePlanner([PlannerStep(text="ya lo sé")]), [{"sufficient": True}], "Sí", [], history=history)
    events = await collect(uc, "¿Y SH0ES?")
    assert f["llm"].history_seen == history and f["rag"].augmented["history"] == history
    assert events[0].data["turn"] == 2


async def test_stops_at_max_iterations():
    planner = FakePlanner([PlannerStep(tool_calls=[call("search_kb", query="x")]) for _ in range(10)])
    uc, _ = build(planner, [], "respuesta", [ev("a", "s")])
    events = await collect(uc)
    assert sum(e.type == "planning" for e in events) == 5
    assert events[-1].type == "done"


async def test_refusal_ends_with_error():
    uc, f = build(FakePlanner([PlannerStep(refused=True)]), [], "", [])
    events = await collect(uc)
    assert events[-1].type == "error" and not f["learned"]


async def test_lifecycle_phases_are_emitted_in_order():
    """El ciclo de vida Agentic RAG debe ser observable fase por fase y en orden."""
    planner = FakePlanner([PlannerStep(tool_calls=[call("search_kb", query="h0")]), PlannerStep(text="listo")])
    uc, _ = build(planner, [{"sufficient": True}], "respuesta [a]", [ev("a", "s")])
    events = await collect(uc)

    phases = []
    for e in events:
        if e.phase and (not phases or phases[-1] != e.phase.value):
            phases.append(e.phase.value)
    assert phases == [
        "user", "memory", "planner", "tools", "retrieval", "tools", "planner", "check",
        "augmentation", "generation", "response", "live_ingest", "memory", "response",
    ]  # fmt: skip

    retrieval = next(e for e in events if e.type == "retrieval")
    assert retrieval.data["service"] == "rag" and retrieval.data["results"][0]["ref"] == "a"
    assert all("t_ms" in e.data for e in events if e.type != "token")


async def test_retry_budget_caps_refine_and_retry():
    """Con el presupuesto agotado se responde igual (declarando la limitación), sin seguir buscando."""
    steps = []
    for _ in range(4):
        steps += [PlannerStep(tool_calls=[call("search_kb", query="x")]), PlannerStep(text="listo")]
    insufficient = {"sufficient": False, "missing": ["algo"], "next_queries": ["q"]}
    uc, f = build(FakePlanner(steps), [insufficient] * 4, "respuesta", [ev("a", "s")])
    events = await collect(uc)
    checks = [e for e in events if e.type == "check"]
    assert len(checks) == 2 and checks[0].data["retry"] and not checks[1].data["retry"]
    assert events[-1].type == "done" and events[-1].data["retries"] == 1


def test_langgraph_exposes_every_agent_node_and_the_retry_loop():
    uc, _ = build(FakePlanner([]), [], "", [])
    graph = uc._graph.get_graph()
    assert set(graph.nodes) >= {
        "start", "memory_load", "planner", "tools", "result_check",
        "rag_augment", "rag_generate", "rag_live_ingest", "memory_write", "memory_archive",
    }  # fmt: skip
    edges = {(e.source, e.target) for e in graph.edges}
    assert ("result_check", "planner") in edges and ("tools", "planner") in edges  # refine & retry
    assert "rag_augment" in uc.graph_mermaid()


async def test_turn_report_is_saved_with_the_answer():
    """El chat puede mostrar cómo se llegó a cada respuesta, también al reabrir la conversación."""
    planner = FakePlanner([PlannerStep(tool_calls=[call("search_kb", query="h0")]), PlannerStep(text="listo")])
    uc, f = build(planner, [{"sufficient": True}], "respuesta [a]", [ev("a", "s")])
    await collect(uc)
    [(msg_id, report)] = f["convs"].reports.items()
    assert f["convs"].messages[msg_id - 1][0] == "assistant"
    types = [e["type"] for e in report["events"]]
    assert {"memory_load", "tool_call", "retrieval", "check", "augment", "citations", "done"} <= set(types)
    assert "token" not in types


async def test_graph_runs_standalone_like_langgraph_studio():
    """Studio invoca el grafo directo, con solo la pregunta: usuario por defecto y conversación nueva."""
    planner = FakePlanner([PlannerStep(tool_calls=[call("search_kb", query="h0")]), PlannerStep(text="listo")])
    uc, f = build(planner, [{"sufficient": True}], "respuesta [a]", [ev("a", "s")])
    uc._default_user_id = "studio-user"
    final = await uc.graph_for_run().ainvoke({"question": "¿Qué da Planck?"})
    assert final["user_id"] == "studio-user" and final["conversation_id"]
    assert final["answer"].strip() == "respuesta [a]" and final["citations"][0]["ref"] == "a"
    assert f["archive"].turns and f["convs"].messages[-1][0] == "assistant"
