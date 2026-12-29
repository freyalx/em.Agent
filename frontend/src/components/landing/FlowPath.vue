<script setup lang="ts">
defineProps<{ d: string; color: string; width: number }>();
</script>
<template>
  <g fill="none" :stroke="color" stroke-linecap="round" stroke-linejoin="round">
    <path :d="d" :stroke-width="width" opacity=".24" />
    <path class="lp-dashes" :d="d" stroke-width="2" stroke-dasharray="6 8" />
    <circle
      v-for="i in 2"
      :key="i"
      class="lp-particle"
      :r="width / 3 + 1"
      :fill="color"
      stroke="white"
      :style="{ offsetPath: 'path(&quot;' + d + '&quot;)', animationDelay: -i * 1.7 + 's' }"
    />
  </g>
</template>
