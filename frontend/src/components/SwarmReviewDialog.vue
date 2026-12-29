<script setup lang="ts">
import { ListChecks, Cpu } from '@lucide/vue';
import Modal from './Modal.vue';
import { useApp, useWorkspace } from '../store';

defineProps<{ filtered: boolean; pending: boolean }>();
const emit = defineEmits<{ clear: []; confirm: []; close: [] }>();
const app = useApp();
const ws = useWorkspace();
function configure() {
  emit('close');
  app.modelPicker = true;
}
</script>

<template>
  <Modal title="五角色评审（SwarmFlow）" @close="emit('close')">
    <template v-if="filtered">
      <p>正式五角色评审仅比较整轮结果。请先清除品类或时段筛选，再核对本轮方案。</p>
      <button class="primary" :disabled="pending" @click="emit('clear')">清除筛选并继续</button>
    </template>
    <template v-else-if="app.provider !== 'http'">
      <p>
        openJiuwen SwarmFlow 五角色正式评审需使用 HTTP 模型（Qwen / DeepSeek / GPT / Gemini /
        Claude）。
      </p>
      <small>当前使用{{ app.activeModelLabel }}。配置完成后，请重新点击「五角色评审」。</small>
      <button class="primary" @click="configure">配置 HTTP 模型</button>
    </template>
    <p v-else-if="app.orchestrator !== 'openjiuwen'">
      请先在服务端启用 openJiuwen 编排，当前未发起模型请求。
    </p>
    <template v-else>
      <div class="review-scope">
        <div class="row">
          <ListChecks />整轮对比<b>{{ ws.trial?.runs.length }} 套方案</b>
        </div>
        <div class="row">
          <Cpu />HTTP 模型<b>{{ app.activeModel?.model }}</b>
        </div>
      </div>
      <p>
        由 openJiuwen SwarmFlow 依次调度 5 位专家角色，<strong>最多 5 次模型请求</strong
        >，数字均来自程序逐单复算，不启动新仿真。
      </p>
      <small>确认后将向所选模型发送课题、约束摘要与汇总指标。</small>
      <div class="row wrap">
        <button class="btn ml" @click="emit('close')">取消</button>
        <button class="primary" :disabled="pending" @click="emit('confirm')">
          确认发起五角色评审
        </button>
      </div>
    </template>
  </Modal>
</template>

<style scoped>
p {
  margin: 0;
  line-height: 1.75;
}
.review-scope {
  display: grid;
  gap: 0.62rem;
  padding: 0.9rem 1rem;
  color: var(--sub);
  background: var(--surface-soft);
  border: 1px solid var(--line);
  border-radius: 12px;
  font-size: 0.93rem;
}
.review-scope b {
  color: var(--ink);
  max-width: 60%;
  overflow-wrap: anywhere;
  text-align: right;
  margin-left: auto;
}
.review-scope svg {
  width: 1.1rem;
}
small {
  color: var(--sub);
}
</style>
