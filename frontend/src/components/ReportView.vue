<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue';
import { Printer, Download, Copy } from '@lucide/vue';
import ExecutionAudit from './ExecutionAudit.vue';
import ReportText from './ReportText.vue';
import { api, type Report, type Trial, type Model } from '../api';
import { sanitizeEngineText, titles } from '../domain/metrics';
import { describeRun, readFrozenPlans, type Label } from '../domain/planLabel';
import { parseReport, winners, type Group } from '../domain/report';

const props = defineProps<{ body: string; report?: Report }>();
const displayBody = computed(() => sanitizeEngineText(props.body));
const view = computed(() => parseReport(displayBody.value));
const labels = ref<Record<string, Label>>({});
const article = ref<HTMLElement>();
const notice = ref('');
let timer: number;
watch(
  () => props.report?.experiment_id,
  async (id, _, cleanup) => {
    labels.value = {};
    if (!id || !view.value) return;
    let active = true;
    cleanup(() => (active = false));
    try {
      const trial = await api<Trial>('experiments/' + id);
      const [plans, model] = await Promise.all([
        readFrozenPlans(trial),
        api<Model>('models/' + trial.model_version_id).catch(() => undefined),
      ]);
      if (!active) return;
      for (const r of trial.runs)
        if (plans[r.id]) labels.value[r.id] = describeRun(trial, r, plans[r.id], model?.content);
    } catch {
      /* Keep frozen titles when the archived experiment is unavailable. */
    }
  },
  { immediate: true },
);
function title(g: Group) {
  return sanitizeEngineText(labels.value[g.runId]?.title || g.title);
}
const best = computed(() => {
  const groups = view.value?.groups ?? [];
  return Object.fromEntries(
    Object.keys(titles).map((key) => [key, groups.length ? winners(groups, key) : []]),
  );
});
const cards = computed(() => {
  if (!view.value) return [];
  const groups = view.value.groups;
  const fastest = best.value.response_time_minutes,
    cheapest = best.value.operating_cost;
  const label = (rows: Group[]) => rows.map(title).join(' / ') || '可比数据不足';
  const engines = new Set(groups.map((g) => g.source ?? '来源未记录'));
  return [
    {
      key: '最短平均办结',
      value: fastest[0]?.entries.response_time_minutes.value ?? '—',
      detail: label(fastest),
    },
    {
      key: '最低运营成本',
      value: cheapest[0]?.entries.operating_cost.value ?? '—',
      detail: label(cheapest),
    },
    {
      key: '最低成本方案 · 整班预算',
      value: cheapest.length === 1 ? (cheapest[0].staffing?.[1] ?? '—') : '见下表',
      detail: cheapest.length === 1 ? '不含班后工资' : '请按方案核对',
    },
    {
      key: '执行来源',
      value: engines.size === 1 ? (groups[0].source ?? '来源未记录') : '多种来源',
      detail: groups.length + ' 套方案 · 全部任务',
    },
  ];
});
function download() {
  const url = URL.createObjectURL(
    new Blob([displayBody.value], { type: 'text/markdown;charset=utf-8' }),
  );
  const link = document.createElement('a');
  link.href = url;
  link.download =
    sanitizeEngineText(props.report?.title || view.value?.title || '复盘报告').replace(
      /[\\/:*?"<>|\u0000-\u001f]/g,
      '_',
    ) + '.md';
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}
async function copy() {
  try {
    await navigator.clipboard.writeText(
      view.value?.note ||
        cards.value.map((c) => c.key + ' ' + c.value + ' · ' + c.detail).join('\n') ||
        displayBody.value,
    );
    notice.value = '核心摘要已复制';
  } catch {
    notice.value = '浏览器未允许复制，请手动选择摘要';
  }
  clearTimeout(timer);
  timer = window.setTimeout(() => (notice.value = ''), 3000);
}
// Native modal dialogs are clipped to the viewport in Chromium print layout.
// Print a standalone copy, without mutating the frozen body or dialog state.
let paper: HTMLElement | undefined;
function cleanupPrint() {
  paper?.remove();
  paper = undefined;
}
function preparePrint() {
  cleanupPrint();
  if (!article.value) return;
  paper = article.value.cloneNode(true) as HTMLElement;
  paper.classList.add('report-paper');
  paper.querySelectorAll('details').forEach((d) => (d.open = true));
  document.body.append(paper);
}
function printReport() {
  window.print();
}
onMounted(() => {
  window.addEventListener('beforeprint', preparePrint);
  window.addEventListener('afterprint', cleanupPrint);
});
onUnmounted(() => {
  clearTimeout(timer);
  window.removeEventListener('beforeprint', preparePrint);
  window.removeEventListener('afterprint', cleanupPrint);
  cleanupPrint();
});
</script>
<template>
  <div class="report-tools">
    <button class="primary" @click="printReport"><Printer />导出 PDF</button>
    <button class="btn" @click="download"><Download />下载 Markdown</button>
    <button class="btn" @click="copy"><Copy />复制核心摘要</button>
    <small role="status">{{ notice }}</small>
  </div>
  <article class="readable" ref="article">
    <template v-if="view">
      <h3>{{ view.title }}</h3>
      <div class="summary-band">
        <div v-for="card in cards" :key="card.key">
          <small>{{ card.key }}</small><strong>{{ card.value }}</strong
          ><span>{{ card.detail }}</span>
        </div>
      </div>
      <section v-if="view.note">
        <h4>核心摘要</h4>
        <ul v-if="view.summary.length">
          <li v-for="(line, i) in view.summary" :key="i"><ReportText :text="line" /></li>
        </ul>
        <div class="analysis" v-if="view.interpretation.length">
          <b>解读</b>
          <p v-for="(line, i) in view.interpretation" :key="i"><ReportText :text="line" /></p>
        </div>
      </section>
      <section class="data">
        <h4>核心指标与排班试算对比表</h4>
        <div class="table-scroll">
          <table>
            <thead>
              <tr>
                <th>指标</th>
                <th v-for="g in view.groups" :key="g.runId" :title="g.title">
                  {{ title(g) }}
                  <span class="ratio" v-if="labels[g.runId]?.badge">{{
                    labels[g.runId].badge
                  }}</span>
                  <small v-if="g.source" class="source">{{ g.source }}</small>
                </th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="(label, key) in titles" :key="key">
                <td>{{ label }}</td>
                <td
                  v-for="g in view.groups"
                  :key="g.runId"
                  :class="{
                    win: best[key].includes(g) && best[key].length < view.groups.length,
                  }"
                >
                  {{ g.entries[key].value }}
                </td>
              </tr>
            </tbody>
            <tbody v-if="view.groups.some((g) => g.staffing)" aria-label="排班试算">
              <tr v-for="(label, i) in ['排班人数', '整班预算', '班后处理']" :key="i">
                <th>{{ label }}</th>
                <td v-for="g in view.groups" :key="g.runId">
                  {{ g.staffing?.[i]?.replace(/^班后处理 /, '') ?? '—' }}
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <small
          >运营成本按实际工时和 AI 调用计费，整班预算按排班工资加 AI 费用计算，未计班后工资。</small
        >
      </section>
      <section v-for="chapter in view.sections" :key="chapter.title">
        <h4>{{ chapter.title }}</h4>
        <ul v-if="chapter.items.length">
          <li v-for="(line, i) in chapter.items" :key="i"><ReportText :text="line" /></li>
        </ul>
        <small v-else>暂无记录</small>
      </section>
      <details>
        <summary>完整报告原文与计算依据</summary>
        <div class="pre">{{ displayBody }}</div>
      </details>
    </template>
    <div v-else class="pre">{{ displayBody }}</div>
  </article>
  <ExecutionAudit v-if="report?.experiment_id" :key="report.id" :report="report" />
</template>
<style scoped>
.report-tools {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}
.report-tools button {
  font-size: 0.94rem;
  padding: 0.5em 0.9em;
}
.report-tools small {
  color: var(--success);
}
.readable {
  min-width: 0;
  color: var(--ink);
  overflow-wrap: anywhere;
  font-variant-numeric: tabular-nums;
  line-height: 1.65;
}
.readable h3 {
  font-size: 1.55rem;
  color: var(--ink);
  font-weight: 750;
  margin: 0 0 12px;
}
.readable h4 {
  display: flex;
  align-items: center;
  gap: 8px;
  color: var(--ink);
  font-size: 1.06rem;
  margin: 0 0 9px;
}
.readable h4::before {
  content: '';
  background: var(--accent);
  width: 4px;
  height: 1.04em;
  border-radius: 2px;
}
.summary-band {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 9px;
}
.summary-band > div {
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  background: var(--surface-raised);
  border-radius: 12px;
  padding: 12px 14px;
}
.summary-band > div:first-child {
  background: var(--report-band);
  color: var(--on-primary);
}
.summary-band > div:nth-child(2) {
  background: var(--success-soft);
  color: var(--success);
}
.summary-band > div:nth-child(3) {
  background: var(--accent-soft);
  color: var(--accent-text);
}
.summary-band small,
.summary-band span {
  font-size: 0.84rem;
  color: inherit;
}
.summary-band strong {
  font-size: 1.42rem;
  line-height: 1.4;
  margin: 6px 0;
}
.summary-band > div:last-child strong {
  font-size: 1.02rem;
}
.readable section,
.readable details {
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: 12px;
  margin-top: 12px;
  padding: 14px 18px;
}
.readable p,
.readable ul {
  margin: 0;
  font-size: 0.97rem;
  line-height: 1.65;
  color: inherit;
  white-space: normal;
}
.readable ul {
  padding-left: 1.3rem;
}
.readable li + li {
  margin-top: 4px;
}
.readable li::marker {
  color: var(--muted);
}
.analysis {
  background: var(--surface-soft);
  border-left: 3px solid var(--line-dark);
  padding: 8px 12px;
  margin-top: 9px;
}
.analysis b {
  color: var(--blue);
  font-size: 0.9rem;
}
.table-scroll {
  overflow-x: auto;
  margin: 6px 0;
}
.readable table {
  table-layout: fixed;
  width: 100%;
  border-collapse: collapse;
  min-width: 560px;
  font-size: 0.93rem;
}
.readable td,
.readable th {
  vertical-align: middle;
  border-bottom: 1px solid var(--line);
  padding: 0.5rem 0.6rem;
  text-align: right;
  line-height: 1.5;
  white-space: normal;
}
.readable th:first-child,
.readable td:first-child {
  text-align: left;
  width: 18%;
}
.readable thead th {
  background: var(--surface-soft);
  color: var(--blue);
}
.source {
  display: block;
  font-size: 0.8rem;
  font-weight: 400;
}
.ratio {
  display: inline-block;
  background: var(--accent-soft-2);
  border-radius: 10px;
  padding: 1px 6px;
  font-size: 0.85em;
}
.win {
  color: var(--success);
  font-weight: 750;
}
.readable details {
  color: var(--sub);
}
.pre {
  margin: 12px 0;
  font-size: 0.92rem;
}
@media screen and (max-width: 820px) {
  .summary-band {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
<style>
.report-paper {
  display: none;
}
@media print {
  @page {
    size: A4;
    margin: 14mm;
  }
  html:has(.report-paper),
  body:has(> .report-paper) {
    background: white !important;
    overflow: visible !important;
    height: auto !important;
    min-height: 0 !important;
    margin: 0;
  }
  body:has(> .report-paper) > :not(.report-paper),
  body:has(> .report-paper) dialog,
  body:has(> .report-paper) dialog::backdrop {
    display: none !important;
  }
  .report-paper {
    display: block !important;
    print-color-adjust: exact;
    font-size: 10pt;
    animation: none !important;
  }
  .report-paper .table-scroll {
    overflow: visible !important;
  }
  .report-paper table {
    min-width: 0 !important;
  }
  .report-paper tr,
  .report-paper li,
  .report-paper .summary-band {
    break-inside: avoid;
  }
  .report-paper h4,
  .report-paper h3 {
    break-after: avoid;
  }
  .report-paper thead {
    display: table-header-group;
  }
  .report-paper details {
    break-before: page;
  }
  .report-paper .pre {
    white-space: pre-wrap;
    overflow-wrap: anywhere;
    max-height: none;
    overflow: visible;
  }
}
</style>
