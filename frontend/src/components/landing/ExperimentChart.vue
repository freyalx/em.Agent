<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { cases } from '../../domain/landingData';
import LandingTabs from './LandingTabs.vue';
const props = defineProps<{ experiment: (typeof cases)[number] }>();
const trend = ref(0);
const colors = ['#7794c5', '#0055ff', '#00a9c9'];
const otherMetric = computed(() =>
  props.experiment.secondary === '整班预算' ? '平均排队' : '平均办结',
);
const series = computed(() =>
  trend.value
    ? props.experiment.trend
    : props.experiment.core.map((v, i) => [v, props.experiment.comparison[i]]),
);
const max = computed(() => Math.ceil(Math.max(...series.value.flat()) / 4) * 4);
const labels = computed(() =>
  trend.value
    ? Array.from(
        { length: 4 },
        (_, i) => `${i * props.experiment.interval}–${(i + 1) * props.experiment.interval} 分`,
      )
    : [props.experiment.metric, otherMetric.value],
);
const tip = ref<{ x: number; y: number; label: string } | null>(null);
watch(series, () => (tip.value = null));
const groups = computed(() =>
  series.value.map((values, i) =>
    values.map((v, j) => ({
      x: trend.value ? 80 + j * 160 : 162 + j * 275 + (i - 1) * 49,
      y: 232 - (v / max.value) * 192,
      label: `${'ABC'[i]} · ${labels.value[j]} · ${v.toFixed(2)} 分钟`,
      value: v.toFixed(2),
    })),
  ),
);
function curve(points: { x: number; y: number }[]) {
  return points
    .map(({ x, y }, i) =>
      i === 0 ? `M${x} ${y}` : `C${x - 80} ${points[i - 1].y} ${x - 80} ${y} ${x} ${y}`,
    )
    .join(' ');
}
</script>
<template>
  <div class="lp-chart">
    <LandingTabs v-model="trend" label="实验图表" :options="['核心指标对照', '班次排队趋势']" />
    <div class="lp-legend">
      <span v-for="(plan, i) in experiment.plans" :key="plan"
        ><i :style="{ background: colors[i] }"></i>{{ 'ABC'[i] }} · {{ plan }}</span
      >
    </div>
    <svg
      viewBox="0 0 610 280"
      :aria-label="trend ? '按到达时段统计的平均排队分钟数' : '分方案办结和排队分钟数'"
      font-size="13"
      fill="#475467"
    >
      <text x="10" y="17">{{ trend ? '平均排队（分钟）' : '分钟' }}</text>
      <g v-for="i in 5" :key="i" :transform="'translate(0 ' + (280 - i * 48) + ')'">
        <path d="M40 0H588" stroke="#dfe8f5" />
        <text x="28" y="5" text-anchor="end">{{ ((i - 1) * max) / 4 }}</text>
      </g>
      <text
        v-for="(label, j) in labels"
        :key="label"
        :x="groups[1][j].x"
        y="262"
        text-anchor="middle"
      >
        {{ label }}
      </text>
      <g v-for="(points, i) in groups" :key="i" :fill="colors[i]">
        <path v-if="trend" :d="curve(points)" :stroke="colors[i]" stroke-width="3" fill="none" />
        <g
          v-for="point in points"
          :key="point.label"
          tabindex="0"
          role="img"
          :aria-label="point.label"
          class="lp-point"
          @mouseenter="tip = point"
          @mouseleave="tip = null"
          @focus="tip = point"
          @blur="tip = null"
          @keydown.esc="tip = null"
        >
          <circle
            v-if="trend"
            :cx="point.x"
            :cy="point.y"
            :r="9 - i * 2"
            stroke="white"
            stroke-width="2"
          />
          <template v-else>
            <rect
              :x="point.x - 18"
              :y="point.y"
              width="36"
              :height="Math.max(2, 232 - point.y)"
              rx="3"
            />
            <text
              :x="point.x"
              :y="point.y - 8"
              font-weight="600"
              text-anchor="middle"
              fill="#101828"
            >
              {{ point.value }}
            </text>
          </template>
        </g>
      </g>
      <g
        v-if="tip"
        role="tooltip"
        pointer-events="none"
        :transform="`translate(${Math.max(120, Math.min(490, tip.x))} ${tip.y - 39})`"
      >
        <rect x="-116" width="232" height="30" rx="6" fill="#081b36" />
        <text y="20" text-anchor="middle" fill="white">{{ tip.label }}</text>
      </g>
    </svg>
    <small>同输入快照 · 随机种子 seed=42 · 仅作演示基线参考</small>
  </div>
</template>
