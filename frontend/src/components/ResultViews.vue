<script setup lang="ts">
import { computed, ref, inject } from 'vue';
import { useWorkspace } from '../store';
import { retestQuestion } from '../domain/planLabel';
import DecisionBriefing from './DecisionBriefing.vue';
import AgentPipeline from './AgentPipeline.vue';
import SimulationReplay from './SimulationReplay.vue';
import ExecutionAudit from './ExecutionAudit.vue';
import TrustedReviewBar from './TrustedReviewBar.vue';
const props = defineProps<{ category?: string; step: number; detailed?: boolean }>();
const ws = useWorkspace();
const runs = computed(() => ws.trial?.runs ?? []);
const replay = ref(props.step === 4 || ws.trial?.status !== 'completed');
const discuss = inject<(text: string) => Promise<void>>('discuss')!;
</script>
<template>
  <div v-if="ws.trial && (runs.length || $slots.filters)" class="views stack">
    <div class="row wrap toolbar">
      <slot name="filters" />
      <div v-if="runs.length" class="row switches">
        <button
          class="btn"
          :disabled="ws.trial.status !== 'completed'"
          :aria-pressed="!replay"
          @click="replay = false"
        >
          决策简报
        </button>
        <button class="btn" :aria-pressed="replay" @click="replay = true">过程动态回放</button>
        <button
          v-if="step === 5 && detailed"
          class="btn ml"
          :disabled="ws.busy || ws.answering"
          @click="
            discuss(
              ws.trial.parent_experiment_id
                ? retestQuestion
                : '请结合本轮方案、任务记录和环节统计，区分观测与假设，建议如何验证。',
            )
          "
        >
          AI 深度复盘解读
        </button>
      </div>
    </div>
    <div class="row wrap meta"><slot name="context" /><ExecutionAudit :trial="ws.trial" /></div>
    <TrustedReviewBar v-if="ws.trial.status === 'completed'" :experiment-id="ws.trial.id" />
    <AgentPipeline :step="step" />
    <SimulationReplay v-if="replay" :runs="runs" />
    <DecisionBriefing v-else-if="ws.trial.status === 'completed'" :category="category" />
    <small v-else>完整简报需所有方案完成，可先回放已完成的方案。</small>
  </div>
</template>
<style scoped>
.views {
  margin: 0;
  gap: 12px;
  min-width: 0;
  max-width: 100%;
}
button[aria-pressed='true'] {
  background: var(--replay-entry);
  color: var(--on-primary);
}
.switches {
  gap: 2px;
  padding: 3px;
  border-radius: 12px;
  background: var(--surface-soft);
  flex-wrap: wrap;
}
.toolbar :deep(.btn) {
  font-size: 0.84rem;
  padding: 6px 10px;
  min-height: 32px;
}
.toolbar :deep(select.auto) {
  min-width: 0;
  max-width: min(100%, 16rem);
  font-size: 0.84rem;
  padding: 6px;
  flex: 1 1 9rem;
}
.meta {
  justify-content: space-between;
  font-size: 0.8rem;
  color: var(--sub);
}
.meta :deep(details[open]) {
  flex-basis: 100%;
}
.meta :deep(.audit:not([open])) {
  border: 0;
  padding: 0;
  background: none;
  margin: 0;
  font-size: 0.8rem;
}
</style>
