<script setup lang="ts">
import { computed } from 'vue';
import { useWorkspace } from '../store';
import InfoTip from './InfoTip.vue';

const props = defineProps<{ runId: string }>();
const ws = useWorkspace();
const reused = computed(() =>
  ws.trial?.runs.some(
    (r) => r.id === props.runId && r.is_baseline && r.execution?.reused_from_run_id,
  ),
);
</script>
<template>
  <span v-if="reused" class="chip reused-baseline">
    复用原参照<InfoTip label="复用原参照说明"
      >快照、模型与事件摘要校验一致，直接复用原参照运行，避免重复仿真。</InfoTip
    >
  </span>
</template>
<style scoped>
.chip.reused-baseline {
  display: inline-flex;
  background: var(--success-soft);
  color: var(--success);
  padding: 0.1rem 0.25rem 0.1rem 0.7rem;
  gap: 0.1rem;
  font-size: 0.82rem;
  border-radius: 1rem;
  vertical-align: middle;
}
</style>
