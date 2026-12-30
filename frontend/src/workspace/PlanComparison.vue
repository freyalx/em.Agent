<script setup lang="ts">
import InfoTip from '../components/InfoTip.vue';
import CapacityBadge from '../components/CapacityBadge.vue';
import AgentPipeline from '../components/AgentPipeline.vue';
import { computed, inject, ref, watch } from 'vue';
import { Sparkles } from '@lucide/vue';
import { api, post, type Model, type Plan } from '../api';
import { useWorkspace } from '../store';
const props = defineProps<{ model: Model }>();
const ws = useWorkspace();
const generate = inject<(id: string) => Promise<void>>('generateBundle')!;
const flush = inject<() => Promise<void>>('flush')!;
type Check = { valid: boolean; issues: string[]; config: Plan['config'] };
const checks = ref<Record<string, Check>>({});
const error = ref('');
const plans = computed(() =>
  ws.plans
    .filter((p) => p.model_version_id === props.model.id)
    .sort((a, b) => a.created_at.localeCompare(b.created_at)),
);
watch(
  () => [props.model.id, plans.value.map((p) => p.id + p.revision + p.status).join()],
  async (_, __, cleanup) => {
    let live = true;
    cleanup(() => (live = false));
    checks.value = {};
    error.value = '';
    if (!plans.value.length) return;
    try {
      const data = await api<{ plan_checks: Record<string, Check> }>('models/' + props.model.id);
      if (live) checks.value = data.plan_checks;
    } catch (e) {
      if (live) error.value = (e as Error).message;
    }
  },
  { immediate: true },
);
const rows = computed(() => {
  const m = props.model.content;
  function row(title: string, f: (c: Check) => string) {
    const values = plans.value.map((p) => (checks.value[p.id] ? f(checks.value[p.id]) : '…'));
    return { title, values, diff: new Set(values).size > 1 };
  }
  const role = (id: string) => m.roles.find((r) => r.id === id)?.name || id;
  return [
    ...Array.from(new Set(m.rules.map((r) => r.task_type)), (t) =>
      row(t + ' · AI', (c) => {
        const a = c.config.task_allocations.find((a) => a.task_type === t);
        return a ? Number((100 * a.ai_share).toFixed(2)) + '%' : '未分配';
      }),
    ),
    row(
      '复核触发',
      (c) =>
        c.config.review_rules
          .filter((r) => r.required)
          .map(
            (r) =>
              (r.trigger === 'ai_handled'
                ? 'AI 经手'
                : r.trigger === 'all'
                  ? '全部'
                  : r.trigger.replace('ai_task:', 'AI 经手 · ')) +
              ' → ' +
              role(r.reviewer_role_id),
          )
          .join('、') || '无',
    ),
    ...m.roles.map((r) =>
      row(r.name, (c) => (c.config.role_capacities[r.id] ?? m.capacities[r.id]) + ' 人'),
    ),
    row('规则校验', (c) => (c.valid ? '通过' : c.issues.join('、'))),
  ];
});
async function freeze(id: string) {
  if (ws.busy || ws.answering) return;
  await flush();
  const plan = plans.value.find((p) => p.id === id);
  if (
    !plan ||
    plan.status !== 'draft' ||
    !window.confirm('确认定版「' + plan.title + '」？定版后只读。')
  )
    return;
  ws.busy = true;
  try {
    ws.setPlan(await post<Plan>('plans/' + id + '/freeze', { expected_revision: plan.revision }));
  } finally {
    ws.busy = false;
  }
}
</script>
<template>
  <section class="panel stack plan-comparison">
    <div class="row wrap">
      <h3>
        多方案横向配置对照表<InfoTip label="方案采纳说明"
          >采纳后只创建草稿，可修改名称和分工。表内展示已保存配置，浅色行标出差异。</InfoTip
        >
      </h3>
      <CapacityBadge :plans="Object.values(checks)" />
      <button class="primary ml" :disabled="ws.busy || ws.answering" @click="generate(model.id)">
        <Sparkles />AI 智能生成多套候选方案
      </button>
    </div>
    <AgentPipeline :step="3" />

    <p v-if="error" class="error">{{ error }}</p>
    <div v-else-if="plans.length" class="scroll-table">
      <table>
        <thead>
          <tr>
            <th>配置</th>
            <th v-for="p in plans" :key="p.id">{{ ws.choiceTitle(p) }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="r in rows" :key="r.title" :class="{ diff: r.diff }">
            <th>{{ r.title }}</th>
            <td v-for="(v, i) in r.values" :key="i">
              <span v-if="r.title === '规则校验' && v === '通过'" class="valid">✓ 合规</span
              ><template v-else
                >{{ v }}
                <div
                  v-if="r.title.endsWith(' · AI') && v.endsWith('%')"
                  class="share"
                  :title="'AI ' + v + ' · 人工 ' + Number((100 - parseFloat(v)).toFixed(2)) + '%'"
                >
                  <div :style="{ width: v }"></div></div
              ></template>
            </td>
          </tr>
          <tr>
            <th>版本</th>
            <td v-for="p in plans" :key="p.id">
              <button
                v-if="p.status === 'draft'"
                class="btn"
                :disabled="ws.busy || ws.answering || !checks[p.id]?.valid"
                @click="freeze(p.id)"
              >
                定版此稿</button
              ><span v-else>已定版 V{{ p.version }}</span>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </section>
</template>
<style scoped>
.plan-comparison {
  min-width: 0;
  max-width: 100%;
}
.scroll-table {
  overflow: auto;
  max-width: 100%;
}
table {
  width: 100%;
  border-collapse: collapse;
}
td,
th {
  padding: 10px;
  min-width: 130px;
  white-space: normal;
  text-align: left;
  overflow-wrap: anywhere;
  border-bottom: 1px solid var(--line);
}
.diff {
  background: var(--accent-soft);
  color: var(--accent-text);
}
.share {
  margin-top: 6px;
  height: 6px;
  background: var(--track);
  border-radius: 6px;
  overflow: hidden;
}
.share div {
  height: 100%;
  background: var(--series-2);
}
.valid {
  color: var(--success);
  background: var(--success-soft);
  border-radius: 20px;
  padding: 3px 9px;
  font-size: 0.84rem;
}
</style>
