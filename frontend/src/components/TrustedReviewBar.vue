<script setup lang="ts">
import { computed, inject, ref, watch } from 'vue';
import { ChevronDown, UsersRound } from '@lucide/vue';
import { api, type ExperimentReview } from '../api';
import { fmt, titles } from '../domain/metrics';
import { useWorkspace } from '../store';
import AgentRoleIcon from './AgentRoleIcon.vue';

const props = defineProps<{ experimentId: string }>();
const ws = useWorkspace();
const openReview = inject<() => void>('openReview')!;
const review = ref<ExperimentReview>();
const expanded = ref(false);
const error = ref('');
const retry = ref(0);
watch(
  [() => props.experimentId, retry],
  async ([id], _, cleanup) => {
    const controller = new AbortController();
    cleanup(() => controller.abort());
    review.value = undefined;
    expanded.value = false;
    error.value = '';
    try {
      const data = await api<ExperimentReview>(
        'experiments/' + id + '/review?mode=full',
        'GET',
        undefined,
        controller.signal,
      );
      if (data?.experiment_id !== id) throw Error('复核记录与当前实验不一致');
      if (!controller.signal.aborted) review.value = data;
    } catch (e) {
      if (!controller.signal.aborted) error.value = (e as Error).message;
    }
  },
  { immediate: true },
);

const verified = computed(() => review.value?.status === 'verified');
const labels = ['输入', '制度', '模型', '方案', '运行', '指标', '报告'];
const nodes = computed(() =>
  labels.map((name, i) => {
    const id = 'C' + i;
    const point = review.value?.checkpoints[id];
    const status = review.value?.remediation.recheck.includes(id)
      ? '需重查'
      : !point
        ? '未核验'
        : point.reused
          ? '已复用'
          : '有效';
    return { id, name, status };
  }),
);
const summary = computed(() => {
  const r = review.value;
  if (!r) return '';
  if (!verified.value) return r.feedback[0]?.reason;
  const valid = nodes.value.every((n) => n.status === '有效' || n.status === '已复用');
  return [r.roles.length + ' 角色程序核验通过', valid && 'C0–C6 有效', '口径：' + r.basis]
    .filter(Boolean)
    .join(' · ');
});
function affected(stage: string) {
  const affected = new Set([stage]);
  const r = review.value!;
  // The server returns the union of all affected nodes in dependency order.
  for (const id of r.remediation.recheck) {
    if (Object.keys(r.checkpoints[id].dependencies).some((key) => affected.has(key)))
      affected.add(id);
  }
  return [...affected].join('、');
}
</script>

<template>
  <section class="trusted-review" aria-label="全流程可信复核">
    <div class="review-line row wrap">
      <div class="verdict row" role="status">
        <template v-if="review">
          <strong class="chip" :class="verified ? 'pass' : 'warm'">
            {{ verified ? '✓ 全流程可信复核通过' : '⚠ 已拦截自动推荐（退回核对）' }}
          </strong>
          <span class="truncate" :title="summary">{{ summary }}</span>
        </template>
        <template v-else-if="error">
          <b>复核暂不可用</b><span class="truncate" :title="error">{{ error }}</span>
        </template>
        <span v-else>正在核对整轮输入、运行记录与指标…</span>
      </div>
      <div class="row">
        <button v-if="error" class="btn" @click="retry++">重新核验</button>
        <button
          v-else
          class="btn"
          :disabled="!review"
          :aria-expanded="expanded"
          @click="expanded = !expanded"
        >
          核验与 C0–C6 <ChevronDown />
        </button>
        <button class="primary" :disabled="ws.busy || ws.answering" @click="openReview()">
          <UsersRound />五角色评审
        </button>
      </div>
    </div>
    <div v-if="review && expanded" class="drawer-body">
      <h4>五角色程序复核轨迹</h4>
      <ol class="review-roles">
        <li v-for="item in review.roles" :key="item.role">
          <div class="row wrap role-head">
            <span class="role-title">
              <AgentRoleIcon :role="item.role" />
              <b>{{ item.role }}</b>
            </span>
            <small v-if="item.elapsed_ms != null">{{ item.elapsed_ms }} ms</small>
          </div>
          {{ item.summary }}
        </li>
      </ol>
      <div class="row wrap">
        <h4>检查点与局部重放</h4>
        <span>修改下游节点时仅重算受影响范围，无需重跑仿真</span>
      </div>
      <ol class="checkpoints">
        <li v-for="node in nodes" :key="node.id" :data-status="node.status">
          <b>{{ node.id }} {{ node.name }}</b
          ><span>{{ node.status }}</span>
        </li>
      </ol>
      <template v-if="review.feedback.length">
        <h4>退回核对</h4>
        <div v-for="(item, i) in review.feedback" :key="i" class="issue row wrap">
          <b>{{ item.stage }} · {{ item.owner }}</b>
          <span>{{ item.reason }}</span>
          <small>影响 {{ affected(item.stage) }}</small>
        </div>
      </template>
      <template v-if="review.history?.values.length">
        <h4>历史回测 · {{ review.basis }}</h4>
        <div v-for="v in review.history.values" :key="v.metric" class="row wrap history">
          <b>{{ titles[v.metric] ?? v.metric }}</b>
          <span>实测 {{ fmt({ value: v.actual, unit: v.unit }) }}</span>
          <span>模拟 {{ fmt({ value: v.estimate, unit: v.unit }) }}</span>
          <b :class="{ risk: v.relative_error != null && v.relative_error > 0.2 }">
            相对偏差
            {{ v.relative_error == null ? '—' : (v.relative_error * 100).toFixed(1) + '%' }}
          </b>
        </div>
        <details
          v-if="review.calibration_note"
          :open="review.history.values.some((v) => (v.relative_error ?? 0) > 0.2)"
        >
          <summary>校准说明</summary>
          {{ review.calibration_note }}
        </details>
      </template>
    </div>
  </section>
</template>

<style scoped>
.trusted-review {
  min-width: 0;
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: 14px;
  font-size: 0.86rem;
  line-height: 1.55;
  color: var(--sub);
  overflow-wrap: anywhere;
}
.review-line {
  padding: 0.6rem 0.8rem;
}
.verdict {
  flex: 1 1 18rem;
}
.verdict b,
.chip {
  flex: none;
}
.chip {
  font-size: inherit;
  padding: 0.32rem 0.68rem;
}
.pass,
.checkpoints [data-status='有效'] {
  color: var(--success);
  background: var(--success-soft);
}
.review-line button {
  padding: 0.42rem 0.7rem;
}
.review-line svg {
  width: 1.05rem;
  height: 1.05rem;
}
[aria-expanded='true'] svg {
  transform: rotate(180deg);
}
.drawer-body {
  padding: 0 0.9rem 0.95rem;
  border-top: 1px solid var(--line);
}
h4 {
  font-size: 0.92rem;
  color: var(--ink);
  margin: 0.85rem 0 0.5rem;
}
.drawer-body .row > span,
.drawer-body .row > small {
  min-width: 0;
}
h4 + span {
  margin-top: 0.35rem;
}
ol {
  display: grid;
  gap: 0.48rem;
  list-style: none;
  padding: 0;
  margin: 0;
}
.review-roles {
  grid-template-columns: repeat(5, minmax(0, 1fr));
}
.review-roles li {
  padding: 0.6rem 0.5rem;
  background: var(--surface-soft);
  border-radius: 10px;
}
.role-head {
  justify-content: space-between;
  column-gap: 0.32rem;
  row-gap: 0.16rem;
  margin-bottom: 0.38rem;
}
.role-title {
  display: inline-flex;
  align-items: center;
  gap: 0.36rem;
  min-width: 0;
  color: var(--blue);
}
.role-title b {
  line-height: 1.3;
  white-space: nowrap;
}
.role-head small {
  margin-left: auto;
  font-size: 0.74rem;
  font-variant-numeric: tabular-nums;
  flex: none;
}
small {
  color: var(--sub);
  font-size: 0.78rem;
}
.checkpoints {
  grid-template-columns: repeat(7, minmax(0, 1fr));
}
.checkpoints li {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  column-gap: 0.48rem;
  border-radius: 1.2rem;
  background: var(--surface-soft);
  padding: 0.34rem 0.25rem;
  font-size: 0.81rem;
}
.checkpoints [data-status='已复用'] {
  color: var(--blue);
  background: var(--accent-soft);
}
.checkpoints [data-status='需重查'],
.issue {
  background: var(--danger-soft);
  color: var(--danger);
}
.risk {
  color: var(--danger);
}
.issue,
.history {
  margin-top: 0.4rem;
  padding: 0.4rem 0.65rem;
  border-radius: 8px;
}
.issue span {
  flex: 1 1 15rem;
}
@media (max-width: 980px) {
  .review-roles {
    grid-template-columns: repeat(auto-fit, minmax(min(100%, 11rem), 1fr));
  }
  .checkpoints {
    grid-template-columns: repeat(auto-fit, minmax(7rem, 1fr));
  }
}
</style>
