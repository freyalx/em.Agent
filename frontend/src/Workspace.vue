<script setup lang="ts">
import { computed, ref, watch, onUnmounted, nextTick, provide } from 'vue';
import { onBeforeRouteUpdate, onBeforeRouteLeave, useRouter, useRoute } from 'vue-router';
import {
  MessageSquareMore,
  Network,
  UsersRound,
  ChartColumnIncreasing,
  MessageCircleMore,
  Sparkles,
  ArrowRight,
  ArrowLeft,
  BookmarkCheck,
  Trash2,
  PanelLeft,
} from '@lucide/vue';
import { steps, date } from './api';
import { useApp, useWorkspace } from './store';
import Header from './Header.vue';
import Topic from './Topic.vue';
import Modeling from './Modeling.vue';
import Plans from './Plans.vue';
import Compare from './Compare.vue';
import Review from './Review.vue';
import Assistant from './Assistant.vue';
const app = useApp(),
  ws = useWorkspace(),
  router = useRouter(),
  route = useRoute();
const step = computed(() => Number(route.params.step));
const names = [
  '明确本次要解决的业务问题、业务目标、应用场景、相关材料与评估重点，作为后续建模、方案共创和模拟对比的基础。',
  '还原企业当前的业务流程、角色分工与业务规则，形成可比较、可验证的业务模型，作为后续方案共创与模拟对比的基线。',
  '基于已确认的业务模型，设计可落地的 AI 部署方案，明确任务分工、人机协作、人员配置与 AI 应用范围。',
  '基于相同的业务模型与输入条件，对比不同方案在业务效果、工作负荷与运营成本方面的表现。',
  '针对模拟结果中出现的异常或不符合预期的变化，结合任务记录分析原因，提出下一步的实验建议。',
];
const sections = [Topic, Modeling, Plans, Compare, Review],
  icons = [MessageSquareMore, Network, UsersRound, ChartColumnIncreasing, MessageCircleMore];
const stage = ref<{
    flush?: () => Promise<void>;
    reset?: () => void;
    next?: () => Promise<boolean>;
    saveReport?: () => void;
  }>(),
  main = ref<HTMLElement>(),
  closed = ref(window.innerWidth <= 1000),
  tiny = ref(false),
  err = ref(''),
  moving = ref(false);
const labels = ['业务建模', '方案共创', '评估并对比方案', '追因复盘', '保存报告'];
let current = '';
watch(
  () => route.params.id,
  async (key) => {
    if (!key) return;
    current = String(key);
    err.value = '';
    try {
      await ws.open(current);
    } catch (e) {
      err.value = (e as Error).message;
    }
  },
  { immediate: true },
);
watch(step, async () => {
  tiny.value = false;
  await nextTick();
  main.value?.scrollTo(0, 0);
});
const flush = async () => {
  if (ws.busy) throw Error('请等待当前操作完成');
  await stage.value?.flush?.();
};
provide('flush', flush);
async function before(toStep?: number) {
  if (!ws.ready || !app.user) return true;
  try {
    await flush();
    if (toStep && ws.project?.step !== toStep) await ws.changeProject({ step: toStep });
    return true;
  } catch (e) {
    app.fail(e);
    return false;
  }
}
onBeforeRouteUpdate((to) => before(to.params.id === current ? Number(to.params.step) : undefined));
onBeforeRouteLeave(() => before());
onUnmounted(() => ws.clear());
async function move(n: number) {
  if (!ws.ready || moving.value) return;
  await router.push('/projects/' + current + '/' + n);
}
async function next() {
  if (moving.value) return;
  if (step.value === 5) {
    stage.value?.saveReport?.();
    return;
  }
  moving.value = true;
  try {
    await flush();
    if (stage.value?.next && !(await stage.value.next())) return;
    await router.push('/projects/' + current + '/' + (step.value + 1));
  } finally {
    moving.value = false;
  }
}
function showChat() {
  closed.value = !closed.value;
}
</script>
<template>
  <div class="shell" :class="[{ closed, mini: tiny, 'narrow-rail': step !== 1 }, 'page-' + step]">
    <aside class="rail">
      <RouterLink to="/" class="brand"><img src="/mark.svg" /><b>AI 入企沙盘</b></RouterLink>
      <nav>
        <button
          v-for="(name, i) in steps"
          :key="i"
          :title="name"
          :class="{ selected: step === i + 1 }"
          :aria-label="name"
          @click="move(i + 1)"
        >
          <component :is="icons[i]" /><span>{{ name }}</span>
        </button>
      </nav>
      <svg viewBox="0 0 230 240" preserveAspectRatio="none" class="waves">
        <path fill="#f9eade" d="M0 1 C95 2 160 102 230 114V240H0Z" />
        <path fill="#f7e1cc" d="M0 32 C103 36 154 140 230 146V240H0Z" />
      </svg>
    </aside>
    <div class="body">
      <button class="menu icon" aria-label="导航" @click="tiny = !tiny"><PanelLeft /></button
      ><Header compact />
      <div v-if="!ws.ready" class="empty">
        <p>{{ err || '正在打开工作区…' }}</p>
        <RouterLink v-if="err" class="btn" to="/">返回工作台</RouterLink>
      </div>
      <div v-else class="workspace">
        <section class="stage">
          <main ref="main" class="scroll">
            <div class="heading">
              <div class="row">
                <h1>{{ steps[step - 1] }}</h1>
                <div class="stepper">
                  <button
                    v-for="(name, i) in steps"
                    :key="i"
                    :class="{ active: step === i + 1 }"
                    @click="move(i + 1)"
                  >
                    <span>{{ i + 1 }}</span><b>{{ name }}</b>
                  </button>
                </div>
              </div>
              <p>{{ names[step - 1] }}</p>
            </div>
            <component :is="sections[step - 1]" :key="current + step" ref="stage" @move="move" />
          </main>
          <footer class="stagebar row">
            <div class="row muted saved">
              <BookmarkCheck />{{
                ws.saveError
                  ? '保存失败'
                  : ws.saving
                    ? '正在保存…'
                    : step === 1
                      ? '已自动保存草稿'
                      : step === 2
                        ? ws.model
                          ? '业务模型 V' + ws.model.version
                          : '业务模型'
                        : step === 3
                          ? ws.plan?.title || '方案草稿'
                          : step === 4
                            ? '模拟对比'
                            : '追因复盘'
              }}<small v-if="step === 1 && ws.project">{{ date(ws.project.saved_at) }}</small>
            </div>
            <button v-if="step === 1" class="row ml textbutton" @click="stage?.reset?.()">
              <Trash2 />清空填写
            </button>
            <button v-if="step > 1" class="btn ml prev" @click="move(step - 1)">
              <ArrowLeft />上一步<span>：{{ steps[step - 2] }}</span>
            </button>
            <button class="primary" :disabled="moving || ws.busy" @click="next">
              {{ step < 3 ? '下一步：' : '' }}{{ labels[step - 1] }}<ArrowRight />
            </button>
          </footer>
        </section>
        <Assistant :key="current" v-show="!closed" :step="step" @close="showChat" @move="move" />
        <button v-if="closed" class="chat-fab" aria-label="展开 AI 助手" @click="showChat">
          <Sparkles /><span>AI 助手</span>
        </button>
      </div>
    </div>
  </div>
</template>
