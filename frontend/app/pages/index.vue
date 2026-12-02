<script setup lang="ts">
const { session, ready } = useSession()
const { messages, busy, ask } = useAgent()

const input = ref('')
const scroller = ref<HTMLElement | null>(null)

const suggestions = [
  '¿La tensión de Hubble sigue vigente después de JWST?',
  '¿Qué dicen Planck y SH0ES sobre H₀ y por qué no coinciden?',
  '¿Las mediciones con TRGB resuelven la tensión?',
]

watchEffect(() => {
  if (ready.value && !session.value) navigateTo('/login')
})

watch(
  () => messages.value.at(-1)?.text,
  () => nextTick(() => scroller.value?.scrollTo({ top: scroller.value.scrollHeight })),
)

function send(text = input.value) {
  if (!text.trim()) return
  input.value = ''
  ask(text)
}
</script>

<template>
  <div class="h-screen flex flex-col bg-neutral-950">
    <AppHeader />

    <div class="flex-1 flex min-h-0">
      <ChatHistory />
      <div class="flex-1 flex flex-col min-w-0">
        <main ref="scroller" class="flex-1 overflow-y-auto">
          <div class="max-w-3xl mx-auto px-4 py-6 space-y-6">
            <div v-if="!messages.length" class="text-center pt-16 space-y-6">
              <h2 class="text-2xl font-semibold">¿Qué controversia exploramos?</h2>
              <p class="text-muted text-sm">El agente busca evidencia de cada postura, verifica que alcance y responde citando fuentes.<br />Puedes seguir preguntando en la misma conversación: recuerda el contexto y aprende de lo que encuentra.</p>
              <div class="flex flex-col gap-2 items-center">
                <UButton v-for="s in suggestions" :key="s" variant="outline" color="neutral" @click="send(s)">{{ s }}</UButton>
              </div>
            </div>

            <template v-for="(m, i) in messages" :key="i">
              <div v-if="m.role === 'user'" class="flex justify-end">
                <div class="bg-primary/15 rounded-2xl px-4 py-2 max-w-[80%] text-sm">{{ m.text }}</div>
              </div>
              <AssistantMessage v-else :message="m" />
            </template>
          </div>
        </main>

        <footer class="border-t border-default p-4">
          <form class="max-w-3xl mx-auto flex gap-2 items-end" @submit.prevent="send()">
            <UTextarea
              v-model="input"
              :rows="1"
              autoresize
              :maxrows="6"
              placeholder="Pregunta sobre una controversia de astrofísica…"
              class="flex-1"
              :disabled="busy"
              @keydown.enter.exact.prevent="send()"
            />
            <UButton type="submit" icon="i-lucide-send" :loading="busy" :disabled="!input.trim()" />
          </form>
        </footer>
      </div>
    </div>

  </div>
</template>
