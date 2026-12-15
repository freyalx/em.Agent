<script setup lang="ts">
import { computed, inject, ref, watch, onMounted, onUnmounted, nextTick } from 'vue';
import {
  Sparkles,
  ChevronsRight,
  Paperclip,
  Send,
  Bot,
  FileText,
  CircleHelp,
  Target,
  ChartColumnIncreasing,
  Layers,
  Check,
  Pencil,
  X,
  ShieldCheck,
  Search,
  SlidersHorizontal,
  FlaskConical,
  FilePlus,
  MessageSquareText,
} from '@lucide/vue';
import { api, all, post, patch, type ChatMessage, type Card } from './api';
import { useApp, useWorkspace } from './store';
import Modal from './Modal.vue';
import DocPreview from './DocPreview.vue';
const props = defineProps<{ step: number }>();
const emit = defineEmits<{ close: []; move: [n: number] }>();
const app = useApp(),
  ws = useWorkspace(),
  flush = inject<() => Promise<void>>('flush')!;
const quick = [
  ['帮我完善业务目标', '补充评估指标建议', '提供常见资料清单', '看看类似企业的做法'],
  ['检查流程合理性', '优化业务规则', '补充缺失的信息', '完善流程说明'],
  ['检查任务分配', '优化人工审核规则', '建议人员配置', '评估风险与收益'],
  ['查看指标含义', '对比业务场景结果', '分析差异原因', '建议新的模拟条件'],
  ['详细解释任务证据', '对比两种改进方向', '生成单因素复验建议', '总结复盘发现'],
];
const introductions = [
  '我会协助你梳理业务、完善信息、生成方案与分析结论。',
  '核对岗位分工、业务规则和流程。你可以告诉我需要修正的地方。',
  '选择一个方案，告诉我希望改善的指标，确认建议后即可更新草稿。',
  '选择对比结果，我可以结合指标和任务记录，帮助你理解差异。',
  '选择需要分析的方案，结合关键任务记录，核对原因并设计下一轮复验。',
];
const icons = [
  [Target, ChartColumnIncreasing, FileText, Layers],
  [Search, SlidersHorizontal, FilePlus, Layers],
  [Layers, ShieldCheck, Target, SlidersHorizontal],
  [ChartColumnIncreasing, Layers, Search, SlidersHorizontal],
  [MessageSquareText, ChartColumnIncreasing, FlaskConical, FileText],
];
const edit = ref<Card>(),
  selected = ref<string[]>([]),
  fileInput = ref<HTMLInputElement>(),
  attach = ref(false),
  value = ref(''),
  chat = ref(''),
  input = ref(''),
  list = ref<ChatMessage[]>([]),
  area = ref<HTMLElement>(),
  pending = ref(false),
  saving = ref(false),
  error = ref(''),
  formError = ref(''),
  preview = ref<{ id: string; loc: string }>();
const draft = computed(() => ws.liveDraft || ws.project!.draft);
const names: Record<string, string> = {
  edit_topic: '完善课题',
  edit_model: '修订业务模型',
  update_plan_title: '修改方案标题',
  update_plan_change_note: '修改方案说明',
  update_plan_config: '更新方案配置',
  patch_plan_config: '调整方案配置',
  retest: '单因素复验',
};
const summary = computed(() => {
  const d = draft.value;
  if (props.step === 1)
    return [
      ['业务目标', d.goals.join('、')],
      ['业务场景', d.scenario],
      ['评估重点', d.evaluation.join('、')],
      ['业务约束', d.constraints.join('、')],
    ];
  if (props.step === 2)
    return [
      [
        '当前模型',
        ws.model
          ? 'V' + ws.model.version + ' · ' + (ws.model.status === 'draft' ? '草稿' : '已确认')
          : '等待创建',
      ],
      ['岗位', ws.model?.content.roles.map((x) => x.name).join('、')],
      ['待确认项', ws.model?.issues.join('、') || '暂无'],
    ];
  if (props.step === 3)
    return [
      ['当前方案', ws.plan?.title],
      ['方案说明', ws.plan?.change_note],
      ['配置状态', ws.plan?.status === 'frozen' ? '已定版' : '草稿'],
    ];
  return [
    ['对比任务', ws.trial?.title],
    ['对比方案', ws.trial?.runs.map((r) => r.plan_title).join('、')],
    ['基线', ws.trial?.runs.find((r) => r.is_baseline)?.plan_title],
    ['所选记录', ws.trial?.runs.find((r) => r.id === ws.runId)?.plan_title],
  ];
});
const hints = computed(() =>
  props.step === 1
    ? [
        ['业务范围和服务对象是否明确？', !!draft.value.question],
        ['是否有可用的现状数据或基线信息？', ws.docs.some((d) => d.status === 'ready')],
        ['是否存在必须遵循的合规或内部规范？', !!draft.value.constraints.length],
      ]
    : [],
);
function bottom() {
  nextTick(() => area.value?.scrollTo({ top: area.value.scrollHeight, behavior: 'smooth' }));
}
let source: EventSource | undefined,
  alive = true;
function connect(id: string) {
  source?.close();
  const item = list.value.find((m) => m.id === id);
  if (!item) return;
  pending.value = true;
  const s = new EventSource('/api/v1/messages/' + id + '/stream');
  source = s;
  s.addEventListener('snapshot', (e) => {
    item.text = JSON.parse(e.data).text;
    bottom();
  });
  s.addEventListener('delta', (e) => {
    item.text += JSON.parse(e.data).text;
    bottom();
  });
  s.addEventListener('citations', (e) => (item.citations = JSON.parse(e.data)));
  s.addEventListener('actions', (e) => (item.actions = JSON.parse(e.data)));
  function done(status: string) {
    s.close();
    item!.status = status;
    pending.value = false;
    bottom();
    const another = list.value.find((m) => m.status === 'generating');
    if (another) connect(another.id);
  }
  s.addEventListener('done', () => done('done'));
  s.addEventListener('error', (e) => {
    if (e instanceof MessageEvent) done('error');
    else if (s.readyState === 2) {
      pending.value = false;
      error.value = '连接断开，请重新加载对话';
    }
  });
}
async function load() {
  error.value = '';
  try {
    const c = await api<{ id: string }>(ws.root + '/assistant/conversation', 'PUT');
    chat.value = 'conversations/' + c.id + '/messages';
    list.value = await all<ChatMessage>(chat.value);
    if (!alive) return;
    const msg = list.value.find((m) => m.status === 'generating');
    if (msg) connect(msg.id);
    if (list.value.length) bottom();
  } catch (e) {
    error.value = (e as Error).message;
  }
}
onMounted(load);
onUnmounted(() => {
  alive = false;
  source?.close();
});
watch(
  () => ws.docs,
  () => {
    selected.value = selected.value.filter((id) => ws.docs.some((d) => d.id === id));
  },
);
async function send(text = input.value) {
  if (!chat.value || pending.value || !text.trim()) return;
  error.value = '';
  pending.value = true;
  attach.value = false;
  try {
    await flush();
    const step = props.step;
    const context =
      step === 2
        ? { model_id: ws.model?.id }
        : step === 3
          ? { plan_id: ws.plan?.id }
          : step >= 4
            ? { experiment_id: ws.trial?.id, run_id: ws.runId || undefined }
            : {};
    const body = {
      text: text.trim(),
      client_id: crypto.randomUUID(),
      step,
      ...context,
      document_ids: selected.value,
    };
    const res = await post<{ reply_id: string }>(chat.value, body);
    input.value = '';
    selected.value = [];
    list.value.push(
      { id: body.client_id, role: 'user', text: body.text, status: 'done', citations: [], actions: [] },
      {
        id: res.reply_id,
        role: 'assistant',
        text: '',
        status: 'generating',
        citations: [],
        actions: [],
      },
    );
    if (alive) {
      connect(res.reply_id);
      bottom();
    }
  } catch (e) {
    pending.value = false;
    error.value = (e as Error).message;
  }
}
async function upload() {
  if (!fileInput.value?.files?.length) return;
  const doc = await ws.upload(fileInput.value.files[0]);
  fileInput.value.value = '';
  if (doc.status === 'ready') selected.value.push(doc.id);
  else app.tell(doc.error || '无法提取文字', true);
}
function pretty(v: unknown) {
  return typeof v === 'string' ? v : JSON.stringify(v, null, 2);
}
const fields: Record<string, string> = {
  question: '问题',
  goals: '目标',
  scenario: '业务场景',
  constraints: '约束',
  evaluation: '评估重点',
  summary: '模型概述',
  roles: '岗位',
  capacities: '容量',
  role_capacities: '岗位容量',
  task_allocations: '任务分工',
  review_rules: '复核规则',
  rules: '业务规则',
  description: '说明',
  human_only: '仅限人工',
  ai_allowed: '允许 AI',
  task_type: '任务',
  handler_type: '处理方式',
  ai_share: 'AI 占比',
  new_value: '调整后',
  old_value: '调整前',
  reason: '理由',
  single_change: '单项变更',
  workflow: '流程',
  steps: '环节',
  unresolved: '待确认',
  assumptions: '假设',
  name: '名称',
  title: '标题',
  evidence: '依据',
};
function display(v: unknown): string {
  if (Array.isArray(v)) return v.map(display).join('、');
  if (v && typeof v === 'object')
    return Object.entries(v)
      .map(([k, value]) => (fields[k] || k) + ' · ' + display(value))
      .join('\n');
  if (typeof v === 'boolean') return v ? '是' : '否';
  return String(v ?? '—');
}
function editing(c: Card) {
  formError.value = '';
  edit.value = c;
  value.value = pretty(c.edited ?? c.proposed);
}
async function saveEdit() {
  const c = edit.value;
  if (!c || saving.value) return;
  saving.value = true;
  formError.value = '';
  try {
    const edited_value = typeof c.proposed === 'string' ? value.value : JSON.parse(value.value);
    Object.assign(c, await patch<Card>('assistant-actions/' + c.id, { edited_value }));
    edit.value = undefined;
  } catch (e) {
    formError.value = e instanceof SyntaxError ? '请保留正确的 JSON 格式' : (e as Error).message;
  } finally {
    saving.value = false;
  }
}
async function apply(c: Card, skip = false) {
  if (saving.value) return;
  saving.value = true;
  try {
    const key = 'assistant-actions/' + c.id;
    if (skip) {
      Object.assign(c, await patch<Card>(key, { skip: true }));
      return;
    }
    await flush();
    const result = await post<{ target: { type: string; id: string } }>(
      key + '/apply',
      c.kind === 'retest' ? { confirm_start: true } : { expected_revision: c.base_revision },
    );
    c.status = 'applied';
    await ws.refresh(result.target);
    const next = ['', 'project', 'model', 'plan', 'experiment'].indexOf(result.target.type);
    if (next > 0 && next !== props.step) emit('move', next);
    app.tell(c.kind === 'retest' ? '已启动复验' : '已采纳，主区域已更新');
  } finally {
    saving.value = false;
  }
}
</script>
<template>
  <aside class="assistant">
    <div class="assistant-head row">
      <Sparkles /><strong>AI 助手</strong
      ><span class="chip">{{ app.provider === 'offline' ? '离线助手' : '工作空间助手' }}</span
      ><button class="icon ml" aria-label="收起 AI 助手" @click="emit('close')">
        <ChevronsRight />
      </button>
    </div>
    <div class="conversation" ref="area">
      <div class="greet">
        <span class="robot"><Bot /></span>
        <div class="bubble">
          你好！{{
            app.provider === 'offline'
              ? '当前为离线模式，可查看资料和表单检查。'
              : '我是你的 AI 工作助手。'
          }}{{ introductions[step - 1] }}
        </div>
      </div>
      <section v-if="!list.length" class="bubble guidance">
        <p v-if="step === 1">
          当前项目为 <b>{{ ws.project?.name }}</b>，以下是根据已填内容整理的课题草稿。
        </p>
        <div class="context-box">
          <h4 class="row">
            <FileText />{{
              ['我的理解（草稿）', '业务模型检查', '当前方案', '对比概况', '本轮复盘'][step - 1]
            }}
          </h4>
          <ul>
            <li v-for="row in summary" :key="row[0]">
              <b>{{ row[0] }}</b> · {{ row[1] || '待补充' }}
            </li>
          </ul>
        </div>
        <div v-if="hints.length" class="hint-box">
          <h4 class="row"><CircleHelp />请核对以下关键信息</h4>
          <div v-for="row in hints" :key="String(row[0])" class="row">
            <span :class="{ checkmark: row[1] }"><Check v-if="row[1]" /></span>{{ row[0] }}
          </div>
        </div>
        <p>
          {{
            step === 1
              ? '你可以直接在左侧补充信息，或在这里告诉我你的想法。'
              : '可以从以下问题开始，也可以在下方输入你想了解的内容。'
          }}
        </p>
      </section>
      <article v-for="m in list" :key="m.id" :class="['message', m.role === 'user' ? 'user' : 'reply']">
        <div class="bubble">
          <div class="pre">
            <template v-for="(piece, i) in m.text.split('**')" :key="i"
              ><b v-if="i % 2">{{ piece }}</b
              ><template v-else>{{ piece }}</template></template
            ><span v-if="m.status === 'generating'" class="thinking">{{
              m.text ? '…' : '正在整理回答…'
            }}</span>
          </div>
          <details v-if="m.citations.length">
            <summary>参考资料与记录 · {{ m.citations.length }}</summary>
            <div v-for="(ref, i) in m.citations" :key="i" class="citation">
              <button
                v-if="ref.document_id"
                @click="preview = { id: ref.document_id, loc: ref.locator }"
              >
                {{ ref.name || '原文' }} · {{ ref.locator }}　{{ ref.quote?.slice(0, 65) }}</button
              ><span v-else
                >{{ ref.title || ref.stage || (ref.model_id ? '模型 V' + ref.version : '任务记录') }}
                {{ ref.task_id }}</span
              >
            </div>
          </details>
        </div>
        <div v-for="c in m.actions" :key="c.id" class="proposal">
          <h4 class="row"><Sparkles />{{ names[c.kind] }}</h4>
          <p>{{ c.reason }}</p>
          <details v-if="c.old_value != null">
            <summary>查看原值</summary>
            <div class="pre">{{ display(c.old_value) }}</div>
          </details>
          <div class="pre proposed">{{ display(c.edited ?? c.proposed) }}</div>
          <div class="row wrap" v-if="c.status === 'pending'">
            <button @click="apply(c, true)" :disabled="saving">略过</button
            ><button class="btn ml" @click="editing(c)"><Pencil />编辑</button
            ><button class="primary" :disabled="saving" @click="apply(c)">
              <Check />{{ c.kind === 'retest' ? '确认启动复验' : '采纳' }}
            </button>
          </div>
          <b v-else>{{ c.status === 'applied' ? '已采纳' : '已略过' }}</b>
        </div>
      </article>
      <details class="context-box" v-if="list.length">
        <summary>
          当前页面 · {{ ['课题信息', '业务模型', '方案配置', '指标对比', '任务证据'][step - 1] }}
        </summary>
        <ul>
          <li v-for="row in summary" :key="row[0]">{{ row[0] }} · {{ row[1] || '待补充' }}</li>
        </ul>
      </details>
      <div class="quick grid">
        <button
          v-for="(t, i) in quick[step - 1]"
          :key="t"
          class="btn"
          :disabled="pending"
          @click="send(t)"
        >
          <component :is="icons[step - 1][i]" />{{ t }}
        </button>
      </div>
    </div>
    <div class="composer">
      <p class="error" v-if="error">{{ error }}<button @click="load">重新加载</button></p>
      <div v-if="attach" class="attachments">
        <label v-for="doc in ws.docs.filter((d) => d.status === 'ready')" :key="doc.id"
          ><input type="checkbox" v-model="selected" :value="doc.id" />{{ doc.name }} V{{
            doc.version
          }}</label
        ><button class="btn" @click="fileInput?.click()"><FilePlus />上传并附加</button
        ><input hidden ref="fileInput" type="file" @change="upload" />
      </div>
      <button v-if="selected.length" class="chip" @click="selected = []">
        已附加 {{ selected.length }} 份资料 <X />
      </button>
      <div class="row">
        <textarea
          v-model="input"
          rows="1"
          maxlength="12000"
          @keydown.enter.exact.prevent="!$event.isComposing && send()"
          aria-label="向 AI 助手提问"
          placeholder="请输入你的问题或补充信息…"
        ></textarea>
        <button class="icon" @click="attach = !attach" title="附加资料"><Paperclip /></button
        ><button class="primary" aria-label="发送" :disabled="pending || !input.trim()" @click="send()">
          <Send />
        </button>
      </div>
    </div>
    <Modal v-if="edit" title="编辑建议" @close="edit = undefined">
      <textarea v-model="value" :rows="typeof edit.proposed === 'string' ? 3 : 12"></textarea>
      <p v-if="formError" class="error">{{ formError }}</p>
      <button class="primary" @click="saveEdit" :disabled="saving">保存建议</button></Modal
    >
    <DocPreview v-if="preview" :id="preview.id" :locator="preview.loc" @close="preview = undefined" />
  </aside>
</template>
