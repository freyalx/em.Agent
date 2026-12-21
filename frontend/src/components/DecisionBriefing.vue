<script setup lang="ts">
import EvidenceBadges from './EvidenceBadges.vue';
import { ref, watch } from 'vue';
import { useRouter } from 'vue-router';
import { api, post, type Trial } from '../api';
import { useWorkspace } from '../store';
import Modal from './Modal.vue';
const tab = ref(0);
type Base = { plan_title: string; run_id: string; evidence_ids: string[] };
type Retest = {
  base_plan_version_id: string;
  single_change: { path: string; old_value: number; new_value: number; reason: string };
};
type Finding = {
  kind: string;
  observation: string;
  hypothesis: string;
  evidence_ids: string[];
  suggested_retest: Retest | null;
};
type Insights = {
  allocation_actuals: (Base & {
    task_type: string;
    target_share: number | null;
    actual_share: number;
    ai_count: number;
    total: number;
    seed: number;
  })[];
  human_ops_breakdown: (Base & {
    manual: number;
    handoff: number;
    review: number;
    other: number;
    total: number;
    verified: boolean;
  })[];
  cost_perspectives: (Base & {
    currency: string;
    operating_cost: number | null;
    shift_budget: number | null;
    released_hours: number | null;
    human_cost: number | null;
    ai_charge: number | null;
    shift_payroll: number | null;
    missing_reason: string | null;
  })[];
  key_findings: Finding[];
  decision_matrix: (Base & {
    goal: string;
    reason: string;
    alternatives: string[];
    assumptions: string;
    pilot: string;
  })[];
  evidence_bank: Record<
    string,
    {
      metrics?: Record<string, number | null>;
      source: string;
      task_id?: string;
      plan_title: string;
    }
  >;
};
const props = defineProps<{ category?: string }>();
const ws = useWorkspace(),
  router = useRouter();
function name(row: Base) {
  const l = ws.runLabel(
    row.run_id,
    row.plan_title,
    data.value?.allocation_actuals.filter((a) => a.run_id === row.run_id),
  );
  return [l.title, l.badge].filter(Boolean).join(' · ');
}
const data = ref<Insights>(),
  error = ref(''),
  pending = ref<Retest>(),
  sending = ref(false);
function number(n: number | null, factor = 1) {
  return n == null ? '—' : Number((n * factor).toFixed(2));
}
watch(
  () => [ws.trial?.id, props.category],
  async (_, __, cleanup) => {
    let live = true;
    cleanup(() => (live = false));
    data.value = undefined;
    tab.value = 0;
    pending.value = undefined;
    error.value = '';
    if (!ws.trial) return;
    try {
      const result = await api<Insights>(
        'experiments/' +
          ws.trial.id +
          '/insights' +
          (props.category ? '?business_category=' + encodeURIComponent(props.category) : ''),
      );
      if (live) data.value = result;
    } catch (e) {
      if (live) error.value = (e as Error).message;
    }
  },
  { immediate: true },
);
async function start() {
  if (!ws.trial || !pending.value || sending.value || ws.busy) return;
  sending.value = true;
  ws.busy = true;
  error.value = '';
  try {
    const trial = await post<Trial>('experiments/' + ws.trial.id + '/retests', pending.value);
    pending.value = undefined;
    ws.compareSetup.setupMode = false;
    await ws.refresh({ type: 'experiment', id: trial.id });
    ws.busy = false;
    await router.push('/projects/' + ws.project!.id + '/4');
  } catch (e) {
    error.value = (e as Error).message;
  } finally {
    ws.busy = false;
    sending.value = false;
  }
}
</script>
<template>
  <div class="stack insights">
    <p class="error" v-if="error">{{ error }}</p>
    <template v-if="data">
      <header class="panel stack">
        <h3>决策简报 · {{ category || '全部任务' }}</h3>
        <div class="kpis">
          <div v-for="c in data.cost_perspectives" :key="c.run_id">
            <b>{{ name(c) }}</b>
            <strong
              >{{
                number(
                  data.evidence_bank[c.evidence_ids[0]]?.metrics?.response_time_minutes ?? null,
                )
              }}
              分钟</strong
            >
            <small>平均办结 · 运营成本 {{ number(c.operating_cost) }} {{ c.currency }}</small>
          </div>
        </div>
        <nav aria-label="简报分层">
          <button
            v-for="(title, index) in [
              '概览',
              '核心发现 (' + data.key_findings.length + ')',
              '决策建议与复验',
              '局限与边界',
              '证据库 (' + Object.keys(data.evidence_bank).length + ')',
            ]"
            :key="index"
            :aria-pressed="tab === index"
            @click="tab = index"
          >
            {{ title }}
          </button>
        </nav>
      </header>
      <section v-if="tab === 1" class="panel stack">
        <h3>核心发现</h3>
        <p v-if="!data.key_findings.length">当前可比记录中未发现反向变化。</p>
        <article v-for="(f, i) in data.key_findings" :key="i" class="observation">
          <b>已观测</b> {{ f.observation }}
          <p>待复验假设 · {{ f.hypothesis }}</p>
          <EvidenceBadges :ids="f.evidence_ids" :bank="data.evidence_bank" />
          <button
            v-if="f.suggested_retest"
            class="btn ml"
            :disabled="ws.busy || ws.answering"
            @click="pending = f.suggested_retest"
          >
            验证这个原因（启动受控复验）
          </button>
        </article>
      </section>
      <section v-else-if="tab === 4" class="panel stack">
        <h3>证据库</h3>
        <p>点击编号展开当前筛选范围的证据，原始字段保留完整精度。</p>
        <EvidenceBadges :ids="Object.keys(data.evidence_bank)" :bank="data.evidence_bank" />
      </section>
      <section v-else-if="tab === 3" class="panel stack">
        <h3>局限与边界</h3>
        <p>
          结论仅针对本轮的输入快照、随机种子与已完成方案。按任务筛选后不分摊整班工资。实际分流可能偏离目标比例。
        </p>
        <p>
          等待差异与人工操作构成是观测结果。原因仍需用同一快照、只改变一个字段进行复验。释放工时不等于现金节省。
        </p>
        <p v-for="c in data.cost_perspectives.filter((x) => x.missing_reason)" :key="c.run_id">
          {{ name(c) }} · {{ c.missing_reason }}
        </p>
        <p v-if="data.decision_matrix.length">{{ data.decision_matrix[0].assumptions }}</p>
      </section>
      <section v-else-if="tab === 2" class="panel stack">
        <h3>面向管理层的综合决策建议</h3>
        <div class="scroll-table">
          <table>
            <thead>
              <tr>
                <th>决策目标</th>
                <th>建议试点</th>
                <th>理由与依据</th>
                <th>其他选择</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="m in data.decision_matrix" :key="m.goal">
                <th>{{ m.goal }}</th>
                <td>{{ name(m) }}</td>
                <td>
                  {{ m.reason }} <EvidenceBadges :ids="m.evidence_ids" :bank="data.evidence_bank" />
                </td>
                <td>{{ m.alternatives.join('；') || '无其他可比方案' }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <p v-if="data.decision_matrix.length">
          {{ data.decision_matrix[0].assumptions }}{{ data.decision_matrix[0].pilot }}
        </p>
        <p v-else>缺少可用于推荐的完整指标。</p>

        <template v-for="(f, i) in data.key_findings" :key="i">
          <article v-if="f.suggested_retest">
            {{ f.hypothesis }}
            <button
              class="btn ml"
              :disabled="ws.busy || ws.answering"
              @click="pending = f.suggested_retest"
            >
              验证这个原因（启动受控复验）
            </button>
          </article>
        </template>
      </section>
      <template v-else>
        <section class="panel stack">
          <h3>三口径成本</h3>
          <div class="cost-grid">
            <article v-for="c in data.cost_perspectives" :key="c.run_id">
              <b>{{ name(c) }}</b>
              <p>
                模拟工时运营成本 <strong>{{ number(c.operating_cost) }} {{ c.currency }}</strong>
              </p>
              <small>人工 {{ number(c.human_cost) }} + AI {{ number(c.ai_charge) }}</small>
              <p>
                固定整班排班预算 <strong>{{ number(c.shift_budget) }} {{ c.currency }}</strong>
              </p>
              <small>整班工资 {{ number(c.shift_payroll) }} + AI {{ number(c.ai_charge) }}</small>
              <p>
                AI 释放人工工时 <strong>{{ number(c.released_hours) }} 小时</strong>
              </p>
              <small v-if="c.missing_reason">{{ c.missing_reason }}</small>
            </article>
          </div>
          <small
            >以基线人工工时为参照，释放工时不等于直接节省现金工资。整班工资不含班后加班费。按任务筛选时不分摊整班工资。—
            表示缺少依据或不适用。</small
          >
        </section>
        <section class="panel stack">
          <h3>目标与实际 AI 分担比例</h3>
          <div class="scroll-table">
            <table>
              <thead>
                <tr>
                  <th>方案</th>
                  <th>任务</th>
                  <th>目标</th>
                  <th>实际</th>
                  <th>分流 / 来单</th>
                  <th>种子</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="a in data.allocation_actuals" :key="a.run_id + a.task_type">
                  <td>{{ name(a) }}</td>
                  <td>{{ a.task_type }}</td>
                  <td>{{ number(a.target_share, 100) }}%</td>
                  <td>{{ number(a.actual_share, 100) }}%</td>
                  <td>{{ a.ai_count }} / {{ a.total }}</td>
                  <td>{{ a.seed }}</td>
                </tr>
              </tbody>
            </table>
          </div>
          <small>按种子逐单随机抽样，实际分担比例可能偏离配置目标。</small>
          <h3>人工操作构成拆解</h3>
          <div class="scroll-table">
            <table>
              <thead>
                <tr>
                  <th>方案</th>
                  <th>纯人工处理</th>
                  <th>AI 转人工接手</th>
                  <th>AI 经手强制复核</th>
                  <th>其他</th>
                  <th>总次数</th>
                  <th>核验</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="o in data.human_ops_breakdown" :key="o.run_id">
                  <td>{{ name(o) }}</td>
                  <td>{{ o.manual }}</td>
                  <td>{{ o.handoff }}</td>
                  <td>{{ o.review }}</td>
                  <td>{{ o.other }}</td>
                  <td>
                    <strong>{{ o.total }}</strong>
                  </td>
                  <td>{{ o.verified ? '一致' : '待核查' }}</td>
                </tr>
              </tbody>
            </table>
          </div>
          <small v-if="!data.human_ops_breakdown.length">缺少可核对的运行事件。</small>
        </section>
      </template></template
    >
    <Modal v-if="pending" title="确认单因素复验" @close="pending = undefined">
      <p>
        {{
          ws.trial?.runs.find((r) => r.plan_version_id === pending?.base_plan_version_id)
            ?.plan_title
        }}
      </p>
      <p>{{ pending.single_change.reason }}</p>
      <strong
        >{{ pending.single_change.path }} · {{ pending.single_change.old_value }} →
        {{ pending.single_change.new_value }}</strong
      >
      <p>使用本轮完整输入快照，与原方案直接比较。确认后将生成定版复验方案并启动仿真。</p>
      <p class="error" v-if="error">{{ error }}</p>
      <button class="primary" :disabled="sending" @click="start">确认启动复验</button>
    </Modal>
  </div>
</template>
<style scoped>
.kpis {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 150px), 1fr));
  gap: 8px;
}
.kpis div {
  display: grid;
  gap: 4px;
  padding: 12px;
  background: #edf4fb;
  border-radius: 12px;
  overflow-wrap: anywhere;
}
.kpis strong {
  font-size: 1.15rem;
  color: #244e7b;
}
nav {
  display: flex;
  gap: 5px;
  flex-wrap: wrap;
}
nav button {
  padding: 7px 10px;
  border-radius: 10px;
  color: #364d6e;
  font-size: 0.9rem;
  background: #f1f4f9;
}
nav button[aria-pressed='true'] {
  background: #36557d;
  color: white;
}

.insights,
.scroll-table {
  min-width: 0;
  max-width: 100%;
}
.scroll-table {
  overflow: auto;
}
table {
  width: 100%;
  border-collapse: collapse;
}
td,
th {
  min-width: 88px;
  padding: 10px;
  text-align: left;
  border-bottom: 1px solid #dae3ec;
  white-space: normal;
  overflow-wrap: anywhere;
}
.cost-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 235px), 1fr));
  gap: 12px;
}
article {
  padding: 14px;
  background: #f3f7fc;
  border-radius: 12px;
  overflow-wrap: anywhere;
}
article p {
  margin: 8px 0;
}
.observation {
  border-left: 3px solid #c77a2b;
  background: #fff7ec;
}
</style>
