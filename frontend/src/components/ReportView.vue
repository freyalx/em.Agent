<script setup lang="ts">
import ExecutionAudit from './ExecutionAudit.vue';
import type { Report } from '../api';
import { computed } from 'vue';
import { titles } from '../domain/metrics';
const props = defineProps<{ body: string; report?: Report }>();
// Keep the complete, immutable report available for audits and older formats.
const view = computed(() => {
  const lines = props.body.split(/\r?\n/);
  if (!lines[0]?.startsWith('# ') || !lines.includes('## 运行数据（来自沙盘实测）')) return;
  const groups: {
    title: string;
    source?: string;
    staffing?: string[];
    entries: { key: string; value: string }[];
  }[] = [];
  const findings: string[] = [];
  let observations = false;
  for (const line of lines) {
    if (line.startsWith('## ')) observations = line === '## 复盘发现';
    if (observations && line.startsWith('- ') && line !== '- 暂无')
      findings.push(line.slice(2).split('（运行 ')[0]);
    if (line.startsWith('### ')) groups.push({ title: line.slice(4), entries: [] });
    if (line.startsWith('执行来源 · ') && groups.length)
      groups.at(-1)!.source = line.slice('执行来源 · '.length);
    if (line.startsWith('排班试算 · ') && groups.length)
      groups.at(-1)!.staffing = line.split(' · ').slice(1);
    const match = line.match(/^- .+?（(\w+)）：(.+?) (\w+)，样本数 /);
    if (!match || !titles[match[1]] || !groups.length) continue;
    const [, key, raw, unit] = match;
    const suffix: Record<string, string> = {
      ratio: '%',
      minutes: ' 分钟',
      CNY: ' 元',
      ops: ' 次',
    };
    const value = Number.isFinite(+raw)
      ? Number((+raw * (unit === 'ratio' ? 100 : 1)).toFixed(2)) + (suffix[unit] ?? unit)
      : raw;
    groups.at(-1)!.entries.push({ key, value });
  }
  if (!groups.length || groups.some((g) => g.entries.length !== Object.keys(titles).length)) return;
  return {
    title: lines[0].slice(2),
    note: lines.slice(1, lines.indexOf('## 运行数据（来自沙盘实测）')).join('\n').trim(),
    groups,
    findings,
    insights: lines
      .slice(
        lines.findIndex((l) => l === '## 关键发现摘要') < 0
          ? lines.length
          : lines.indexOf('## 关键发现摘要'),
      )
      .filter(Boolean),
  };
});
</script>
<template>
  <ExecutionAudit v-if="report?.experiment_id" :key="report.id" :report="report" />
  <article class="readable" v-if="view">
    <h3>{{ view.title }}</h3>
    <p v-if="view.note">{{ view.note }}</p>
    <small>沙盘模拟结果 · 全部任务</small>
    <div class="data">
      <table>
        <thead>
          <tr>
            <th>指标</th>
            <th v-for="(group, i) in view.groups" :key="i">
              {{ group.title
              }}<small v-if="group.source" class="source">{{ group.source.split(' · ')[0] }}</small>
            </th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="(label, key) in titles" :key="key">
            <td>{{ label }}</td>
            <td v-for="(group, i) in view.groups" :key="i">
              {{ group.entries.find((e) => e.key === key)?.value }}
            </td>
          </tr>
        </tbody>
        <tbody v-if="view.groups.some((g) => g.staffing)" aria-label="排班试算">
          <tr v-for="(label, i) in ['排班人数', '整班预算', '班后处理']" :key="i">
            <th>{{ label }}</th>
            <td v-for="(group, j) in view.groups" :key="j">
              {{ group.staffing?.[i]?.replace(/^班后处理 /, '') ?? '—' }}
            </td>
          </tr>
        </tbody>
      </table>
      <small v-if="view.groups.some((g) => g.staffing)"
        >运营成本按实际工时计费，整班预算按排班人数和时段计费。两者均含 AI
        费用，整班预算未计班后工资。</small
      >
      <small v-else>成本以人工工时和 AI 处理次数估算，未计入整班增员费用。</small>
    </div>
    <h4 v-if="view.findings.length">复盘发现</h4>
    <p v-for="(finding, i) in view.findings" :key="i">{{ finding }}</p>
    <template v-for="(line, i) in view.insights" :key="i">
      <h4 v-if="line.startsWith('## ')">{{ line.slice(3) }}</h4>
      <p v-else>{{ line.replace(/^- /, '') }}</p>
    </template>
    <details>
      <summary>完整报告与计算依据</summary>
      <div class="pre">{{ body }}</div>
    </details>
  </article>
  <article class="pre" v-else>{{ body }}</article>
</template>
<style scoped>
.source {
  display: block;
  font-weight: 400;
}
.readable {
  min-width: 0;
  overflow-wrap: anywhere;
}
.readable p {
  margin: 0.5rem 0 1rem;
  line-height: 1.7;
}
.data {
  overflow-x: auto;
  margin: 0.5rem 0 1rem;
}
td,
th {
  min-width: 7rem;
  padding: 0.55rem 0.4rem;
}
td:not(:first-child),
th:not(:first-child) {
  text-align: right;
}
details {
  margin-top: 0.8rem;
  color: #49638a;
}
</style>
