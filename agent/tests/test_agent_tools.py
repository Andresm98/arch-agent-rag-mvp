from astro_agent.application.use_cases.agent_tools import ToolExecutor, build_tool_specs

from .fakes import FakeEmbeddings, FakeMemory, FakeRag, FakeScience, call, ev


def tools(kb=(), openalex=()):
    return ToolExecutor("u", "c1", FakeRag(list(kb), ""), FakeEmbeddings(), FakeMemory(), FakeScience(list(openalex)))


def test_stance_enum_comes_from_the_rag_service():
    [kb, *_] = build_tool_specs(["early_universe_low_h0", "local_ladder_high_h0"])
    assert kb.input_schema["properties"]["stance"]["enum"] == ["early_universe_low_h0", "local_ladder_high_h0"]


async def test_unknown_stance_falls_back_to_unfiltered_search():
    t = tools(kb=[ev("1807.06209", "early")])
    [out] = await t.run_all([call("search_kb", query="planck", stance="late")])
    assert "Sin resultados con stance=late" in out.content and "1807.06209" in out.content
    assert t.trace["call_search_kb"].fallback_used


async def test_keeps_every_chunk_of_the_same_paper():
    chunks = [ev("2408.06153", "mid"), ev("2408.06153", "mid")]
    chunks[1] = type(chunks[1])(**{**chunks[1].__dict__, "content": "otro fragmento"})
    t = tools(kb=chunks)
    await t.run_all([call("search_kb", query="cchp")])
    assert len(t.evidence) == 2 and list(t.by_ref) == ["2408.06153"]


async def test_unconfigured_source_is_reported_as_not_configured_not_error():
    t = tools()
    [out] = await t.run_all([call("search_ads", query="h0")])
    assert out.is_error and "no configurada" in out.content
    assert t.trace["call_search_ads"].status == "not_configured"


async def test_only_external_sources_feed_the_rag_live():
    t = tools(kb=[ev("kb1", "s")], openalex=[ev("W1", None, origin="openalex")])
    await t.run_all([call("search_kb", query="x"), call("search_openalex", query="y")])
    assert [e.ref for e in t.external_evidence] == ["W1"]


async def test_repeated_queries_in_a_turn_are_served_from_cache():
    t = tools(kb=[ev("a", "s")])
    rag = t._rag
    await t.run_all([call("search_kb", query="Hubble  Tension")])
    [out] = await t.run_all([call("search_kb", query="hubble tension")])
    assert len(rag.retrieve_calls) == 1 and "Consulta repetida" in out.content
