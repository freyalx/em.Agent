<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { api, type Trial, type Report } from '../api';
import { ENGINE_NAME, engineDisplayName, sanitizeEngineText } from '../domain/metrics';
import type { Timeline } from '../domain/timeline';
import { useWorkspace } from '../store';
import AgentPipeline from './AgentPipeline.vue';
const props = defineProps<{ trial?: Trial; report?: Report }>();
const ws = useWorkspace();
const open = ref(false),
  records = ref<Timeline[]>([]),
  errors = ref<string[]>([]),
  loading = ref(false);
const id = computed(() => props.trial?.id || props.report?.experiment_id);
const workflow = computed(
  () =>
    (!props.report &&
      [...ws.conversation]
        .reverse()
        .find(
          (m) =>
            m.role === 'assistant' && m.context?.experiment_id === id.value && m.context?.workflow,
        )?.context?.workflow) ||
    records.value.find((r) => r.workflow)?.workflow,
);
watch([id, open, () => props.trial?.completed_runs], async (_, __, cleanup) => {
  let active = true;
  cleanup(() => (active = false));
  if (!id.value || !open.value) return;
  loading.value = true;
  errors.value = [];
  records.value = [];
  try {
    const trial = props.trial || (await api<Trial>('experiments/' + id.value));
    if (!active) return;
    const runs = trial.runs.filter(
      (r) =>
        r.status === 'completed' && (!props.report?.run_ids || props.report.run_ids.includes(r.id)),
    );
    const results = await Promise.allSettled(
      runs.map((r) => api<Timeline>('runs/' + r.id + '/timeline?buckets=10&include_workflow=true')),
    );
    if (active)
      results.forEach((result, i) => {
        if (result.status === 'fulfilled') records.value.push(result.value);
        else errors.value.push(runs[i].plan_title + ' · ' + result.reason.message);
      });
  } catch (e) {
    if (active) errors.value.push((e as Error).message);
  } finally {
    if (active) loading.value = false;
  }
});
</script>
<template>
  <details v-if="id" class="audit" @toggle="open = ($event.target as HTMLDetailsElement).open">
    <summary>openJiuwen &amp; {{ ENGINE_NAME }} 执行记录</summary>
    <p v-if="loading">读取执行记录…</p>
    <p class="error" v-for="error in errors" :key="error">{{ sanitizeEngineText(error) }}</p>
    <template v-if="open && !loading">
      <small>本轮最近一次已记录的助手工作流 · 随对话更新</small>
      <AgentPipeline v-if="workflow" :record="workflow" />
      <p v-else>未记录本轮 openJiuwen 轨迹</p>
      <div v-for="r in records" :key="r.run_id">
        <b>{{ sanitizeEngineText(r.plan_title) }}</b>
        <template v-if="r.execution">
          <p>
            {{ r.execution.engine === 'mock' ? 'mock' : engineDisplayName(r.execution.engine) }} ·
            调度 {{ r.execution.scheduler ?? '未记录' }} · 业务事件 {{ r.execution.events }}
          </p>
          <p v-if="r.execution.engine !== 'mock'">
            步数 {{ r.execution.steps }} · 角色智能体 {{ r.execution.actors ?? '未记录' }} ·
            引擎推进 {{ r.execution.elapsed_seconds ?? '未记录' }} 秒
          </p>
        </template>
        <p v-else>缺少有效执行回执</p>
      </div>
      <small
        >execution.json 的 elapsed_seconds 是引擎模拟时钟推进量。Mock 事件计数来自
        events.jsonl。</small
      >
    </template>
  </details>
</template>
<style scoped>
.audit {
  font-size: 0.92rem;
  border: 1px solid var(--line);
  border-radius: 12px;
  background: var(--surface-soft);
  padding: 10px 14px;
  margin: 8px 0;
  min-width: 0;
  overflow-wrap: anywhere;
}
.audit > div {
  margin: 10px 0;
  padding: 10px;
  border-radius: 8px;
  background: var(--surface);
}
p {
  margin: 3px 0;
}
</style>
