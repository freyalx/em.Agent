<script setup lang="ts">
// Project a rectangular solid from its back corner along the two 30° floor axes.
const {
  w,
  d,
  h,
  top = '#fff',
  left = '#b8d5fc',
  right = '#789fe7',
} = defineProps<{ w: number; d: number; h: number; top?: string; left?: string; right?: string }>();
const slope = Math.tan(Math.PI / 6);
</script>
<template>
  <g stroke-linejoin="round">
    <path :d="`M${-d} ${d * slope}l${w} ${w * slope}v${h}l${-w} ${-w * slope}Z`" :fill="left" />
    <path :d="`M${w} ${w * slope}l${-d} ${d * slope}v${h}l${d} ${-d * slope}Z`" :fill="right" />
    <path :d="`M0 0l${w} ${w * slope}l${-d} ${d * slope}l${-w} ${-w * slope}Z`" :fill="top" />
  </g>
</template>
