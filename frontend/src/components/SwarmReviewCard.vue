<script setup lang="ts">
import { computed } from 'vue';
import type { ModelBudget, ReviewTeam } from '../api';
import AgentRoleIcon from './AgentRoleIcon.vue';

const props = defineProps<{ team: ReviewTeam; budget?: ModelBudget; scope?: string }>();
const verdict = computed(() => {
  if (!props.team.accepted) return { state: 'returned', text: '✕ 独立复核退回' };
  if (props.team.trial_decision === 'budget_review')
    return { state: 'warm', text: '✓ 核对通过 · 需确认增量预算' };
  return { state: 'accepted', text: '✓ 独立复核通过' };
});
</script>

<template>
  <section class="swarm-card" aria-label="SwarmFlow 五角色评审交接卡">
    <header>openJiuwen {{ team.engine }} · {{ team.skill }}</header>
    <small v-if="scope">{{ scope }}</small>
    <strong class="chip" :class="verdict.state">{{ verdict.text }}</strong>
    <div v-if="budget" class="ledger" aria-label="调用统计">
      <span>{{ budget.requests }} 次调用</span>
      <span v-if="budget.tokens != null">{{ budget.tokens.toLocaleString('zh-CN') }} tokens</span>
      <span v-if="budget.elapsed_ms != null"
        >总耗时
        {{
          budget.elapsed_ms < 1000
            ? budget.elapsed_ms + ' ms'
            : (budget.elapsed_ms / 1000).toFixed(1) + ' s'
        }}</span
      >
    </div>
    <ol>
      <li v-for="(step, i) in team.handoffs" :key="step.role">
        <span class="step-index">{{ i + 1 }}</span>
        <div class="step-body">
          <div class="role-title">
            <AgentRoleIcon :role="step.role" size="sm" />
            <b>{{ step.role }}</b>
          </div>
          {{ step.result }}
        </div>
      </li>
    </ol>
  </section>
</template>

<style scoped>
.swarm-card {
  line-height: 1.5;
  font-size: 0.88rem;
  color: var(--sub);
  overflow-wrap: anywhere;
}
header {
  font-size: 0.85rem;
  color: var(--blue);
  font-weight: 650;
  margin-bottom: 0.55rem;
}
.chip {
  display: inline-flex;
  font-size: 0.84rem;
  white-space: normal;
  padding: 0.28rem 0.68rem;
}
small {
  display: block;
  margin-bottom: 0.5rem;
  color: var(--sub);
}
.accepted {
  color: var(--success);
  background: var(--success-soft);
}
.returned {
  color: var(--danger);
  background: var(--danger-soft);
}
.ledger {
  display: flex;
  flex-wrap: wrap;
  gap: 0.34rem;
  margin: 0.6rem 0;
  font-size: 0.79rem;
  font-variant-numeric: tabular-nums;
}
.ledger span {
  border: 1px solid var(--line);
  padding: 0.12rem 0.5rem;
  border-radius: 1rem;
  background: var(--surface-soft);
}
ol {
  padding: 0;
  margin: 0.8rem 0 0.5rem;
  list-style: none;
}
li {
  display: flex;
  gap: 0.65rem;
  position: relative;
}
li:not(:last-child) {
  padding-bottom: 0.65rem;
}
li:not(:last-child)::before {
  content: '';
  position: absolute;
  top: 1.35rem;
  bottom: 0;
  left: 0.66rem;
  border-left: 1px solid var(--line);
}
.step-index {
  flex: none;
  text-align: center;
  width: 1.35rem;
  height: 1.35rem;
  line-height: 1.35rem;
  font-weight: 650;
  border-radius: 50%;
  background: var(--accent-soft);
  color: var(--blue);
}
.step-body {
  min-width: 0;
}
.role-title {
  display: flex;
  align-items: center;
  gap: 0.36rem;
}
li b {
  display: inline;
  color: var(--ink);
}
</style>
