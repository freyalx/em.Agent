<script setup lang="ts">
import { retestSummary } from '../../domain/planLabel';
import ResultViews from '../../components/ResultViews.vue';
import { computed, ref, watch } from 'vue';
import {
  Target,
  TrendingUp,
  FileText,
  Layers,
  Network,
  FlaskConical,
  Play,
  Plus,
  Save,
  ArrowLeft,
  ArrowRight,
} from '@lucide/vue';
import { all, api, post, type Trial, type Plan, type Report, date, statuses } from '../../api';
import {
  executionSource,
  stageName,
  titles,
  keys,
  change,
  metric,
  fmt,
} from '../../domain/metrics';
import { useApp, useWorkspace } from '../../store';
import Modal from '../../components/Modal.vue';
import ReportView from '../../components/ReportView.vue';
const eventNames: Record<string, string> = {
  task_created: '收到工单',
  ai_processed: 'AI 处理',
  human_processed: '人工处理',
  review_queued: '等待复核',
  review_completed: '复核完成',
  rework_triggered: '触发返工',
  handoff_to_human: '转交人工',
  task_completed: '办结',
  task_failed: '未办结',
};
function taskName(id: string) {
  return id.replace(/^task-(\d+)$/, '工单 $1');
}
interface Evidence {
  event_type: string;
  task_type: string;
  event_id: string;
  seq: number;
  stage: string;
  task_id: string;
  wait_minutes: number;
  work_minutes: number;
  actor_type: string;
  outcome?: string;
}
interface Finding {
  id: string;
  content: string;
  run_id: string;
  evidence_ref: { stage: string; task_id: string };
}
const emit = defineEmits<{ move: [n: number] }>();
const ws = useWorkspace(),
  app = useApp(),
  runs = computed(() => ws.trial?.runs || []);
const row = computed(() => ws.comparison?.summary.find((r) => r.run_id === ws.runId));
const base = computed(() => ws.comparison?.summary.find((r) => r.is_baseline));
const stages = computed(() =>
  [...(ws.comparison?.stage_distribution.find((s) => s.run_id === ws.runId)?.stages || [])].sort(
    (a, b) => b.total_wait_minutes - a.total_wait_minutes,
  ),
);
const uri = computed(() => 'experiments/' + ws.trial?.id);
const events = ref<Evidence[]>([]),
  findings = ref<Finding[]>([]),
  panel = ref(''),
  ev = ref<Evidence>(),
  text = ref(''),
  title = ref(''),
  report = ref<Report>(),
  err = ref(''),
  page = ref(1),
  total = ref(0),
  plan = ref<Plan>(),
  role = ref(''),
  capacity = ref(1),
  query = ref(''),
  eventType = ref('');
let requestNumber = 0;
const model = computed(() => ws.models.find((m) => m.id === ws.trial?.model_version_id));
const old = computed(
  () =>
    plan.value?.config.role_capacities[role.value] ??
    model.value?.content.capacities[role.value] ??
    0,
);
const done = computed(() => runs.value.some((r) => r.id === ws.runId && r.status === 'completed'));
const summary = computed(
  () =>
    retestSummary(ws.trial, ws.comparison, model.value?.content) ||
    (stages.value[0]?.total_wait_minutes
      ? stageName(stages.value[0].stage) +
        '环节累计等待 ' +
        stages.value[0].total_wait_minutes.toFixed(1) +
        ' 分钟，在所选方案中最长。可结合每条任务记录检查等待原因。'
      : '当前记录未显示明显的环节等待。可对照人工操作量及解决率核实其他差异。'),
);
async function readEvents(n: number) {
  const id = ws.runId;
  query.value = query.value.trim().replace(/^(?:工单\s*)?(\d+)$/, 'task-$1');
  const current = ++requestNumber;
  const res = await api<{ items: Evidence[]; total: number }>(
    'runs/' +
      id +
      '/events?page_size=8&page=' +
      n +
      (eventType.value ? '&event_type=' + encodeURIComponent(eventType.value) : '') +
      (query.value ? '&task_id=' + encodeURIComponent(query.value) : ''),
  );
  if (id === ws.runId && current === requestNumber) {
    ws.evidenceFilter = {
      page: n,
      ...(query.value ? { task_id: query.value } : {}),
      ...(eventType.value ? { event_type: eventType.value } : {}),
    };
    events.value = res.items;
    total.value = res.total;
    page.value = n;
  }
}
watch(
  () => [ws.runId, done.value],
  async () => {
    events.value = [];
    ws.evidenceFilter = {};
    findings.value = [];
    total.value = 0;
    query.value = '';
    eventType.value = '';
    plan.value = undefined;
    if (!done.value || !row.value) return;
    const id = ws.runId;
    const [f, p] = await Promise.all([
      all<Finding>(uri.value + '/findings?run_id=' + id),
      api<Plan>('plans/' + row.value.plan_version_id),
      readEvents(1),
    ]);
    if (id !== ws.runId) return;
    findings.value = f;
    plan.value = p;
    role.value =
      p.config.review_rules.find((r) => r.required)?.reviewer_role_id ||
      model.value?.content.roles[0]?.id ||
      '';
    capacity.value = old.value + 1;
  },
  { immediate: true },
);
function show(value: string) {
  panel.value = value;
  err.value = '';
  text.value = '';
}
function saveReport() {
  if (!done.value) {
    app.tell('请选择已完成的运行记录', true);
    return;
  }
  title.value = ws.project!.name + ' · 复盘报告';
  show('保存报告');
  text.value = summary.value;
}
async function submit() {
  if (ws.busy) return;
  err.value = '';
  ws.busy = true;
  try {
    if (panel.value === '保存报告') {
      const trialUrl = uri.value;
      const completed = runs.value.filter((r) => r.status === 'completed').map((r) => r.id);
      const notes = await all<Finding>(trialUrl + '/findings');
      if (trialUrl !== uri.value) return;
      report.value = await post<Report>(trialUrl + '/reports', {
        title: title.value,
        summary_text: text.value,
        run_ids: completed,
        finding_ids: notes.filter((f) => completed.includes(f.run_id)).map((f) => f.id),
      });
      void ws.refreshReportCount();
      show('已保存到我的报告');
    } else if (panel.value === '记录发现' && ev.value) {
      const { event_id, task_id, seq, stage } = ev.value;
      const f = await post<Finding>(uri.value + '/findings', {
        run_id: ws.runId,
        evidence_ref: { event_id, task_id, seq, stage },
        content: text.value,
      });
      findings.value.unshift(f);
      panel.value = '';
    } else if (panel.value === '配置单因素复验' && plan.value) {
      const trial = await post<Trial>(uri.value + '/retests', {
        base_plan_version_id: plan.value.id,
        compare_with_source: true,
        plan_title:
          plan.value.title +
          ' · ' +
          (model.value?.content.roles.find((r) => r.id === role.value)?.name || '岗位') +
          capacity.value +
          '人',
        title: '容量复验 ' + (ws.trials.length + 1),
        single_change: {
          path: 'role_capacities.' + role.value,
          old_value: old.value,
          new_value: capacity.value,
          reason: text.value,
        },
      });
      ws.plans = await all(ws.root + '/plans');
      await ws.selectTrial(trial.id);
      panel.value = '';
      ws.busy = false;
      emit('move', 4);
    }
  } catch (e) {
    err.value = (e as Error).message;
  } finally {
    ws.busy = false;
  }
}
defineExpose({ saveReport });
</script>
<template>
  <div class="stack review">
    <section class="panel row wrap" v-if="ws.trial">
      <h3 class="row"><Target />当前分析对象</h3>
      <select class="auto" v-model="ws.runId" aria-label="切换分析对象">
        <option v-for="r of runs" :key="r.id" :value="r.id">
          {{ ws.runTitle(r.id, r.plan_title) }} · {{ statuses[r.status] }}
        </option>
      </select>
      <small>基线 · {{ base ? ws.runTitle(base.run_id, base.plan_title) : '无' }}</small>
      <select
        class="ml auto"
        :value="ws.trial.id"
        @change="ws.selectTrial(($event.target as HTMLSelectElement).value)"
        aria-label="对比历史"
      >
        <option v-for="t of ws.trials" :key="t.id" :value="t.id">
          {{ t.title || '复验' }} · {{ date(t.created_at) }}
        </option>
      </select>
    </section>
    <section v-if="!done || !row" class="panel empty">
      <Network />请先选择已完成的对比任务。<button class="btn" @click="emit('move', 4)">
        查看模拟对比
      </button>
    </section>
    <template v-else>
      <ResultViews :key="ws.trial?.id" :step="5" detailed />
      <div class="grid two">
        <section class="panel">
          <h3 class="row"><TrendingUp />相对基线的变化</h3>
          <div v-for="k in keys" :key="k" class="row diff">
            <b>{{ titles[k] }}</b><small
              >{{ fmt(metric(base, k)) }} → {{ fmt(metric(row, k)) }}</small
            ><strong class="ml">{{ change(metric(row, k), metric(base, k)) }}</strong>
          </div>
        </section>
        <section class="panel">
          <h3 class="row">
            <FileText />结论摘要
            <span v-if="ws.trial" class="chip ml">{{
              executionSource(ws.trial.runs.find((r) => r.id === row?.run_id))
            }}</span>
          </h3>
          <p>{{ summary }}</p>
          <div v-if="row.run_id !== base?.run_id && base" class="hint">
            <b>与「{{ ws.runTitle(base.run_id, base.plan_title) }}」相比</b>
            <p>
              人工操作量
              {{
                change(metric(row, 'human_operations'), metric(base, 'human_operations'))
              }}，运营成本
              {{ change(metric(row, 'operating_cost'), metric(base, 'operating_cost')) }}。
            </p>
          </div>
          <p v-for="f in findings" :key="f.id">
            {{ f.content }}
          </p>
        </section>
      </div>
      <div class="grid review-layout">
        <section class="panel">
          <div class="row wrap">
            <h3 class="row"><Layers />任务记录与证据</h3>
            <form class="row wrap ml" @submit.prevent="readEvents(1)">
              <select
                class="auto"
                v-model="eventType"
                aria-label="筛选环节"
                @change="
                  query = '';
                  readEvents(1);
                "
              >
                <option value="">全部环节</option>
                <option v-for="(name, key) in eventNames" :key="key" :value="key">
                  {{ name }}
                </option>
              </select>
              <input
                type="search"
                aria-label="任务编号"
                placeholder="任务编号"
                v-model="query"
                @search="readEvents(1)"
              /><button class="btn">查找</button>
            </form>
          </div>
          <table aria-label="任务记录">
            <thead>
              <tr>
                <th>任务</th>
                <th>类别</th>
                <th>环节</th>
                <th>等待 / 处理（分）</th>
                <th>发现</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="e in events" :key="e.event_id">
                <td :title="e.task_id">
                  <button
                    class="textbutton"
                    @click="
                      eventType = '';
                      query = e.task_id;
                      readEvents(1);
                    "
                  >
                    {{ taskName(e.task_id) }}
                  </button>
                </td>
                <td>{{ e.task_type }}</td>
                <td>{{ eventNames[e.event_type] || stageName(e.stage) }}</td>
                <td>
                  {{ e.wait_minutes.toFixed(1) }} /
                  {{ e.work_minutes.toFixed(1) }}
                </td>
                <td>
                  <button
                    title="记录发现"
                    @click="
                      ev = e;
                      show('记录发现');
                    "
                  >
                    <Plus />
                  </button>
                </td>
              </tr>
            </tbody>
          </table>
          <p v-if="!events.length">没有可用的任务记录。</p>
          <div class="row pagination">
            <button class="icon" :disabled="page === 1" @click="readEvents(page - 1)">
              <ArrowLeft /></button
            >{{ page }} / {{ Math.max(1, Math.ceil(total / 8))
            }}<button class="icon" :disabled="page * 8 >= total" @click="readEvents(page + 1)">
              <ArrowRight />
            </button>
          </div>
        </section>
        <section class="panel">
          <h3 class="row"><Network />各环节累计等待</h3>
          <p class="muted">所有工单的等待时间合计</p>
          <div class="diff row" v-for="s in stages" :key="s.stage">
            <span>{{ stageName(s.stage) }}</span><b class="ml"
              >{{ s.total_wait_minutes.toFixed(1) }} 分</b
            >
          </div>
        </section>
      </div>
      <section class="panel row wrap">
        <h3 class="row"><FlaskConical />单因素复验</h3>
        <span>只调整一个岗位的人数</span
        ><button class="btn ml" :disabled="!plan" @click="show('配置单因素复验')">
          <Play />配置复验</button
        ><button class="btn" @click="saveReport"><Save />保存报告</button>
      </section>
    </template>
  </div>
  <Modal
    :document-view="panel === '已保存到我的报告'"
    v-if="panel"
    :title="panel"
    @close="panel = ''"
  >
    <template v-if="panel === '已保存到我的报告'"
      ><ReportView v-if="report" :body="report.body" :report="report" />
      <RouterLink class="primary" to="/me">查看我的报告</RouterLink></template
    >
    <form v-else @submit.prevent="submit">
      <template v-if="panel === '配置单因素复验'"
        ><label
          >岗位<select v-model="role" @change="capacity = old + 1">
            <option v-for="r in model?.content.roles" :key="r.id" :value="r.id">
              {{ r.name }}
            </option>
          </select></label
        ><label
          >调整后人数（原人数 {{ old }}）<input
            type="number"
            v-model="capacity"
            min="1"
            required /></label
      ></template>
      <label v-if="panel === '保存报告'">标题<input v-model="title" required /></label>
      <div v-if="panel === '记录发现'" class="hint">
        {{ taskName(ev?.task_id || '') }} · {{ ev?.task_type }} ·
        {{ eventNames[ev?.event_type || ''] || stageName(ev?.stage || '') }} · 等待
        {{ ev?.wait_minutes.toFixed(2) }} 分钟
      </div>
      <label
        >{{
          panel === '保存报告'
            ? '复盘摘要'
            : panel === '记录发现'
              ? '观察到的现象'
              : '调整原因（选填）'
        }}<textarea v-model="text" :required="panel !== '配置单因素复验'" rows="4" />
      </label>
      <button
        class="primary"
        :disabled="ws.busy || (panel === '配置单因素复验' && old === capacity)"
      >
        {{ panel === '配置单因素复验' ? '确认启动复验' : '确认保存' }}
      </button>
    </form>
    <p v-if="err" class="error">{{ err }}</p>
  </Modal>
</template>
