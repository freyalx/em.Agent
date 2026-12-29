<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue';
import { cases } from '../../domain/landingData';
import LandingTabs from './LandingTabs.vue';
const props = defineProps<{ experiment: (typeof cases)[number] }>();
const trend = ref(0);
const colors = ['#556b88', '#0052d9', '#00758a'];
const plot = ref<SVGSVGElement>();
const inView = ref(false);
let observer: IntersectionObserver;
onMounted(() => {
  observer = new IntersectionObserver(([entry]) => {
    inView.value = entry.isIntersecting;
  });
  observer.observe(plot.value!);
});
onUnmounted(() => observer.disconnect());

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
      <span v-for="(plan, i) in experiment.legend" :key="plan" :title="experiment.plans[i]"
        ><i :style="{ background: colors[i] }"></i>{{ 'ABC'[i] }} · {{ plan }}</span
      >
    </div>
    <svg
      ref="plot"
      :class="{ 'in-view': inView }"
      viewBox="0 0 610 280"
      :aria-label="trend ? '按到达时段统计的平均排队分钟数' : '分方案办结和排队分钟数'"
      font-size="13"
      fill="var(--body)"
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
      <g v-for="(points, i) in groups" :key="`${experiment.title}-${trend}-${i}`" :fill="colors[i]">
        <path
          v-if="trend"
          class="lp-line"
          pathLength="1"
          :d="curve(points)"
          :stroke="colors[i]"
          stroke-width="3"
          fill="none"
          :style="{ animationDelay: i * 70 + 'ms' }"
        />
        <g
          v-for="(point, j) in points"
          :key="point.label"
          tabindex="0"
          role="img"
          :aria-label="point.label"
          class="lp-point"
          :style="{
            '--delay': (trend ? i * 70 + j * 115 : (j * groups.length + i) * 60) + 'ms',
          }"
          @mouseenter="tip = point"
          @mouseleave="tip = null"
          @focus="tip = point"
          @blur="tip = null"
          @keydown.esc="tip = null"
        >
          <template v-if="trend">
            <circle class="lp-ripple" :cx="point.x" :cy="point.y" r="10" />
            <circle
              class="lp-dot"
              :cx="point.x"
              :cy="point.y"
              :r="9 - i * 2"
              stroke="white"
              stroke-width="2"
            />
          </template>
          <template v-else>
            <rect
              class="lp-bar"
              :x="point.x - 18"
              :y="Math.min(230, point.y)"
              width="36"
              :height="Math.max(2, 232 - point.y)"
              rx="3"
            />
            <text
              :x="point.x"
              :y="point.y - 8"
              font-weight="600"
              text-anchor="middle"
              fill="var(--title)"
            >
              {{ point.value }}
            </text>
          </template>
        </g>
      </g>
      <g
        v-if="tip"
        :key="tip.label"
        role="tooltip"
        pointer-events="none"
        :transform="`translate(${Math.max(120, Math.min(490, tip.x))} ${tip.y - 39})`"
      >
        <rect x="-116" width="232" height="30" rx="8" fill="white" stroke="#bfceed" />
        <text y="20" text-anchor="middle" fill="var(--title)">
          {{ tip.label }}
        </text>
      </g>
    </svg>
    <small>种子 42</small>
  </div>
</template>

<style scoped>
.lp-bar {
  transform-box: fill-box;
  transform-origin: center bottom;
}
.lp-point:is(:hover, :focus) .lp-bar {
  filter: brightness(1.1);
}
.lp-ripple {
  opacity: 0;
  pointer-events: none;
  transform-box: fill-box;
  transform-origin: center;
}
.lp-point:is(:hover, :focus) .lp-ripple {
  opacity: 0.25;
}
[role='tooltip'] {
  filter: drop-shadow(0 3px 5px #1a47751a);
}
@media (prefers-reduced-motion: no-preference) {
  .in-view .lp-bar {
    animation: lp-bar-rise 650ms var(--ease-out) var(--delay) backwards;
    transition:
      scale 240ms var(--ease-out),
      filter 240ms var(--ease-out);
  }
  .lp-point:is(:hover, :focus) .lp-bar {
    scale: 1.07 1.015;
  }
  .in-view .lp-line {
    stroke-dasharray: 1;
    animation: lp-line-draw 950ms var(--ease-out) backwards;
  }
  .in-view .lp-dot,
  .in-view .lp-point text {
    animation: lp-chart-fade 360ms var(--ease-out) var(--delay) backwards;
  }
  .lp-point:is(:hover, :focus) .lp-ripple {
    animation: lp-chart-ripple 1.25s var(--ease-out) infinite;
  }
  [role='tooltip'] {
    animation: lp-chart-fade 200ms var(--ease-out);
  }
}
@keyframes lp-bar-rise {
  from {
    transform: scaleY(0);
  }
}
@keyframes lp-line-draw {
  from {
    stroke-dashoffset: 1;
  }
}
@keyframes lp-chart-fade {
  from {
    opacity: 0;
  }
}
@keyframes lp-chart-ripple {
  from {
    opacity: 0.45;
  }
  to {
    opacity: 0;
    transform: scale(2.3);
  }
}
</style>
