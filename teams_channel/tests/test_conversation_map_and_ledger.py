from astro_teams.application.run_ledger import RunLedger
from astro_teams.infrastructure.persistence.conversation_map import InMemoryConversationMap


async def test_in_memory_map_set_get_clear_and_last_run():
    m = InMemoryConversationMap()
    assert await m.get("teams", "x") is None
    await m.set("teams", "x", "c1", {"serviceUrl": "https://smba"})
    await m.remember_run("teams", "x", "r1")
    assert await m.get("teams", "x") == "c1"
    assert await m.last_run("teams", "x") == "r1"
    await m.set("teams", "x", "c2")  # la referencia se conserva si no llega una nueva
    assert m._data[("teams", "x")].conversation_ref == {"serviceUrl": "https://smba"}
    await m.clear("teams", "x")
    assert await m.get("teams", "x") is None and await m.last_run("teams", "x") is None


async def test_remember_run_without_row_is_noop():
    m = InMemoryConversationMap()
    await m.remember_run("teams", "nada", "r1")
    assert await m.last_run("teams", "nada") is None


def test_ledger_exact_activity_then_last_and_lru_bound():
    led = RunLedger(max_items=2)
    led.remember("c", "a1", "r1")
    led.remember("c", "a2", "r2")
    assert led.lookup("c", "a1") == "r1"
    assert led.lookup("c", "desconocida") == "r2"
    led.remember("c", "a3", "r3")
    assert led.lookup("c", "a1") == "r3"  # a1 expulsada por el LRU → cae al último run
