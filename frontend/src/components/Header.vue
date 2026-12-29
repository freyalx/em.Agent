<script setup lang="ts">
import { ref, onMounted } from 'vue';
import { useRouter } from 'vue-router';
import {
  BriefcaseBusiness,
  Bell,
  CircleHelp,
  ChevronDown,
  UserRound,
  LogOut,
  Globe,
  LayoutGrid,
} from '@lucide/vue';
import { all, post, type Trial } from '../api';
import { ENGINE_NAME } from '../domain/metrics';
import { useApp, useWorkspace } from '../store';
import Modal from './Modal.vue';
defineProps<{ compact?: boolean }>();
const router = useRouter(),
  app = useApp(),
  ws = useWorkspace(),
  panel = ref(''),
  jobs = ref<Trial[]>([]);
async function logout() {
  await post('auth/logout');
  app.user = null;
  app.projects = [];
  await router.replace('/login');
}
function switchTo(e: Event) {
  const id = (e.target as HTMLSelectElement).value,
    p = app.projects.find((v) => v.id === id);
  void router.push(p ? '/projects/' + p.id + '/' + p.step : '/workbench');
}
async function tasks() {
  jobs.value = await all<Trial>('experiments?status=running');
}
onMounted(tasks);
</script>
<template>
  <header class="top">
    <RouterLink v-if="!compact" class="brand" to="/"
      ><img src="/mark.svg" alt="" />算境<small class="brand-sub">AI 入企沙盘</small></RouterLink
    >
    <div v-else class="picker row">
      <span>当前业务工作区</span
      ><label class="row"
        ><BriefcaseBusiness /><select
          aria-label="切换工作区"
          :value="ws.project?.id"
          @change="switchTo"
        >
          <option v-for="p in app.projects" :key="p.id" :value="p.id">{{ p.name }}</option>
          <option value="">返回工作台</option></select
        ><ChevronDown
      /></label>
    </div>
    <div v-if="!compact" class="tabs">
      <RouterLink to="/">官网首页</RouterLink><RouterLink to="/workbench">工作台</RouterLink
      ><RouterLink to="/me">我的</RouterLink>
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
      <button class="row account" @click="panel = panel === 'user' ? '' : 'user'">
        <span class="avatar"><UserRound /></span><b>{{ app.user?.nickname }}</b
        ><ChevronDown />
      </button>
    </div>
    <template v-if="panel === 'user'"
      ><div class="veil" @click="panel = ''"></div>
      <div class="drop">
        <RouterLink to="/" @click="panel = ''"><Globe />官网首页</RouterLink
        ><RouterLink to="/workbench" @click="panel = ''"><LayoutGrid />工作台</RouterLink
        ><RouterLink to="/me" @click="panel = ''"><UserRound />我的</RouterLink
        ><button @click="logout"><LogOut />退出登录</button>
      </div></template
    >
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
