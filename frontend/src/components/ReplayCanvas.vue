<script setup lang="ts">
import { computed, useId } from 'vue';
import type { Frame, Timeline } from '../domain/timeline';
const props = defineProps<{ timeline: Timeline; frame: Frame; playing: boolean }>();
const marker = useId();
const roles = computed(() =>
  [...props.timeline.roles].sort((a, b) => Number(b.is_ai) - Number(a.is_ai)),
);
const height = computed(() => Math.max(1, roles.value.length) * 112 + 12);
const center = computed(() => height.value / 2);
function y(key: string) {
  return 62 + 112 * roles.value.findIndex((role) => 'role:' + role.id === key);
}
const edges = computed(() => {
  const map = new Map<string, Frame['edge_flows'][number]>();
  for (const f of props.timeline.frames)
    for (const e of f.edge_flows) map.set(JSON.stringify([e.source, e.target]), e);
  return Array.from(map.values(), ({ source, target }) => {
    const count =
      props.frame.edge_flows.find((e) => e.source === source && e.target === target)?.count ?? 0;
    const mid = center.value,
      a = y(source),
      b = y(target);
    if (source === 'entry')
      return {
        count,
        d: `M80 ${mid} C118 ${mid},104 ${b - 18},156 ${b - 18}`,
        x: 112,
        y: (mid + b - 18) / 2,
      };
    if (target === 'exit')
      return {
        count,
        d: `M364 ${a + 18} C416 ${a + 18},402 ${mid},440 ${mid}`,
        x: 409,
        y: (mid + a + 18) / 2,
      };
    const sign = b >= a ? 1 : -1;
    const side = sign === 1 ? 364 : 156;
    const x = side + sign * 34;
    return {
      count,
      d: `M${side} ${a - 15} C${x} ${a - 15},${x} ${b + 15},${side} ${b + 15}`,
      x: side + sign * 25,
      y: (a + b) / 2,
    };
  });
});
const nodes = computed(() =>
  roles.value.map((role, i) => ({
    ...role,
    ...props.frame.node_states[role.id],
    y: 62 + 112 * i,
  })),
);
</script>
<template>
  <svg
    :viewBox="'0 0 520 ' + height"
    role="img"
    :aria-label="timeline.plan_title + ' 岗位协作沙盘'"
    :class="{ playing }"
  >
    <defs>
      <marker :id="marker" markerWidth="6" markerHeight="6" refX="5" refY="3" orient="auto">
        <path d="M0 0L6 3L0 6Z" fill="#8098ae" />
      </marker>
    </defs>
    <g v-for="(e, i) in edges" :key="i" :class="{ flowing: e.count }">
      <path :d="e.d" class="edge" :marker-end="'url(#' + marker + ')'" />
    </g>
    <g v-for="(e, i) in edges" :key="'count' + i">
      <g v-if="e.count" :transform="'translate(' + e.x + ',' + e.y + ')'">
        <rect x="-15" y="-10" width="30" height="20" rx="9" fill="#285979" />
        <text y="4" class="light">{{ e.count }}</text>
      </g>
    </g>
    <g
      v-for="(title, i) in ['任务进入', '办结归档']"
      :key="i"
      :transform="'translate(' + (i ? 478 : 42) + ',' + center + ')'"
    >
      <rect x="-38" y="-22" width="76" height="44" rx="14" fill="#35557a" />
      <text y="5" class="light">{{ title }}</text>
    </g>
    <g
      v-for="n in nodes"
      :key="n.id"
      :transform="'translate(260,' + n.y + ')'"
      class="station"
      :class="{
        queued: n.waiting_queue > 0,
        hot: n.capacity != null && n.waiting_queue > n.capacity,
      }"
    >
      <title>
        {{ n.name }} · 在办 {{ n.in_progress }} · 排队 {{ n.waiting_queue }} · 累计处理
        {{ n.completed_total }} · 转出 {{ n.handoff_total }}
      </title>
      <rect x="-102" y="-46" width="204" height="92" rx="15" class="node" />
      <text y="-23" class="name">
        {{ n.name.length > 10 ? n.name.slice(0, 9) + '…' : n.name }}
        {{ n.is_ai ? '' : (n.capacity ?? '—') + ' 人' }}
      </text>
      <rect x="-93" y="-13" width="92" height="26" rx="12" class="queue" />
      <text x="-47" y="5" class="amount">排队 {{ n.waiting_queue }}</text>
      <text x="49" y="5">在办 {{ n.in_progress }}</text>
      <text y="33">
        累计处理 {{ n.completed_total }}
        <tspan v-if="n.is_ai">· 转人工 {{ n.handoff_total }}</tspan>
      </text>
    </g>
  </svg>
</template>
<style scoped>
svg {
  width: 100%;
  display: block;
  min-width: 0;
  max-width: 660px;
  margin: auto;
}
text {
  font-size: 14px;
  text-anchor: middle;
  fill: #324d69;
}
.light {
  fill: white;
  font-size: 13px;
}
.edge {
  fill: none;
  stroke: #c4d4e4;
  stroke-width: 1.6;
}
.flowing .edge {
  stroke: #347a9d;
  stroke-width: 2.2;
  stroke-dasharray: 5 4;
}
@media (prefers-reduced-motion: no-preference) {
  .playing .flowing .edge {
    animation: move 0.65s linear infinite;
  }
}
@keyframes move {
  to {
    stroke-dashoffset: -18;
  }
}
.node {
  fill: white;
  stroke: #bdcfe3;
  stroke-width: 1.5;
}
.name,
.amount {
  font-weight: 700;
}
.queue {
  fill: #e6f5ee;
}
.queued .node {
  stroke: #e7a34e;
  fill: #fff6ea;
}
.queued .queue {
  fill: #f9d091;
}
.hot .node {
  stroke: #cd614a;
  fill: #fff1eb;
}
.hot .queue {
  fill: #b74228;
}
.hot .amount {
  fill: white;
}
</style>
