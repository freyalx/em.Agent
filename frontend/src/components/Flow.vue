<script setup lang="ts">
import { computed } from 'vue';
import { Graph, layout } from '@dagrejs/dagre';
import type { Content } from '../api';
const props = defineProps<{ workflow: Content['workflow'] }>();
const drawing = computed(() => {
  const g = new Graph({ multigraph: true }).setGraph({
    rankdir: 'LR',
    nodesep: 26,
    ranksep: 34,
    marginx: 14,
    marginy: 16,
  });
  const steps = props.workflow.steps,
    labels = new Map(steps.map((s, i) => [s, String(i)]));
  steps.forEach((s, i) =>
    g.setNode(String(i), {
      label: s,
      width: Math.min(156, Math.max(78, s.length * 15 + 24)),
      height: 58,
    }),
  );
  const links = props.workflow.edges.length
    ? props.workflow.edges
    : steps.slice(1).map((s, i) => ({ source: steps[i], target: s, condition: '' }));
  links.forEach((e, i) => {
    if (labels.has(e.source) && labels.has(e.target))
      g.setEdge(labels.get(e.source)!, labels.get(e.target)!, { label: e.condition }, String(i));
  });
  layout(g);
  return {
    box: '0 0 ' + g.graph().width + ' ' + g.graph().height,
    nodes: g.nodes().map((id) => {
      const n = g.node(id),
        name = steps[Number(id)];
      return {
        ...n,
        name,
        style:
          !g.inEdges(id)?.length || !g.outEdges(id)?.length
            ? 'green'
            : name.includes('AI')
              ? 'violet'
              : /人工|坐席|受理/.test(name)
                ? 'orange'
                : 'blue',
      };
    }),
    lines: g.edges().map((e) => ({
      label: g.edge(e).label,
      path:
        'M' +
        g
          .edge(e)
          .points.map((p: { x: number; y: number }) => p.x + ',' + p.y)
          .join(' L'),
    })),
  };
});
</script>
<template>
  <svg
    v-if="workflow.steps.length"
    class="flow"
    :viewBox="drawing.box"
    role="img"
    aria-label="业务流程图"
  >
    <defs>
      <marker
        id="tip"
        viewBox="0 0 10 10"
        refX="9"
        refY="5"
        markerWidth="6"
        markerHeight="6"
        orient="auto"
      >
        <path d="M0 0 10 5 0 10 2 5Z" fill="#516b89" />
      </marker>
    </defs>
    <path
      v-for="(l, i) of drawing.lines"
      :key="i"
      :d="l.path"
      fill="none"
      stroke="#516b89"
      stroke-width="1.6"
      marker-end="url(#tip)"
    >
      <title>{{ l.label }}</title>
    </path>
    <g v-for="(n, i) of drawing.nodes" :key="i" :class="n.style">
      <title>{{ n.name }}</title>
      <rect :x="n.x - n.width / 2" :y="n.y - 29" :width="n.width" height="58" rx="11" />
      <text :x="n.x" :y="n.y + (n.name.length > 9 ? -4 : 5)" text-anchor="middle">
        {{ n.name.slice(0, 9) }}
        <tspan v-if="n.name.length > 9" :x="n.x" dy="17">
          {{ n.name.slice(9, 17) }}{{ n.name.length > 17 ? '…' : '' }}
        </tspan>
      </text>
    </g>
  </svg>
  <div v-else class="empty">编辑流程后将在这里生成流程图。</div>
</template>
