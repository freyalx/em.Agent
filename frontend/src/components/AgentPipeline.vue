<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import type { ChatMessage, WorkflowTrace } from '../api';
import { useApp, useWorkspace } from '../store';
const props = defineProps<{ message?: ChatMessage; step?: number; record?: WorkflowTrace }>();
const app = useApp(),
  ws = useWorkspace();
const item = computed(
  () =>
    props.message ??
    (props.step
      ? ws.conversation.find(
          (m) =>
            m.status === 'generating' &&
            m.context?.step === props.step &&
            (props.step === 3 || m.context?.experiment_id === ws.trial?.id),
        )
      : undefined),
);
const trace = computed(() => props.record ?? item.value?.context?.workflow);
const active = computed(() => item.value?.status === 'generating');
const current = computed(() => trace.value?.steps.find((s) => s.status === 'running'));
const elapsed = ref(0);
watch(
  () => (active.value ? item.value?.id : null),
  (id, _, cleanup) => {
    if (!id) return;
    elapsed.value = 0;
    const since = performance.now();
    const timer = window.setInterval(
      () => (elapsed.value = Math.floor((performance.now() - since) / 1000)),
      500,
    );
    cleanup(() => clearInterval(timer));
  },
  { immediate: true },
);
const stages = computed(
  () =>
    trace.value?.plan.map((name, i) => {
      const step = trace.value?.steps[i];
      return {
        name,
        step,
        state:
          step?.status === 'running' && !active.value && !props.record
            ? 'failed'
            : (step?.status ?? 'pending'),
      } as const;
    }) ?? [],
);
const labels = { done: '✓ 完成', running: '● 进行中', failed: '× 中断', pending: '○ 待命' };
</script>
<template>
  <div v-if="active || trace" class="pipeline">
    <div v-if="active" class="live" role="status">
      <strong>{{ current?.name || '等待执行记录' }}</strong>
      <span>已用 {{ elapsed }} 秒</span>
      <b>{{
        app.provider === 'codex_cli'
          ? 'Codex CLI（本机额度）'
          : app.provider === 'http'
            ? 'HTTP API · ' + app.modelName
            : '离线 · 本地规则'
      }}</b>
      <small>可通过 EM_LLM_URL、EM_LLM_MODEL、EM_LLM_KEY 接入外部 OpenAI 兼容模型。</small>
    </div>
    <details v-if="trace" :open="active || !!record">
      <summary>
        {{ trace.provider }} {{ trace.version }} ·
        {{ active ? '正在执行' : message?.status === 'error' ? '执行中断' : '查看执行记录' }}
      </summary>
      <small>{{ trace.name }}</small>
      <ol>
        <li v-for="({ name, step, state }, i) in stages" :key="i" :class="state">
          <b>{{ name }}</b>
          <span
            >{{ labels[state] }}
            <template v-if="step && state !== 'running' && step.status !== 'running'">
              · {{ step.duration_ms }} ms</template
            ></span
          >
          <small>{{ step?.type }} {{ step?.summary }}</small>
        </li>
      </ol>
      <details v-if="trace.transitions?.length">
        <summary>状态变化 ({{ trace.transitions.length }})</summary>
        <small v-for="(s, i) in trace.transitions" :key="i"
          >{{ s.name }} · {{ labels[s.status] }} {{ s.summary }}</small
        >
      </details>
    </details>
  </div>
</template>
<style scoped>
.pipeline {
  font-size: 0.88rem;
  line-height: 1.5;
  overflow-wrap: anywhere;
  min-width: 0;
  margin: 6px 0 10px;
}
.live,
ol {
  display: flex;
  flex-wrap: wrap;
  gap: 7px;
  align-items: baseline;
  margin: 8px 0;
  padding: 0;
}
.live {
  padding: 12px;
  border-radius: 12px;
  background: #eef5ff;
  color: #27456b;
}
.live strong {
  color: #925114;
  margin-right: auto;
}
small {
  display: block;
  flex-basis: 100%;
  color: inherit;
}
li {
  display: grid;
  flex: 1 1 150px;
  min-width: 0;
  gap: 3px;
  border: 1px solid currentColor;
  border-radius: 14px;
  background: #f4f6f9;
  padding: 8px 12px;
  color: #5b6677;
}
.done {
  color: #186b57;
  background: #ecf8f3;
}
.running {
  color: #945112;
  background: #fff5e5;
}
.failed {
  color: #ac3030;
  background: #fff0f0;
}
@media (prefers-reduced-motion: no-preference) {
  .running span {
    animation: breathe 1.4s ease-in-out infinite alternate;
  }
}
@keyframes breathe {
  to {
    opacity: 0.55;
  }
}
</style>
