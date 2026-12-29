<script setup lang="ts">
import { ref, watch, computed, onUnmounted } from 'vue';
import {
  FileText,
  Target,
  Layers,
  Paperclip,
  ChartColumnIncreasing,
  CloudUpload,
  Sparkles,
  Eye,
  Download,
  Trash2,
} from '@lucide/vue';
import { clone, api, type Doc } from '../../api';
import { useApp, useWorkspace } from '../../store';
import DocPreview from '../../components/DocPreview.vue';
import Modal from '../../components/Modal.vue';
const app = useApp(),
  ws = useWorkspace();
const draft = ref(clone(ws.project!.draft));
const emit = defineEmits<{ organize: [ids: string[]] }>();
const selected = ref<string[]>([]);
const choosing = ref(false);
const ready = computed(() => ws.docs.filter((d) => d.status === 'ready'));
function ask() {
  if (!draft.value.question.trim()) {
    app.tell('先写下想解决的问题', true);
    return;
  }
  selected.value = ready.value.slice(0, 12).map((d) => d.id);
  if (ready.value.length && app.provider !== 'offline') choosing.value = true;
  else emit('organize', []);
}
const fields = [
  { field: 'goals', name: '业务目标', icon: Target },
  { field: 'evaluation', name: '评估重点', icon: ChartColumnIncreasing },
  { field: 'constraints', name: '业务约束', icon: Layers },
] as const;
type ScopeField = (typeof fields)[number]['field'];
const textFields = ref({ goals: '', evaluation: '', constraints: '' });
function syncText() {
  for (const { field } of fields) textFields.value[field] = draft.value[field].join('\n');
}
syncText();
function updateField(key: ScopeField, e: Event) {
  const value = (e.target as HTMLTextAreaElement).value;
  textFields.value[key] = value;
  draft.value[key] = value
    .split('\n')
    .map((s) => s.trim())
    .filter(Boolean);
}
const preview = ref<Doc>(),
  clear = ref(false),
  drag = ref(false),
  input = ref<HTMLInputElement>(),
  error = ref('');
let timer: number,
  writing: Promise<void> | undefined,
  previous = JSON.stringify(draft.value);
const dirty = computed(() => JSON.stringify(draft.value) !== JSON.stringify(ws.project?.draft));
watch(
  draft,
  () => {
    clearTimeout(timer);
    ws.liveDraft = draft.value;
    ws.saving = dirty.value;
    if (dirty.value) timer = window.setTimeout(() => flush().catch(app.fail), 650);
  },
  { deep: true, immediate: true },
);
watch(
  () => ws.project?.draft,
  (next) => {
    if (next && !writing) {
      draft.value = clone(next);
      syncText();
      previous = JSON.stringify(next);
    }
  },
);
async function flush() {
  clearTimeout(timer);
  if (writing) await writing;
  if (JSON.stringify(draft.value) === previous) {
    ws.saving = false;
    return;
  }
  const data = clone(draft.value);
  ws.saving = true;
  ws.saveError = false;
  error.value = '';
  writing = ws.changeProject({ draft: data });
  try {
    await writing;
    previous = JSON.stringify(data);
  } catch (e) {
    ws.saveError = true;
    error.value = (e as Error).message;
    throw e;
  } finally {
    writing = undefined;
    ws.saving = false;
  }
  if (previous !== JSON.stringify(draft.value)) await flush();
}
async function resetForm() {
  await flush();
  await ws.changeProject({ clear_draft: true });

  clear.value = false;
}
function next() {
  if (
    !draft.value.question.trim() ||
    !draft.value.goals.length ||
    !draft.value.scenario.trim() ||
    !draft.value.evaluation.length
  ) {
    app.tell('请补齐问题描述、业务目标、业务场景和评估重点', true);
    return Promise.resolve(false);
  }
  return Promise.resolve(true);
}
async function files(items: FileList | null) {
  drag.value = false;
  if (!items || ws.busy) return;
  ws.busy = true;
  try {
    for (const file of Array.from(items)) {
      if (file.size > 50 * 1024 * 1024) throw Error('单个文件不能超过 50 MB');
      const d = await ws.upload(file);
      if (d.error) app.tell(d.error, true);
    }
  } finally {
    ws.busy = false;
    if (input.value) input.value.value = '';
  }
}
async function remove(doc: Doc) {
  await api('documents/' + doc.id, 'DELETE');
  ws.docs = ws.docs.filter((d) => d.id !== doc.id);
}
onUnmounted(() => {
  clearTimeout(timer);
  ws.liveDraft = undefined;
  ws.saving = false;
  ws.saveError = false;
});
defineExpose({ flush, reset: () => (clear.value = true), next });
</script>

<template>
  <div class="topic-work stack">
    <section class="panel question">
      <div class="row wrap">
        <h3 class="row"><FileText />业务问题</h3>
        <small class="ml">{{ draft.question.length }} / 300</small>
      </div>
      <textarea
        v-model="draft.question"
        aria-label="问题描述"
        placeholder="你要决定哪些工作交给 AI？目前最担心什么？"
        maxlength="300"
        rows="2"
      />
    </section>
    <section class="panel docs">
      <div class="section-title">
        <Paperclip />
        <div>
          <h3>相关材料</h3>
          <small>可上传制度、流程说明或业务记录</small>
        </div>
      </div>
      <input
        hidden
        type="file"
        multiple
        ref="input"
        accept=".pdf,.pptx,.docx,.xlsx,.csv,.jpg,.jpeg,.png,.txt,.md"
        @change="files(input!.files)"
      />
      <button
        class="upload"
        :class="{ drag }"
        @click="input?.click()"
        @dragover.prevent="drag = true"
        @dragleave="drag = false"
        @drop.prevent="files($event.dataTransfer?.files || null)"
      >
        <CloudUpload />
        <div>
          <b>{{ ws.busy ? '正在解析资料…' : '点击上传文件，或拖拽文件至此' }}</b><small
            >支持 PDF、PPTX、Word、Excel、图片等，单个文件 ≤ 50 MB</small
          >
        </div>
      </button>
      <div class="row doc" v-for="doc in ws.docs" :key="doc.id">
        <span class="file-icon" :data-ext="doc.name.split('.').pop()?.toLowerCase()">{{
          doc.name.split('.').pop()?.slice(0, 3).toUpperCase()
        }}</span>
        <button class="truncate" :title="doc.error || doc.name" @click="preview = doc">
          {{ doc.name }} {{ doc.version > 1 ? 'V' + doc.version : '' }}</button
        ><small class="ml">{{
          doc.status !== 'ready'
            ? doc.status === 'needs_text'
              ? '需补文字'
              : '解析失败'
            : doc.size > 1048576
              ? (doc.size / 1048576).toFixed(1) + ' MB'
              : Math.ceil(doc.size / 1024) + ' KB'
        }}</small>
        <button title="查看原文" @click="preview = doc"><Eye /></button
        ><a :href="'/api/v1/documents/' + doc.id + '/content'" title="下载原件"><Download /></a
        ><button title="移出列表" @click="remove(doc)"><Trash2 /></button>
      </div>
    </section>
    <section class="panel priority">
      <div class="row wrap">
        <h3 class="row"><Sparkles />确定评估范围</h3>
        <small>{{
          app.provider === 'offline'
            ? '离线提取，场景和约束请自行核实'
            : '可直接填写，或让助手根据问题和资料提出建议'
        }}</small>
        <button class="btn ml" :disabled="!draft.question.trim() || ws.busy" @click="ask">
          <Sparkles />{{ app.provider === 'offline' ? '根据问题整理' : 'AI 整理课题' }}
        </button>
      </div>
      <label class="scene-field"
        >业务场景<input aria-label="业务场景" v-model="draft.scenario"
      /></label>
      <div class="grid topic-fields">
        <label v-for="f in fields" :key="f.field"
          ><span class="row"
            ><component :is="f.icon" />{{ f.name
            }}<small v-if="f.field === 'constraints'">选填</small></span
          >
          <textarea
            :aria-label="f.name"
            rows="4"
            :value="textFields[f.field]"
            @input="updateField(f.field, $event)"
          />
        </label>
      </div>
      <small>每行一项。评估重点会随本次输入保存，用来确定对比时优先查看的指标。</small>
    </section>
  </div>
  <Modal title="选择整理课题的依据" v-if="choosing" @close="choosing = false">
    <p>助手将参考当前业务问题和勾选的资料。采纳后才会更新左侧表单。</p>
    <label v-for="d in ready" :key="d.id" class="row"
      ><input v-model="selected" type="checkbox" :value="d.id" />{{ d.name }}</label
    >
    <button
      class="primary"
      :disabled="selected.length > 12"
      @click="
        choosing = false;
        emit('organize', selected);
      "
    >
      生成建议
    </button>
  </Modal>
  <DocPreview v-if="preview" :id="preview.id" :name="preview.name" @close="preview = undefined" />
  <Modal v-if="clear" title="清空课题填写内容？" @close="clear = false"
    ><p>已上传的材料和历史版本会保留。</p>
    <button class="primary" @click="resetForm">确认清空</button></Modal
  >
</template>
<style scoped>
.topic-work .panel {
  padding: 0.9rem 1.05rem;
  margin: 0;
}
.topic-work .section-title {
  margin-bottom: 0.5rem;
}
.topic-work .upload {
  min-height: 3.7rem;
  padding: 0.5rem;
}
.topic-work textarea {
  margin-top: 0.42rem;
  min-height: 3rem;
  line-height: 1.55;
}
.scene-field {
  display: flex;
  align-items: center;
  gap: 1rem;
  margin: 0.65rem 0;
  white-space: nowrap;
}
.scene-field input {
  margin: 0;
  flex: 1;
}
.topic-fields {
  grid-template-columns: repeat(auto-fit, minmax(min(13rem, 100%), 1fr));
  gap: 0.75rem;
  margin-bottom: 0.54rem;
}
.topic-fields svg {
  color: var(--accent-text);
}
</style>
