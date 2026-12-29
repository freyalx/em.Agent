<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import type { Insights } from '../domain/insights';
import { useWorkspace } from '../store';

const props = defineProps<{ text: string; bank?: Insights['evidence_bank'] }>();
const ws = useWorkspace();
const expanded = ref('');
const proof = ref<HTMLElement>();
watch(
  expanded,
  (id) => {
    if (id) proof.value?.scrollIntoView({ block: 'nearest' });
  },
  { flush: 'post' },
);
watch(
  () => props.bank,
  () => (expanded.value = ''),
);
const active = computed(() => props.bank?.[expanded.value]);

// Render tokens as Vue text nodes, never as model-supplied HTML.
function inline(line: string) {
  let bold = false;
  return line
    .split(/(`[^`\n]+`|\*\*|[【\[]\s*E\d+(?:\s*[,，、]\s*E\d+)*\s*[】\]])/g)
    .filter(Boolean)
    .map((text) => {
      if (text === '**') {
        bold = !bold;
        return { text: '', bold };
      }
      const code = text.startsWith('`') && text.endsWith('`') && text.length > 1;
      if (code) text = text.slice(1, -1);
      return {
        text,
        bold,
        code,
        ids: /^[【\[]\s*E\d+/.test(text) && /[】\]]$/.test(text) ? text.match(/E\d+/g) : null,
      };
    })
    .filter((part) => part.text);
}
const blocks = computed(() => {
  const result: { tag: 'p' | 'ul' | 'ol'; start?: number; lines: ReturnType<typeof inline>[] }[] =
    [];
  let separate = true;
  for (const line of props.text.split(/\r?\n/)) {
    const value = line.trim();
    if (!value) {
      separate = true;
      continue;
    }
    const match = value.match(/^(?:[-•]|(\d+)\.)\s+/);
    const tag = match ? (match[1] ? 'ol' : 'ul') : 'p';
    if (separate || result.at(-1)?.tag !== tag)
      result.push({ tag, start: match?.[1] ? Number(match[1]) : undefined, lines: [] });
    result.at(-1)!.lines.push(inline(value.slice(match?.[0].length ?? 0)));
    separate = false;
  }
  return result;
});
function fmt(n?: number | null, unit = '') {
  return n == null ? '未记录' : Number(n.toFixed(2)) + ' ' + unit;
}
function percent(n?: number | null) {
  return n == null ? '未记录' : fmt(n * 100, '%');
}
const summary = computed(() => {
  const e = active.value;
  if (!e) return '';
  return e.source === 'comparison'
    ? [
        '平均办结 ' + fmt(e.metrics?.response_time_minutes, '分钟'),
        '复核等待 ' + fmt(e.wait_minutes, '分钟'),
        '运营成本 ' + fmt(e.metrics?.operating_cost, e.currency),
        '整班预算 ' + fmt(e.shift_budget, e.currency),
      ].join(' · ')
    : [
        '人工处理 ' + fmt(e.manual, '次'),
        '人工复核 ' + fmt(e.review, '次'),
        '转人工 ' + fmt(e.handoff, '次'),
        '人工工时 ' + fmt(e.human_minutes, '分钟'),
      ].join(' · ');
});
</script>
<template>
  <div class="assistant-text">
    <component v-for="(block, i) in blocks" :key="i" :is="block.tag" :start="block.start">
      <component :is="block.tag === 'p' ? 'span' : 'li'" v-for="(line, j) in block.lines" :key="j">
        <template v-for="(part, k) in line" :key="k">
          <template v-if="part.ids">
            <template v-for="id in part.ids" :key="id">
              <button
                v-if="bank?.[id]"
                class="e-pill"
                :aria-expanded="expanded === id"
                :title="'核验证据 ' + id"
                @click="expanded = expanded === id ? '' : id"
              >
                {{ id }}
              </button>
              <span v-else class="e-pill" title="当前实验或筛选范围没有对应证据">{{ id }}</span>
            </template>
          </template>
          <code v-else-if="part.code">{{ part.text }}</code>
          <strong v-else-if="part.bold">{{ part.text }}</strong>
          <template v-else>{{ part.text }}</template>
        </template>
      </component>
    </component>
    <section v-if="active" ref="proof" class="e-summary" aria-live="polite">
      <b>{{ expanded }} · {{ ws.runTitle(active.run_id, active.plan_title) }}</b>
      <div>来源 {{ active.source }}</div>
      <div>{{ summary }}</div>
      <div v-for="(share, task) in active.target_share" :key="task">
        {{ task }} · AI 目标 {{ percent(share) }} / 实际 {{ percent(active.actual_share?.[task]) }}
      </div>
      <div v-if="active.task_id">样例工单 {{ active.task_id }}</div>
    </section>
  </div>
</template>
<style scoped>
.assistant-text {
  overflow-wrap: anywhere;
  line-height: 1.65;
}
p,
ul,
ol {
  margin: 0;
  padding: 0;
}
p > span {
  display: block;
}
ul,
ol {
  padding-left: 1.36em;
}
li::marker {
  color: var(--sub);
  font-weight: 600;
}
li + li {
  margin-top: 0.28em;
}
.assistant-text > :not(:first-child) {
  margin-top: 0.5em;
}
code {
  font:
    0.88em/1.5 ui-monospace,
    monospace;
  background: var(--surface-raised);
  padding: 0.13em 0.32em;
  border-radius: 0.3rem;
  color: var(--sub);
  box-decoration-break: clone;
}
.e-pill {
  display: inline-block;
  border-radius: 1em;
  background: var(--accent-soft);
  border: 1px solid var(--accent-border);
  padding: 0 0.43em;
  color: var(--blue);
  font-size: 0.78em;
  font-weight: 650;
  line-height: 1.55;
  margin: 0 0.14em;
  vertical-align: 0.08em;
}
button.e-pill:hover,
.e-pill[aria-expanded='true'] {
  background: var(--solid);
  color: var(--on-primary);
}
.e-summary {
  padding: 0.64rem 0.8rem;
  background: var(--surface-soft);
  border-radius: 0.7rem;
  color: var(--sub);
  font-size: 0.87rem;
}
</style>
