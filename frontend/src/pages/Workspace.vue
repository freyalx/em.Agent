<script setup lang="ts">
import { computed, ref, watch, onUnmounted, nextTick, provide } from 'vue';
import { onBeforeRouteUpdate, onBeforeRouteLeave, useRouter, useRoute } from 'vue-router';
import { Sparkles, ArrowRight, ArrowLeft, BookmarkCheck, Trash2 } from '@lucide/vue';
import { steps, date } from '../api';
import { sanitizeEngineText } from '../domain/metrics';
import { useApp, useWorkspace } from '../store';
import Header from '../components/Header.vue';
import Topic from '../workspace/details/Topic.vue';
import Modeling from '../workspace/details/Modeling.vue';
import Plans from '../workspace/details/Plans.vue';
import Compare from '../workspace/details/Compare.vue';
import Review from '../workspace/details/Review.vue';
import Guide from '../workspace/Guide.vue';
import Results from '../workspace/Results.vue';
import '../styles/guide.css';
import ModelPickerModal from '../components/ModelPickerModal.vue';
import ProjectSidebar from '../workspace/ProjectSidebar.vue';
import Assistant from '../workspace/Assistant.vue';
const app = useApp(),
  ws = useWorkspace(),
  router = useRouter(),
  route = useRoute();
const step = computed(() => Number(route.params.step));
const names = [
  '先确定要做的决策，以及什么结果值得投入。',
  '还原现行分工与业务限制，确保每套方案都从同一个起点出发。',
  '明确哪些职责可以调整，形成可供比较的分工方案。',
  '让各方案处理同一批任务，衡量收益、代价和未达成的目标。',
  '从运行记录中寻找差异的原因，验证改进建议能否成立。',
];
const sections = [Topic, Modeling, Plans, Compare, Review];
const assistant = ref<InstanceType<typeof Assistant>>();
async function organize(ids: string[]) {
  closed.value = false;
  await nextTick();
  await assistant.value?.organize(ids);
}
const stage = ref<{
    retryTrial?: () => Promise<void>;
    flush?: () => Promise<void>;
    reset?: () => void;
    next?: () => Promise<boolean>;
    prepare?: () => Promise<boolean>;
    saveReport?: () => void;
  }>(),
  main = ref<HTMLElement>(),
  closed = ref(window.innerWidth <= 1000),
  drawer = ref(false),
  collapsed = ref(false),
  err = ref(''),
  moving = ref(false);
const narrow = window.matchMedia('(max-width: 700px)');
function closeDrawer() {
  drawer.value = false;
}
narrow.addEventListener('change', closeDrawer);
onUnmounted(() => narrow.removeEventListener('change', closeDrawer));
const primaryAction = computed(() => {
  if (step.value === 4) return ws.compareLabel;
  if (step.value === 5) return '保存报告';
  if (!ws.guided) return ['下一步：业务建模', '下一步：方案共创', '评估并对比方案'][step.value - 1];
  if (step.value === 1) return '进入业务建模';
  if (step.value === 2)
    return ws.model?.status === 'confirmed' ? '进入方案共创' : '确认模型，进入方案共创';
  return ws.plan?.status === 'draft' ? '定版并进入模拟对比' : '进入模拟对比';
});
let current = '';
watch(
  () => route.params.id,
  async (key) => {
    if (!key) return;
    current = String(key);
    closeDrawer();
    err.value = '';
    try {
      await ws.open(current);
    } catch (e) {
      err.value = (e as Error).message;
    }
  },
  { immediate: true },
);
watch(
  [step, () => ws.ready],
  () => {
    if (step.value === 4 && ws.ready)
      ws.initCompare(
        ws.model?.status === 'confirmed'
          ? ws.modelId
          : ws.models.find((m) => m.status === 'confirmed')?.id || '',
      );
  },
  { immediate: true, flush: 'sync' },
);
watch(step, async () => {
  drawer.value = false;
  await nextTick();
  main.value?.scrollTo(0, 0);
});
const flush = async () => {
  if (ws.busy) throw Error('请等待当前操作完成');
  await stage.value?.flush?.();
};
provide('flush', flush);
provide('prepareChat', async () => (await stage.value?.prepare?.()) ?? true);
provide('openReview', () => {
  closed.value = false;
  assistant.value?.openReview();
});
provide('generateBundle', async (id: string) => {
  closed.value = false;
  await nextTick();
  await assistant.value?.generateBundle(id);
});
provide('discuss', async (text = '') => {
  closed.value = false;
  await nextTick();
  if (!text) {
    assistant.value?.focus();
    return;
  }
  return assistant.value?.send(text);
});
async function switchMode() {
  await flush();
  ws.guided = !ws.guided;
  await nextTick();
  main.value?.scrollTo(0, 0);
}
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
async function openAsset(kind: 'model' | 'plan' | 'trial', id: string) {
  if (!ws.ready || moving.value) return;
  const project = ws.project;
  const target = kind === 'model' ? 2 : kind === 'plan' ? 3 : step.value === 5 ? 5 : 4;
  moving.value = true;
  try {
    // Same-step jumps bypass the route guard. Save before replacing an edited plan.
    if (step.value === target) await flush();
    else if (await router.push('/projects/' + current + '/' + target)) return;
    if (ws.project?.id !== project?.id || step.value !== target) return;
    if (kind === 'plan') {
      await ws.selectPlan(id);
      if (ws.plan?.id === id) ws.modelId = ws.plan.model_version_id;
    } else if (kind === 'trial') {
      await ws.selectTrial(id);
      if (ws.trial?.id === id) ws.compareSetup.setupMode = false;
    }
    drawer.value = false;
    main.value?.scrollTo(0, 0);
  } catch (e) {
    app.fail(e);
  } finally {
    moving.value = false;
  }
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
    if (step.value === 4) {
      switch (ws.compareStatus) {
        case 'needs_plans':
          return await router.push('/projects/' + current + '/3');
        case 'incomplete':
          if (ws.guided) await switchMode();
          app.tell('请核对至少两套方案、参照方案、业务量和耗时费用。');
          return;
        case 'ready':
          return await ws.launch();
        case 'failed':
        case 'partial_failed':
          if (ws.guided) await switchMode();
          if (
            window.confirm(
              (ws.trial?.runs
                .map((r) => sanitizeEngineText(r.failure_reason || ''))
                .filter(Boolean)
                .join('；') || '本次仿真未全部成功') + '。是否使用原输入重试？',
            )
          )
            await stage.value?.retryTrial?.();
          return;
        case 'completed':
          break;
        default:
          return;
      }
    }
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
  <div
    class="shell"
    :class="[{ closed, drawer, collapsed }, 'page-' + step]"
    @keydown.esc="closeDrawer"
  >
    <Header compact :drawer="drawer" @toggle-drawer="drawer = !drawer" />
    <ModelPickerModal v-if="app.modelPicker && app.activeModel" :active="app.activeModel" />
    <div class="shell-body">
      <div v-if="drawer" class="drawer-backdrop" @click="closeDrawer"></div>
      <ProjectSidebar
        :key="ws.project?.id"
        :step="step"
        :collapsed="collapsed && !drawer"
        :moving="moving"
        @toggle="collapsed = !collapsed"
        @close="closeDrawer"
        @open="openAsset"
      />
      <div v-if="!ws.ready" class="empty">
        <p>{{ err || '正在打开工作区…' }}</p>
        <RouterLink v-if="err" class="btn" to="/workbench">返回工作台</RouterLink>
      </div>
      <div v-else class="workspace" :inert="drawer">
        <section class="stage">
          <main ref="main" class="scroll">
            <div class="heading">
              <div class="row">
                <h1>{{ steps[step - 1] }}</h1>
                <div class="stepper" role="navigation" aria-label="决策流程">
                  <button
                    v-for="(name, i) in steps"
                    :key="i"
                    :class="{
                      active: step === i + 1,
                      done: step !== i + 1 && ws.completedSteps[i],
                    }"
                    :aria-label="name"
                    :aria-current="step === i + 1 ? 'step' : undefined"
                    :aria-description="ws.completedSteps[i] ? '已完成' : '未完成'"
                    :disabled="moving"
                    @click="move(i + 1)"
                  >
                    <span aria-hidden="true">{{
                      step !== i + 1 && ws.completedSteps[i] ? '✓' : i + 1
                    }}</span><b>{{ name }}</b>
                  </button>
                </div>
              </div>
              <div class="mode-line">
                <p>{{ names[step - 1] }}</p>
                <button class="btn" :disabled="ws.busy || ws.answering" @click="switchMode">
                  {{ ws.guided ? '详细设置' : '返回简明视图' }}
                </button>
              </div>
            </div>
            <component
              :is="ws.guided ? (step < 4 ? Guide : Results) : sections[step - 1]"
              :step="step"
              :key="current + step"
              ref="stage"
              @organize="organize"
              @move="move"
            />
          </main>
          <footer class="stagebar row">
            <div class="row muted saved">
              <BookmarkCheck />{{
                ws.saveError
                  ? '保存失败'
                  : ws.saving
                    ? '正在保存…'
                    : step === 1
                      ? ws.guided
                        ? '课题草稿'
                        : '已自动保存草稿'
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
            <button
              v-if="step === 1 && !ws.guided"
              class="row ml textbutton"
              @click="stage?.reset?.()"
            >
              <Trash2 />清空填写
            </button>
            <button v-if="step > 1" class="btn ml prev" @click="move(step - 1)">
              <ArrowLeft />上一步<span>：{{ steps[step - 2] }}</span>
            </button>
            <button
              class="primary"
              :class="{ ml: step === 1 && ws.guided }"
              :disabled="
                moving ||
                ws.busy ||
                (ws.guided && ws.answering) ||
                (step === 4 &&
                  (ws.answering ||
                    ws.compareSetup.importing ||
                    ['running', 'queued'].includes(ws.compareStatus)))
              "
              @click="next"
            >
              {{ primaryAction }}<ArrowRight />
            </button>
          </footer>
        </section>
        <Assistant
          ref="assistant"
          :primary-action="primaryAction"
          :key="current"
          v-show="!closed"
          :step="step"
          @close="showChat"
          @move="move"
        />
        <button v-if="closed" class="chat-fab" aria-label="展开 AI 助手" @click="showChat">
          <Sparkles /><span>AI 助手</span>
        </button>
      </div>
    </div>
  </div>
</template>
