<script setup lang="ts">
import { computed, useId } from 'vue';
import type { Frame, Timeline } from '../domain/timeline';
const props = defineProps<{
  title: string;
  roles: Timeline['roles'];
  timeline?: Timeline;
  frame?: Frame;
  playing: boolean;
  running?: boolean;
}>();
const marker = useId();
const roles = computed(() => [...props.roles].sort((a, b) => Number(b.is_ai) - Number(a.is_ai)));
const flows = computed(() => {
  const pairs = new Map<string, Frame['edge_flows'][number]>();
  for (const f of props.timeline?.frames ?? [])
    for (const e of f.edge_flows) pairs.set(JSON.stringify([e.source, e.target]), e);
  return [...pairs.values()];
});
const height = computed(() =>
  Math.max(238, roles.value.length * 118 + 8, flows.value.length * 29 + 16),
);
const center = computed(() => height.value / 2);
function y(index: number) {
  return ((index + 0.5) * height.value) / roles.value.length;
}
const nodes = computed(() =>
  roles.value.map((role, i) => ({ ...role, y: y(i), state: props.frame?.node_states[role.id] })),
);
// Route each class of flow through a dedicated lane. Reserve a whole label slot
// for every observed edge, even while idle, so counts never jump between frames.
const edges = computed(() => {
  const mid = center.value;
  const occupied = new Map<number, number[]>();
  function reserve(x: number, wanted: number) {
    const slots = occupied.get(x) ?? [];
    const ys = Array.from(
      { length: Math.floor(height.value / 29) },
      (_, i) => mid + 29 * (i - (Math.floor(height.value / 29) - 1) / 2),
    );
    const slot = ys
      .filter((n) => !slots.includes(n))
      .sort((a, b) => Math.abs(a - wanted) - Math.abs(b - wanted))[0];
    occupied.set(x, [...slots, slot]);
    return slot;
  }
  const at = (key: string) => y(roles.value.findIndex((r) => 'role:' + r.id === key));
  return flows.value.map(({ source, target }) => {
    const count =
      props.frame?.edge_flows.find((e) => e.source === source && e.target === target)?.count ?? 0;
    const entry = source === 'entry',
      exit = target === 'exit';
    // Long transfers bypass the short handover loops on the opposite side.
    const across =
      !entry &&
      !exit &&
      Math.abs(at(source) - at(target)) > (height.value / roles.value.length) * 1.5;
    const startX = entry ? 36 : across ? 126 : 304,
      endX = exit ? 394 : entry || across ? 126 : 304;
    const a = entry ? mid : at(source) + (exit ? 27 : -26),
      b = exit ? mid : at(target) + (entry ? 0 : across ? 26 : 4);
    const x = entry ? 59 : exit ? 373 : across ? 102 : 330;
    const cy = reserve(x, entry ? b : exit ? a : across ? a + (b - a) * 0.32 : (a + b) / 2);
    const bend = entry || exit ? 0 : Math.sign(b - a) * 18;
    const d = `M${startX} ${a} C${x} ${a} ${x} ${cy - bend} ${x} ${cy} S${x} ${b} ${endX} ${b}`;
    const name = (key: string) => roles.value.find((r) => 'role:' + r.id === key)?.name;
    return {
      count,
      d,
      x,
      y: cy,
      target,
      label: (name(source) ?? '任务进入') + ' → ' + (name(target) ?? '办结归档'),
    };
  });
});
</script>
<template>
  <svg
    :viewBox="'0 0 430 ' + height"
    role="img"
    :aria-label="title + ' 岗位协作沙盘'"
    :class="{ playing, running }"
  >
    <defs>
      <marker :id="marker" markerWidth="5" markerHeight="5" refX="4" refY="2.5" orient="auto">
        <path d="M0 0L5 2.5L0 5Z" fill="var(--chart-link)" />
      </marker>
    </defs>
    <g v-for="(e, i) in edges" :key="i" :class="{ flowing: e.count }">
      <path :d="e.d" class="edge" :marker-end="'url(#' + marker + ')'" />
    </g>
    <g v-for="(e, i) in edges" :key="'count' + i">
      <g v-if="e.count" class="flow-count" :transform="'translate(' + e.x + ',' + e.y + ')'">
        <title>{{ e.label }} · {{ e.count }} 次</title>
        <rect
          x="-19"
          y="-12"
          width="38"
          height="24"
          rx="12"
          :fill="e.target === 'exit' ? 'var(--replay-exit)' : 'var(--replay-entry)'"
        />
        <text
          y="5"
          class="light"
          :textLength="e.count > 999 ? 32 : undefined"
          lengthAdjust="spacingAndGlyphs"
        >
          {{ e.count }}
        </text>
      </g>
    </g>
    <g
      v-for="(caption, i) in ['任务进入', '办结归档']"
      :key="i"
      :transform="'translate(' + (i ? 412 : 18) + ',' + center + ')'"
    >
      <rect
        x="-17"
        y="-51"
        width="34"
        height="102"
        rx="15"
        :fill="i ? 'var(--replay-exit)' : 'var(--replay-entry)'"
      />
      <text v-for="(letter, j) in caption" :key="j" :y="j * 21 - 26" class="light">
        {{ letter }}
      </text>
    </g>
    <g
      v-for="n in nodes"
      :key="n.id"
      :transform="'translate(215,' + n.y + ')'"
      class="station"
      :class="{
        queued: n.state && n.state.waiting_queue > 0,
        hot: n.state && n.capacity != null && n.state.waiting_queue > n.capacity,
        ai: n.is_ai,
      }"
    >
      <title>
        {{ n.name }}<template v-if="n.state"> · 在办 {{ n.state.in_progress }} · 排队
        {{ n.state.waiting_queue }} · 累计处理 {{ n.state.completed_total }} · 转出
        {{ n.state.handoff_total }}</template>
      </title>
      <rect x="-88" y="-49" width="176" height="98" rx="15" class="node" />
      <text :y="n.state ? -25 : -6" class="name">
        {{ n.name.length > 7 ? n.name.slice(0, 6) + '…' : n.name
        }}{{ n.is_ai ? '' : ' ' + (n.capacity ?? '—') + ' 人' }}
      </text>
      <template v-if="n.state">
        <rect x="-82" y="-14" width="80" height="27" rx="12" class="queue" />
        <text x="-42" y="5" class="amount">排队 {{ n.state.waiting_queue }}</text>
        <text x="42" y="5">在办 {{ n.state.in_progress }}</text>
        <text y="34">
          累计 {{ n.state.completed_total }}
          <tspan v-if="n.is_ai">· 转出 {{ n.state.handoff_total }}</tspan>
        </text>
      </template>
      <text v-else y="21" class="hint">{{ running ? '推演中' : '等待运行记录' }}</text>
    </g>
  </svg>
</template>
<style scoped>
svg {
  display: block;
  width: 100%;
  max-width: 620px;
  min-width: 0;
  margin: auto;
}
text {
  font-size: 15px;
  text-anchor: middle;
  fill: var(--ink);
  font-weight: 500;
}
.name,
.light,
.amount {
  font-weight: 700;
}
.name {
  font-size: 17px;
}
.light {
  fill: var(--on-primary);
}
.hint {
  fill: var(--sub);
}
.edge {
  fill: none;
  stroke: var(--chart-link);
  stroke-width: 1.6;
}
.flowing .edge {
  stroke: var(--chart-active);
  stroke-width: 2.3;
  stroke-dasharray: 5 4;
}
.node {
  fill: var(--surface);
  stroke: var(--chart-link);
  stroke-width: 1.6;
}
.ai .node {
  fill: var(--replay-ai);
  stroke: var(--accent);
}
.queue {
  fill: var(--success-soft);
}
.queued .node {
  stroke: var(--warning);
  fill: var(--warning-soft);
}
.queued .queue {
  fill: var(--replay-queue);
}
.hot .node {
  stroke: var(--danger);
  fill: var(--danger-soft);
}
.hot .queue {
  fill: var(--replay-overload);
}
.hot .amount {
  fill: var(--on-primary);
}
@media (prefers-reduced-motion: no-preference) {
  .playing .flowing .edge {
    animation: move 0.65s linear infinite;
  }
  .running .node {
    animation: pulse 1.8s ease-in-out infinite;
  }
}
@keyframes move {
  to {
    stroke-dashoffset: -18;
  }
}
@keyframes pulse {
  50% {
    stroke: var(--chart-active);
    stroke-width: 3;
    fill: var(--replay-ai);
  }
}
</style>
