<script setup lang="ts">
import { computed } from 'vue';
const props = defineProps<{ text: string }>();
const pieces = computed(() => props.text.split(/([\[【]\s*E\d+(?:\s*[,，、]\s*E\d+)*\s*[\]】])/g));
</script>
<template>
  <template v-for="(part, i) in pieces" :key="i">
    <template v-if="i % 2"
      ><span class="citation" v-for="(ref, j) in part.match(/E\d+/g)" :key="j">{{
        ref
      }}</span></template
    >
    <template v-else>{{ part }}</template>
  </template>
</template>
<style scoped>
.citation {
  background: var(--accent-soft);
  color: var(--blue);
  border: 1px solid var(--accent-border);
  border-radius: 6px;
  display: inline-block;
  font-size: 0.8em;
  font-weight: 650;
  padding: 0 0.4em;
  margin: 0 0.16em;
  line-height: 1.55;
}
</style>
