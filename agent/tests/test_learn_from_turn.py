from astro_agent.application.use_cases.learn_from_turn import LearnFromTurnUseCase
from astro_agent.domain.models import UserProfile

from .fakes import FakeEmbeddings


class _LLM:
    async def structured(self, system, prompt, schema):
        # El modelo "alucina" jerga técnica que el usuario no escribió
        return schema(jerga=["che", "postura", "CMB"], temas=["tensión de Hubble"], tono="informal")


class _Memory:
    def __init__(self):
        self.saved = None
        self.memories = []

    async def get_profile(self, user_id):
        return UserProfile(user_id)

    async def save_profile(self, profile):
        self.saved = profile

    async def add_memories(self, user_id, memories):
        self.memories += memories


async def test_only_expressions_the_user_wrote_are_learned_as_jargon():
    mem = _Memory()
    out = await LearnFromTurnUseCase(_LLM(), FakeEmbeddings(), mem).execute(
        "u", "¿Qué da Planck? Sin vueltas, che", "..."
    )
    assert mem.saved.jerga == ["che"]
    assert out["new_jerga"] == ["che"] and out["new_temas"] == ["tensión de Hubble"]
