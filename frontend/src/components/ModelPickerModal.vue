<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue';
import { Check, ChevronDown, RotateCcw, ShieldCheck, Zap } from '@lucide/vue';
import {
  api,
  post,
  CODEX_DEFAULT_MODEL,
  effortLabel,
  effortIndexFor,
  effortOptions,
  type ActiveModel,
  type ModelOption,
  type ModelPreset,
} from '../api';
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
const effortIndex = ref(0);
const efforts = computed(() => effortOptions(selected.value));
const currentEffort = computed(() => efforts.value[effortIndex.value]);
const progress = computed(() => {
  const last = efforts.value.length - 1;
  return (last > 0 ? (effortIndex.value / last) * 100 : 0) + '%';
});
const activeEffort = computed(() =>
  effortLabel(
    props.active.reasoning_effort,
    props.active.provider,
    props.active.family,
    props.active.presets,
  ),
);
const options = computed<ModelOption[]>(
  () => selected.value.model_options ?? selected.value.models.map((id) => ({ id, label: id })),
);
const chosen = computed(() => options.value.find((opt) => opt.id === model.value));
const menuOpen = ref(false);
const selector = ref<HTMLElement>();
const trigger = ref<HTMLButtonElement>();
const menu = ref<HTMLElement>();
const menuBelow = ref(false);
const menuHeight = ref(0);
const cursor = ref(0);

function focusOption(index: number) {
  cursor.value = Math.max(0, Math.min(index, options.value.length - 1));
  menu.value?.querySelectorAll('button')[cursor.value]?.focus();
}
async function openMenu() {
  if (!trigger.value) return;
  const rect = trigger.value.getBoundingClientRect();
  const dialog = trigger.value.closest('dialog')!.getBoundingClientRect();
  const above = rect.top - dialog.top;
  const below = dialog.bottom - rect.bottom;
  menuBelow.value = below > above && above < 300;
  menuHeight.value = (menuBelow.value ? below : above) - 14;
  menuOpen.value = true;
  await nextTick();
  focusOption(options.value.findIndex((opt) => opt.id === model.value));
}
function dismissMenu() {
  menuOpen.value = false;
  trigger.value?.focus();
}
function outside(event: Event) {
  if (!selector.value?.contains(event.target as Node)) menuOpen.value = false;
}
function choose(id: string) {
  model.value = id;
  dismissMenu();
}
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
function select(
  p: ModelPreset,
  useLocal = p.family === 'gpt' &&
    props.active.codex_available &&
    !(props.active.family === 'gpt' && props.active.provider === 'http'),
) {
  if (password.value) password.value.value = '';
  const active = props.active;
  const current = p.family === active.family && useLocal === (active.provider === 'codex_cli');
  selected.value = p;
  local.value = useLocal;
  model.value = current && active.model !== CODEX_DEFAULT_MODEL ? active.model : p.default_model;
  endpoint.value = current && !useLocal ? active.api_url : p.api_url;
  effortIndex.value = effortIndexFor(p, current ? active.reasoning_effort : undefined);
  result.value = '';
}
select(selected.value);
watch([local, endpoint, model, effortIndex], () => (result.value = ''));
function close() {
  if (menuOpen.value) return dismissMenu();
  if (pending.value && pending.value !== 'test') return;
  if (password.value) password.value.value = '';
  app.modelPicker = false;
}
async function run(action: 'test' | 'save' | 'default') {
  if (pending.value) return;
  pending.value = action;
  failed.value = false;
  result.value = '';
  const selection = { model: model.value.trim(), reasoning_effort: currentEffort.value.value };
  const body =
    action === 'default'
      ? { mode: 'default' }
      : local.value
        ? { mode: 'codex_cli', ...selection }
        : {
            mode: 'http',
            family: selected.value.family,
            ...selection,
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
  <Modal
    wide
    title="选择 AI 模型"
    class="model-picker"
    @close="close"
    @pointerdown.capture="outside"
    @focusin.capture="outside"
  >
    <div class="current row">
      <div
        class="status row"
        :title="
          app.activeModelLabel + (activeEffort ? ' · 推理：' + activeEffort : '') + ' · ' + source
        "
      >
        <ModelBrandIcon :family="active.family" />
        <span
          >当前正在使用 <b>{{ app.activeModelLabel }}</b>
          <span v-if="activeEffort" class="effort-badge">推理：{{ activeEffort }}</span>
          · {{ source }}</span
        >
      </div>
      <button
        v-if="active.has_override || active.source === 'user_api'"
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
          <small v-else
            >{{ p.models.slice(0, 2).join(' · ')
            }}<span v-if="p.models.length > 2" class="count">
              等 {{ p.models.length }} 个</span
            ></small
          >
          <em v-if="p.family === 'gpt' && active.codex_available">支持本机免 Key</em>
        </button>
      </div>
      <div v-if="selected.family === 'gpt' && active.codex_available" class="modes row">
        <button :aria-pressed="local" @click="select(selected, true)">使用本机 Codex 额度</button>
        <button :aria-pressed="!local" @click="select(selected, false)">
          使用自定义 OpenAI API Key
        </button>
      </div>
      <div class="config">
        <div v-if="options.length" ref="selector" class="model-select">
          <button
            ref="trigger"
            type="button"
            class="model-trigger row"
            aria-haspopup="listbox"
            :aria-expanded="menuOpen"
            :aria-controls="menuOpen ? 'model-options' : undefined"
            @click="menuOpen ? dismissMenu() : openMenu()"
            @keydown.down.prevent="openMenu"
            @keydown.up.prevent="openMenu"
          >
            <ModelBrandIcon :family="selected.family" />
            <b class="truncate">{{ chosen?.label || model || '选择模型' }}</b>
            <code v-if="chosen" class="truncate">{{ model }}</code>
            <span class="effort-badge ml"><Zap />{{ currentEffort.label }}</span>
            <ChevronDown class="chevron" />
          </button>
          <div
            v-if="menuOpen"
            ref="menu"
            id="model-options"
            class="model-options"
            :class="{ below: menuBelow, dense: options.length > 5 }"
            :style="{ '--available': menuHeight + 'px' }"
            role="listbox"
            aria-label="选择模型"
            @keydown.esc.prevent.stop="dismissMenu"
            @keydown.up.prevent="focusOption(cursor - 1)"
            @keydown.down.prevent="focusOption(cursor + 1)"
            @keydown.home.prevent="focusOption(0)"
            @keydown.end.prevent="focusOption(options.length - 1)"
            @keydown.tab="menuOpen = false"
          >
            <div class="menu-title" aria-hidden="true">选择模型</div>
            <button
              v-for="opt in options"
              :key="opt.id"
              type="button"
              role="option"
              tabindex="-1"
              :aria-selected="opt.id === model"
              @click="choose(opt.id)"
            >
              <span class="option-name"
                ><b>{{ opt.label }}</b
                ><small v-if="opt.badge">{{ opt.badge }}</small></span
              >
              <code>{{ opt.id }}</code>
              <span v-if="opt.note" class="note">{{ opt.note }}</span>
              <Check v-if="opt.id === model" class="ml" />
            </button>
          </div>
        </div>
        <div v-if="!local && !options.length" class="model-id row">
          <label for="model-id">模型 ID</label>
          <input id="model-id" v-model="model" autocomplete="off" placeholder="输入模型 ID" />
        </div>
        <div class="effort" :style="{ '--tiers': efforts.length }">
          <div class="row wrap">
            <b><Zap /> 推理强度</b><span class="effort-badge">{{ currentEffort.label }}</span>
            <small class="ml">{{ currentEffort.hint }}</small>
          </div>
          <div class="track" :style="{ '--progress': progress }">
            <div class="scale" aria-hidden="true">
              <i
                v-for="(e, i) in efforts"
                :key="e.value"
                :class="{ reached: i <= effortIndex }"
              ></i>
            </div>
            <input
              type="range"
              min="0"
              :max="Math.max(0, efforts.length - 1)"
              step="1"
              v-model.number="effortIndex"
              aria-label="推理强度"
              :aria-valuetext="currentEffort.label"
            />
          </div>
          <div class="ticks">
            <button
              v-for="(e, i) in efforts"
              :key="e.value"
              type="button"
              :aria-pressed="i === effortIndex"
              @click="effortIndex = i"
            >
              {{ e.label }}
            </button>
          </div>
        </div>
        <p v-if="local" class="muted">沿用本机 Codex 登录，无需填写 API Key。</p>
        <template v-else>
          <div class="credentials">
            <label
              >API Endpoint
              <input
                v-model="endpoint"
                autocomplete="off"
                spellcheck="false"
                placeholder="https://…/v1/chat/completions"
              />
            </label>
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
          </div>
          <small v-if="selected.family === 'claude'"
            >支持 Anthropic 官方 Key。使用 OpenAI 兼容网关时，请填以 /chat/completions
            结尾的完整地址。</small
          >
          <small class="safety"
            ><ShieldCheck />仅当前会话内存生效，退出即清除，不写入数据库。请仅使用可信接口。</small
          >
        </template>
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
  color: var(--sub);
  background: var(--surface-soft);
  border: 1px solid var(--line);
  border-radius: 1.6rem;
  padding: 0.34rem 0.94rem 0.34rem 0.44rem;
  overflow-wrap: anywhere;
}
.status b {
  color: var(--ink);
  margin-left: 0.2rem;
}
.status .effort-badge {
  margin-left: 0.35rem;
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
  border: 1px solid var(--line);
  border-radius: 1rem;
  background: var(--button-bg);
  --badge-size: 2.25rem;
}
.provider:hover {
  border-color: var(--button-hover-border);
  color: var(--ink);
  box-shadow: 0 3px 10px #2844640b;
}
.provider[aria-pressed='true'] {
  border-color: var(--success);
  box-shadow: inset 0 0 0 1px var(--success);
  background: var(--success-soft);
  color: var(--success);
}
.provider small {
  grid-column: 1/-1;
  font-size: 0.8rem;
  overflow-wrap: anywhere;
}
.provider .count {
  white-space: nowrap;
}
.provider em {
  position: absolute;
  top: 0;
  right: 1rem;
  transform: translateY(-35%);
  font-style: normal;
  font-size: 0.7rem;
  color: var(--accent-text);
  background: var(--accent-soft);
  border-radius: 1rem;
  padding: 0.12rem 0.54rem;
}
.check {
  background: var(--success-solid);
  color: var(--on-primary);
  border-radius: 50%;
  padding: 0.18rem;
}
.config {
  background: var(--surface-soft);
  border: 1px solid var(--line);
  grid-template-columns: minmax(0, 1fr);
  border-radius: 1rem;
  --config-padding: 1.2rem;
  padding: 1rem var(--config-padding);
  display: grid;
  gap: 0.58rem;
  margin-top: 1rem;
  font-size: 0.91rem;
}
.config input:not([type='range']) {
  font-weight: 400;
  background: var(--field);
  padding: 0.52rem 0.74rem;
}
.config label {
  font-weight: 600;
  margin: 0;
}
.model-select {
  position: relative;
}
.model-trigger {
  width: 100%;
  background: var(--surface);
  border-radius: 0.78rem;
  padding: 0.68rem 0.85rem;
  border: 1px solid var(--field-border);
  box-shadow: 0 2px 5px #24436a09;
}
.model-trigger b {
  font-size: 1rem;
}
.model-trigger:hover,
.model-trigger[aria-expanded='true'] {
  border-color: var(--button-hover-border);
  color: var(--ink);
}
.chevron {
  color: var(--sub);
  transition: transform 0.16s;
}
.model-trigger[aria-expanded='true'] .chevron {
  transform: rotate(180deg);
}
.model-options {
  position: absolute;
  z-index: 2;
  inset-inline: calc(1px - var(--config-padding));
  bottom: calc(100% + 0.4rem);
  max-height: min(26rem, var(--available));
  overflow-y: auto;
  overscroll-behavior: contain;
  padding: 0.4rem;
  background: var(--surface);
  border-radius: 1rem;
  border: 1px solid var(--overlay-border);
  box-shadow: var(--overlay-shadow);
}
.model-options.below {
  top: calc(100% + 0.4rem);
  bottom: auto;
}
.menu-title {
  padding: 0.4rem 0.7rem 0.55rem;
  font-weight: 600;
  color: var(--sub);
  font-size: 0.86rem;
}
.model-options button {
  width: 100%;
  display: flex;
  align-items: center;
  text-align: left;
  gap: 0.65rem;
  border-radius: 0.6rem;
  padding: 0.78rem 0.7rem;
}
.model-options.dense button {
  padding-block: 0.3rem;
}
.model-options button[aria-selected='true'] {
  color: var(--accent-text);
  background: var(--accent-soft);
}
.model-options button:is(:hover, :focus-visible) {
  background: var(--button-hover);
  color: var(--blue);
  outline-offset: -2px;
}
.option-name {
  display: flex;
  flex: none;
  align-items: center;
  gap: 0.46rem;
  min-width: 12.2rem;
}
.option-name small {
  color: var(--success);
  font-size: 0.72rem;
  font-weight: 600;
  border-radius: 1rem;
  background: var(--success-soft);
  padding: 0.08rem 0.42rem;
}
.model-select code,
.note {
  font-size: 0.8rem;
  color: var(--sub);
  overflow-wrap: anywhere;
}
.model-options code {
  min-width: 10rem;
}
.model-id label {
  flex: none;
  color: var(--sub);
}
.credentials {
  display: grid;
  grid-template-columns: minmax(0, 2fr) minmax(0, 1fr);
  gap: 0.8rem;
}
.effort {
  border-block: 1px solid var(--line);
  padding: 0.84rem 0 0.57rem;
  margin-block: 0.15rem;
}
.effort svg {
  color: var(--accent-text);
}
.track {
  position: relative;
  /* Align the thumb's center with the first and last label columns. */
  margin: 0.76rem calc(50% / var(--tiers) - 13px) 0;
  border-radius: 999px;
  background: var(--track);
  height: 26px;
}
.scale {
  margin-inline: 13px;
  position: relative;
  display: flex;
  align-items: center;
  justify-content: space-between;
  height: 100%;
}
.scale::before,
.scale::after {
  content: '';
  position: absolute;
  border-radius: 999px;
}
.scale::before {
  background: var(--slider-fill);
  left: -13px;
  height: 100%;
  width: calc(var(--progress) + 26px);
}
.scale i {
  background: var(--muted);
  width: 6px;
  height: 6px;
  margin-inline: -3px;
  border-radius: 50%;
  position: relative;
}
.scale i.reached {
  background: #ffffffa1;
}
.scale::after {
  left: var(--progress);
  transform: translateX(-50%);
  width: 21px;
  height: 21px;
  background: var(--on-primary);
  box-shadow: 0 1px 5px #103f824d;
}
.track:has(:focus-visible) {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}
.track input[type='range'] {
  position: absolute;
  inset: 0;
  margin: 0;
  padding: 0;
  border: 0;
  appearance: none;
  height: 100%;
  width: 100%;
  opacity: 0;
  cursor: pointer;
}
.track input::-webkit-slider-thumb {
  appearance: none;
  width: 26px;
  height: 26px;
}
.track input::-moz-range-thumb {
  width: 26px;
  height: 26px;
  border: 0;
}
.ticks {
  display: grid;
  grid-template-columns: repeat(var(--tiers), minmax(0, 1fr));
  justify-items: center;
  margin-top: 0.25rem;
}
.ticks button {
  min-width: 2.6rem;
  white-space: nowrap;
  font-size: 0.84rem;
  padding: 0.22rem 0.5rem;
  color: var(--sub);
  border-radius: 0.5rem;
}
.ticks button:is(:hover, [aria-pressed='true']) {
  color: var(--accent-text);
  font-weight: 650;
  background: var(--accent-soft);
}
.safety,
.modes {
  display: flex;
  gap: 0.5rem;
  align-items: center;
  flex-wrap: wrap;
}
.modes button {
  font-size: 0.8rem;
  border: 1px solid var(--line);
  border-radius: 0.5rem;
  background: var(--surface);
  padding: 0.22rem 0.55rem;
  color: var(--sub);
}
.modes button[aria-pressed='true'] {
  background: var(--success-soft);
  border-color: var(--success-border);
  color: var(--success);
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
  color: var(--sub);
}
.safety svg {
  color: var(--success);
}
.actions {
  flex-wrap: wrap;
  font-size: 0.92rem;
}
.actions span {
  color: var(--success);
  overflow-wrap: anywhere;
}
.actions .failed {
  color: var(--danger);
}
@media (max-width: 780px) {
  .model-options button {
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto;
    gap: 0.15rem;
  }
  .option-name,
  .model-options code,
  .note {
    min-width: 0;
    grid-column: 1;
    flex-wrap: wrap;
  }
  .model-options svg {
    grid-column: 2;
    grid-row: 1;
  }
  .model-trigger code {
    display: none;
  }
  .credentials {
    grid-template-columns: minmax(0, 1fr);
  }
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
    --config-padding: 0.81rem;
    padding: var(--config-padding);
  }
}
</style>
