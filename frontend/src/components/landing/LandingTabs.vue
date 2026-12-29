<script setup lang="ts">
const selected = defineModel<number>({ required: true });
const props = defineProps<{ label: string; options: readonly string[] }>();
function move(event: KeyboardEvent) {
  const n = props.options.length;
  const target: Record<string, number> = {
    ArrowLeft: (selected.value + n - 1) % n,
    ArrowRight: (selected.value + 1) % n,
    Home: 0,
    End: n - 1,
  };
  if (!(event.key in target)) return;
  event.preventDefault();
  selected.value = target[event.key];
  (event.currentTarget as HTMLElement).querySelectorAll('button')[selected.value].focus();
}
</script>
<template>
  <div class="lp-tabs" role="tablist" :aria-label="label" @keydown="move">
    <button
      v-for="(text, i) in options"
      :key="text"
      role="tab"
      :aria-selected="selected === i"
      :tabindex="selected === i ? 0 : -1"
      @click="selected = i"
    >
      {{ text }}
    </button>
  </div>
</template>
