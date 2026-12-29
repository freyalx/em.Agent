<script setup lang="ts">
import { ref, computed, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import {
  Plus,
  FileText,
  Search,
  BriefcaseBusiness,
  ArrowRight,
  UserRound,
  Clock3,
  LockKeyhole,
  FolderOpen,
  Layers,
  ChevronRight,
  LogOut,
  Pencil,
  Trash2,
} from '@lucide/vue';
import {
  api,
  ApiError,
  all,
  post,
  patch,
  del,
  steps,
  date,
  retryDatabaseRead,
  type Project,
  type Report,
  type User,
} from '../api';
import { useApp, useWorkspace } from '../store';
import Header from '../components/Header.vue';
import Modal from '../components/Modal.vue';
import ReportView from '../components/ReportView.vue';
import { sanitizeEngineText } from '../domain/metrics';
import { isSample } from '../domain/navigation';
import { createExample, createWarehouseExample } from '../domain/example';
const app = useApp(),
  route = useRoute(),
  router = useRouter(),
  profile = computed(() => route.path === '/me');
const filter = ref(''),
  modal = ref(''),
  pendingRename = ref<Project | null>(null),
  renameName = ref(''),
  pendingDelete = ref<Project | null>(null),
  reports = ref<Report[]>(),
  listStatus = ref(''),
  detailStatus = ref(''),
  selected = ref(''),
  report = ref<Report>(),
  name = ref(''),
  newName = ref(app.user?.nickname || ''),
  oldPass = ref(''),
  newPass = ref(''),
  busy = ref(false),
  error = ref('');
const projects = computed(() => app.projects.filter((p) => p.name.includes(filter.value.trim())));
let reportRequest = 0;
watch(
  profile,
  async (visible, _, onCleanup) => {
    let active = true;
    onCleanup(() => {
      active = false;
    });
    selected.value = '';
    reports.value = undefined;
    listStatus.value = '正在加载报告…';
    try {
      await retryDatabaseRead(
        app.load,
        (message) => {
          if (visible) listStatus.value = message;
          else app.tell(message, true);
        },
        () => active,
      );
      if (active && visible) await loadReports(() => active);
    } catch (e) {
      if (active) {
        listStatus.value = '报告加载失败，请重新进入我的报告。';
        app.fail(e);
      }
    }
  },
  { immediate: true },
);
async function loadReports(active = () => profile.value) {
  const request = ++reportRequest;
  const current = () => active() && request === reportRequest;
  const items = await retryDatabaseRead(
    () => all<Report>('me/reports'),
    (message) => {
      listStatus.value = message;
    },
    current,
  );
  if (current()) reports.value = items;
}
function show(title: string) {
  error.value = '';
  modal.value = title;
}
function closeModal() {
  if (busy.value && (pendingDelete.value || pendingRename.value)) return;
  modal.value = '';
  pendingRename.value = null;
  pendingDelete.value = null;
}
function askRename(project: Project) {
  selected.value = '';
  pendingRename.value = project;
  renameName.value = project.name;
  show('重命名项目');
}
async function confirmRename() {
  const project = pendingRename.value;
  const nextName = renameName.value.trim();
  if (!project || !nextName || nextName === project.name) return;
  const saved = await run(async () => {
    let updated: Project;
    try {
      updated = await patch<Project>('projects/' + project.id, {
        name: nextName,
        expected_revision: project.revision,
      });
    } catch (e) {
      if (!(e instanceof ApiError && e.status === 409)) throw e;
      await app.load();
      const latest = app.projects.find((p) => p.id === project.id);
      if (!latest) throw e;
      pendingRename.value = latest;
      throw new Error('项目已更新，当前名称为「' + latest.name + '」。请核对后重新保存。');
    }
    app.projects = app.projects.map((p) => (p.id === updated.id ? updated : p));
    const ws = useWorkspace();
    if (ws.project?.id === updated.id) ws.project = updated;
  });
  if (!saved) return;
  pendingRename.value = null;
  app.tell('已重命名项目');
  await app.load();
}
function askDelete(project: Project) {
  selected.value = '';
  pendingDelete.value = project;
  show('删除项目');
}
async function confirmDelete() {
  const project = pendingDelete.value;
  if (!project) return;
  const deleted = await run(() => del('projects/' + project.id));
  if (!deleted) return;
  pendingDelete.value = null;

  // The delete has committed even if a subsequent refresh fails.
  app.projects = app.projects.filter((p) => p.id !== project.id);
  reports.value = reports.value?.filter((r) => r.project_id !== project.id);
  app.tell('已删除项目');
  await Promise.all([app.load(), profile.value && loadReports()]);
}
async function run(fn: () => Promise<void>) {
  if (busy.value) return false;
  busy.value = true;
  error.value = '';
  try {
    await fn();
    modal.value = '';
    return true;
  } catch (e) {
    error.value = (e as Error).message;
    if (!modal.value) app.fail(e);
    return false;
  } finally {
    busy.value = false;
  }
}
function create(sample?: 'service' | 'warehouse') {
  return run(async () => {
    const project =
      sample === 'warehouse'
        ? await createWarehouseExample()
        : sample
          ? await createExample()
          : await post<Project>('projects', { name: name.value.trim() });
    await app.load();
    await router.push('/projects/' + project.id + (sample === 'warehouse' ? '/4' : '/1'));
  });
}
watch(
  () => [route.path, route.query.sample] as const,
  async ([path, sample]) => {
    if (path === '/workbench' && isSample(sample)) {
      // Consume the intent before making any requests so reload/back cannot replay it.
      if (!(await router.replace('/workbench'))) await create(sample);
    }
  },
  { immediate: true },
);
watch(selected, async (id, _, onCleanup) => {
  detailStatus.value = '';
  if (!id) return;
  let active = true;
  onCleanup(() => {
    active = false;
  });
  try {
    const data = await retryDatabaseRead(
      () => api<Report>('reports/' + id),
      (message) => {
        detailStatus.value = message;
      },
      () => active,
    );
    if (active && data) {
      report.value = data;
      show('查看报告');
    }
  } finally {
    if (active) selected.value = '';
  }
});
function saveProfile() {
  return run(async () => {
    if (modal.value === '修改密码') {
      app.user = await post<User>('me/password', {
        old_password: oldPass.value,
        new_password: newPass.value,
      });
      oldPass.value = '';
      newPass.value = '';
    } else app.user = await patch<User>('me', { nickname: newName.value.trim() });
    app.tell('已保存');
  });
}
async function logout() {
  await post('auth/logout');
  app.user = null;
  app.projects = [];
  await router.replace('/login');
}
</script>
<template>
  <Header />
  <main class="home">
    <div class="welcome" v-if="!profile">
      <div>
        <div class="eyebrow row"><span></span>工作台</div>
        <h1>{{ app.user?.nickname }}，你好</h1>
        <p>从一个业务问题开始，逐步找到适合团队的 AI 应用方式。</p>
      </div>
      <section class="stack" aria-label="快速体验">
        <strong>快速体验</strong>
        <div class="row wrap">
          <button class="primary" :disabled="busy" @click="show('新建项目')">
            <Plus />新建项目
          </button>
          <button class="btn warehouse" :disabled="busy" @click="create('warehouse')">
            <Layers />体验仓储案例（推荐）
          </button>
          <button class="btn" :disabled="busy" @click="create('service')">创建客服示例</button>
        </div>
        <small v-if="busy && !pendingDelete && !pendingRename" role="status">正在准备…</small>
      </section>
    </div>
    <template v-else>
      <div class="panel row wrap profile">
        <span class="avatar"><UserRound /></span>
        <div>
          <h2>{{ app.user?.nickname }}</h2>
          <span class="muted">{{ app.user?.email }}</span>
        </div>
        <button class="btn ml" @click="show('修改昵称')">修改昵称</button
        ><button class="btn" @click="show('修改密码')"><LockKeyhole />修改密码</button
        ><button class="btn" @click="logout"><LogOut />退出登录</button>
      </div>
      <h2 class="row">
        <FileText />我的报告 <small v-if="reports">{{ reports.length }}</small>
      </h2>
      <div class="panel reports">
        <p v-if="!reports" role="status">{{ listStatus }}</p>
        <p v-else-if="!reports.length" class="muted">在追因复盘页保存的报告会出现在这里。</p>
        <p v-if="detailStatus" role="status">{{ detailStatus }}</p>
        <button v-for="r in reports" :key="r.id" @click="selected = r.id" class="row">
          <FileText />{{ sanitizeEngineText(r.title)
          }}<small class="ml">{{ date(r.created_at) }}</small
          ><ChevronRight />
        </button></div
    ></template>
    <div class="row wrap">
      <h2 class="row">
        <FolderOpen />我的项目 <small>{{ projects.length }}</small>
      </h2>
      <label class="search ml"
        ><Search /><input placeholder="搜索项目" type="search" v-model="filter"
      /></label>
    </div>
    <div v-if="projects.length" class="grid projects">
      <article v-for="p in projects" :key="p.id" class="panel project-card">
        <div class="row">
          <span class="folder"><BriefcaseBusiness /></span>
          <span class="chip ml">{{ steps[p.step - 1] }}</span>
          <button
            type="button"
            class="icon project-rename"
            title="重命名项目"
            :aria-label="'重命名项目 ' + p.name"
            :disabled="busy"
            @click="askRename(p)"
          >
            <Pencil />
          </button>
          <button
            type="button"
            class="icon project-delete"
            title="删除项目"
            :aria-label="'删除项目 ' + p.name"
            :disabled="busy"
            @click="askDelete(p)"
          >
            <Trash2 />
          </button>
        </div>
        <h3>
          <RouterLink class="card-link" :to="'/projects/' + p.id + '/' + p.step">
            {{ p.name }}
          </RouterLink>
        </h3>
        <p>{{ p.draft.question || '尚未填写业务问题' }}</p>
        <div class="bars">
          <i v-for="i in 5" :key="i" :class="{ on: i <= p.step }"></i>
        </div>
        <div class="row muted"><Clock3 />{{ date(p.saved_at) }}<ArrowRight class="ml" /></div>
      </article>
    </div>
    <div v-else class="panel empty">
      <FolderOpen />
      <h3>{{ filter ? '没有匹配的项目' : '还没有项目' }}</h3>
      <p v-if="!filter" class="muted">点击右上角的「新建项目」开始。</p>
    </div>
  </main>
  <Modal :document-view="modal === '查看报告'" v-if="modal" :title="modal" @close="closeModal">
    <form v-if="modal === '新建项目'" @submit.prevent="create()">
      <label
        >项目名称<input
          v-model.trim="name"
          placeholder="例如，客户服务 AI 应用工作区"
          required
          maxlength="160"
          autofocus /></label
      ><button class="primary" :disabled="busy || !name">创建并进入 <ArrowRight /></button>
    </form>
    <form v-else-if="modal === '重命名项目' && pendingRename" @submit.prevent="confirmRename">
      <label
        >项目名称
        <input
          v-model.trim="renameName"
          required
          maxlength="160"
          autofocus
          :disabled="busy"
          placeholder="请输入新的项目名称"
        />
      </label>
      <div class="row modal-actions">
        <button type="button" class="btn" :disabled="busy" @click="closeModal">取消</button>
        <button
          type="submit"
          class="primary"
          :disabled="busy || !renameName || renameName === pendingRename.name"
        >
          保存
        </button>
      </div>
    </form>
    <template v-else-if="modal === '删除项目' && pendingDelete">
      <strong class="delete-prompt">确认删除项目「{{ pendingDelete.name }}」？</strong>
      <p class="muted">
        删除后将一并清除该项目的企业资料、业务模型、方案版本、模拟对比记录、AI
        对话与已保存报告，且无法恢复。
      </p>
      <div class="row modal-actions">
        <button type="button" class="btn" autofocus :disabled="busy" @click="closeModal">
          取消
        </button>
        <button type="button" class="btn danger" :disabled="busy" @click="confirmDelete">
          {{ busy ? '正在删除…' : '确认删除' }}
        </button>
      </div>
    </template>
    <ReportView v-else-if="modal === '查看报告' && report" :body="report.body" :report="report" />
    <form v-else @submit.prevent="saveProfile">
      <template v-if="modal === '修改密码'"
        ><label
          >原密码<input
            type="password"
            required
            autocomplete="current-password"
            v-model="oldPass" /></label
        ><label
          >新密码<input
            type="password"
            minlength="8"
            required
            autocomplete="new-password"
            v-model="newPass" /></label></template
      ><label v-else>昵称<input v-model="newName" required maxlength="64" /></label
      ><button class="primary" :disabled="busy">保存</button>
    </form>
    <p class="error" role="alert" v-if="error">{{ error }}</p>
  </Modal>
</template>
