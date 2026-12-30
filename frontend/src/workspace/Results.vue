<script setup lang="ts">
import InfoTip from '../components/InfoTip.vue';
import { retestQuestion, retestSummary } from '../domain/planLabel';
import ResultViews from '../components/ResultViews.vue';
import { ref, computed, inject, watch, onUnmounted, toRef } from 'vue';
import { api, all, post, date, statuses, type Comparison, type Report } from '../api';
import { useApp, useWorkspace } from '../store';
import InsightText from '../components/InsightText.vue';
import { loadInsights, measures, mins, metricTitle, type Insights } from '../domain/insights';
import { ENGINE_NAME, stageName, executionLabel, sanitizeEngineText } from '../domain/metrics';
import InputNote from './InputNote.vue';
import Modal from '../components/Modal.vue';
import ReportView from '../components/ReportView.vue';
import { Sparkles, ChartColumnIncreasing, Search, ShieldCheck } from '@lucide/vue';
const props = defineProps<{ step: number }>();
const ws = useWorkspace(),
  app = useApp();
const discuss = inject<(text?: string, sources?: boolean) => Promise<void>>('discuss')!;
const trial = computed(() => ws.trial),
  c = computed(() => ws.comparison);
const setup = computed({
  get: () => props.step === 4 && ws.compareSetup.setupMode,
  set: (value: boolean) => {
    ws.compareSetup.setupMode = value;
  },
});
const frozen = computed(() => ws.choices);
const base = computed({
    get: () => ws.compareSetup.baselineId,
    set: (id: string) => {
      ws.compareSetup.baselineId = id;
    },
  }),
  category = toRef(ws, 'comparisonCategory'),
  detail = ref(''),
  note = ref(''),
  reconnect = ref(false);
const disabled = computed(() => ws.busy || ws.answering);
const report = ref<Report>(),
  saving = ref(false);
const blocked = computed(() => frozen.value.length < 2);
const focus = computed(() => trial.value?.snapshot?.conditions.extra_conditions?.topic);
const runs = computed(() => trial.value?.runs.filter((r) => r.status === 'completed') || []);
const active = computed(() => runs.value.find((r) => r.id === ws.runId));
const finished = computed(() => trial.value?.status === 'completed');
watch(
  setup,
  (preparing) => {
    if (preparing) category.value = '';
  },
  { immediate: true },
);
watch(category, () => (detail.value = ''));
const versionName = ws.runTitle;
const analysis = computed(() =>
  trial.value && c.value
    ? measures(
        trial.value,
        { ...c.value, stage_distribution: slice.value?.stage_distribution || [] },
        category.value,
      )
    : undefined,
);
const featured = computed(() => analysis.value?.top || []);
const chart = computed(
  () => analysis.value?.series.find((s) => s.key === detail.value) || featured.value[0],
);
const evidenceBank = ref<Insights['evidence_bank']>();
watch(
  [trial, category, finished],
  async ([current, scope, ready], _, cleanup) => {
    evidenceBank.value = undefined;
    if (!current || !ready) return;
    let stale = false;
    cleanup(() => (stale = true));
    try {
      const data = await loadInsights(current, scope);
      if (!stale) evidenceBank.value = data.evidence_bank;
    } catch {
      // Keep the analysis readable even if evidence is unavailable.
    }
  },
  { immediate: true },
);
const insight = computed(() =>
  [...ws.conversation]
    .reverse()
    .find(
      (m) =>
        m.status === 'done' &&
        m.role === 'assistant' &&
        m.context?.step === props.step &&
        m.context.experiment_id === trial.value?.id &&
        m.context.run_id === ws.runId &&
        (m.context.comparison?.business_category || '') === category.value,
    ),
);
const subset = ref<Comparison>();
const slice = computed(() => (category.value ? subset.value : c.value));
const stages = computed(() =>
  [...(slice.value?.stage_distribution.find((x) => x.run_id === ws.runId)?.stages || [])].sort(
    (a, b) => b.total_wait_minutes - a.total_wait_minutes,
  ),
);
const worst = computed(() => stages.value.find((x) => x.longest_wait_task_id));
const distribution = computed(() =>
  slice.value?.stage_distribution.find((x) => x.run_id === ws.runId),
);
const engine = computed(() => executionLabel(trial.value?.runs));
const source = computed(() => trial.value?.snapshot?.conditions);
const comparisonText = computed(
  () =>
    featured.value
      .map(
        (s) =>
          s.label +
          ' · ' +
          s.samples
            .map((a) => versionName(a.row.run_id, a.row.plan_title) + ' ' + a.formatted)
            .join('，'),
      )
      .join('。') + '。',
);
type Evidence = {
  event_id: string;
  task_id: string;
  task_type: string;
  seq: number;
  event_type: string;
  stage: string;
  wait_minutes: number;
  work_minutes: number;
  timestamp_minutes: number;
};
const events = ref<Evidence[]>([]);
const eventNames: Record<string, string> = {
  task_created: '任务进入',
  ai_processed: 'AI 处理',
  human_processed: '人工处理',
  review_queued: '等待复核',
  review_completed: '复核完成',
  rework_triggered: '触发返工',
  handoff_to_human: '转交人工',
  task_completed: '任务办结',
  task_failed: '处理失败',
};
const address = computed(() => 'experiments/' + trial.value?.id);
const evidence = computed(
  () =>
    events.value.find((e) => e.wait_minutes > 0 && e.stage === worst.value?.stage) ||
    events.value.at(-1),
);
const finding = ref('');
watch(
  [() => ws.runId, category, finished, setup],
  async () => {
    events.value = [];
    finding.value = '';
    ws.evidenceFilter = {};
    if (setup.value || !active.value) return;
    const id = ws.runId,
      scope = category.value;
    subset.value = undefined;
    if (scope) {
      const filtered = await api<Comparison>(
        address.value + '/comparison?business_category=' + encodeURIComponent(scope),
      );
      if (!live || id !== ws.runId || scope !== category.value) return;
      subset.value = filtered;
    }
    if (props.step !== 5) return;
    const task = worst.value?.longest_wait_task_id;
    const path =
      'runs/' +
      id +
      '/events?page_size=50' +
      (scope ? '&business_category=' + encodeURIComponent(scope) : '');
    const first = task || (await api<{ items: Evidence[] }>(path)).items[0]?.task_id;
    if (!first || id !== ws.runId) return;
    const rows = await all<Evidence>('runs/' + id + '/events?task_id=' + encodeURIComponent(first));
    if (id === ws.runId && live && scope === category.value) {
      events.value = rows;
      ws.evidenceFilter = { task_id: first };
    }
  },
  { immediate: true },
);
let live = true,
  timer: number;
watch(
  () => [trial.value?.id, trial.value?.status, trial.value?.completed_runs, setup.value],
  () => {
    clearTimeout(timer);
    if (setup.value || !trial.value || !['queued', 'running'].includes(trial.value.status)) return;
    const id = trial.value.id;
    async function poll() {
      if (!live || setup.value || id !== ws.trial?.id) return;
      try {
        await ws.selectTrial(id);
        reconnect.value = false;
      } catch {
        reconnect.value = true;
        if (live) timer = window.setTimeout(poll, 3300);
      }
    }
    timer = window.setTimeout(poll, 1500);
  },
  { immediate: true },
);
watch(
  () => trial.value?.id,
  () => {
    category.value = '';
    detail.value = '';
    if (!active.value)
      ws.runId = (runs.value.find((r) => !r.is_baseline) || runs.value[0])?.id || ws.runId;
  },
);
onUnmounted(() => {
  live = false;
  clearTimeout(timer);

  if (!ws.guided) ws.comparisonCategory = '';
  ws.evidenceFilter = {};
});
async function interpret() {
  await discuss(
    trial.value?.parent_experiment_id
      ? retestQuestion
      : props.step === 4
        ? '对照本次课题，哪种方案更接近目标？用记录中的具体差异和代价回答，说明哪些结果还缺证据。'
        : '请结合本轮方案、任务记录和环节统计，解释最影响业务目标的差异，区分事实与待验证原因，建议如何验证。',
  );
}
async function next() {
  if (!runs.value.length) {
    app.tell('请先完成一次对比');
    return false;
  }
  return true;
}
function saveReport() {
  if (!runs.value.length) {
    app.tell('请先完成一次对比');
    return;
  }
  note.value = [
    category.value ? '本次分析范围为' + category.value + '。' : '',
    trial.value?.parent_experiment_id && !category.value
      ? retestSummary(trial.value, c.value, ws.trialModel)
      : comparisonText.value,
    insight.value?.text ? '解读 · ' + sanitizeEngineText(insight.value.text) : '',
  ]
    .filter(Boolean)
    .join('\n');
  saving.value = true;
}
async function writeReport() {
  if (ws.busy || !note.value.trim()) return;
  ws.busy = true;
  try {
    const ids = runs.value.map((x) => x.id);
    const notes = await all<{ id: string; run_id: string }>(address.value + '/findings');
    report.value = await post<Report>(address.value + '/reports', {
      title: ws.project!.name + ' · 复盘报告',
      summary_text: note.value,
      run_ids: ids,
      finding_ids: notes.filter((x) => ids.includes(x.run_id)).map((x) => x.id),
    });
    void ws.refreshReportCount();
    saving.value = false;
  } finally {
    ws.busy = false;
  }
}
async function saveEvidence() {
  if (!evidence.value || ws.busy || finding.value) return;
  ws.busy = true;
  try {
    const { event_id, task_id, seq, stage, task_type, work_minutes, wait_minutes } = evidence.value;
    const content =
      task_type +
      ' · ' +
      stageName(stage) +
      '，处理 ' +
      mins(work_minutes) +
      '，等待 ' +
      mins(wait_minutes);
    await post(address.value + '/findings', {
      run_id: ws.runId,
      evidence_ref: { event_id, task_id, seq, stage },
      content,
    });
    finding.value = content;
    app.tell('已加入复盘发现');
  } finally {
    ws.busy = false;
  }
}
defineExpose({ next, saveReport });
</script>
<template>
  <div class="guide">
    <section v-if="setup" class="brief">
      <div class="row wrap">
        <div class="kicker"><ChartColumnIncreasing />本轮对比</div>
        <button v-if="trial" :disabled="disabled" class="btn ml" @click="setup = false">
          返回已有结果
        </button>
      </div>
      <h2>{{ ws.project?.draft.question || '选择要评估的方案' }}</h2>
      <p v-if="blocked">请先在同一业务模型下定版两套方案。</p>
      <template v-else>
        <div class="people">
          <span
            v-for="p in frozen.filter((x) => ws.compareSetup.selectedPlans.includes(x.id))"
            :key="p.id"
            >{{ ws.choiceTitle(p) }}{{ p.id === base ? ' · 参照' : '' }}</span
          >
        </div>
        <details>
          <summary>选择方案与参照</summary>
          <label v-for="p in frozen" :key="p.id" class="row"
            ><input
              type="checkbox"
              v-model="ws.compareSetup.selectedPlans"
              :disabled="
                disabled ||
                (ws.compareSetup.selectedPlans.length >= 4 &&
                  !ws.compareSetup.selectedPlans.includes(p.id))
              "
              :value="p.id"
            />{{ ws.choiceTitle(p) }}</label
          >
          <select class="auto" v-model="base" :disabled="disabled" aria-label="参照方案">
            <option
              v-for="p in frozen.filter((x) => ws.compareSetup.selectedPlans.includes(x.id))"
              :value="p.id"
              :key="p.id"
            >
              {{ ws.choiceTitle(p) }}
            </option>
          </select>
        </details>
        <InputNote />
        <template v-if="ws.compareSetup.loads.some((t) => t.count !== '')">
          <div v-for="a in ws.compareSetup.loads" :key="a.task_type" class="key-value">
            <b>{{ a.task_type }}</b><span
              >{{ a.count }} 件 · 人工 {{ a.base_human_minutes }} 分钟
              <template v-if="a.enabled">
                · AI {{ a.base_ai_minutes }} 分钟 · 转人工 {{ a.error }}%</template
              >
              · 复核 {{ a.review_minutes }} 分钟</span
            >
          </div>
          <p>
            {{ ws.compareSetup.hours }} 小时 · 人工
            {{ ws.compareSetup.cost === '' ? '未提供' : ws.compareSetup.cost }} 元/小时 · AI
            {{ ws.compareSetup.aiCost === '' ? '未提供' : ws.compareSetup.aiCost }} 元/次 · 随机种子
            {{ ws.compareSetup.seed }}
          </p>
        </template>
        <p v-else>
          提供业务量、各类任务的耗时和已知费用。助手会按分工整理所需条件，缺少的数据可以直接在对话中补充。
        </p>
        <div class="actions row wrap">
          <button
            class="primary"
            :disabled="disabled"
            @click="
              discuss(
                '从对话和资料整理本轮运行条件。按业务目标选择最有用的对比指标，给出可保存的运行条件卡。',
                true,
              )
            "
          >
            <Sparkles />{{ ws.compareSetup.inputsConfirmed ? '重新整理条件' : 'AI 整理运行条件' }}
          </button>
          <button class="btn" @click="discuss()">补充业务数据</button>
        </div>
      </template>
    </section>
    <section v-else-if="!trial || !c" class="brief">请先在模拟对比中运行方案。</section>
    <template v-else>
      <section class="brief result-shell">
        <ResultViews :key="trial.id" :step="step" :category="category">
          <template #filters>
            <div class="kicker">
              <component :is="step === 4 ? ChartColumnIncreasing : Search" />{{
                step === 4 ? '方案差异' : '运行证据'
              }}
            </div>
            <select
              class="ml auto"
              :disabled="disabled"
              :value="trial.id"
              aria-label="切换对比"
              @change="ws.selectTrial(($event.target as HTMLSelectElement).value)"
            >
              <option v-for="r in ws.trials" :key="r.id" :value="r.id">
                {{ r.title || '复验' }} · {{ date(r.created_at) }}
              </option>
            </select>
            <button
              v-if="step === 4"
              class="btn"
              @click="
                category = '';
                setup = true;
              "
              :disabled="disabled"
            >
              新建对比
            </button>
            <template v-if="runs.length"
              ><select
                class="auto"
                aria-label="分析方案"
                v-model="ws.runId"
                :disabled="ws.answering"
              >
                <option v-for="r in runs" :key="r.id" :value="r.id">
                  {{ versionName(r.id, r.plan_title)
                  }}{{
                    r.is_baseline && !versionName(r.id, r.plan_title).includes('参照')
                      ? ' · 参照'
                      : ''
                  }}
                </option>
              </select>
              <select
                class="auto"
                aria-label="按业务类型查看"
                v-model="category"
                :disabled="ws.answering"
              >
                <option value="">全部任务</option>
                <option v-for="x in c.available_business_categories" :key="x" :value="x">
                  {{ x }}
                </option>
              </select>
            </template>
          </template>
          <template #context>
            <details class="result-question">
              <summary>本轮课题</summary>
              {{ focus?.question || trial.title }} · {{ engine }}
            </details>
            <p v-if="!finished">
              {{ reconnect ? '正在重新连接' : statuses[trial.status] }} · 完成
              {{ trial.completed_runs }} / {{ trial.total_runs }} 套方案
            </p>
            <p v-for="r in trial.runs.filter((r) => r.failure_reason)" :key="r.id" class="error">
              {{ r.plan_title }} · {{ sanitizeEngineText(r.failure_reason || '') }}
            </p>
          </template>
        </ResultViews>
        <template v-if="step === 4 && chart">
          <div class="pills">
            <button
              v-for="s in featured"
              :key="s.key"
              :class="{ on: s.key === chart.key }"
              @click="detail = s.key"
            >
              {{ s.label }}
            </button>
            <select class="auto" aria-label="切换指标" v-model="detail">
              <option value="">其他指标</option>
              <option v-for="s in analysis?.series" :key="s.key" :value="s.key">
                {{ s.label }}
              </option>
            </select>
          </div>
          <div class="axis-title">{{ chart.label }} · {{ category || '全部任务' }}</div>
          <div class="barline" v-for="s in chart.samples" :key="s.row.run_id">
            <span>{{ versionName(s.row.run_id, s.row.plan_title) }}</span>
            <div class="bartrack">
              <i
                :class="{ test: !s.row.is_baseline }"
                :style="{
                  width: (chart.max && s.m?.value ? (100 * s.m.value) / chart.max : 0) + '%',
                }"
              ></i>
            </div>
            <strong>{{ s.formatted }}</strong><small>{{ s.difference }}</small>
          </div>
          <p v-if="analysis?.missing.length">
            本范围缺少可比数据 · {{ analysis.missing.join('、') }}
          </p>
        </template>
        <template v-if="step === 5 && active">
          <div class="guide-note" v-if="worst">
            <b
              >{{ stageName(worst.stage) }}的累计等待最长，合计
              {{ mins(worst.total_wait_minutes) }}。</b
            >
            <InfoTip label="等待样本说明"
              >以下为该环节等待最久的一条记录，用于核对过程，不能代表平均情况。</InfoTip
            >
          </div>
          <p v-else>
            {{
              distribution?.stages.length
                ? '记录中未发现排队等待。可检查处理耗时和任务完成情况。'
                : '当前缺少可回放的记录。'
            }}
          </p>
          <div v-if="events.length" class="timeline">
            <h3>{{ events[0].task_type }} · {{ events[0].task_id.replace('task-', '任务 ') }}</h3>
            <div
              v-for="e in events"
              :key="e.seq"
              class="event"
              :class="{ delay: e.wait_minutes > 0 }"
            >
              <span>{{ eventNames[e.event_type] || stageName(e.stage) }}</span>
              <b v-if="e.work_minutes">处理 {{ mins(e.work_minutes) }}</b
              ><strong v-if="e.wait_minutes">排队 {{ mins(e.wait_minutes) }}</strong>
              <small class="ml"
                >+ {{ mins(e.timestamp_minutes - events[0].timestamp_minutes) }}</small
              >
            </div>
            <button class="btn" :disabled="!!finding || ws.busy" @click="saveEvidence">
              {{ finding ? '已加入复盘发现' : '将这条证据加入报告' }}
            </button>
          </div>
        </template>
        <div v-if="runs.length" class="next-reading">
          <div class="kicker"><Sparkles />{{ step === 4 ? '目标达成情况' : '原因分析' }}</div>
          <InsightText
            v-if="insight"
            class="insight"
            :text="sanitizeEngineText(insight.text)"
            :bank="evidenceBank"
          />
          <p v-else-if="ws.answering">助手正在核对本轮指标和任务记录…</p>
          <InsightText
            v-else-if="step === 4"
            class="insight"
            :text="comparisonText"
            :bank="evidenceBank"
          />
          <p v-else>可以请助手对照分工与环节数据，解释差异。</p>
          <div class="actions row wrap">
            <button class="btn" :disabled="disabled" @click="interpret">
              {{ step === 5 ? 'AI 深度复盘解读' : insight ? '重新分析' : '请 AI 分析' }}
            </button>
            <button
              v-if="step === 5"
              class="btn"
              :disabled="disabled"
              @click="
                discuss('结合以上证据给出一张可执行的单因素复验建议，明确要验证的判断和评价指标。')
              "
            >
              设计单因素复验
            </button>
          </div>
        </div>
        <details class="methods" v-if="source">
          <summary><ShieldCheck /> 推演方法与数据来源</summary>
          <p>
            {{ engine }} · 运行时段 {{ source.horizon_minutes }} 分钟 · 随机种子 {{ source.seed }}
          </p>
          <p>{{ source.extra_conditions?.source }}</p>
          <p v-if="engine === ENGINE_NAME">
            平台按同一随机种子生成任务到达时间和分流抽样。{{ ENGINE_NAME }}
            调度岗位智能体。人工任务依到达顺序分给最早空闲的员工，AI
            可并行处理。转人工、复核按分工规则触发。
          </p>
          <p v-else>请核实运行来源。演示数据仅用于展示交互。</p>
          <p>
            推演使用任务分工、容量、处理耗时与复核规则。流程图用于核对业务，图中未配置的环节不参与计算。单次结果只适用于本轮假设，仍需历史记录校准与试点检验。
          </p>
          <p v-if="chart?.samples[0]?.m?.calculation_basis">
            {{ chart.samples[0].m.calculation_basis }}
          </p>
        </details>
      </section>
    </template>
    <Modal v-if="saving" title="核对复盘结论" @close="saving = false"
      ><p>报告将关联本轮已完成方案和选取的证据。</p>
      <textarea rows="7" aria-label="复盘结论" v-model="note"></textarea
      ><button class="primary" @click="writeReport" :disabled="ws.busy || !note.trim()">
        确认保存报告
      </button></Modal
    >
    <Modal document-view v-if="report" title="已保存到我的报告" @close="report = undefined"
      ><ReportView :body="report.body" :report="report"
    /></Modal>
  </div>
</template>
