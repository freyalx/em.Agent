<script setup lang="ts">
import { computed, ref, watch, onUnmounted } from 'vue';
import {
  ChartColumnIncreasing,
  Layers,
  UsersRound,
  Clock3,
  CircleCheck,
  Coins,
  TrendingUp,
  Play,
  SlidersHorizontal,
  Workflow,
  Network,
  Check,
  Lightbulb,
} from '@lucide/vue';
import { useApp, useWorkspace } from '../../store';
import { post, statuses, date, type Trial } from '../../api';
import {
  executionLabel,
  executionSource,
  stageName,
  keys,
  titles,
  fmt,
  metric,
  palette,
  change,
} from '../../domain/metrics';
import { importLoads, columns, type Load } from '../../domain/loads';
import Modal from '../../components/Modal.vue';
import ShiftBudget from '../../components/ShiftBudget.vue';
const ws = useWorkspace(),
  app = useApp();
const emit = defineEmits<{ move: [n: number] }>();
const frozen = computed(() => ws.plans.filter((p) => p.status === 'frozen').reverse());
const mid = ref(
  frozen.value.find((p) => p.model_version_id === ws.plan?.model_version_id)?.model_version_id ||
    frozen.value[0]?.model_version_id ||
    '',
);
const choices = computed(() => frozen.value.filter((p) => p.model_version_id === mid.value));
const ids = ref<string[]>([]),
  base = ref(''),
  loads = ref<Load[]>([]),
  cost = ref<number | ''>(''),
  aiCost = ref<number | ''>(''),
  hours = ref<number | ''>(''),
  seed = ref(42),
  setup = ref(!ws.trial),
  key = ref('response_time_minutes'),
  condition = ref(false);
const c = computed(() => ws.comparison),
  rows = computed(() => c.value?.summary || []),
  baseline = computed(() => rows.value.find((s) => s.is_baseline)),
  current = computed(() => rows.value.find((s) => s.run_id === ws.runId) || rows.value[0]);
const source = ref(''),
  sourceId = ref(''),
  importing = ref(false),
  category = ref('');
const tables = computed(() =>
  ws.docs.filter((d) => d.status === 'ready' && /\.csv$/i.test(d.name)),
);
watch(
  mid,
  () => {
    source.value = '';
    sourceId.value = tables.value[0]?.id || '';
    hours.value = cost.value = aiCost.value = '';
    const rules = ws.models.find((m) => m.id === mid.value)?.content.rules || [];
    loads.value = [...new Set(rules.map((r) => r.task_type))].map((task_type) => ({
      task_type,
      count: '',
      base_human_minutes: '',
      review_minutes: '',
      base_ai_minutes: '',
      error: '',
      enabled: rules
        .filter((r) => r.task_type === task_type)
        .every((r) => r.ai_allowed && !r.human_only),
    }));
    ids.value = choices.value.slice(0, 3).map((p) => p.id);
    base.value = ids.value[0] || '';
  },
  { immediate: true },
);
watch(ids, () => {
  if (!ids.value.includes(base.value)) base.value = ids.value[0] || '';
});
async function readTable() {
  const d = tables.value.find((d) => d.id === sourceId.value);
  if (!d || importing.value) return;
  importing.value = true;
  try {
    const version = mid.value;
    const data = await importLoads(d, loads.value);
    if (version !== mid.value || sourceId.value !== d.id) return;
    loads.value = data.loads;
    hours.value = data.hours;
    cost.value = data.cost;
    aiCost.value = data.aiCost;
    source.value = d.name + ' V' + d.version;
    app.tell('已按任务名称匹配，请核对数值后提交');
  } finally {
    importing.value = false;
  }
}
const focus = computed(() =>
  setup.value ? ws.project?.draft : ws.trial?.snapshot?.conditions.extra_conditions?.topic,
);
const priority = computed(() => {
  const e = focus.value?.evaluation.join(' ') || '';
  return keys.filter(
    (k) =>
      e.includes(titles[k]) ||
      (
        {
          response_time_minutes: /办结|时长|耗时|时效|处理时间/,
          human_operations: /操作|人工次数/,
          relative_human_load: /负担|工作量|负荷/,
          operating_cost: /成本|费用/,
          resolution_rate: /解决率|办结率/,
        } as Record<string, RegExp>
      )[k]?.test(e),
  );
});
const sourceLabel = computed(() =>
  setup.value
    ? app.engine === 'mock'
      ? '演示数据'
      : app.engine === 'agentsociety'
        ? 'AgentSociety 2'
        : ''
    : executionLabel(ws.trial?.runs),
);
const unitCosts = computed(() => ws.trial?.snapshot?.conditions.unit_costs);
const trialModel = computed(
  () => ws.models.find((m) => m.id === ws.trial?.model_version_id)?.content,
);
function usesAI(task: string) {
  const rules = trialModel.value?.rules.filter((r) => r.task_type === task);
  return rules?.length && rules.every((r) => r.ai_allowed && !r.human_only);
}
const changeLabel = computed(() => {
  const [kind, index, property] = ws.trial?.single_change?.path?.split('.') || [];
  if (kind === 'role_capacities') {
    const role = trialModel.value?.roles.find((r) => r.id === index);
    return (role?.name || '岗位') + '人数';
  }
  const fields: Record<string, string> = {
    ai_share: 'AI 占比',
    handler_type: '处理方式',
    role_id: '接手岗位',
    ai_model_version: '模型版本',
    ai_unit_cost: 'AI 单价',
    trigger: '触发条件',
    reviewer_role_id: '复核岗位',
    required: '强制复核',
  };
  if (!property || !fields[property]) return '复验改动';
  return (
    '第' +
    (Number(index) + 1) +
    '条' +
    (kind === 'review_rules' ? '复核规则' : '任务分工') +
    '的' +
    fields[property]
  );
});
const activeRows = computed(() =>
  rows.value.map((r) =>
    category.value
      ? {
          ...r,
          metrics:
            c.value?.category_breakdown
              .find((x) => x.run_id === r.run_id)
              ?.metrics.filter((m) => m.business_category === category.value) ?? [],
        }
      : r,
  ),
);
watch(
  [setup, category],
  () => {
    ws.comparisonCategory = setup.value ? '' : category.value;
    ws.comparingNew = setup.value;
  },
  { immediate: true, flush: 'sync' },
);
onUnmounted(() => {
  ws.comparisonCategory = '';
  ws.comparingNew = false;
});
function waitMinutes(runId: string) {
  const stages = c.value?.stage_distribution.find((r) => r.run_id === runId)?.stages;
  if (!stages?.length) return '缺少记录';
  const item = stages.find((s) => s.stage === 'review');
  return item ? item.total_wait_minutes.toFixed(1) + ' 分钟' : '无复核';
}
watch(
  () => ws.trial?.id,
  () => {
    category.value = '';
    key.value = priority.value[0] || keys[0];
  },
  { immediate: true },
);

const running = computed(() => ['running', 'queued'].includes(ws.trial?.status || ''));
let timer: number;
let active = true;
const reconnecting = ref(false);
watch(
  () => [ws.trial?.id, ws.trial?.status, ws.trial?.completed_runs],
  () => {
    clearTimeout(timer);
    reconnecting.value = false;
    if (!running.value) return;
    const id = ws.trial!.id;
    const poll = async () => {
      if (!active || ws.trial?.id !== id || !running.value) return;
      try {
        await ws.selectTrial(id);
      } catch {
        if (!active || ws.trial?.id !== id || !running.value) return;
        reconnecting.value = true;
        timer = window.setTimeout(poll, 4000);
      }
    };
    timer = window.setTimeout(() => poll().catch(app.fail), 1300);
  },
  { immediate: true },
);
onUnmounted(() => {
  active = false;
  clearTimeout(timer);
});
async function retryTrial() {
  const previous = ws.trial;
  if (!previous || ws.busy || !['failed', 'partial_failed'].includes(previous.status)) return;
  ws.busy = true;
  try {
    const next = await post<Trial>(ws.root + '/experiments', {
      title: '重新对比 ' + (ws.trials.length + 1),
      model_version_id: previous.model_version_id,
      snapshot_id: previous.snapshot_id,
      plan_version_ids: previous.runs.map((r) => r.plan_version_id),
      baseline_plan_version_id: previous.baseline_plan_version_id,
    });
    if (ws.trial?.id === previous.id) await ws.selectTrial(next.id);
  } finally {
    ws.busy = false;
  }
}
async function start() {
  const m = ws.models.find((v) => v.id === mid.value);
  if (!m || !ids.value.length || !hours.value || importing.value) return;
  ws.busy = true;
  try {
    const workloads = loads.value.map(({ error, enabled, ...input }) => ({
      ...input,
      business_category: input.task_type,
      base_ai_minutes: enabled ? input.base_ai_minutes : input.base_human_minutes,
      review_minutes: input.review_minutes || 0,
      ai_error_rate: enabled ? Number(error) / 100 : 0,
    }));
    const snap = await post<{ id: string }>(ws.root + '/snapshots', {
      model_version_id: m.id,
      conditions: {
        seed: seed.value,
        workloads,
        extra_conditions: { topic: ws.project?.draft, source: source.value || '手动输入' },
        horizon_minutes: hours.value * 60,
        unit_costs: {
          human_hourly_cost: cost.value,
          default_ai_unit_cost: aiCost.value,
        },
      },
    });
    const trial = await post<Trial>(ws.root + '/experiments', {
      title: '方案对比 ' + (ws.trials.length + 1),
      model_version_id: m.id,
      plan_version_ids: ids.value,
      baseline_plan_version_id: base.value,
      snapshot_id: snap.id,
    });
    await ws.selectTrial(trial.id);
    setup.value = false;
    key.value = priority.value[0] || keys[0];
  } finally {
    ws.busy = false;
  }
}
const bars = computed(() =>
  keys.map((k) => {
    const values = rows.value.map((r) => metric(r, k)?.value ?? 0);
    const max = Math.max(...values, 0.00001);
    return values.map((v) => (100 * v) / max);
  }),
);
const series = computed(
  () =>
    c.value?.trends.map((s) =>
      s.metrics.filter((m) => m.metric_key === key.value && m.value != null),
    ) || [],
);
const scale = computed(
  () => Math.max(...series.value.flatMap((s) => s.map((m) => m.value!)), 0.00001) * 1.1,
);
const xpos = (label: string) =>
  30 +
  (398 * c.value!.available_time_buckets.indexOf(label)) /
    Math.max(1, c.value!.available_time_buckets.length - 1);
const ypos = (v: number) => 135 - (120 * v) / scale.value;
function next() {
  if (!ws.trial || running.value) {
    app.tell('请先完成一次对比', true);
    return Promise.resolve(false);
  }
  return Promise.resolve(true);
}
defineExpose({ next });
</script>
<template>
  <div class="stack compare">
    <section class="panel row wrap">
      <h3 class="row"><Layers />业务模型基础</h3>
      <select class="auto" v-if="setup && frozen.length" v-model="mid" aria-label="选择业务模型">
        <option
          v-for="m in ws.models.filter((m) => frozen.some((p) => p.model_version_id === m.id))"
          :key="m.id"
          :value="m.id"
        >
          业务模型 V{{ m.version }}
        </option>
      </select>
      <small v-else>各方案使用同一批任务和计算标准</small
      ><span v-if="sourceLabel" class="chip" :class="{ warm: sourceLabel === '演示数据' }">{{
        sourceLabel
      }}</span>
      <select
        v-if="ws.trials.length"
        class="ml auto"
        :value="setup ? '' : ws.trial?.id"
        aria-label="切换对比"
        @change="
          ws.selectTrial(($event.target as HTMLSelectElement).value);
          setup = false;
        "
      >
        <option value="" disabled>历史对比</option>
        <option v-for="t in ws.trials" :key="t.id" :value="t.id">
          {{ t.title || '复验' }} · {{ date(t.created_at) }}
        </option>
      </select>
      <button v-if="!setup" class="btn" @click="setup = true"><SlidersHorizontal />新建对比</button>
    </section>
    <div class="panel empty" v-if="!frozen.length">
      <Layers />
      <p>请先定版需要对比的方案。</p>
      <button class="primary" @click="emit('move', 3)">前往方案共创</button>
    </div>
    <form v-else-if="setup" @submit.prevent="start" class="stack">
      <section class="panel">
        <h3 class="row"><UsersRound />对比方案 <small>选择同一模型下的定版方案</small></h3>
        <div class="grid plan-cards">
          <label
            v-for="p in choices"
            :key="p.id"
            class="option-card"
            :class="{ selected: ids.includes(p.id) }"
            ><h4 class="row">
              <Layers />{{ p.title
              }}<input type="checkbox" v-model="ids" :value="p.id" class="ml" />
            </h4>
            <p v-if="p.change_note">{{ p.change_note }}</p>
            <small>V{{ p.version }} · {{ date(p.saved_at) }}</small></label
          >
        </div>
      </section>
      <section class="panel">
        <div class="row wrap">
          <h3 class="row"><SlidersHorizontal />共同输入条件</h3>
          <template v-if="tables.length"
            ><select v-model="sourceId" class="auto ml" aria-label="选用业务量表">
              <option v-for="d in tables" :key="d.id" :value="d.id">{{ d.name }}</option>
            </select>
            <button type="button" class="btn" :disabled="importing" @click="readTable">
              从资料填入
            </button></template
          >
        </div>
        <small v-if="source">来源 · {{ source }}，请核对下方输入，后续以本页确认的数值为准。</small>
        <div class="grid fields">
          <label
            >基线方案<select v-model="base" aria-label="基线方案" required>
              <option
                v-for="p in choices.filter((p) => ids.includes(p.id))"
                :value="p.id"
                :key="p.id"
              >
                {{ p.title }}
              </option>
            </select></label
          >
          <label
            >到达时段（小时）<input
              required
              v-model="hours"
              type="number"
              min="1"
              max="24" /></label
          ><label
            >人工成本（元 / 小时）<input required type="number" min="0" step="0.01" v-model="cost"
          /></label>
          <label
            >默认 AI 单价（元 / 次）<input
              required
              type="number"
              min="0"
              step="0.01"
              v-model="aiCost"
          /></label>
        </div>
        <small>人工成本按实际处理和复核分钟数折算，单独排班的固定费用需另计。</small>
        <div class="load-inputs">
          <table>
            <thead>
              <tr>
                <th>任务类型</th>
                <th>单量</th>
                <th>人工（分钟 / 单）</th>
                <th>AI（分钟 / 单）</th>
                <th>AI 转人工比例</th>
                <th>复核分钟 / 单</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="item in loads" :key="item.task_type">
                <td>{{ item.task_type }}</td>
                <td>
                  <input
                    v-model.number="item.count"
                    :aria-label="item.task_type + '单量'"
                    required
                    type="number"
                    min="0"
                    max="2000"
                  />
                </td>
                <td>
                  <input
                    v-model.number="item.base_human_minutes"
                    :aria-label="item.task_type + '人工耗时'"
                    required
                    type="number"
                    min="0.01"
                    step="0.01"
                  />
                </td>
                <template v-if="item.enabled">
                  <td>
                    <input
                      v-model.number="item.base_ai_minutes"
                      :aria-label="item.task_type + 'AI 耗时'"
                      required
                      type="number"
                      min="0.01"
                      step="0.01"
                    />
                  </td>
                  <td>
                    <label class="row"
                      ><input
                        type="number"
                        v-model.number="item.error"
                        :aria-label="item.task_type + 'AI 转人工比例'"
                        min="0"
                        max="100"
                        step="0.1"
                        required
                      />%</label
                    >
                  </td>
                </template>
                <td v-else colspan="2">仅限人工</td>
                <td>
                  <input
                    v-model.number="item.review_minutes"
                    type="number"
                    min="0"
                    required
                    step="0.01"
                    :aria-label="item.task_type + '复核分钟'"
                  />
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <details class="conditions">
          <summary>业务量表格式与更多设置</summary>
          <p>
            在提出问题页上传 CSV，表头按以下顺序，每类任务一行。任务名与模型一致，不涉及 AI
            的任务相关列填 0。复核时间只对启用复核的方案生效。
          </p>
          <small>{{ columns.split(' ').join('，') }}</small>
          <label
            >随机种子（相同输入可重复对比）<input type="number" required min="0" v-model="seed"
          /></label>
          <small>按 AI 处理后需要返工的比例估算转人工单量。方案指定的 AI 单价优先于默认值。</small>
        </details>
        <div class="row">
          <button type="button" v-if="ws.trial" class="btn" @click="setup = false">返回结果</button
          ><b>共 {{ loads.reduce((n, x) => n + Number(x.count), 0) }} 单</b
          ><button
            class="primary ml"
            :disabled="
              !ids.length || ws.busy || importing || !loads.some((x) => Number(x.count) > 0)
            "
          >
            <Play />开始对比
          </button>
        </div>
      </section>
    </form>
    <template v-else-if="ws.trial && c">
      <section class="panel">
        <div class="row wrap">
          <h3 class="row"><UsersRound />对比方案</h3>
          <span class="chip"
            >{{ statuses[ws.trial.status] }} · {{ ws.trial.completed_runs }} /
            {{ ws.trial.total_runs }}</span
          ><button v-if="running" class="btn ml" @click="ws.selectTrial(ws.trial!.id)">
            刷新进度
          </button>
          <small v-if="reconnecting" role="status">进度暂时无法刷新，正在重连…</small>
          <button
            v-if="['failed', 'partial_failed'].includes(ws.trial.status)"
            class="btn ml"
            :disabled="ws.busy"
            @click="retryTrial"
          >
            按原条件重新对比
          </button>
        </div>
        <div class="plan-cards grid">
          <button
            v-for="r in ws.trial.runs"
            :key="r.id"
            class="option-card"
            :class="{ selected: r.id === ws.runId }"
            @click="ws.runId = r.id"
          >
            <h4 class="row">
              <Layers />{{ r.plan_title }}<span class="radio ml"><Check /></span>
            </h4>
            <small
              >{{ r.is_baseline ? '基线 · ' : '' }}{{ statuses[r.status] }}
              {{ r.failure_reason }}</small
            >
          </button>
        </div>
      </section>
      <template v-if="rows.some((s) => s.metrics.length)">
        <section class="panel">
          <div class="row">
            <h3 class="row"><ChartColumnIncreasing />关键指标对比</h3>
            <select class="auto" v-model="category" aria-label="按任务查看">
              <option value="">全部任务</option>
              <option v-for="a in c.available_business_categories" :key="a">{{ a }}</option>
            </select>
            <button class="ml textbutton" @click="condition = true">查看计算口径</button>
          </div>
          <div v-if="focus?.evaluation.length" class="focus">
            <b>本轮评估</b> {{ focus.evaluation.join(' · ') }}
          </div>
          <div class="grid metrics">
            <button
              class="metric"
              :class="{ selected: key === k, priority: priority.includes(k) }"
              v-for="(k, i) in keys"
              :key="k"
              @click="key = k"
            >
              <h4 class="row">
                <component :is="[Clock3, CircleCheck, Layers, UsersRound, Coins][i]" />{{
                  titles[k]
                }}
              </h4>
              <div
                v-for="(r, j) in activeRows"
                :key="r.run_id"
                class="row"
                :title="metric(r, k)?.missing_reason || r.plan_title"
              >
                <i :style="{ background: palette[j % 6] }"></i><span>{{ j + 1 }}</span
                ><b class="ml">{{ fmt(metric(r, k)) }}</b>
              </div>
            </button>
          </div>
          <div class="row wrap legend">
            <small v-for="(r, i) in rows" :key="r.run_id"
              ><i :style="{ background: palette[i % 6] }"></i>{{ i + 1 }} ·
              {{ r.plan_title }}</small
            >
          </div>
        </section>
        <section
          v-if="c.stage_distribution.some((r) => r.stages.some((s) => s.stage === 'review'))"
          class="panel row wrap"
        >
          <b>复核累计等待 · 全部任务</b>
          <span class="chip" v-for="(r, j) in rows" :key="r.run_id"
            >{{ j + 1 }} · {{ waitMinutes(r.run_id) }}</span
          >
        </section>
        <p v-if="category" class="focus">
          上方指标卡按「{{ category }}」筛选。以下图表和复盘使用全部任务。
        </p>
        <ShiftBudget v-if="c" :rows="c.stage_distribution" />
        <details class="panel" v-if="ws.trial.snapshot">
          <summary>本轮输入与评估依据</summary>
          <template v-if="focus">
            <p v-if="focus.question">{{ focus.question }}</p>
            <p v-if="focus.goals.length">目标 · {{ focus.goals.join('、') }}</p>
            <p v-if="focus.evaluation.length">评估重点 · {{ focus.evaluation.join('、') }}</p>
            <p v-if="focus.constraints.length">约束 · {{ focus.constraints.join(' ') }}</p>
          </template>
          <p>
            <span v-if="ws.trial.snapshot.conditions.extra_conditions?.source"
              >{{ ws.trial.snapshot.conditions.extra_conditions.source }} · </span
            >{{ ws.trial.snapshot.conditions.horizon_minutes / 60 }} 小时 · 随机种子
            {{ ws.trial.snapshot.conditions.seed }}
          </p>
          <p v-if="unitCosts">
            人工时薪 {{ unitCosts.human_hourly_cost ?? '未提供' }} · 默认 AI 单价
            {{ unitCosts.default_ai_unit_cost ?? '未提供' }} / 次（{{ unitCosts.currency }}）
          </p>
          <div v-for="x in ws.trial.snapshot.conditions.workloads" :key="x.task_type">
            {{ x.task_type }} · {{ x.count }} 单 · 人工 {{ x.base_human_minutes }} 分钟 / 单<span
              v-if="usesAI(x.task_type)"
            >
              · AI {{ x.base_ai_minutes }} 分钟 / 单 · 转人工
              {{ Number((100 * x.ai_error_rate).toFixed(2)) }}%</span
            ><span v-if="x.review_minutes"> · 复核 {{ x.review_minutes }} 分钟 / 单</span>
          </div>
          <p v-for="run in ws.trial.runs.filter((r) => r.status === 'completed')" :key="run.id">
            {{ run.plan_title }} · {{ executionSource(run)
            }}<template v-if="run.execution?.engine === 'agentsociety2'">
              · {{ run.execution.steps }} 步 · {{ run.execution.events }} 条事件</template
            >
          </p>
          <p v-if="ws.trial.single_change">
            复验改动 · {{ changeLabel }} {{ ws.trial.single_change.old_value }} →
            {{ ws.trial.single_change.new_value }}　{{ ws.trial.single_change.reason }}
          </p>
        </details>
        <div class="grid two">
          <section class="panel">
            <h3 class="row"><Network />指标相对大小 <small>各项最大值为 100%</small></h3>
            <div class="bars-chart">
              <div v-for="(group, i) in bars" :key="i">
                <span
                  v-for="(v, j) in group"
                  :key="j"
                  :title="rows[j].plan_title + ' · ' + fmt(metric(rows[j], keys[i]))"
                  :style="{ height: v + '%', background: palette[j % 6] }"
                ></span
                ><small>{{ ['办结时长', '解决率', '操作量', '人工负荷', '运营成本'][i] }}</small>
              </div>
            </div>
          </section>
          <section class="panel">
            <h3 class="row">
              <TrendingUp />关键指标趋势<select class="ml auto" v-model="key">
                <option v-for="k in keys" :key="k" :value="k">
                  {{ titles[k] }}
                </option>
              </select>
            </h3>
            <svg viewBox="0 0 460 164" class="line-chart">
              <path
                v-for="i in 5"
                :key="i"
                :d="'M30 ' + (135 - (i - 1) * 30) + 'h400'"
                stroke="#e3e7ee"
              />
              <g v-for="(s, i) in series" :key="i">
                <polyline
                  fill="none"
                  stroke-width="2.5"
                  :stroke="palette[i % 6]"
                  :points="s.map((m) => xpos(m.time_bucket) + ',' + ypos(m.value!)).join(' ')"
                />
                <circle
                  v-for="p in s"
                  :key="p.time_bucket"
                  :cx="xpos(p.time_bucket)"
                  :cy="ypos(p.value!)"
                  r="3.5"
                  fill="white"
                  stroke-width="2"
                  :stroke="palette[i % 6]"
                >
                  <title>
                    {{ rows[i].plan_title }} · {{ p.time_bucket }} ·
                    {{ fmt(p) }}
                  </title>
                </circle>
              </g>
              <text x="30" y="157">{{ c.available_time_buckets[0] }}</text>
              <text x="430" text-anchor="end" y="157">
                {{ c.available_time_buckets.at(-1) }}
              </text>
            </svg>
          </section>
          <section class="panel">
            <h3 class="row"><Workflow />环节工作量</h3>
            <table>
              <thead>
                <tr>
                  <th>环节</th>
                  <th>事件数</th>
                  <th>人工操作</th>
                  <th>等待（分）</th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="s in c.stage_distribution.find((x) => x.run_id === ws.runId)?.stages"
                  :key="s.stage"
                >
                  <td>{{ stageName(s.stage) }}</td>
                  <td>{{ s.event_count }}</td>
                  <td>{{ s.human_ops }}</td>
                  <td>{{ s.total_wait_minutes.toFixed(1) }}</td>
                </tr>
              </tbody>
            </table>
          </section>
          <section class="panel">
            <h3 class="row"><Lightbulb />主要差异 <small>所选方案相对基线</small></h3>
            <div v-for="k in keys" :key="k" class="row diff">
              <span>{{ titles[k] }}</span><b class="ml">{{
                change(metric(current, k), metric(baseline, k))
              }}</b>
            </div>
          </section>
        </div>
      </template></template
    >
  </div>
  <Modal v-if="condition" title="指标计算口径" @close="condition = false"
    ><p>{{ current?.plan_title }} · {{ category || '全部任务' }}</p>
    <div
      v-for="m in activeRows.find((r) => r.run_id === current?.run_id)?.metrics"
      :key="m.metric_key"
    >
      <b>{{ titles[m.metric_key] }} · {{ m.sample_count }} 个样本</b>
      <p>{{ m.missing_reason || m.calculation_basis }}</p>
      <small v-if="m.metric_key === 'relative_human_load'"
        >100% 表示与基线所用人工工时相同，无法据此判断员工是否满负荷。</small
      >
      <small v-if="m.metric_key === 'operating_cost'"
        >按实际人工工时及 AI 处理次数估算，未计入整班排班费用。</small
      >
    </div></Modal
  >
</template>
<style scoped>
.focus {
  margin: 0.5rem 0;
  color: #40597a;
  font-size: 0.89rem;
  line-height: 1.55;
}
.priority h4:after {
  content: '';
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: #c37931;
}
.load-inputs input {
  width: 5rem;
}

.load-inputs {
  overflow-x: auto;
  margin: 1rem 0;
}
.load-inputs input {
  max-width: 7rem;
  min-width: 4.5rem;
}
.conditions {
  margin-bottom: 1rem;
}
.conditions label {
  max-width: 20rem;
  margin-block: 0.8rem;
}
.fields {
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 11rem), 1fr));
}
</style>
