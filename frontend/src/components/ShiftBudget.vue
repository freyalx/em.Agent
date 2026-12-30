<script setup lang="ts">
import { useWorkspace } from '../store';
import { computed } from 'vue';
import type { Comparison } from '../api';
const ws = useWorkspace();
const props = defineProps<{ rows: Comparison['stage_distribution'] }>();
const estimates = computed(() =>
  props.rows.flatMap(({ run_id, plan_title, staffing }) =>
    staffing ? [{ run_id, plan_title, staffing }] : [],
  ),
);
</script>
<template>
  <details v-if="estimates.length" class="panel shift-budget">
    <summary>核对排班预算和实际工时 · 全部任务</summary>
    <p>按所有岗位在整个来单时段排班估算。预算包含整班工资和 AI 处理费，超时部分的工资另计。</p>
    <div class="load-inputs">
      <table>
        <thead>
          <tr>
            <th>方案</th>
            <th>人数</th>
            <th>排班工时</th>
            <th>实际工时</th>
            <th>班后工时</th>
            <th>整班预算</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="r in estimates" :key="r.run_id">
            <td>{{ ws.runTitle(r.run_id, r.plan_title) }}</td>
            <td>{{ r.staffing.people }}</td>
            <td>{{ Number((r.staffing.scheduled_minutes / 60).toFixed(2)) }} 小时</td>
            <td>{{ Number((r.staffing.human_minutes / 60).toFixed(2)) }} 小时</td>
            <td>{{ Number(r.staffing.after_hours_minutes.toFixed(1)) }} 分钟</td>
            <td>
              {{
                r.staffing.shift_budget == null
                  ? '缺少单价'
                  : r.staffing.shift_budget.toLocaleString('zh-CN') +
                    ' ' +
                    (r.staffing.currency === 'CNY' ? '元' : r.staffing.currency)
              }}
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <small>实际工时是所有人工处理和复核时间的总和，已包含班后工时。等待时间单独统计。</small>
  </details>
</template>
<style scoped>
.load-inputs {
  overflow-x: auto;
}
.shift-budget table {
  min-width: 46rem;
}
.shift-budget th,
.shift-budget td {
  white-space: nowrap;
  padding: 0.55rem;
}
.shift-budget p {
  margin: 0.7rem 0;
}
</style>
