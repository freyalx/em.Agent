<script setup lang="ts">
import { ref } from 'vue';
import { ArrowRight } from '@lucide/vue';
import { departments, type Department } from '../../domain/landingData';
import DepartmentScene from './DepartmentScene.vue';
import IsoBlock from './IsoBlock.vue';
import FlowPath from './FlowPath.vue';
import LandingTabs from './LandingTabs.vue';

const emit = defineEmits<{ select: [id: Department] }>();
const mode = ref(1),
  current = ref<(typeof departments)[number]>(departments[0]);
const layout = {
  service: [139, 240, 103, 93],
  warehouse: [541, 240, 577, 93],
  people: [340, 94, 174, 25],
  research: [340, 379, 526, 418],
};
const routes = [
  ['M139 240L340 124L541 240', 'M541 240L340 356L139 240'],
  [
    'M139 240L232 294L340 232L448 294L541 240',
    'M340 116L240 174L340 232L440 174L541 240',
    'M340 232L401 267L278 338L340 374',
  ],
];
</script>
<template>
  <div class="lp-enterprise" :class="{ connected: mode }">
    <div class="lp-control">
      <b><i class="lp-lamp"></i>企业沙盘</b
      ><LandingTabs v-model="mode" label="沙盘模式" :options="['纯人工基线', 'AI 协同接入']" />
    </div>
    <svg viewBox="0 0 680 490" aria-label="企业部门与 AI 协作管线">
      <defs>
        <linearGradient id="campus" x2=".25" y2="1">
          <stop stop-color="#fff" />
          <stop offset="1" stop-color="#d7eaff" />
        </linearGradient>
        <pattern id="floor-grid" width="44" height="25.4" patternUnits="userSpaceOnUse">
          <path
            d="M0 12.7L22 0L44 12.7L22 25.4Z"
            stroke="#8abadf"
            opacity=".37"
            stroke-width=".9"
            fill="none"
          />
        </pattern>
        <linearGradient id="tower" x2="0" y2="1">
          <stop stop-color="#006ea7" />
          <stop offset="1" stop-color="#0052d9" />
        </linearGradient>
      </defs>
      <g transform="translate(340 48)">
        <IsoBlock
          class="lp-platform"
          :w="321"
          :d="321"
          :h="23"
          top="url(#campus)"
          left="#a8c9f7"
          right="#739fec"
        />
        <IsoBlock
          :w="321"
          :d="321"
          :h="10"
          top="url(#floor-grid)"
          left="#e4f4ff"
          right="#bdd9ff"
          stroke="#fff"
          stroke-width="2"
        />
        <path
          d="M-290 194L-252 216M-245 220L-235 226M290 194L252 216M245 220L235 226"
          stroke="#fff"
          stroke-width="3"
        />
      </g>
      <g :key="mode" class="lp-change">
        <FlowPath
          v-for="(route, i) in routes[mode]"
          :key="route"
          :d="route"
          :width="11"
          :color="mode && i % 2 ? '#00b8d9' : '#0055ff'"
        />
      </g>
      <g
        class="lp-hub"
        :aria-label="mode ? 'AI 中枢已接入' : 'AI 中枢休眠'"
        role="img"
        transform="translate(340 239) scale(.94)"
      >
        <ellipse
          class="lp-pulse"
          rx="85"
          ry="48"
          fill="#c7f4ff"
          stroke="#00b8d9"
          stroke-width="2"
        />
        <IsoBlock
          transform="translate(0 -46)"
          :w="68"
          :d="68"
          :h="12"
          left="#5b97ff"
          right="#0047cf"
        />
        <IsoBlock
          transform="translate(0 -48)"
          :w="53"
          :d="53"
          :h="10"
          top="#dffaff"
          left="#00cbe3"
          right="#0076ff"
        />
        <IsoBlock
          transform="translate(0 -89)"
          :w="44"
          :d="44"
          :h="46"
          top="#63e7ff"
          left="url(#tower)"
          right="#034ad2"
          stroke="#aaf6ff"
        />
        <IsoBlock
          transform="translate(0 -97)"
          :w="47"
          :d="47"
          :h="10"
          top="#00b8d9"
          left="#90f2ff"
          right="#3ad7f8"
          stroke="white"
        />
        <path d="M0 -91L36 -70L0 -49L-36 -70Z" fill="#007aff" />
        <text transform="matrix(1 .577 0 1 -36 -23)" font-size="27" font-weight="800" fill="white">
          AI
        </text>
        <path d="M9 0l26 -15M9 -7l26 -15M9 -14l15 -9" stroke="#74f7ff" stroke-width="2" />
      </g>
      <g
        v-for="dept in departments"
        :key="dept.id"
        role="button"
        tabindex="0"
        :aria-label="dept.name"
        class="lp-department"
        @mouseenter="current = dept"
        @focus="current = dept"
        @click="emit('select', dept.id)"
        @keydown.enter.prevent="emit('select', dept.id)"
        @keydown.space.prevent="emit('select', dept.id)"
      >
        <path
          :d="`M${layout[dept.id][2]} ${layout[dept.id][3]}L${layout[dept.id][0]} ${layout[dept.id][1] - 45}`"
          stroke="#649ae7"
          stroke-dasharray="4 3"
        />
        <g
          :transform="`translate(${layout[dept.id][0]} ${layout[dept.id][1]}) scale(${dept.id === 'people' ? 0.83 : 1})`"
        >
          <ellipse
            class="lp-department-ring"
            cy="5"
            rx="106"
            ry="61"
            fill="transparent"
            stroke="#00a4ff"
            stroke-width="2"
          />
          <DepartmentScene :kind="dept.id" class="lp-building" />
        </g>
        <g :transform="`translate(${layout[dept.id][2]} ${layout[dept.id][3]})`">
          <g class="lp-department-card">
            <rect x="-63" y="-18" width="126" height="36" rx="8" fill="white" stroke="#c0d7f7" />
            <circle cx="-51" r="4" fill="#0055ff" />
            <text x="6" y="6" text-anchor="middle" font-weight="600" font-size="16" fill="#111827">
              {{ dept.name }}
            </text>
          </g>
        </g>
      </g>
    </svg>
    <button class="lp-info" @click="emit('select', current.id)">
      <span aria-live="polite"
        ><b>{{ current.name }}</b> · {{ current.work
        }}<small>{{ mode ? current.ai : 'AI 中枢休眠' }}</small></span
      >
      <span>{{ current.action }} <ArrowRight /></span>
    </button>
  </div>
</template>

<style scoped>
.lp-department-ring {
  opacity: 0;
}
.lp-department:is(:hover, :focus-visible) .lp-department-ring {
  opacity: 0.65;
}
@media (prefers-reduced-motion: no-preference) {
  .lp-department-card {
    transform-box: fill-box;
    transform-origin: center;
  }
  .lp-building,
  .lp-department-card {
    transition: transform 340ms var(--ease-out);
  }
  .lp-department:is(:hover, :focus-visible) .lp-building {
    transform: translateY(-6px);
  }
  .lp-department:is(:hover, :focus-visible) .lp-department-card {
    transform: translateY(-2px) scale(1.04);
    animation: lp-department-pop 450ms var(--ease-out);
  }
  .lp-department:is(:hover, :focus-visible) .lp-department-ring {
    animation: lp-department-pulse 1.8s var(--ease-out) infinite;
  }
}
@keyframes lp-department-pop {
  from {
    transform: none;
  }
  50% {
    transform: translateY(-4px) scale(1.075);
  }
}
@keyframes lp-department-pulse {
  to {
    stroke-width: 12;
    opacity: 0;
  }
}
</style>
