<script setup lang="ts">
import { useId } from 'vue';
import { Cable, CloudOff } from '@lucide/vue';
import type { ActiveModel } from '../api';
defineProps<{ family?: ActiveModel['family'] }>();
const gradient = useId();
</script>

<template>
  <span class="emblem" :class="family" aria-hidden="true">
    <Cable v-if="family === 'custom'" />
    <CloudOff v-else-if="!family || family === 'offline'" />
    <svg v-else viewBox="0 0 32 32" fill="currentColor">
      <g v-if="family === 'qwen'">
        <path
          v-for="i in 3"
          :key="i"
          :transform="'rotate(' + i * 120 + ' 16 16)'"
          d="M16 1 25 16h-6L16 11l-3 5H7L16 1Z"
        />
      </g>
      <g v-if="family === 'deepseek'">
        <path
          d="M2 12q5-4 12 2l4 3q6 4 8-4-5-2-4-8 4 1 6 5 1-3 4-3 0 5-4 7-1 13-14 12Q4 25 2 12Z"
        />
        <path d="M8 20q5 5 14 2-8 6-14-2" fill="white" />
        <circle cx="8" cy="15.5" r="1.4" fill="white" />
      </g>
      <g
        v-if="family === 'gpt'"
        fill="none"
        stroke="currentColor"
        stroke-linejoin="round"
        stroke-width="2.4"
      >
        <path
          v-for="i in 6"
          :key="i"
          :transform="'rotate(' + i * 60 + ' 16 16)'"
          d="M11 19V9a7 7 0 0 1 13-3L26 10"
        />
      </g>
      <g v-if="family === 'gemini'">
        <linearGradient :id="gradient" x1="0" y1="0" x2="1" y2="1">
          <stop stop-color="#ff7552" />
          <stop offset=".43" stop-color="#9657de" />
          <stop offset=".73" stop-color="#327cff" />
          <stop offset="1" stop-color="#00cbb9" />
        </linearGradient>
        <path
          :fill="'url(#' + gradient + ')'"
          d="M16 0Q18 14 32 16 18 18 16 32 14 18 0 16 14 14 16 0"
        />
      </g>
      <g v-if="family === 'claude'">
        <path
          v-for="i in 13"
          :key="i"
          :transform="'rotate(' + (i * 360) / 13 + ' 16 16)'"
          :d="i % 2 ? 'M14 1h3l.5 16h-3Z' : 'M14 4h3l.5 13h-3Z'"
        />
      </g>
    </svg>
  </span>
</template>

<style scoped>
.emblem {
  color: color-mix(in srgb, var(--vendor, var(--sub)), white var(--vendor-light));
  background: color-mix(in srgb, currentColor 8%, var(--surface));
  border: 1px solid color-mix(in srgb, currentColor 16%, var(--surface));
  width: var(--badge-size, 1.55rem);
  aspect-ratio: 1;
  display: inline-grid;
  place-items: center;
  flex: none;
  border-radius: 30%;
}
.emblem svg {
  width: 74%;
  height: 74%;
  color: inherit;
}
.qwen {
  --vendor: #6657ef;
}
.deepseek {
  --vendor: #195ae1;
}
.gpt {
  --vendor: #0b8269;
}
.gemini {
  --vendor: #4b7bed;
}
.claude {
  --vendor: #d96032;
}
.custom {
  --vendor: #415c85;
}
</style>
