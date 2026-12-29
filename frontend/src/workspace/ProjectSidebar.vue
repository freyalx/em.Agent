<script setup lang="ts">
import { computed, ref } from 'vue';
import {
  PanelLeftClose,
  PanelLeftOpen,
  X,
  FolderKanban,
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

defineProps<{ collapsed: boolean; moving: boolean }>();
defineEmits<{ toggle: []; close: []; open: [kind: 'model' | 'plan' | 'trial', id: string] }>();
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
  <aside class="rail" aria-label="项目资产" :class="{ compact: collapsed }">
    <div class="rail-head">
      <RouterLink
        to="/workbench"
        class="brand"
        title="算境 · AI 入企沙盘"
        aria-label="算境 · AI 入企沙盘"
      >
        <img src="/mark.svg" alt="" /><b>算境</b>
      </RouterLink>
      <button
        class="toggle"
        :title="collapsed ? '展开项目栏' : '收起项目栏'"
        :aria-expanded="!collapsed"
        @click="$emit('toggle')"
      >
        <PanelLeftOpen v-if="collapsed" /><PanelLeftClose v-else />
      </button>
      <button class="dismiss" aria-label="关闭项目栏" @click="$emit('close')"><X /></button>
    </div>
    <div class="assets">
      <nav aria-label="全局导航">
        <RouterLink to="/workbench" title="全部项目" aria-label="全部项目"
          ><FolderKanban /><span>全部项目</span></RouterLink
        >
        <RouterLink to="/me" title="我的报告" aria-label="我的报告"
          ><NotebookText /><span>我的报告</span><small>{{ ws.reportCount }}</small></RouterLink
        >
      </nav>
      <section aria-label="企业资料">
        <h2>
          <Files />企业资料<small>{{ documents.length }}</small>
        </h2>
        <button
          class="shortcut"
          :title="'企业资料 · ' + documents.length + ' 份'"
          @click="$emit('toggle')"
        >
          <Files /><small>{{ documents.length }}</small>
        </button>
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
            d.status === 'ready' ? 'V' + d.version : d.status === 'failed' ? '解析失败' : '待补文字'
          }}</em>
        </button>
        <p v-if="!documents.length">暂无资料</p>
        <p v-else-if="documents.length > 4">共 {{ documents.length }} 份</p>
      </section>
      <section aria-label="业务模型">
        <h2><Network />业务模型</h2>
        <button
          class="shortcut"
          title="查看业务模型"
          :disabled="moving"
          @click="$emit('open', 'model', ws.modelId)"
        >
          <Network />
        </button>
        <button class="item model" :disabled="moving" @click="$emit('open', 'model', ws.modelId)">
          <span v-if="ws.model"
            >V{{ ws.model.version }} · {{ statuses[ws.model.status] || ws.model.status }}</span
          >
          <span v-else>尚未建模</span>
          <ChevronRight />
          <em v-if="staffing" :title="staffing">{{ staffing }}</em>
        </button>
      </section>
      <section aria-label="定版方案">
        <h2>
          <Layers />定版方案<small>{{ ws.frozenPlans.length }}</small>
        </h2>
        <button
          class="shortcut"
          :title="'定版方案 · ' + ws.frozenPlans.length + ' 套'"
          @click="$emit('toggle')"
        >
          <Layers /><small>{{ ws.frozenPlans.length }}</small>
        </button>
        <button
          v-for="p in ws.visiblePlans"
          :key="p.id"
          class="item"
          :title="ws.choiceTitle(p)"
          :aria-pressed="p.id === ws.plan?.id"
          :disabled="moving"
          @click="$emit('open', 'plan', p.id)"
        >
          <i class="diamond" /><span>{{ ws.choiceTitle(p) }}</span>
        </button>
        <p v-if="!ws.frozenPlans.length">暂无定版方案</p>
      </section>
      <section aria-label="推演与复验">
        <h2>
          <History />推演与复验<small>{{ ws.trials.length }}</small>
        </h2>
        <button
          class="shortcut"
          :title="'推演与复验 · ' + ws.trials.length + ' 轮'"
          @click="$emit('toggle')"
        >
          <History /><small>{{ ws.trials.length }}</small>
        </button>
        <button
          v-for="t in history"
          :key="t.id"
          class="item"
          :title="t.title + ' · ' + (statuses[t.status] || t.status)"
          :aria-pressed="t.id === ws.trial?.id"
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
      </section>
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
    <svg viewBox="0 0 230 240" preserveAspectRatio="none" class="waves" aria-hidden="true">
      <path fill="var(--wave-1)" d="M0 1 C95 2 160 102 230 114V240H0Z" />
      <path fill="var(--wave-2)" d="M0 32 C103 36 154 140 230 146V240H0Z" />
    </svg>
  </aside>
  <DocPreview v-if="preview" :id="preview.id" :name="preview.name" @close="preview = undefined" />
</template>
<style scoped>
.rail {
  position: relative;
  isolation: isolate;
  min-height: 0;
  height: 100dvh;
  background: var(--rail-bg);
  border-right: 1px solid var(--rail-border);
  display: flex;
  flex-direction: column;
  color: var(--sub);
}
.waves {
  position: absolute;
  bottom: 0;
  width: 100%;
  height: 22vh;
  z-index: -1;
  opacity: 0.44;
}
.rail-head,
nav a,
h2,
button {
  display: flex;
  align-items: center;
  gap: 0.6rem;
}
.rail-head {
  flex: none;
  justify-content: space-between;
  padding: 0 0.8rem 0 1rem;
  min-height: 3.6rem;
}
.brand {
  font-size: 1.16rem;
  gap: 0.4rem;
}
.brand img {
  width: 1.96rem;
}
.rail svg:not(.waves) {
  width: 1.16rem;
  height: 1.16rem;
  flex: none;
  color: var(--sub);
}
button,
nav a {
  border-radius: 0.58rem;
  text-align: left;
}
button:not(:disabled):hover,
nav a:hover {
  background: var(--surface);
  color: var(--accent-hover);
  box-shadow: 0 1px 4px #23416a0c;
}
.toggle,
.dismiss,
.shortcut {
  justify-content: center;
  width: 2rem;
  height: 2rem;
}
.dismiss,
.shortcut {
  display: none;
}
.assets {
  overflow-y: auto;
  overscroll-behavior: contain;
  scrollbar-width: thin;
  scrollbar-color: var(--scroll-thumb) transparent;
  padding: 0.55rem 0.8rem;
  flex: 1;
}
nav a,
h2,
.item {
  padding: 0.42rem 0.55rem;
}
nav a,
h2 {
  font-size: 0.96rem;
  font-weight: 650;
  color: var(--ink);
}
section {
  border-top: 1px solid var(--rail-border);
  margin-top: 0.64rem;
  padding-top: 0.5rem;
}
h2,
p {
  margin: 0;
}
small {
  margin-left: auto;
  background: var(--counter);
  color: var(--counter-text);
  border-radius: 0.55rem;
  padding: 0 0.42rem;
  font-size: 0.8rem;
  font-weight: 600;
}
p {
  font-size: 0.84rem;
  color: var(--muted);
  padding: 0.24rem 0.6rem;
}
.item {
  width: 100%;
  font-size: 0.88rem;
  gap: 0.5rem;
}
.item[aria-pressed='true'] {
  color: var(--rail-selected-text);
  background: var(--rail-selected);
  font-weight: 600;
}
.item span,
.model em {
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.item em {
  margin-left: auto;
  font-size: 0.78rem;
  color: var(--sub);
  font-style: normal;
  flex: none;
}
.item svg:not(.waves) {
  width: 1rem;
  height: 1rem;
}
.model {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  row-gap: 0.14rem;
}
.model em {
  grid-column: 1/-1;
  margin: 0;
  font-size: 0.85rem;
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
  box-shadow: 0 3px 10px #23416a07;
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
.rail .vendors svg:not(.waves) {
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
@media (min-width: 701px) {
  .compact .rail-head {
    padding: 0.75rem 0 0;
    flex-direction: column;
  }
  .compact .brand b,
  .compact nav span,
  .compact section > :not(.shortcut),
  .compact .model-card :is(.vendors, b, small) {
    display: none;
  }
  .compact .assets {
    padding: 0.5rem 0.42rem;
  }
  .compact nav a,
  .compact .shortcut {
    display: flex;
    justify-content: center;
    position: relative;
    width: 100%;
    height: 2.95rem;
    padding: 0;
  }
  .compact small {
    position: absolute;
    top: 0;
    right: 0;
    font-size: 0.68rem;
    padding: 0 0.22rem;
  }
  .compact .model-card {
    margin: 0.44rem;
    padding: 0.5rem 0;
  }
  .compact .current-model {
    position: relative;
    justify-content: center;
  }
  .compact .current-model .dot {
    position: absolute;
    right: 0.26rem;
    bottom: 0;
    box-shadow: 0 0 0 2px var(--surface);
  }
}
@media (max-width: 700px) {
  .rail {
    display: none;
    position: fixed;
    top: 3.6rem;
    bottom: 0;
    left: 0;
    z-index: 9;
    width: min(85vw, 19rem);
    height: auto;
    box-shadow: 0 0 0 100vw var(--backdrop);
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
