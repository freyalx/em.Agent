<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue';
import { useRouter } from 'vue-router';
import {
  BriefcaseBusiness,
  Bell,
  CircleHelp,
  ChevronDown,
  Palette,
  Check,
  UserRound,
  LogOut,
  Globe,
  LayoutGrid,
  PanelLeft,
} from '@lucide/vue';
import { all, post, type Trial } from '../api';
import { ENGINE_NAME } from '../domain/metrics';
import { useApp, useWorkspace } from '../store';
import { workbenchThemes } from '../domain/theme';
import Modal from './Modal.vue';
defineProps<{ compact?: boolean; drawer?: boolean }>();
defineEmits<{ 'toggle-drawer': [] }>();
const router = useRouter(),
  app = useApp(),
  ws = useWorkspace(),
  panel = ref(''),
  jobs = ref<Trial[]>([]);
const account = ref<HTMLButtonElement>();
const themeOpen = ref(false);
const currentTheme = computed(() => workbenchThemes.find((item) => item.id === app.theme));

function closeAccount() {
  panel.value = '';
  account.value?.focus();
}

watch(panel, (value, _, onCleanup) => {
  if (value !== 'user') {
    themeOpen.value = false;
    return;
  }
  function dismiss(event: KeyboardEvent) {
    if (event.key === 'Escape') closeAccount();
  }
  document.addEventListener('keydown', dismiss);
  onCleanup(() => document.removeEventListener('keydown', dismiss));
});

function moveTheme(event: KeyboardEvent, index: number) {
  const directions: Record<string, number> = {
    ArrowUp: -1,
    ArrowLeft: -1,
    ArrowDown: 1,
    ArrowRight: 1,
  };
  const offset = directions[event.key];
  if (!offset) return;
  event.preventDefault();
  const count = workbenchThemes.length;
  const next = (index + count + offset) % count;
  app.setTheme(workbenchThemes[next].id);
  (event.currentTarget as HTMLElement).parentElement?.querySelectorAll('button')[next].focus();
}

async function logout() {
  await post('auth/logout');
  app.user = null;
  app.projects = [];
  await router.replace('/login');
}
async function switchTo(e: Event) {
  const select = e.target as HTMLSelectElement;
  const p = app.projects.find((v) => v.id === select.value);
  if (await router.push(p ? '/projects/' + p.id + '/' + p.step : '/workbench')) {
    // The workspace can block navigation while a draft is being saved.
    select.value = ws.project?.id ?? '';
  }
}
async function tasks() {
  jobs.value = await all<Trial>('experiments?status=running');
}
onMounted(tasks);
</script>
<template>
  <header class="top">
    <button
      v-if="compact"
      type="button"
      class="menu icon"
      aria-label="导航"
      aria-controls="project-assets"
      :aria-expanded="drawer"
      @click="$emit('toggle-drawer')"
    >
      <PanelLeft />
    </button>
    <RouterLink class="brand" to="/"
      ><img src="/mark.svg" alt="" />算境<small class="brand-sub">AI 入企沙盘</small></RouterLink
    >
    <nav class="tabs" aria-label="全局导航">
      <RouterLink to="/">官网首页</RouterLink>
      <RouterLink to="/workbench" :class="{ active: compact }">工作台</RouterLink>
      <RouterLink to="/me">我的</RouterLink>
    </nav>
    <div v-if="compact" class="picker row">
      <span aria-hidden="true">/</span>
      <label class="row"
        ><BriefcaseBusiness /><select
          aria-label="切换工作区"
          :title="ws.project?.name"
          :value="ws.project?.id"
          @change="switchTo"
        >
          <option v-for="p in app.projects" :key="p.id" :value="p.id">{{ p.name }}</option>
          <option value="">返回工作台</option></select
        ><ChevronDown
      /></label>
    </div>
    <div class="row ml tools">
      <button
        class="icon"
        @click="
          panel = '任务进度';
          tasks();
        "
        aria-label="任务进度"
      >
        <Bell /><i v-if="jobs.length"></i></button
      ><button class="icon" @click="panel = '使用帮助'" aria-label="使用帮助">
        <CircleHelp />
      </button>
      <div class="divider"></div>
      <button
        ref="account"
        class="row account"
        :aria-label="app.user?.nickname || '账号菜单'"
        :aria-expanded="panel === 'user'"
        @click="panel = panel === 'user' ? '' : 'user'"
      >
        <span class="avatar"><UserRound /></span><b>{{ app.user?.nickname }}</b
        ><ChevronDown />
      </button>
    </div>
    <template v-if="panel === 'user'">
      <div class="veil" @click="closeAccount"></div>
      <div class="drop">
        <RouterLink to="/" @click="panel = ''"><Globe />官网首页</RouterLink>
        <RouterLink to="/workbench" @click="panel = ''"><LayoutGrid />工作台</RouterLink>
        <RouterLink to="/me" @click="panel = ''"><UserRound />我的</RouterLink>
        <div class="drop-sep" role="separator"></div>
        <button
          type="button"
          class="drop-theme-trigger"
          :aria-expanded="themeOpen"
          @click="themeOpen = !themeOpen"
        >
          <Palette />主题 <span class="theme-name">{{ currentTheme?.name }}</span><ChevronDown
            class="theme-arrow"
          />
        </button>
        <div v-if="themeOpen" class="theme-submenu" role="radiogroup" aria-label="工作台主题">
          <button
            v-for="(item, index) in workbenchThemes"
            :key="item.id"
            type="button"
            role="radio"
            :aria-checked="app.theme === item.id"
            :tabindex="app.theme === item.id ? 0 : -1"
            @keydown="moveTheme($event, index)"
            @click="app.setTheme(item.id)"
          >
            <span class="theme-palette" aria-hidden="true">
              <i
                v-for="color in item.swatches"
                :key="color"
                :style="{ backgroundColor: color }"
              ></i>
            </span>
            <span>
              <b>{{ item.name }}</b><span v-if="item.badge" class="theme-badge">{{
                item.badge
              }}</span>
              <small>{{ item.desc }}</small>
            </span>
            <Check v-if="app.theme === item.id" class="theme-check" />
          </button>
        </div>
        <div class="drop-sep" role="separator"></div>
        <button @click="logout"><LogOut />退出登录</button>
      </div>
    </template>
    <Modal v-else-if="panel" :title="panel" @close="panel = ''"
      ><template v-if="panel === '使用帮助'">
        <p>
          从工作台新建项目，提交课题和资料。核对业务模型并确认后，可以配置多份方案。方案定版后参与对比，在追因复盘中查看任务证据并保存报告。
        </p>
        <p>右栏会保留本项目的对话。修改建议需要你确认采纳，已定版的内容需另存新版。</p>
        <div class="hint">
          当前助手 ·
          {{
            app.provider === 'offline'
              ? '离线规则提示'
              : app.provider === 'codex_cli'
                ? 'Codex CLI（完整回复）'
                : '模型 API（流式回复）'
          }}<br />任务编排 ·
          {{ app.orchestrator === 'openjiuwen' ? 'openJiuwen Agent Core' : '直接调用'
          }}<br />执行方式 · {{ app.engine === 'mock' ? '演示数据' : ENGINE_NAME }}
        </div></template
      >
      <template v-else
        ><p v-if="!jobs.length">当前没有进行中的任务。</p>
        <RouterLink
          v-for="job in jobs"
          :key="job.id"
          :to="'/projects/' + job.project_id + '/4'"
          @click="panel = ''"
          >{{ job.title }} · {{ job.completed_runs }} / {{ job.total_runs }}</RouterLink
        ></template
      >
    </Modal>
  </header>
</template>

<style scoped>
.drop {
  width: min(18.5rem, calc(100vw - 2.8rem));
  max-height: calc(100dvh - 5.5rem);
  overflow-y: auto;
}
.drop .drop-sep {
  height: 1px;
  margin: 0.28rem 0.65rem;
  padding: 0;
  background: var(--line);
}
.theme-name,
.theme-badge {
  color: var(--accent-text);
  background: var(--accent-soft);
  font-weight: 600;
  border-radius: 1rem;
}
.theme-name {
  margin-left: auto;
  font-size: 0.84rem;
  padding: 0.15rem 0.58rem;
}
.theme-badge {
  font-size: 0.74rem;
  margin-left: 0.5rem;
  padding: 0.12rem 0.38rem;
}
.theme-arrow {
  color: var(--sub);
}
.drop-theme-trigger[aria-expanded='true'] .theme-arrow {
  transform: rotate(180deg);
}
@media (prefers-reduced-motion: no-preference) {
  .theme-arrow {
    transition: transform 160ms ease;
  }
}
.drop .theme-submenu {
  display: grid;
  background: transparent;
  padding: 0.18rem 0.3rem 0.35rem;
  gap: 0.28rem;
}
.theme-submenu button {
  display: flex;
  align-items: center;
  text-align: left;
  gap: 0.8rem;
  padding: 0.68rem;
  border: 1px solid transparent;
  border-radius: 0.62rem;
  color: var(--ink);
}
.theme-submenu button:hover {
  background: var(--surface-soft);
}
.theme-submenu button[aria-checked='true'] {
  border-color: var(--accent-border);
  background: var(--accent-soft-2);
  color: var(--accent-text);
}
.theme-submenu small {
  display: block;
  margin-top: 0.15rem;
  color: var(--sub);
}
.theme-palette {
  display: flex;
  padding-left: 0.25rem;
}
.theme-palette i {
  width: 1.05rem;
  height: 1.05rem;
  border-radius: 50%;
  margin-left: -0.25rem;
  border: 1px solid var(--surface);
  box-shadow: 0 0 0 1px var(--line-dark);
}
.theme-check {
  margin-left: auto;
}
</style>
