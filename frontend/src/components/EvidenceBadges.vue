<script setup lang="ts">
import { ref, computed } from 'vue';
import { titles } from '../domain/metrics';
type Evidence = {
  source: string;
  plan_title: string;
  task_id?: string;
  wait_minutes?: number | null;
  metrics?: Record<string, number | null>;
  manual?: number;
  handoff?: number;
  review?: number;
  other?: number;
  human_minutes?: number;
  seed?: number;
  currency?: string;
  arrivals?: Record<string, number>;
  routed?: Record<string, number>;
};
const props = defineProps<{ ids: string[]; bank: Record<string, Evidence> }>();
const open = ref('');
const active = computed(() => props.bank[open.value]);
function fmt(value?: number | null, unit = '') {
  return value == null ? '未记录' : Number(value.toFixed(2)) + ' ' + unit;
}
function operations(e: Evidence) {
  if (e.manual == null || e.handoff == null || e.review == null || e.other == null) return null;
  return e.manual + e.handoff + e.review + e.other;
}
function caption(e: Evidence) {
  return e.source === 'comparison'
    ? '复核累计等待 · ' + fmt(e.wait_minutes, '分钟')
    : '人工操作构成 · ' + fmt(operations(e), '次');
}
const rows = computed(() => {
  const e = active.value;
  if (!e) return [];
  const fields =
    e.source === 'comparison'
      ? [
          ['复核累计等待', fmt(e.wait_minutes, '分钟')],
          ...Object.entries(e.metrics ?? {}).map(([k, v]) => [
            titles[k] || k,
            k === 'resolution_rate' || k === 'relative_human_load'
              ? fmt(v == null ? null : v * 100, '%')
              : fmt(
                  v,
                  (
                    {
                      operating_cost: e.currency,
                      human_operations: '次',
                      response_time_minutes: '分钟',
                    } as Record<string, string>
                  )[k],
                ),
          ]),
        ]
      : [
          ['人工处理', fmt(e.manual, '次')],
          ['转人工接手', fmt(e.handoff, '次')],
          ['AI 经手复核', fmt(e.review, '次')],
          ['其他操作', fmt(e.other, '次')],
          ['合计', fmt(operations(e), '次')],
          ['人工工时', fmt(e.human_minutes, '分钟')],
          ...Object.entries(e.arrivals ?? {}).map(([name, count]) => [
            name + ' · AI / 来单',
            (e.routed?.[name] ?? 0) + ' / ' + count,
          ]),
          ['随机种子', e.seed],
        ];
  return e.task_id
    ? [...fields, [e.source === 'comparison' ? '最长复核等待工单' : '样例工单', e.task_id]]
    : fields;
});
</script>
<template>
  <div class="evidence">
    <div class="badges">
      <template v-for="id in ids" :key="id">
        <button
          v-if="bank[id]"
          :data-evidence="id"
          :aria-expanded="open === id"
          @click="open = open === id ? '' : id"
        >
          <strong>{{ id }}</strong> {{ bank[id].plan_title }} · {{ caption(bank[id]) }}
        </button>
      </template>
    </div>
    <section v-if="active" class="proof">
      <b>{{ open }} · {{ active.plan_title }}</b> · 来源 {{ active.source }}
      <table aria-label="证据明细">
        <tbody>
          <tr v-for="[k, v] in rows" :key="k">
            <th>{{ k }}</th>
            <td>{{ v }}</td>
          </tr>
        </tbody>
      </table>
      <details>
        <summary>查看原始字段</summary>
        <pre>{{ JSON.stringify(active, null, 2) }}</pre>
      </details>
    </section>
  </div>
</template>
<style scoped>
.badges {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
  margin: 10px 0;
}
.badges button {
  min-width: 0;
  max-width: 100%;
  white-space: normal;
  text-align: left;
  overflow-wrap: anywhere;
  font-size: 0.86rem;
  background: white;
  color: #365981;
  border: 1px solid #bfcfe4;
  border-radius: 14px;
  padding: 6px 10px;
}
.badges button[aria-expanded='true'],
.badges button:hover {
  background: #35557d;
  color: white;
}
.proof {
  background: #fff;
  border: 1px solid #ccdaec;
  padding: 14px;
  border-radius: 12px;
  overflow-wrap: anywhere;
}
table {
  width: 100%;
  margin: 10px 0;
  border-collapse: collapse;
}
th,
td {
  padding: 6px;
  text-align: left;
  border-bottom: 1px solid #ebeff5;
  font-size: 0.9rem;
}
pre {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  font-size: 0.8rem;
  max-height: 240px;
  overflow: auto;
}
</style>
