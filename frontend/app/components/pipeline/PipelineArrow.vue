<script setup lang="ts">
defineProps<{ step?: number | string; label?: string; active?: boolean; direction?: 'down' | 'up'; dashed?: boolean }>()
</script>

<template>
  <div class="flex items-center justify-center gap-2 py-1 select-none">
    <div class="relative flex flex-col items-center" :class="direction === 'up' && 'flex-col-reverse'">
      <div class="w-0.5 h-6 rounded" :class="[active ? 'flow-line' : 'bg-accented', dashed && !active && 'opacity-50']" />
      <UIcon
        :name="direction === 'up' ? 'i-lucide-chevron-up' : 'i-lucide-chevron-down'"
        class="size-4 -my-1"
        :class="active ? 'text-primary' : 'text-dimmed'"
      />
    </div>
    <div v-if="label" class="flex items-center gap-1.5 text-[11px]" :class="active ? 'text-primary font-medium' : 'text-muted'">
      <span
        v-if="step !== undefined"
        class="size-4 rounded-full grid place-items-center text-[10px] font-bold"
        :class="active ? 'bg-primary text-inverted' : 'bg-accented text-toned'"
      >{{ step }}</span>
      {{ label }}
    </div>
  </div>
</template>

<style scoped>
.flow-line {
  background: repeating-linear-gradient(180deg, var(--ui-primary) 0 5px, transparent 5px 9px);
  background-size: 100% 18px;
  animation: flow 0.6s linear infinite;
}
@keyframes flow {
  from { background-position: 0 0; }
  to { background-position: 0 18px; }
}
</style>
