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
import { useApp, useWorkspace } from './store';
import { post, statuses, date, type Trial } from './api';
import { stageName, keys, titles, fmt, metric, palette, change } from './metrics';
import Modal from './Modal.vue';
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
  count = ref(50),
  cost = ref(60),
  aiCost = ref(0.12),
  hours = ref(8),
  seed = ref(42),
  setup = ref(!ws.trial),
  key = ref('response_time_minutes'),
  condition = ref(false);
const c = computed(() => ws.comparison),
  rows = computed(() => c.value?.summary || []),
  baseline = computed(() => rows.value.find((s) => s.is_baseline)),
  current = computed(() => rows.value.find((s) => s.run_id === ws.runId) || rows.value[0]);
watch(
  mid,
  () => {
    ids.value = choices.value.slice(0, 3).map((p) => p.id);
    base.value = ids.value[0] || '';
  },
  { immediate: true },
);
watch(ids, () => {
  if (!ids.value.includes(base.value)) base.value = ids.value[0] || '';
});
const running = computed(() => ['running', 'queued'].includes(ws.trial?.status || ''));
let timer: number;
watch(
  () => [ws.trial?.id, ws.trial?.status, ws.trial?.completed_runs],
  () => {
    clearTimeout(timer);
    if (!running.value) return;
    const id = ws.trial!.id;
    const poll = async () => {
      if (ws.trial?.id === id) await ws.selectTrial(id);
    };
    timer = window.setTimeout(() => poll().catch(app.fail), 1300);
  },
  { immediate: true },
);
onUnmounted(() => clearTimeout(timer));
async function start() {
  const m = ws.models.find((v) => v.id === mid.value);
  if (!m || !ids.value.length) return;
  ws.busy = true;
  try {
    const workloads = [...new Set(m.content.rules.map((r) => r.task_type))].map((task_type) => ({
      task_type,
      business_category: task_type,
      count: count.value,
      base_human_minutes: 8,
      base_ai_minutes: 1,
    }));
    const snap = await post<{ id: string }>(ws.root + '/snapshots', {
      model_version_id: m.id,
      conditions: {
        seed: seed.value,
        workloads,
        horizon_minutes: hours.value * 60,
        unit_costs: { human_hourly_cost: cost.value, default_ai_unit_cost: aiCost.value },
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
      <small v-else>相同的业务模型、输入快照与指标口径</small
      ><span v-if="app.engine === 'mock'" class="chip warm">演示数据</span>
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
              <Layers />{{ p.title }}<input type="checkbox" v-model="ids" :value="p.id" class="ml" />
            </h4>
            <p>{{ p.change_note || '方案版本 V' + p.version }}</p>
            <small>V{{ p.version }} · {{ date(p.saved_at) }}</small></label
          >
        </div>
      </section>
      <section class="panel">
        <h3 class="row"><SlidersHorizontal />共同输入条件</h3>
        <div class="grid fields">
          <label
            >基线方案<select v-model="base" aria-label="基线方案" required>
              <option v-for="p in choices.filter((p) => ids.includes(p.id))" :value="p.id" :key="p.id">
                {{ p.title }}
              </option>
            </select></label
          ><label>每类任务数<input required v-model="count" type="number" min="1" max="2000" /></label>
          <label
            >到达时段（小时）<input required v-model="hours" type="number" min="1" max="24" /></label
          ><label
            >人工成本（元 / 小时）<input required type="number" min="0" step="0.01" v-model="cost"
          /></label>
          <label
            >默认 AI 单价（元 / 次）<input
              required
              type="number"
              min="0"
              step="0.01"
              v-model="aiCost" /></label
          ><label>随机种子<input type="number" required min="0" v-model="seed" /></label>
        </div>
        <p class="hint">
          演示输入按每类任务人工处理 8 分钟、AI 处理 1 分钟估算。若方案已指定 AI
          单价，优先使用方案配置。
        </p>
        <div class="row">
          <button type="button" v-if="ws.trial" class="btn" @click="setup = false">返回结果</button
          ><button class="primary ml" :disabled="!ids.length || ws.busy"><Play />开始对比</button>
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
          ><button class="btn ml" @click="ws.selectTrial(ws.trial!.id)">刷新进度</button>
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
            <button class="ml textbutton" @click="condition = true">查看计算口径</button>
          </div>
          <div class="grid metrics">
            <button
              class="metric"
              :class="{ selected: key === k }"
              v-for="(k, i) in keys"
              :key="k"
              @click="key = k"
            >
              <h4 class="row">
                <component :is="[Clock3, CircleCheck, Layers, UsersRound, Coins][i]" />{{ titles[k] }}
              </h4>
              <div
                v-for="(r, j) in rows"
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
              ><i :style="{ background: palette[i % 6] }"></i>{{ i + 1 }} · {{ r.plan_title }}</small
            >
          </div>
        </section>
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
                ><small>{{ ['响应时长', '解决率', '操作量', '人工负荷', '运营成本'][i] }}</small>
              </div>
            </div>
          </section>
          <section class="panel">
            <h3 class="row">
              <TrendingUp />关键指标趋势<select class="ml auto" v-model="key">
                <option v-for="k in keys" :key="k" :value="k">{{ titles[k] }}</option>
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
                  <title>{{ rows[i].plan_title }} · {{ p.time_bucket }} · {{ fmt(p) }}</title>
                </circle>
              </g>
              <text x="30" y="157">{{ c.available_time_buckets[0] }}</text>
              <text x="430" text-anchor="end" y="157">{{ c.available_time_buckets.at(-1) }}</text>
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
    ><div v-for="m in current?.metrics" :key="m.metric_key">
      <b>{{ titles[m.metric_key] }} · {{ m.sample_count }} 个样本</b>
      <p>{{ m.missing_reason || m.calculation_basis }}</p>
    </div></Modal
  >
</template>
