<script setup lang="ts">
import { computed, reactive, ref } from 'vue';
import {
  PanelLeftClose,
  PanelLeftOpen,
  X,
  ChevronDown,
  NotebookText,
  Files,
  Network,
  Layers,
  History,
  FileText,
  FileSpreadsheet,
  ChevronRight,
} from '@lucide/vue';
import { useApp, useWorkspace } from '../store';
import { effortLabel, statuses, type Doc } from '../api';
import ModelBrandIcon from '../components/ModelBrandIcon.vue';
import DocPreview from '../components/DocPreview.vue';

const props = defineProps<{ step: number; collapsed: boolean; moving: boolean }>();
const emit = defineEmits<{
  toggle: [];
  close: [];
  open: [kind: 'model' | 'plan' | 'trial', id: string];
}>();
const app = useApp(),
  ws = useWorkspace();
const preview = ref<Doc>();
// The project documents endpoint excludes removed versions.
const documents = computed(() => {
  const latest = new Map<string, Doc>();
  for (const doc of ws.docs) {
    const previous = latest.get(doc.name);
    if (!previous || doc.version > previous.version) latest.set(doc.name, doc);
  }
  return [...latest.values()];
});
const staffing = computed(() => {
  const content = ws.model?.content;
  return content?.roles.map((r) => [r.name, content.capacities[r.id]].join(' ').trim()).join(' · ');
});
const history = computed(() =>
  [...ws.trials].sort((a, b) => b.created_at.localeCompare(a.created_at)).slice(0, 4),
);
const groups = computed(
  () =>
    [
      { key: 'docs', name: '企业资料', icon: Files, count: documents.value.length, unit: '份' },
      { key: 'model', name: '业务模型', icon: Network, count: ws.models.length, unit: '版' },
      { key: 'plans', name: '定版方案', icon: Layers, count: ws.frozenPlans.length, unit: '套' },
      { key: 'trials', name: '推演与复验', icon: History, count: ws.trials.length, unit: '轮' },
    ] as const,
);
const folded = reactive({ docs: false, model: false, plans: false, trials: false });
function toggleGroup(key: keyof typeof folded) {
  if (!props.collapsed) {
    folded[key] = !folded[key];
  } else if (key === 'model') {
    emit('open', 'model', ws.modelId);
  } else {
    folded[key] = false;
    emit('toggle');
  }
}
const effort = computed(() =>
  effortLabel(
    app.activeModel?.reasoning_effort,
    app.provider,
    app.activeModel?.family,
    app.activeModel?.presets,
  ),
);
const modelTitle = computed(
  () =>
    '当前模型：' +
    app.activeModelLabel +
    (effort.value ? ' · 推理：' + effort.value : '') +
    '（点击切换模型）',
);
</script>

<template>
  <aside id="project-assets" class="rail" aria-label="项目资产" :class="{ compact: collapsed }">
    <div class="rail-head">
      <h2 v-if="!collapsed">项目资产</h2>
      <button
        type="button"
        class="toggle"
        :aria-label="collapsed ? '展开项目栏' : '收起项目栏'"
        :title="collapsed ? '展开项目栏' : '收起项目栏'"
        :aria-expanded="!collapsed"
        @click="$emit('toggle')"
      >
        <PanelLeftOpen v-if="collapsed" /><PanelLeftClose v-else />
      </button>
      <button class="dismiss" aria-label="关闭项目栏" @click="$emit('close')"><X /></button>
    </div>
    <div class="assets">
      <section v-for="group in groups" :key="group.key" :aria-label="group.name">
        <button
          type="button"
          :class="collapsed ? 'shortcut' : 'group-head'"
          :title="group.name + ' · ' + group.count + ' ' + group.unit"
          :aria-label="group.name"
          :aria-expanded="collapsed ? undefined : !folded[group.key]"
          :aria-controls="collapsed ? undefined : 'assets-' + group.key"
          :disabled="collapsed && group.key === 'model' && moving"
          @click="toggleGroup(group.key)"
        >
          <component :is="group.icon" />
          <span v-if="!collapsed">{{ group.name }}</span>
          <small>{{ group.count }}</small>
          <ChevronDown v-if="!collapsed" class="caret" />
        </button>
        <div
          v-if="!collapsed"
          :id="'assets-' + group.key"
          v-show="!folded[group.key]"
          class="group-items"
        >
          <template v-if="group.key === 'docs'">
            <button
              v-for="d in documents.slice(0, 4)"
              :key="d.id"
              class="item"
              :disabled="d.status !== 'ready'"
              :title="d.name + ' V' + d.version"
              @click="preview = d"
            >
              <FileSpreadsheet v-if="/\.csv$/i.test(d.name)" /><FileText v-else />
              <span>{{ d.name }}</span><em>{{
                d.status === 'ready'
                  ? 'V' + d.version
                  : d.status === 'failed'
                    ? '解析失败'
                    : '待补文字'
              }}</em>
            </button>
            <p v-if="!documents.length">暂无资料</p>
            <p v-else-if="documents.length > 4">共 {{ documents.length }} 份</p>
          </template>
          <template v-else-if="group.key === 'model'">
            <button
              class="item model"
              :aria-pressed="step === 2"
              :disabled="moving"
              :title="staffing"
              @click="$emit('open', 'model', ws.modelId)"
            >
              <span v-if="ws.model"
                >V{{ ws.model.version }} · {{ statuses[ws.model.status] || ws.model.status }}</span
              >
              <span v-else>尚未建模</span>
              <ChevronRight />
            </button>
            <p v-if="staffing" class="staffing" :title="staffing">{{ staffing }}</p>
          </template>
          <template v-else-if="group.key === 'plans'">
            <button
              v-for="p in ws.visiblePlans"
              :key="p.id"
              class="item"
              :title="ws.choiceTitle(p)"
              :aria-pressed="step === 3 && p.id === ws.plan?.id"
              :disabled="moving"
              @click="$emit('open', 'plan', p.id)"
            >
              <i class="diamond" /><span>{{ ws.choiceTitle(p) }}</span>
            </button>
            <p v-if="!ws.frozenPlans.length">暂无定版方案</p>
          </template>
          <template v-else>
            <button
              v-for="t in history"
              :key="t.id"
              class="item"
              :title="t.title + ' · ' + (statuses[t.status] || t.status)"
              :aria-pressed="step >= 4 && t.id === ws.trial?.id"
              :disabled="moving"
              @click="$emit('open', 'trial', t.id)"
            >
              <i
                class="dot"
                :class="t.status"
                :aria-label="statuses[t.status] || t.status"
                role="img"
              />
              <strong>{{ t.parent_experiment_id ? '复验' : '主对比' }}</strong><span>{{
                t.title
              }}</span>
            </button>
            <p v-if="!history.length">暂无推演记录</p>
          </template>
        </div>
      </section>
      <RouterLink to="/me" class="item report-link" title="我的报告" aria-label="我的报告">
        <NotebookText /><span v-if="!collapsed">决策报告</span><small>{{ ws.reportCount }}</small>
      </RouterLink>
    </div>
    <button
      class="model-card"
      :title="modelTitle"
      :aria-label="modelTitle"
      @click="app.modelPicker = true"
    >
      <span class="vendors"
        >AI 模型
        <ModelBrandIcon
          v-for="p in app.activeModel?.presets.slice(0, 5)"
          :key="p.family"
          :family="p.family"
        />
        <small v-if="effort"
          ><i class="dot completed" />{{ app.provider === 'codex_cli' ? '本机' : 'API' }}</small
        >
        <small v-else>切换</small>
        <ChevronRight />
      </span>
      <span class="current-model">
        <ModelBrandIcon :family="app.activeModel?.family" />
        <b class="truncate">{{ app.activeModelLabel }}</b>
        <span v-if="effort && !collapsed" class="effort-badge">{{ effort }}</span>
        <i v-else class="dot" :class="{ completed: app.provider !== 'offline' }" />
        <small v-if="!effort">离线</small>
      </span>
    </button>
  </aside>
  <DocPreview v-if="preview" :id="preview.id" :name="preview.name" @close="preview = undefined" />
</template>
<style scoped>
.rail {
  display: flex;
  flex-direction: column;
  min-height: 0;
  background: var(--rail-bg);
  border-right: 1px solid var(--rail-border);
  color: var(--sub);
}
.rail-head,
button,
.report-link {
  display: flex;
  align-items: center;
  gap: 0.55rem;
}
.rail-head {
  flex: none;
  justify-content: space-between;
  height: 2.65rem;
  margin-top: 0.45rem;
  padding: 0 0.7rem 0 1.15rem;
}
.rail-head h2 {
  font-size: 0.98rem;
  font-weight: 650;
}
.rail svg {
  width: 1.1rem;
  height: 1.1rem;
  flex: none;
}
button,
.report-link {
  text-align: left;
  border-radius: 0.55rem;
}
button:not(:disabled):hover,
.report-link:hover {
  color: var(--accent-text);
  background: var(--surface-raised);
}
.toggle,
.dismiss {
  justify-content: center;
  width: 2rem;
  height: 2rem;
}
.dismiss {
  display: none;
}
.assets {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  overscroll-behavior: contain;
  scrollbar-width: thin;
  scrollbar-color: var(--scroll-thumb) transparent;
  padding: 0.45rem 0.6rem;
}
section {
  margin-bottom: 0.68rem;
}
.group-head,
.item,
.shortcut {
  position: relative;
  width: 100%;
  height: 33px;
  padding: 0 0.55rem;
}
.group-head,
.report-link {
  font-size: 0.82rem;
  font-weight: 600;
  color: var(--sub);
}
.group-head .caret {
  width: 0.92rem;
  height: 0.92rem;
}
@media (prefers-reduced-motion: no-preference) {
  .caret {
    transition: transform 160ms ease;
  }
}
.group-head[aria-expanded='false'] .caret {
  transform: rotate(-90deg);
}
small {
  flex: none;
  margin-left: auto;
  background: var(--counter);
  color: var(--counter-text);
  border-radius: 1rem;
  min-width: 1.35rem;
  padding: 0 0.38rem;
  font-size: 0.74rem;
  font-weight: 600;
  line-height: 1.25rem;
  text-align: center;
  font-variant-numeric: tabular-nums;
}
.group-items .item {
  padding-left: 1.1rem;
  font-size: 0.86rem;
  color: var(--ink);
}
.group-items .item:disabled {
  opacity: 1;
  color: var(--sub);
}
.group-items .item[aria-pressed='true'] {
  color: var(--rail-selected-text);
  background: var(--rail-selected);
  font-weight: 600;
}
.item[aria-pressed='true']::before {
  content: '';
  position: absolute;
  left: 0;
  width: 2.5px;
  height: 54%;
  border-radius: 2px;
  background: var(--accent);
}
.item span,
p {
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.item em,
p {
  font-size: 0.79rem;
  color: var(--sub);
  font-style: normal;
}
.item em,
.model svg {
  margin-left: auto;
  flex: none;
}
p {
  padding: 0.25rem 0.55rem 0.25rem 1.1rem;
}
.staffing {
  padding-top: 0;
}
.group-items svg {
  width: 1rem;
  height: 1rem;
  color: var(--sub);
}
.diamond,
.dot {
  width: 0.5rem;
  height: 0.5rem;
  flex: none;
  border-radius: 50%;
  background: var(--muted);
}
.diamond {
  transform: rotate(45deg) scale(0.84);
  border-radius: 2px;
  background: var(--muted);
}
[aria-pressed='true'] .diamond,
.running,
.queued {
  background: var(--accent);
}
.completed {
  background: var(--success);
}
.failed,
.partial_failed,
.partially_failed {
  background: var(--danger);
}
.item strong {
  flex: none;
  font-size: 0.82rem;
}
.model-card {
  flex: none;
  flex-direction: column;
  align-items: stretch;
  margin: 0.6rem 0.72rem 0.9rem;
  border-radius: 0.95rem;
  padding: 0.72rem 0.55rem;
  background: var(--model-card);
  border: 1px solid var(--model-border);
  box-shadow: var(--shadow);
}
.vendors,
.current-model {
  display: flex;
  align-items: center;
  font-size: 0.89rem;
  color: var(--ink);
  gap: 0.35rem;
}
.vendors {
  font-weight: 600;
  font-size: 0.84rem;
  gap: 0.13rem;
  --badge-size: 1rem;
}
.vendors .emblem {
  background: none;
  border: 0;
}
.vendors .emblem:first-child {
  margin-left: 0.28rem;
}
.model-card small {
  display: inline-flex;
  align-items: center;
  gap: 0.28rem;
  flex: none;
  margin-left: 0;
  padding: 0;
  background: none;
  color: var(--sub);
  font-size: 0.76rem;
}
.vendors small,
.current-model .dot {
  margin-left: auto;
}
.rail .vendors svg {
  width: 0.86rem;
  height: 0.86rem;
}
.current-model:has(.effort-badge) {
  gap: 0.23rem;
  font-size: 0.79rem;
  --badge-size: 1.2rem;
}
.current-model .effort-badge {
  padding-inline: 0.31rem;
}
.model-card .dot {
  width: 0.4rem;
  height: 0.4rem;
}
.compact .rail-head {
  justify-content: center;
  padding: 0;
}
.compact .model-card :is(.vendors, b, small) {
  display: none;
}
.compact .assets {
  padding-inline: 6px;
}
.compact .shortcut,
.compact .report-link {
  justify-content: center;
  height: 42px;
  padding: 0;
}
.compact .assets svg {
  width: 1.25rem;
  height: 1.25rem;
}
.compact .assets small {
  position: absolute;
  top: 0;
  right: 0;
  min-width: 1rem;
  line-height: 1rem;
  font-size: 0.68rem;
  padding: 0 0.22rem;
}
.compact .model-card {
  margin-inline: 6px;
  padding: 0.5rem 0;
}
.compact .current-model {
  position: relative;
  justify-content: center;
}
.compact .current-model .dot {
  position: absolute;
  right: 0.3rem;
  bottom: 0;
  box-shadow: 0 0 0 2px var(--surface);
}
@media (max-width: 700px) {
  .rail {
    display: none;
    position: absolute;
    inset: 0 auto 0 0;
    z-index: 9;
    width: min(85vw, 19rem);
  }
  .drawer .rail,
  .dismiss {
    display: flex;
  }
  .toggle {
    display: none;
  }
}
</style>
