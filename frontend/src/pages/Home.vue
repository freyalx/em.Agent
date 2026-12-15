<script setup lang="ts">
import { ref, computed, onMounted } from 'vue';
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
} from '@lucide/vue';
import { api, all, post, patch, steps, date, type Project, type Report, type User } from '../api';
import { useApp } from '../store';
import Header from '../components/Header.vue';
import Modal from '../components/Modal.vue';
import ReportView from '../components/ReportView.vue';
import { createExample } from '../domain/example';
const app = useApp(),
  route = useRoute(),
  router = useRouter(),
  profile = computed(() => route.path === '/me');
const filter = ref(''),
  modal = ref(''),
  reports = ref<Report[]>([]),
  report = ref<Report>(),
  name = ref(''),
  newName = ref(app.user?.nickname || ''),
  oldPass = ref(''),
  newPass = ref(''),
  busy = ref(false),
  error = ref('');
const projects = computed(() => app.projects.filter((p) => p.name.includes(filter.value.trim())));
onMounted(async () => {
  await app.load();
  reports.value = await all<Report>('me/reports');
});
function show(title: string) {
  error.value = '';
  modal.value = title;
}
async function run(fn: () => Promise<void>) {
  if (busy.value) return;
  busy.value = true;
  error.value = '';
  try {
    await fn();
    modal.value = '';
  } catch (e) {
    error.value = (e as Error).message;
    if (!modal.value) app.fail(e);
  } finally {
    busy.value = false;
  }
}
function create(sample = false) {
  return run(async () => {
    const project = sample
      ? await createExample()
      : await post<Project>('projects', { name: name.value.trim() });
    await app.load();
    await router.push('/projects/' + project.id + '/1');
  });
}
async function openReport(id: string) {
  report.value = await api<Report>('reports/' + id);
  show('查看报告');
}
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
      <div class="row wrap">
        <button class="btn" :disabled="busy" @click="create(true)">
          <Layers />{{ busy ? '正在准备…' : '创建客服示例' }}</button
        ><button class="primary" :disabled="busy" @click="show('新建项目')">
          <Plus />新建项目
        </button>
      </div>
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
        <FileText />我的报告 <small>{{ reports.length }}</small>
      </h2>
      <div class="panel reports">
        <p v-if="!reports.length" class="muted">在追因复盘页保存的报告会出现在这里。</p>
        <button v-for="r in reports" :key="r.id" @click="openReport(r.id)" class="row">
          <FileText />{{ r.title }}<small class="ml">{{ date(r.created_at) }}</small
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
      <RouterLink
        v-for="p in projects"
        :key="p.id"
        :to="'/projects/' + p.id + '/' + p.step"
        class="panel"
        ><div class="row">
          <span class="folder"><BriefcaseBusiness /></span
          ><span class="chip ml">{{ steps[p.step - 1] }}</span>
        </div>
        <h3>{{ p.name }}</h3>
        <p>{{ p.draft.question || '尚未填写业务问题' }}</p>
        <div class="bars">
          <i v-for="i in 5" :key="i" :class="{ on: i <= p.step }"></i>
        </div>
        <div class="row muted"><Clock3 />{{ date(p.saved_at) }}<ArrowRight class="ml" /></div
      ></RouterLink>
    </div>
    <div v-else class="panel empty">
      <FolderOpen />
      <h3>{{ filter ? '没有匹配的项目' : '还没有项目' }}</h3>
      <p v-if="!filter" class="muted">点击右上角的「新建项目」开始。</p>
    </div>
  </main>
  <Modal v-if="modal" :title="modal" @close="modal = ''">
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
    <ReportView v-else-if="modal === '查看报告' && report" :body="report.body" />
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
    <p class="error" v-if="error">{{ error }}</p>
  </Modal>
</template>
