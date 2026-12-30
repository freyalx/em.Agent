<script setup lang="ts">
import InfoTip from '../components/InfoTip.vue';
import ReusedBaselineBadge from './ReusedBaselineBadge.vue';
import EvidenceBadges from './EvidenceBadges.vue';
import { computed, ref, watch } from 'vue';
import { useRouter } from 'vue-router';
import { loadInsights, type Base, type Insights, type Retest } from '../domain/insights';
import { post, type Trial } from '../api';
import { useWorkspace } from '../store';
import Modal from './Modal.vue';
const tab = ref(0);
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
function decimal(value: number | null) {
  return value == null ? '—' : value.toFixed(2);
}
const metrics = computed(() => {
  const result = data.value;
  if (!result) return [];
  const rows = result.cost_perspectives.map((c) => {
    const e = result.evidence_bank[c.evidence_ids[0]];
    return {
      id: c.run_id,
      title: name(c),
      values: [
        e?.metrics?.response_time_minutes ?? null,
        c.operating_cost,
        e?.wait_minutes ?? null,
      ],
    };
  });
  return ['平均办结', '运营成本', '复核累计等待'].map((title, i) => {
    const values = rows.map((r) => r.values[i]).filter((v): v is number => v != null);
    const best = values.length >= 2 ? Math.min(...values) : null;
    const max = Math.max(0, ...values);
    return {
      title,
      unit: i === 1 ? result.cost_perspectives[0]?.currency : '分钟',
      items: rows.map((r) => {
        const value = r.values[i];
        return {
          id: r.id,
          title: r.title,
          value,
          best: best !== null && value === best,
          width: max && value != null ? (100 * value) / max : 0,
        };
      }),
    };
  });
});
const headlines = computed(() => {
  const result = data.value;
  if (!result) return [];
  const lines = result.decision_matrix
    .filter((m) => ['最短办结时间', '最低运营成本'].includes(m.goal))
    .map((m) => {
      const cost = m.goal === '最低运营成本';
      const row = metrics.value[cost ? 1 : 0];
      const value = row.items.find((x) => x.id === m.run_id)?.value;
      const wait = metrics.value[2].items.find((x) => x.id === m.run_id)?.value;
      return (
        m.goal +
        ' · ' +
        name(m) +
        '（' +
        (value == null ? m.reason : decimal(value) + ' ' + row.unit) +
        (cost && wait != null ? '，复核累计等待 ' + decimal(wait) + ' 分钟' : '') +
        '）'
      );
    });
  return lines.length
    ? lines
    : [result.key_findings[0]?.observation || '缺少可用于推荐的完整指标。'];
});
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
      const result = await loadInsights(ws.trial, props.category);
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
      <nav aria-label="简报分层">
        <button
          v-for="(title, index) in [
            '概览',
            '核心发现 (' + data.key_findings.length + ')',
            '决策建议与复验',
            '数据明细',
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
      <section v-else-if="tab === 5" class="panel stack">
        <h3>证据库</h3>
        <p>点击编号展开当前筛选范围的证据，原始字段保留完整精度。</p>
        <EvidenceBadges :ids="Object.keys(data.evidence_bank)" :bank="data.evidence_bank" />
      </section>
      <section v-else-if="tab === 4" class="panel stack">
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
      <template v-else-if="tab === 0">
        <div class="takeaway">
          <strong v-for="line in headlines" :key="line">{{ line }}</strong>
        </div>
        <div class="metric-grid">
          <article v-for="metric in metrics" :key="metric.title">
            <b>{{ metric.title }} · {{ metric.unit }}</b>
            <div
              class="sample"
              v-for="item in metric.items"
              :key="item.id"
              :class="{ winner: item.best }"
            >
              <small>{{ item.title }}</small>
              <div class="value">
                <strong>{{ decimal(item.value) }}</strong><span v-if="item.best">最低</span>
              </div>
              <div v-if="item.value != null" class="track">
                <div :style="{ width: item.width + '%' }"></div>
              </div>
            </div>
          </article>
        </div>
        <section>
          <h3>
            三口径成本<InfoTip label="三口径成本说明"
              >以基线人工工时为参照，释放工时不等于直接节省现金工资。整班工资不含班后加班费。按任务筛选时不分摊整班工资。—
              表示缺少依据或不适用。</InfoTip
            >
          </h3>
          <div class="cost-grid">
            <article v-for="c in data.cost_perspectives" :key="c.run_id">
              <div class="row wrap">
                <b>{{ name(c) }}</b><ReusedBaselineBadge :run-id="c.run_id" />
              </div>
              <div class="value" title="模拟工时运营成本">
                <strong>{{ decimal(c.operating_cost) }}</strong> {{ c.currency }}
                <InfoTip :label="name(c) + '成本构成'"
                  >模拟工时运营成本：人工 {{ number(c.human_cost) }} + AI
                  {{ number(c.ai_charge) }}。固定整班排班预算：整班工资
                  {{ number(c.shift_payroll) }} + AI {{ number(c.ai_charge) }}。{{
                    c.missing_reason
                  }}</InfoTip
                >
              </div>
              <small
                >整班预算 <b>{{ decimal(c.shift_budget) }} {{ c.currency }}</b></small
              >
              <small
                >释放工时 <b>{{ number(c.released_hours) }} 小时</b></small
              >
            </article>
          </div>
        </section>
      </template>
      <template v-else>
        <section class="panel stack">
          <h3>
            目标与实际 AI 分担比例<InfoTip label="分流抽样说明"
              >按种子逐单随机抽样，实际分担比例可能偏离配置目标。</InfoTip
            >
          </h3>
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
.takeaway {
  display: grid;
  gap: 4px;
  color: var(--ink);
  background: var(--takeaway);
  padding: 14px 18px;
  border-radius: 14px;
  border-left: 4px solid var(--success);
  overflow-wrap: anywhere;
}
.metric-grid,
.cost-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 165px), 1fr));
  gap: 14px;
}
.metric-grid article,
.cost-grid article {
  border-radius: 14px;
  border: 1px solid var(--line);
  background: var(--surface);
  font-size: 0.9rem;
  min-width: 0;
}
.sample {
  margin-top: 12px;
}
.value {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  line-height: 1.35;
  margin: 4px 0;
}
.value strong {
  font-size: 1.5rem;
  font-variant-numeric: tabular-nums;
  color: var(--ink);
}
.value span {
  color: var(--success);
  background: var(--success-soft);
  padding: 2px 7px;
  border-radius: 20px;
  font-size: 0.78rem;
}
.track {
  height: 5px;
  border-radius: 8px;
  background: var(--track);
  overflow: hidden;
}
.track div {
  height: 100%;
  background: var(--series-1);
}
.winner .track div {
  background: var(--series-4);
}
.winner strong {
  color: var(--success);
}
.cost-grid {
  margin-top: 10px;
}
.cost-grid article {
  background: var(--surface-soft);
}
.cost-grid small {
  display: flex;
  justify-content: space-between;
  gap: 4px;
  margin-top: 6px;
  flex-wrap: wrap;
}
.insights small {
  color: var(--sub);
  font-size: 0.82rem;
}
nav {
  display: flex;
  gap: 5px;
  flex-wrap: wrap;
}
nav button {
  padding: 7px 10px;
  border-radius: 10px;
  color: var(--sub);
  font-size: 0.9rem;
  background: var(--surface-soft);
}
nav button[aria-pressed='true'] {
  background: var(--solid);
  color: var(--on-primary);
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
  border-bottom: 1px solid var(--line);
  white-space: normal;
  overflow-wrap: anywhere;
}
article {
  padding: 14px;
  background: var(--surface-soft);
  border-radius: 12px;
  overflow-wrap: anywhere;
}
article p {
  margin: 8px 0;
}
.observation {
  border-left: 3px solid var(--accent);
  background: var(--accent-soft-2);
}
</style>
