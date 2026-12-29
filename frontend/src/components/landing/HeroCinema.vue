<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue';
import { ArrowDown, ArrowRight, ChevronDown } from '@lucide/vue';
import type { Scene } from '../../domain/landingData';
import { ENGINE_NAME } from '../../domain/metrics';

const props = defineProps<{ creating: Scene | null }>();
defineEmits<{ start: []; go: [section: 'sandbox' | 'schemes'] }>();

const acts = [
  {
    image: '/hero/act1-enterprise.jpg',
    portraitFocus: '70%',
    title: ['AI 进入企业后，', '工作会怎样改变？'],
    description: '在同一家模拟企业中，先试运行，再决定如何引入 AI。',
  },
  {
    image: '/hero/act2-warehouse.jpg',
    portraitFocus: '83%',
    title: ['全量 AI 预审，', '为何反而排起长队？'],
    description: '对比 0% / 50% / 100% 预审比例，部署前提前看见复核瓶颈。',
  },
  {
    image: '/hero/act3-compare.jpg',
    portraitFocus: '66%',
    title: ['先做多方案对照，', '再决定如何引入 AI'],
    description: '锁定同一批来单与制度红线，量化人机协作的真实收益与代价。',
  },
];
const AUTOPLAY_MS = 2500;
const MIN_VISIBLE = 0.25;
const hero = ref<HTMLElement>();
const index = ref(0);
const act = computed(() => acts[index.value]);
const motion = window.matchMedia('(prefers-reduced-motion: reduce)');
const reduced = ref(motion.matches);
const hidden = ref(document.hidden);
const inView = ref(false);
const hovering = ref(false);
const keyboardFocus = ref(false);
const playing = computed(
  () =>
    inView.value &&
    !hidden.value &&
    !reduced.value &&
    !hovering.value &&
    !keyboardFocus.value &&
    !props.creating,
);

function selectAct(next: number) {
  index.value = (next + acts.length) % acts.length;
}

let remaining = AUTOPLAY_MS;
watch([playing, index], ([running, current], [, previous], onCleanup) => {
  if (current !== previous) remaining = AUTOPLAY_MS;
  if (!running) return;
  const deadline = performance.now() + remaining;
  const timer = window.setTimeout(() => selectAct(index.value + 1), remaining);
  // Vue also runs this cleanup on unmount, before discarding the watcher.
  onCleanup(() => {
    window.clearTimeout(timer);
    remaining = Math.max(0, deadline - performance.now());
  });
});

function syncMotion() {
  reduced.value = motion.matches;
}
function syncVisibility() {
  hidden.value = document.hidden;
}
function syncFocus(event: FocusEvent | KeyboardEvent) {
  keyboardFocus.value =
    event.target instanceof HTMLButtonElement &&
    (event.type === 'keydown' || event.target.matches(':focus-visible'));
}
function onHover(event: PointerEvent) {
  hovering.value = event.pointerType !== 'touch';
}

let observer: IntersectionObserver;
onMounted(() => {
  observer = new IntersectionObserver(
    (entries) => {
      inView.value = entries[entries.length - 1].intersectionRatio >= MIN_VISIBLE;
    },
    { threshold: MIN_VISIBLE },
  );
  observer.observe(hero.value!);
  document.addEventListener('visibilitychange', syncVisibility);
  motion.addEventListener('change', syncMotion);
});
onUnmounted(() => {
  observer.disconnect();
  document.removeEventListener('visibilitychange', syncVisibility);
  motion.removeEventListener('change', syncMotion);
});
</script>

<template>
  <section
    id="hero"
    ref="hero"
    tabindex="-1"
    aria-label="企业沙盘"
    aria-roledescription="轮播"
    @focusin="syncFocus"
    @focusout="keyboardFocus = false"
    @pointerdown="keyboardFocus = false"
    @keydown="syncFocus"
    @keydown.left.exact.prevent="selectAct(index - 1)"
    @keydown.right.exact.prevent="selectAct(index + 1)"
  >
    <div class="lp-cinema-backdrop" aria-hidden="true">
      <img
        v-for="(item, i) in acts"
        :key="item.image"
        class="lp-cinema-image"
        :class="{ active: i === index }"
        :style="{ '--portrait-focus': item.portraitFocus }"
        :src="item.image"
        :fetchpriority="i === 0 ? 'high' : 'auto'"
        decoding="async"
        alt=""
      />
    </div>
    <div class="lp-wrap lp-pitch">
      <div class="lp-act-selector">
        <img src="/mark.svg" alt="" width="46" height="46" />
      </div>
      <div class="lp-eyebrow">多智能体企业仿真决策平台 · openJiuwen × {{ ENGINE_NAME }}</div>
      <div :aria-live="playing ? 'off' : 'polite'" aria-atomic="true">
        <h1>{{ act.title[0] }}<br />{{ act.title[1] }}</h1>
        <p>{{ act.description }}</p>
      </div>
      <div class="lp-actions" @pointerenter="onHover" @pointerleave="hovering = false">
        <button class="lp-action" :disabled="!!creating" @click="$emit('start')">
          {{ creating === 'warehouse' ? '创建中…' : '体验示例沙盘' }} <ArrowRight />
        </button>
        <button class="lp-action secondary" @click="$emit('go', 'schemes')">
          查看推演流程 <ArrowDown />
        </button>
      </div>
    </div>
    <button
      class="lp-next"
      aria-label="切换下一幕"
      @pointerenter="onHover"
      @pointerleave="hovering = false"
      @click="selectAct(index + 1)"
    >
      <ArrowRight />
    </button>
    <button class="lp-explore" aria-label="向下探索互动沙盘" @click="$emit('go', 'sandbox')">
      <ChevronDown />
    </button>
  </section>
</template>
