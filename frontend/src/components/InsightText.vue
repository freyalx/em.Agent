<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { highlight } from '../domain/highlight';
import type { Insights } from '../domain/insights';
import { fmt } from '../domain/metrics';
import { useWorkspace } from '../store';

const props = defineProps<{ text: string; bank?: Insights['evidence_bank'] }>();
const ws = useWorkspace();
const blocks = computed(() => highlight(props.text));
const expanded = ref('');
const active = computed(() => props.bank?.[expanded.value]);
watch([() => props.text, () => props.bank], () => (expanded.value = ''));

const details = computed(() => {
  const e = active.value;
  if (!e) return [];
  const currency = e.currency || 'CNY';
  const fields: [string, number | null | undefined, string][] =
    e.source === 'comparison'
      ? [
          ['平均办结', e.metrics?.response_time_minutes, 'minutes'],
          ['复核等待', e.wait_minutes, 'minutes'],
          ['运营成本', e.metrics?.operating_cost, currency],
          ['整班预算', e.shift_budget, currency],
        ]
      : [
          ['人工处理', e.manual, 'ops'],
          ['人工复核', e.review, 'ops'],
          ['转人工', e.handoff, 'ops'],
          ['人工工时', e.human_minutes, 'minutes'],
        ];
  return fields.map(([name, value, unit]) => name + ' ' + fmt({ value: value ?? null, unit }));
});

function reveal(el: Element) {
  el.scrollIntoView({ block: 'nearest' });
}
</script>
<template>
  <div class="insight-text">
    <component v-for="(block, i) in blocks" :key="i" :is="block.tag">
      <component
        v-for="(line, j) in block.lines"
        :key="j"
        :is="block.tag === 'p' ? 'span' : 'li'"
        :value="line.number"
      >
        <template v-for="(token, k) in line.tokens" :key="k">
          <template v-if="token.ids">
            <template v-for="(id, n) in token.ids" :key="n">
              <button
                v-if="bank?.[id]"
                type="button"
                class="e-pill"
                :title="'核验证据 ' + id"
                :aria-expanded="expanded === id"
                @click="expanded = expanded === id ? '' : id"
              >
                {{ id }}
              </button>
              <span v-else class="e-pill" title="当前实验或筛选范围没有对应证据">{{ id }}</span>
            </template>
          </template>
          <template v-else-if="token.kind === 'text'">{{ token.text }}</template>
          <component v-else :is="token.bold ? 'strong' : 'span'" :class="'hl-' + token.kind">{{
            token.text
          }}</component>
        </template>
      </component>
    </component>
    <Transition name="proof" @enter="reveal">
      <section v-if="active" :key="expanded" class="e-summary" aria-live="polite">
        <b>{{ expanded }} · {{ ws.runTitle(active.run_id, active.plan_title) }}</b>
        <div>{{ details.join(' · ') }}</div>
        <div>
          来源 {{ active.source
          }}<template v-if="active.task_id"> · 样例工单 {{ active.task_id }}</template>
        </div>
      </section>
    </Transition>
  </div>
</template>
<style scoped>
.insight-text {
  overflow-wrap: anywhere;
  color: var(--sub);
  line-height: 1.88;
}
.insight-text > :is(p, ol, ul) {
  margin: 0;
  padding: 0;
  font-size: inherit;
  white-space: pre-wrap;
}
.insight-text > :is(ol, ul) {
  padding-left: 1.6em;
}
ul li::marker {
  content: '– ';
}
p > span {
  display: block;
}
.insight-text > :not(:first-child) {
  margin-top: 0.65rem;
}
li + li {
  margin-top: 0.3rem;
}
[class^='hl-'],
.e-pill {
  font-variant-numeric: tabular-nums;
  box-decoration-break: clone;
  -webkit-box-decoration-break: clone;
  font-weight: 650;
  border-radius: 0.38rem;
}
.hl-good,
.hl-warn,
.hl-metric,
.hl-ref {
  display: inline-block;
  max-width: 100%;
  line-height: 1.42;
  vertical-align: baseline;
}
.hl-good,
.hl-warn {
  padding: 0.06em 0.36em;
}
.hl-good {
  color: var(--success);
  background: var(--success-soft);
}
.hl-warn {
  color: var(--warning);
  background: var(--warning-soft);
}
.hl-metric {
  color: var(--accent-text);
  background: var(--accent-soft);
  padding: 0.06em 0.34em;
}
.hl-ref {
  color: var(--ink);
  background: var(--surface-raised);
  border: 1px solid var(--line);
  padding: 0.04em 0.36em;
  font-size: 0.94em;
  font-weight: 580;
}
.hl-bold {
  color: var(--ink);
}
.insight-text strong {
  font-weight: 700;
}
.e-pill {
  display: inline-block;
  background: var(--accent-soft);
  border: 1px solid var(--accent-border);
  color: var(--blue);
  border-radius: 1em;
  font-size: 0.78em;
  line-height: 1.55;
  padding: 0 0.43em;
  margin: 0 0.14em;
  vertical-align: 0.08em;
  max-width: calc(100% - 0.28em);
}
button.e-pill:hover,
.e-pill[aria-expanded='true'] {
  background: var(--solid);
  color: var(--on-primary);
}
.e-summary {
  padding: 0.65rem 0.9rem;
  border-radius: 0.7rem;
  background: var(--surface);
  border: 1px solid var(--line);
  font-size: 0.93rem;
  font-variant-numeric: tabular-nums;
}
.e-summary b {
  color: var(--blue);
}
@media (prefers-reduced-motion: no-preference) {
  .proof-enter-active {
    transition: opacity 0.18s ease;
  }
  .proof-enter-from {
    opacity: 0;
  }
}
</style>
