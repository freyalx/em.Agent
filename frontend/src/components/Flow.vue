<script setup lang="ts">
import { computed } from 'vue';
import { Graph, layout } from '@dagrejs/dagre';
import type { Content, Plan } from '../api';
const props = defineProps<{
  workflow: Content['workflow'];
  rules?: Content['rules'];
  allocations?: Plan['config']['task_allocations'];
}>();
function participates(name: string) {
  if (/收单|分类|归档|开始|结束/.test(name)) return false;
  const all = props.rules || [];
  const matching = all.filter((r) => name.includes(r.task_type));
  const rules = matching.length ? matching : all;
  const ai = rules.filter(
    (r) =>
      r.ai_allowed &&
      !r.human_only &&
      (!props.allocations ||
        props.allocations.some((a) => a.task_type === r.task_type && a.ai_share > 0)),
  );
  if (/复核/.test(name.replaceAll('复核员', ''))) return ai.some((r) => r.ai_reviewer_id);
  if (/预审|转人工|接手|AI处理/i.test(name)) return ai.length > 0;
  return rules.length > 0 && /人工|审核|核对|处理|办理/.test(name);
}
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
      width: Math.min(156, Math.max(94, s.length * 15 + 24)),
      height: 80,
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
        simulated: participates(name),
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
        <path d="M0 0 10 5 0 10 2 5Z" fill="var(--chart-link)" />
      </marker>
    </defs>
    <path
      v-for="(l, i) of drawing.lines"
      :key="i"
      :d="l.path"
      fill="none"
      stroke="var(--chart-link)"
      stroke-width="1.6"
      marker-end="url(#tip)"
    >
      <title>{{ l.label }}</title>
    </path>
    <g v-for="(n, i) of drawing.nodes" :key="i" :class="n.style">
      <title>
        {{ n.name }} ·
        {{
          n.simulated
            ? '参与仿真：按方案与任务规则触发，实际发生以运行事件为准'
            : '流程示意：未映射独立计时环节'
        }}
      </title>
      <rect :x="n.x - n.width / 2" :y="n.y - 40" :width="n.width" height="80" rx="11" />
      <text :x="n.x" :y="n.y + (n.name.length > 9 ? -17 : -6)" text-anchor="middle">
        {{ n.name.slice(0, 9) }}
        <tspan v-if="n.name.length > 9" :x="n.x" dy="17">
          {{ n.name.slice(9, 17) }}{{ n.name.length > 17 ? '…' : '' }}
        </tspan>
      </text>
      <text
        :x="n.x"
        :y="n.y + 24"
        text-anchor="middle"
        :style="{ fontSize: '12px', fill: n.simulated ? 'var(--success)' : 'var(--sub)' }"
      >
        {{ n.simulated ? '参与仿真' : '流程示意' }}
      </text>
    </g>
  </svg>
  <div v-else class="empty">编辑流程后将在这里生成流程图。</div>
  <small v-if="workflow.steps.length"
    >参与仿真：按任务规则与方案触发，以实际事件为准。流程示意：不单独计时。</small
  >
</template>
