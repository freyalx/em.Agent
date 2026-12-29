<script setup lang="ts">
import { ref, useId, nextTick, watch } from 'vue';
import { Info } from '@lucide/vue';
defineProps<{ label: string }>();
const id = useId(),
  trigger = ref<HTMLButtonElement>(),
  tip = ref<HTMLElement>();
const open = ref(false),
  pinned = ref(false);
function position() {
  if (!trigger.value || !tip.value) return;
  const r = trigger.value.getBoundingClientRect(),
    box = tip.value;
  box.style.left = Math.max(8, Math.min(r.left, innerWidth - box.offsetWidth - 8)) + 'px';
  box.style.top =
    Math.max(
      8,
      r.bottom + box.offsetHeight + 14 > innerHeight ? r.top - box.offsetHeight - 6 : r.bottom + 6,
    ) + 'px';
}
function show() {
  open.value = true;
  nextTick(position);
}
function hide() {
  open.value = pinned.value = false;
}
function toggle() {
  if (pinned.value) hide();
  else {
    pinned.value = true;
    show();
  }
}
function outside(e: PointerEvent) {
  if (!trigger.value?.contains(e.target as Node) && !tip.value?.contains(e.target as Node)) hide();
}
watch(open, (visible, _, cleanup) => {
  if (!visible) return;
  window.addEventListener('resize', position);
  window.addEventListener('scroll', position, true);
  document.addEventListener('pointerdown', outside);
  cleanup(() => {
    window.removeEventListener('resize', position);
    window.removeEventListener('scroll', position, true);
    document.removeEventListener('pointerdown', outside);
  });
});
</script>
<template>
  <button
    ref="trigger"
    type="button"
    class="info-tip"
    :aria-label="label"
    :aria-expanded="open"
    :aria-describedby="open ? id : undefined"
    @mouseenter="show"
    @focus="show"
    @mouseleave="!pinned && hide()"
    @blur="hide"
    @click="toggle"
    @keydown.esc.stop="hide"
  >
    <Info aria-hidden="true" />
  </button>
  <Teleport to="body"
    ><div v-if="open" ref="tip" :id="id" role="tooltip"><slot /></div
  ></Teleport>
</template>
<style scoped>
.info-tip {
  display: inline-flex;
  vertical-align: middle;
  align-items: center;
  justify-content: center;
  width: 1.6rem;
  height: 1.6rem;
  color: var(--sub);
  background: transparent;
  padding: 0;
  border-radius: 50%;
}
.info-tip:hover,
.info-tip:focus-visible {
  background: var(--accent-soft);
  color: var(--blue);
}
[role='tooltip'] {
  position: fixed;
  z-index: 2000;
  width: min(310px, calc(100vw - 16px));
  background: var(--tooltip);
  color: var(--on-primary);
  padding: 12px 16px;
  line-height: 1.65;
  font-size: 0.84rem;
  border-radius: 12px;
  box-shadow: var(--overlay-shadow);
  overflow-wrap: anywhere;
}
</style>
