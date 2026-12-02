<script setup lang="ts">
import type { NodeStatus } from '~/composables/usePipeline'

const props = defineProps<{
  title: string
  icon: string
  status: NodeStatus
  subtitle?: string
  badge?: string | number | null
  selected?: boolean
  compact?: boolean
}>()
defineEmits<{ select: [] }>()

const tone = computed(() => ({
  idle: 'border-default bg-elevated/30 text-muted',
  active: 'border-primary bg-primary/10 text-highlighted node-active',
  done: 'border-success/60 bg-success/5 text-highlighted',
  error: 'border-error bg-error/10 text-highlighted',
  skipped: 'border-dashed border-default bg-transparent text-dimmed',
})[props.status])

const statusIcon = computed(() => ({
  idle: null,
  active: 'i-lucide-loader-circle',
  done: 'i-lucide-circle-check',
  error: 'i-lucide-circle-x',
  skipped: 'i-lucide-circle-slash',
})[props.status])
</script>

<template>
  <button
    type="button"
    class="relative w-full rounded-xl border-2 text-left transition-all duration-300 hover:border-primary/70"
    :class="[tone, compact ? 'px-2.5 py-2' : 'px-3.5 py-3', selected && 'ring-2 ring-primary/60 ring-offset-2 ring-offset-default']"
    @click="$emit('select')"
  >
    <div class="flex items-center gap-2">
      <UIcon :name="icon" :class="compact ? 'size-4' : 'size-5'" class="shrink-0" />
      <span class="font-medium truncate" :class="compact ? 'text-xs' : 'text-sm'">{{ title }}</span>
      <UIcon
        v-if="statusIcon"
        :name="statusIcon"
        class="ml-auto size-4 shrink-0"
        :class="{ 'animate-spin text-primary': status === 'active', 'text-success': status === 'done', 'text-error': status === 'error' }"
      />
    </div>
    <p v-if="subtitle" class="mt-1 text-[11px] leading-snug text-muted line-clamp-2">{{ subtitle }}</p>
    <span
      v-if="badge !== null && badge !== undefined && badge !== '' && badge !== 0"
      class="absolute -top-2 -right-2 min-w-5 h-5 px-1.5 rounded-full bg-primary text-inverted text-[11px] font-semibold grid place-items-center"
    >{{ badge }}</span>
  </button>
</template>

<style scoped>
.node-active {
  box-shadow: 0 0 0 0 color-mix(in oklab, var(--ui-primary) 55%, transparent);
  animation: node-pulse 1.4s ease-out infinite;
}
@keyframes node-pulse {
  0% { box-shadow: 0 0 0 0 color-mix(in oklab, var(--ui-primary) 55%, transparent); }
  100% { box-shadow: 0 0 0 12px transparent; }
}
</style>
