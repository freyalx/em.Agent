<script setup lang="ts">
import { ref, watch, computed, onUnmounted } from 'vue';
import {
  FileText,
  Target,
  Layers,
  Paperclip,
  ChartColumnIncreasing,
  CloudUpload,
  Headset,
  Eye,
  Download,
  Trash2,
  Info,
} from '@lucide/vue';
import { clone, api, type Doc } from './api';
import { useApp, useWorkspace } from './store';
import DocPreview from './DocPreview.vue';
import Modal from './Modal.vue';
const app = useApp(),
  ws = useWorkspace();
const draft = ref(clone(ws.project!.draft)),
  goals = ['提升客户问题响应效率', '降低人工坐席工作负荷', '提升客户满意度', '优化服务运营成本'],
  metrics = ['服务效果', '落地可行性', '投入与成本', '风险与合规'];
const details = [
  '问题解决率、响应时效',
  '数据与系统条件、实施难度',
  '人力、系统改造、运营成本',
  '数据安全、内容合规',
];
const scenarios: Record<string, string> = {
  客户服务:
    '基于企业知识与业务流程，提供智能问答、工单辅助处理、坐席智能助手等能力，支持售前咨询、问题解答、工单分流与处理建议。',
  财务审核: '提取票据要素，核对费用标准和审批权限，定位需要人工复核的异常项。',
  人力资源: '整理岗位要求和入职流程，辅助员工查询制度与提交申请。',
  供应链管理: '核对订单、库存和交付记录，跟进异常订单与补货需求。',
  营销与销售: '汇总客户需求，辅助线索分类、商机分析和销售跟进。',
};
type List = 'goals' | 'evaluation';
const lists: { field: List; title: string; options: string[]; sub: string }[] = [
  {
    field: 'goals',
    title: '业务目标',
    options: goals,
    sub: '期望通过 AI 应用达成的业务结果（可多选）',
  },
  { field: 'evaluation', title: '评估重点', options: metrics, sub: '选择希望重点关注的维度（可多选）' },
];
const extra = ref({ goals: false, evaluation: false });
const custom = ref(!Object.keys(scenarios).includes(draft.value.scenario) && !!draft.value.scenario);
const preview = ref<Doc>(),
  clear = ref(false),
  drag = ref(false),
  input = ref<HTMLInputElement>(),
  error = ref('');
let timer: number,
  writing: Promise<void> | undefined,
  previous = JSON.stringify(draft.value);
const dirty = computed(() => JSON.stringify(draft.value) !== JSON.stringify(ws.project?.draft));
function other(key: List, options: string[]) {
  return draft.value[key].filter((v) => !options.includes(v)).join('、');
}
function setOther(key: List, options: string[], value: string) {
  draft.value[key] = [
    ...draft.value[key].filter((v) => options.includes(v)),
    ...value.split('、').filter((v) => v.trim()),
  ];
}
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
      previous = JSON.stringify(next);
      custom.value = !!next.scenario && !Object.keys(scenarios).includes(next.scenario);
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
  extra.value = { goals: false, evaluation: false };
  clear.value = false;
  custom.value = false;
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
function sceneChange(e: Event) {
  const value = (e.target as HTMLSelectElement).value;
  custom.value = value === '其他';
  draft.value.scenario = custom.value ? '' : value;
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
  <div class="topic grid">
    <section class="panel question">
      <div class="section-title">
        <FileText />
        <div>
          <h3>问题描述 <em>*</em></h3>
          <small>请简要描述当前的业务问题、挑战或待改进的痛点（建议 50–300 字）</small>
        </div>
      </div>
      <div class="counted">
        <textarea
          v-model="draft.question"
          aria-label="问题描述"
          maxlength="300"
          placeholder="描述业务现状、主要痛点，以及希望 AI 帮你解决的问题…"
        ></textarea
        ><small>{{ draft.question.length }} / 300</small>
      </div>
      <div v-if="error" class="error">{{ error }}，请保留输入并重新核对。</div>
    </section>
    <section v-for="entry in lists" :key="entry.field" :class="['panel', entry.field]">
      <div class="section-title">
        <component :is="entry.field === 'goals' ? Target : ChartColumnIncreasing" />
        <div>
          <h3>{{ entry.title }} <em>*</em> <Info v-if="entry.field === 'goals'" class="tiny" /></h3>
          <small>{{ entry.sub }}</small>
        </div>
      </div>
      <div class="checks">
        <label
          v-for="(choice, i) in entry.options"
          :key="choice"
          :class="{ checked: draft[entry.field].includes(choice) }"
          ><input type="checkbox" :value="choice" v-model="draft[entry.field]" /><span
            >{{ choice
            }}<template v-if="entry.field === 'evaluation'">（如：{{ details[i] }}）</template></span
          ></label
        >
        <div class="row custom-check">
          <label
            ><input
              type="checkbox"
              :checked="extra[entry.field] || !!other(entry.field, entry.options)"
              @change="
                extra[entry.field] = ($event.target as HTMLInputElement).checked;
                if (!extra[entry.field]) setOther(entry.field, entry.options, '');
              "
            />其他（可自定义）</label
          >
          <input
            placeholder="请输入具体内容"
            :value="other(entry.field, entry.options)"
            @focus="extra[entry.field] = true"
            @input="setOther(entry.field, entry.options, ($event.target as HTMLInputElement).value)"
          />
        </div>
      </div>
    </section>
    <section class="panel scene">
      <div class="section-title">
        <Layers />
        <div>
          <h3>业务场景 <em>*</em></h3>
          <small>选择本次重点探索的 AI 应用场景</small>
        </div>
      </div>
      <div class="scene-input">
        <Headset /><select
          :value="custom ? '其他' : draft.scenario"
          @change="sceneChange"
          aria-label="业务场景"
        >
          <option value="" disabled>选择业务场景</option>
          <option v-for="(_, k) in scenarios" :key="k">{{ k }}</option>
          <option>其他</option>
        </select>
      </div>
      <input v-if="custom" v-model="draft.scenario" placeholder="输入业务场景" />
      <div v-else class="hint">
        <b>场景示例 · {{ draft.scenario || '客户服务' }}</b>
        <p>{{ scenarios[draft.scenario || '客户服务'] }}</p>
      </div>
      <details>
        <summary>
          业务约束{{ draft.constraints.length ? '（' + draft.constraints.length + '）' : '（选填）' }}
        </summary>
        <textarea
          placeholder="如审批权限、合规条件，每行一条"
          :value="draft.constraints.join('\n')"
          @change="
            draft.constraints = ($event.target as HTMLTextAreaElement).value
              .split('\n')
              .map((s) => s.trim())
              .filter(Boolean)
          "
        ></textarea>
      </details>
    </section>
    <section class="panel docs">
      <div class="section-title">
        <Paperclip />
        <div>
          <h3>相关材料</h3>
          <small>上传与业务相关的材料（可选），帮助 AI 更准确理解业务背景</small>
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
  </div>
  <DocPreview v-if="preview" :id="preview.id" :name="preview.name" @close="preview = undefined" />
  <Modal v-if="clear" title="清空课题填写内容？" @close="clear = false"
    ><p>已上传的材料和历史版本会保留。</p>
    <button class="primary" @click="resetForm">确认清空</button></Modal
  >
</template>
