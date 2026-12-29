<script setup lang="ts">
import { computed, ref } from 'vue';
import { ArrowDown, ArrowRight, ChevronDown } from '@lucide/vue';
import type { Scene } from '../../domain/landingData';
import { ENGINE_NAME } from '../../domain/metrics';

defineProps<{ creating: Scene | null }>();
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
const index = ref(0);
const act = computed(() => acts[index.value]);
function advance(delta: number) {
  index.value = (index.value + delta + acts.length) % acts.length;
}
</script>

<template>
  <section
    id="hero"
    tabindex="-1"
    aria-label="企业沙盘"
    aria-roledescription="轮播"
    @keydown.left.exact.prevent="advance(-1)"
    @keydown.right.exact.prevent="advance(1)"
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
        <span class="lp-act-count">0{{ index + 1 }} / 0{{ acts.length }}</span>
        <div class="lp-act-bars" role="group" aria-label="选择幕次">
          <button
            v-for="(item, i) in acts"
            :key="item.image"
            :aria-label="`第 ${i + 1} 幕 · ${item.title.join('')}`"
            :aria-pressed="index === i"
            @click="index = i"
          ></button>
        </div>
      </div>
      <div class="lp-eyebrow">多智能体企业仿真决策平台 · openJiuwen × {{ ENGINE_NAME }}</div>
      <div aria-live="polite" aria-atomic="true">
        <h1>{{ act.title[0] }}<br />{{ act.title[1] }}</h1>
        <p>{{ act.description }}</p>
      </div>
      <div class="lp-actions">
        <button class="lp-action" :disabled="!!creating" @click="$emit('start')">
          {{ creating === 'warehouse' ? '创建中…' : '体验示例沙盘' }} <ArrowRight />
        </button>
        <button class="lp-action secondary" @click="$emit('go', 'schemes')">
          查看推演流程 <ArrowDown />
        </button>
      </div>
    </div>
    <button class="lp-next" aria-label="切换下一幕" @click="advance(1)">
      <ArrowRight />
    </button>
    <button class="lp-explore" aria-label="向下探索互动沙盘" @click="$emit('go', 'sandbox')">
      <ChevronDown />
    </button>
  </section>
</template>
