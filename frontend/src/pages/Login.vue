<script setup lang="ts">
import { ref } from 'vue';
import { afterLogin } from '../domain/navigation';
import { useRoute, useRouter } from 'vue-router';
import {
  ArrowRight,
  Mail,
  LockKeyhole,
  UserRound,
  Eye,
  EyeOff,
  Network,
  UsersRound,
  ChartNoAxesCombined,
  MessagesSquare,
  ScanSearch,
  Sparkles,
} from '@lucide/vue';
import { post, steps } from '../api';
import { useApp } from '../store';
const app = useApp(),
  route = useRoute(),
  router = useRouter();
const signup = ref(false),
  visible = ref(false),
  email = ref(''),
  nickname = ref(''),
  password = ref(''),
  working = ref(false),
  error = ref('');
async function submit() {
  working.value = true;
  error.value = '';
  try {
    const auth = { email: email.value.trim(), password: password.value };
    if (signup.value)
      await post('auth/register', { ...auth, nickname: nickname.value.trim() || undefined });
    else await post('auth/login', auth);
    await app.init();
    await router.replace(afterLogin(route.query));
  } catch (e) {
    error.value = (e as Error).message;
  } finally {
    working.value = false;
  }
}
</script>
<template>
  <div class="login">
    <div class="login-art" aria-hidden="true"></div>
    <RouterLink to="/" class="brand"
      ><img src="/mark.svg" alt="" />算境<small class="brand-sub">AI 入企沙盘</small></RouterLink
    >
    <div class="signin">
      <section class="intro">
        <div class="row eyebrow"><span></span>企业 AI 决策工作台</div>
        <h1>企业 AI 部署前的<br /><em>组织级试运行</em></h1>
        <p>用同一批业务比较不同分工，<br />看清交接、等待和用人成本。</p>
        <div class="journey">
          <div
            v-for="(icon, i) in [
              MessagesSquare,
              Network,
              UsersRound,
              ChartNoAxesCombined,
              ScanSearch,
            ]"
            :key="i"
          >
            <span><component :is="icon" /></span>{{ steps[i] }}
          </div>
        </div>
      </section>
      <form @submit.prevent="submit" class="access">
        <div class="row">
          <div class="shine"><Sparkles /></div>
          <h2>{{ signup ? '创建账号' : '欢迎回来' }}</h2>
        </div>
        <p class="muted">
          {{ signup ? '注册后即可创建你的第一个业务项目。' : '登录后继续你的业务项目。' }}
        </p>
        <label v-if="signup"
          >昵称<input
            v-model="nickname"
            maxlength="64"
            placeholder="怎么称呼你？"
            autocomplete="nickname" /><UserRound
        /></label>
        <label
          >邮箱<input
            v-model="email"
            type="email"
            autocomplete="email"
            placeholder="输入邮箱地址"
            required /><Mail
        /></label>
        <label
          >密码<input
            v-model="password"
            :type="visible ? 'text' : 'password'"
            :autocomplete="signup ? 'new-password' : 'current-password'"
            minlength="8"
            maxlength="256"
            placeholder="至少 8 位字符"
            required /><LockKeyhole /><button
            type="button"
            aria-label="显示或隐藏密码"
            @click="visible = !visible"
          >
            <EyeOff v-if="visible" /><Eye v-else /></button
        ></label>
        <p v-if="error" role="alert" class="error">{{ error }}</p>
        <button class="primary" :disabled="working">
          {{ working ? '连接中…' : signup ? '注册并进入' : '登录' }}<ArrowRight />
        </button>
        <div class="switch-login">
          {{ signup ? '已有账号？' : '还没有账号？'
          }}<button
            type="button"
            @click="
              signup = !signup;
              error = '';
              password = '';
            "
          >
            {{ signup ? '返回登录' : '立即注册' }}
          </button>
        </div>
      </form>
    </div>
  </div>
</template>
