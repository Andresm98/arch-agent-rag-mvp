from astro_agent.domain.models import ProfileDelta, UserProfile


def test_profile_merge_keeps_unique_jargon():
    p = UserProfile("u", jerga=["la tensión"])
    merged = p.merge(ProfileDelta(nivel="tecnico", jerga=["la tensión", "Hubble-gate"]))
    assert merged.nivel == "tecnico"
    assert merged.jerga == ["la tensión", "Hubble-gate"]


def test_profile_merge_ignores_case_duplicates():
    p = UserProfile("u", preferencias=["Respuestas cortas"])
    merged = p.merge(ProfileDelta(preferencias=["respuestas cortas ", "con tablas"]))
    assert merged.preferencias == ["Respuestas cortas", "con tablas"]
