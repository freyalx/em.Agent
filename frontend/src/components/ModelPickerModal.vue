<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { Check, RotateCcw, ShieldCheck, Zap } from '@lucide/vue';
import { api, post, type ActiveModel, type ModelPreset } from '../api';
import { useApp } from '../store';
import Modal from './Modal.vue';
import ModelBrandIcon from './ModelBrandIcon.vue';

const props = defineProps<{ active: ActiveModel }>();
const app = useApp();
const selected = ref<ModelPreset>(
  props.active.presets.find((p) => p.family === props.active.family) ?? props.active.presets[0],
);
const local = ref(false);
const endpoint = ref('');
const model = ref('');
// The key stays in the password control, never in Pinia or browser storage.
const password = ref<HTMLInputElement>();
const pending = ref('');
const result = ref('');
const failed = ref(false);
const source = computed(
  () =>
    ({
      codex_cli: '本机 Codex 额度',
      offline: '本地规则',
      server_http: '服务默认 API',
      user_api: 'API Key ' + (props.active.key_hint ?? ''),
    })[props.active.source],
);
const reuse = computed(
  () =>
    props.active.source === 'user_api' &&
    props.active.family === selected.value.family &&
    endpoint.value.trim() === props.active.api_url,
);
function select(p: ModelPreset) {
  if (password.value) password.value.value = '';
  const current = p.family === props.active.family;
  selected.value = p;
  local.value =
    p.family === 'gpt' &&
    props.active.codex_available &&
    !(current && props.active.source === 'user_api');
  const apiActive = current && props.active.provider === 'http';
  model.value = apiActive ? props.active.model : p.default_model;
  endpoint.value = apiActive ? props.active.api_url : p.api_url;
  result.value = '';
}
select(selected.value);
watch([local, endpoint, model], () => (result.value = ''));
function close() {
  if (pending.value === 'save') return;
  if (password.value) password.value.value = '';
  app.modelPicker = false;
}
async function run(action: 'test' | 'save' | 'default') {
  if (pending.value) return;
  pending.value = action;
  failed.value = false;
  result.value = '';
  const body =
    action === 'default'
      ? { mode: 'default' }
      : local.value
        ? { mode: 'codex_cli' }
        : {
            mode: 'http',
            family: selected.value.family,
            model: model.value.trim(),
            api_url: endpoint.value.trim(),
            api_key: password.value?.value.trim() || '',
          };
  try {
    if (action === 'test') {
      const check = await post<{ ok: boolean; latency_ms: number; message: string }>(
        'me/model/test',
        body,
      );
      failed.value = !check.ok;
      result.value = check.message + (check.ok ? ' · ' + check.latency_ms + ' ms' : '');
    } else {
      app.activeModel = await api<ActiveModel>('me/model', 'PUT', body);
      pending.value = '';
      close();
      app.tell('已启用 ' + app.activeModelLabel);
    }
  } catch (error) {
    failed.value = true;
    result.value = error instanceof Error ? error.message : '连接失败，请重试';
  } finally {
    pending.value = '';
  }
}
</script>

<template>
  <Modal wide title="选择 AI 模型" class="model-picker" @close="close">
    <div class="current row">
      <div class="status row">
        <ModelBrandIcon :family="active.family" />
        <span
          >当前正在使用 <b>{{ active.display_name }}</b> · {{ source }}</span
        >
      </div>
      <button
        v-if="
          active.source === 'user_api' ||
          (active.provider === 'codex_cli' && active.model !== active.codex_model)
        "
        class="textbutton ml"
        :disabled="!!pending"
        @click="run('default')"
      >
        <RotateCcw />恢复默认
      </button>
    </div>
    <fieldset :disabled="!!pending">
      <div class="providers">
        <button
          v-for="p in active.presets"
          :key="p.family"
          class="provider"
          :aria-pressed="p.family === selected.family"
          @click="select(p)"
        >
          <ModelBrandIcon :family="p.family" />
          <b>{{ p.name }}</b>
          <Check v-if="p.family === selected.family" class="check" />
          <small v-if="p.family === 'custom'">OpenAI 兼容网关 · 私有部署</small>
          <small v-else-if="p.family === 'claude'">claude-sonnet-4 · claude-opus-4</small>
          <small v-else>{{ p.models.slice(0, 2).join(' · ') }}</small>
          <em v-if="p.family === 'gpt' && active.codex_available">支持本机免 Key</em>
        </button>
      </div>
      <div v-if="selected.family === 'gpt' && active.codex_available" class="modes row">
        <button :aria-pressed="local" @click="local = true">使用本机 Codex 额度</button>
        <button :aria-pressed="!local" @click="local = false">使用自定义 OpenAI API Key</button>
      </div>
      <div v-if="local" class="config">
        <b>{{ active.codex_model }}</b>
        <p>沿用本机 Codex 登录，无需填写 API Key。</p>
      </div>
      <div v-else class="config">
        <div class="shortcuts">
          <label for="model-id">模型 ID</label>
          <button
            v-for="id in selected.models"
            :key="id"
            :aria-pressed="id === model"
            @click="model = id"
          >
            {{ id }}
          </button>
        </div>
        <input id="model-id" v-model="model" autocomplete="off" placeholder="输入模型 ID" />
        <label
          >API Endpoint
          <input
            v-model="endpoint"
            autocomplete="off"
            spellcheck="false"
            placeholder="https://…/v1/chat/completions"
          />
        </label>
        <small v-if="selected.family === 'claude'"
          >支持 Anthropic 官方 Key。使用 OpenAI 兼容网关时，请填以 /chat/completions
          结尾的完整地址。</small
        >
        <label
          >API Key
          <input
            ref="password"
            type="password"
            autocomplete="off"
            @input="result = ''"
            :placeholder="
              reuse ? '已配置 ' + active.key_hint + '，留空沿用' : '请输入该接口的 API Key'
            "
          />
        </label>
        <small class="safety"
          ><ShieldCheck />仅当前会话内存生效，退出即清除，不写入数据库。请仅使用可信接口。</small
        >
      </div>
    </fieldset>
    <div class="actions row">
      <span role="status" :class="{ failed }">{{ result }}</span>
      <button class="btn ml" :disabled="!!pending" @click="run('test')">
        <Zap />{{ pending === 'test' ? '测试中…' : '测试连接' }}
      </button>
      <button class="primary" :disabled="!!pending" @click="run('save')">
        <Check />启用此模型
      </button>
    </div>
  </Modal>
</template>

<style scoped>
.model-picker.wide {
  width: min(95vw, 57rem);
}
.model-picker :deep(.dialog-inner) {
  gap: 0.95rem;
}
.status {
  font-size: 0.91rem;
  color: #45607d;
  background: #f2f6fb;
  border: 1px solid #e4ebf5;
  border-radius: 1.6rem;
  padding: 0.34rem 0.94rem 0.34rem 0.44rem;
  overflow-wrap: anywhere;
}
.status b {
  color: var(--ink);
  margin-left: 0.2rem;
}
.current button {
  flex: none;
}
fieldset {
  min-width: 0;
  margin: 0;
  padding: 0;
  border: none;
}
.providers {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 0.75rem;
}
.provider {
  display: grid;
  grid-template-columns: auto 1fr auto;
  font-size: 0.95rem;
  position: relative;
  align-content: start;
  align-items: center;
  gap: 0.6rem;
  text-align: left;
  padding: 1rem;
  border: 1px solid #dde3ec;
  border-radius: 1rem;
  background: linear-gradient(145deg, white, #fafbfd);
  --badge-size: 2.25rem;
}
.provider:hover {
  border-color: #85a6bc;
  color: var(--ink);
  box-shadow: 0 3px 10px #2844640b;
}
.provider[aria-pressed='true'] {
  border-color: #118461;
  box-shadow: inset 0 0 0 1px #118461;
  background: linear-gradient(135deg, #f0fcf7, #f7fcf9);
  color: #095944;
}
.provider small {
  grid-column: 1/-1;
  font-size: 0.8rem;
  overflow-wrap: anywhere;
}
.provider em {
  position: absolute;
  top: 0;
  right: 1rem;
  transform: translateY(-35%);
  font-style: normal;
  font-size: 0.7rem;
  color: #84531d;
  background: #fff1da;
  border-radius: 1rem;
  padding: 0.12rem 0.54rem;
}
.check {
  background: #10805e;
  color: white;
  border-radius: 50%;
  padding: 0.18rem;
}
.config {
  background: #fbf8f5;
  border: 1px solid #efe7de;
  border-radius: 1rem;
  padding: 1rem 1.2rem;
  display: grid;
  gap: 0.58rem;
  margin-top: 1rem;
  font-size: 0.91rem;
}
.config input:not([type='checkbox']) {
  font-weight: 400;
  background: white;
  padding: 0.52rem 0.74rem;
}
.config label {
  font-weight: 600;
  margin: 0;
}
.shortcuts,
.safety,
.modes {
  display: flex;
  gap: 0.5rem;
  align-items: center;
  flex-wrap: wrap;
}
.shortcuts label {
  margin-right: 0.3rem;
}
.shortcuts button,
.modes button {
  font-size: 0.8rem;
  border: 1px solid var(--line);
  border-radius: 0.5rem;
  background: white;
  padding: 0.22rem 0.55rem;
  color: #415a78;
}
.shortcuts button[aria-pressed='true'],
.modes button[aria-pressed='true'] {
  background: #e6f5ef;
  border-color: #addbc9;
  color: #096948;
}
.modes {
  margin-top: 1rem;
}
.modes button {
  font-size: 0.9rem;
  padding: 0.56rem;
  flex: 1;
}
.safety {
  flex-wrap: nowrap;
  font-size: 0.82rem;
  color: #506981;
}
.safety svg {
  color: #128262;
}
.actions {
  flex-wrap: wrap;
  font-size: 0.92rem;
}
.actions span {
  color: #087150;
  overflow-wrap: anywhere;
}
.actions .failed {
  color: #ad361b;
}
@media (max-width: 780px) {
  .providers {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .provider {
    --badge-size: 1.7rem;
    padding: 0.68rem;
    gap: 0.4rem;
    font-size: 0.86rem;
  }
  .provider em {
    right: 0.4rem;
  }
  .config {
    padding: 0.81rem;
  }
}
</style>
