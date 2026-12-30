<script setup lang="ts">
import { ref, watch } from 'vue';

const selected = defineModel<number>({ required: true });
const props = defineProps<{ label: string; options: readonly string[] }>();
const list = ref<HTMLDivElement>();
const indicator = ref<{
  width: string;
  transform: string;
  transition?: string;
}>();

function alignIndicator(slide = false) {
  const tab = list.value?.querySelector<HTMLButtonElement>('[aria-selected="true"]');
  if (!tab) {
    indicator.value = undefined;
    return;
  }
  const width = `${tab.offsetWidth}px`;
  const transform = `translateX(${tab.offsetLeft}px)`;
  if (indicator.value?.width === width && indicator.value.transform === transform) return;
  indicator.value = {
    width,
    transform,
    transition: slide ? undefined : 'none',
  };
}

// A label can change width even when the surrounding tab list stays the same size.
watch(
  [list, () => props.options.length],
  ([element], _, onCleanup) => {
    if (!element) return;
    const observer = new ResizeObserver(() => alignIndicator());
    observer.observe(element, { box: 'border-box' });
    element
      .querySelectorAll('button')
      .forEach((tab) => observer.observe(tab, { box: 'border-box' }));
    onCleanup(() => observer.disconnect());
    alignIndicator();
  },
  { flush: 'post' },
);
watch(selected, () => alignIndicator(true), { flush: 'post' });

function move(event: KeyboardEvent) {
  const n = props.options.length;
  const target: Record<string, number> = {
    ArrowLeft: (selected.value + n - 1) % n,
    ArrowRight: (selected.value + 1) % n,
    Home: 0,
    End: n - 1,
  };
  if (!Object.hasOwn(target, event.key)) return;
  event.preventDefault();
  const index = target[event.key];
  selected.value = index;
  list.value?.querySelectorAll('button')[index].focus();
}
</script>
<template>
  <div ref="list" class="lp-tabs" role="tablist" :aria-label="label" @keydown="move">
    <span v-if="indicator" class="lp-tab-indicator" aria-hidden="true" :style="indicator"></span>
    <button
      v-for="(text, i) in options"
      :key="i"
      type="button"
      role="tab"
      :aria-selected="selected === i"
      :tabindex="selected === i ? 0 : -1"
      @click="selected = i"
    >
      {{ text }}
    </button>
  </div>
</template>

<style scoped>
.landing-page .lp-tabs {
  position: relative;
  min-width: 0;
  max-width: 100%;
  overflow: clip;
  border-radius: 999px;
}
.lp-tab-indicator {
  position: absolute;
  inset: 4px auto 4px 0;
  pointer-events: none;
  border-radius: inherit;
  background: white;
  box-shadow: 0 2px 7px #1a47751c;
}
.landing-page .lp-tabs button {
  position: relative;
  border-radius: inherit;
  overflow-wrap: anywhere;
  text-wrap: balance;
}
.landing-page .lp-tabs button:focus-visible {
  outline-offset: 0;
}
@media (prefers-reduced-motion: no-preference) {
  .lp-tab-indicator {
    transition:
      transform 360ms var(--ease-out),
      width 360ms var(--ease-out);
  }
  .lp-tabs button {
    transition: color 200ms var(--ease-out);
  }
}
</style>
