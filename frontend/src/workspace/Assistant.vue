<script setup lang="ts">
import ModelBrandIcon from '../components/ModelBrandIcon.vue';
import AssistantReply from '../components/AssistantReply.vue';
import SwarmReviewDialog from '../components/SwarmReviewDialog.vue';
import CapacityBadge from '../components/CapacityBadge.vue';
import { loadInsights, type Insights } from '../domain/insights';
import { computed, inject, ref, watch, onMounted, onUnmounted, nextTick } from 'vue';
import {
  Sparkles,
  ChevronsRight,
  Paperclip,
  Send,
  Bot,
  ChevronDown,
  ChevronUp,
  ArrowDown,
  FilePlus,
  Check,
  Pencil,
  X,
  LoaderCircle,
  FileText,
  ScanText,
} from '@lucide/vue';
import {
  api,
  effortLabel,
  all,
  post,
  patch,
  steps,
  type Inputs,
  type ChatMessage,
  type Card,
  type Plan,
} from '../api';
import { useApp, useWorkspace } from '../store';
import Modal from '../components/Modal.vue';
const props = defineProps<{ step: number; primaryAction: string }>();
const emit = defineEmits<{ close: []; move: [n: number] }>();
const app = useApp(),
  ws = useWorkspace(),
  flush = inject<() => Promise<void>>('flush')!;
const prepareChat = inject<() => Promise<boolean>>('prepareChat')!;
const effort = computed(() =>
  effortLabel(
    app.activeModel?.reasoning_effort,
    app.provider,
    app.activeModel?.family,
    app.activeModel?.presets,
  ),
);
const entry = ref<HTMLTextAreaElement>();
function focus() {
  entry.value?.focus();
}
const previewText = '五角色评审';
const confirmText = '确认五角色评审';
const baseQuick = [
  ['帮我完善业务目标', '补充评估指标建议', '提供常见资料清单', '检查业务范围'],
  ['检查流程合理性', '优化业务规则', '补充缺失的信息', '完善流程说明'],
  ['检查任务分配', '优化人工审核规则', '建议人员配置', '评估风险与收益'],
  ['查看指标含义', '对比业务场景结果', '分析差异原因', '建议新的模拟条件'],
  ['核对任务证据', '对比改进方向', '建议单因素复验', '总结复盘发现'],
];
const introductions = [
  '你希望 AI 帮团队解决什么问题？',
  '可以问我某条规则来自哪份资料。',
  '告诉我想怎么分工，我会给出可以核对的修改建议。',
  '选好对比结果后，可以问我各项指标有什么变化。',
  '我可以帮你找出值得复验的问题。',
];
const edit = ref<Card>(),
  selected = computed({
    get: () => ws.attachedIds,
    set: (ids: string[]) => {
      ws.attachedIds = ids;
    },
  }),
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
  contextOpen = ref(false),
  quickOpen = ref(true),
  expanded = ref(new Set<string>()),
  readingHistory = ref(false);
function toggleCard(id: string) {
  if (expanded.value.has(id)) expanded.value.delete(id);
  else expanded.value.add(id);
}
function scrollPosition() {
  const el = area.value;
  if (el) readingHistory.value = el.scrollHeight - el.scrollTop - el.clientHeight > 32;
}
function resizeEntry() {
  const el = entry.value;
  if (!el) return;
  el.style.height = 'auto';
  el.style.height = el.scrollHeight + 'px';
}
watch(input, resizeEntry, { flush: 'post' });
function submit(event: KeyboardEvent) {
  if (event.isComposing) return;
  event.preventDefault();
  void send();
}
function slide(event: WheelEvent) {
  const row = event.currentTarget as HTMLElement;
  if (!event.deltaX && row.scrollWidth > row.clientWidth) {
    event.preventDefault();
    row.scrollLeft += event.deltaY;
  }
}
const bank = ref<Insights['evidence_bank']>();
function matches(m: ChatMessage) {
  const c = m.context;
  return (
    props.step >= 4 &&
    !(props.step === 4 && ws.compareSetup.setupMode) &&
    !!ws.trial &&
    c?.experiment_id === ws.trial.id &&
    (!c.comparison?.time_bucket || c.comparison.time_bucket === 'ALL') &&
    (c.comparison?.business_category || 'ALL') === (ws.comparisonCategory || 'ALL')
  );
}
const evidenceTrial = computed(() =>
  ws.trial?.status === 'completed' &&
  list.value.some((m) => m.role === 'assistant' && matches(m) && /E\d+/.test(m.text))
    ? ws.trial
    : undefined,
);
watch([evidenceTrial, () => ws.comparisonCategory], async ([trial, category], _, cleanup) => {
  bank.value = undefined;
  if (!trial) return;
  let live = true;
  cleanup(() => (live = false));
  try {
    const insights = await loadInsights(trial, category);
    if (live) bank.value = insights.evidence_bank;
  } catch {
    /* Preserve the reply and leave unavailable evidence non-interactive. */
  }
});
watch(
  [list, pending],
  () => {
    if (alive) {
      ws.conversation = list.value;
      ws.answering = pending.value;
    }
  },
  { deep: true },
);
const draft = computed(() => ws.liveDraft || ws.project!.draft);
const names: Record<string, string> = {
  create_plan_bundle: '候选方案',
  edit_topic: '完善课题',
  prepare_inputs: '运行条件',
  edit_model: '修订业务模型',
  update_plan_title: '修改方案标题',
  update_plan_change_note: '修改方案说明',
  update_plan_config: '更新方案配置',
  patch_plan_config: '调整方案配置',
  retest: '单因素复验',
};
const targetRun = computed(() => ws.trial?.runs.find((r) => r.id === ws.runId));
const canReview = computed(
  () =>
    (props.step === 5 || (props.step === 4 && !ws.compareSetup.setupMode)) &&
    ws.trial?.status === 'completed',
);
const filtered = computed(() =>
  [ws.comparisonCategory, ws.evidenceFilter.business_category, ws.evidenceFilter.time_bucket].some(
    (v) => v && v !== 'ALL',
  ),
);
const reviewDialog = ref(false);
watch([() => props.step, () => ws.trial?.id, canReview], () => (reviewDialog.value = false));
const followup = computed(() => {
  const d = draft.value;
  if (props.step === 1) {
    if (!d.question.trim()) return '你们现在怎样开展工作？希望引入 AI 后有什么变化？';
    if (!d.scenario.trim()) return '这项工作由哪个团队负责，通常从哪一步开始？';
    if (!d.goals.length) return '这次最希望改善什么结果？';
    if (!d.evaluation.length) return '你会用什么数据判断改善是否有效？';
    if (!d.constraints.length) return '哪些任务必须保留人工处理或复核？';
  }
  if (props.step === 2) {
    if (!ws.model) return '准备按哪份资料提取岗位和流程？';
    if (ws.model.issues.length) return '请先核实这一项。' + ws.model.issues[0];
  }
  if (props.step === 3) {
    if (!ws.plan) return '准备从现行分工开始，还是复制已有方案？';
    const task = ws.plan.config.task_allocations.find((t) => t.ai_share > 0 && !t.role_id);
    if (task) return '「' + task.task_type + '」出现异常时，由谁接手？';
  }
  if (props.step === 4 && ws.compareSetup.setupMode)
    return '可以直接描述业务量和处理时间，或附上已有资料。';
  if (props.step >= 4 && !ws.trial) return '要先对比哪一组已定版方案？';
  if (props.step >= 4 && targetRun.value?.status === 'failed')
    return '当前方案运行失败。可以先排查原因，已有结果会保留。';
  return '';
});
const quick = computed(() => {
  const options = [...baseQuick[props.step - 1]];
  if (props.step === 1 && draft.value.question.trim()) {
    options[0] = '根据当前问题整理课题';
    options[1] = draft.value.evaluation.length ? '哪些指标能直接算？' : '应该用什么衡量效果？';
    options[2] = '还缺什么业务数据？';
  }
  if (props.step === 2 && ws.model) {
    options[0] = ws.model.issues.length ? '先解决哪项缺口？' : '追溯关键规则原文';
    if (ws.model.content.rules.some((r) => r.human_only || !r.ai_allowed))
      options[1] = '哪些任务必须人工处理？';
  }
  if (props.step === 3 && ws.plan) {
    options[0] = '检查当前方案的人工限制';
    options[1] = '复核安排有没有遗漏？';
  }
  if (props.step === 4) {
    if (ws.compareSetup.setupMode)
      return [
        '还缺什么输入？',
        '哪些方案适合做基线？',
        '怎样估算人工时长？',
        '需要哪些业务量数据？',
      ];
    options[0] = ws.comparisonCategory ? '比较这类任务的办结时间' : '哪些指标改善了？';
    options[1] = ws.comparisonCategory ? '这类任务的操作量如何？' : '整班预算和运营成本差多少？';
    options[2] = '哪里等待最久？';
  }
  if (props.step === 5 && ws.evidenceFilter.task_id) options[0] = '解释这张单';
  if (canReview.value) options.splice(1, 0, previewText);
  return options;
});
const selection = computed(() => {
  const s = ws.compareSetup;
  if (props.step === 4 && s.setupMode)
    return ws.choices
      .filter((p) => s.selectedPlans.includes(p.id))
      .map((p) => ({
        title: p.title,
        label: ws.choiceTitle(p),
        baseline: p.id === s.baselineId,
      }));
  if (props.step === 3 && ws.plan)
    return [{ title: ws.plan.title, label: ws.choiceTitle(ws.plan), baseline: false }];
  if (props.step < 4) return [];
  return (
    ws.trial?.runs.map((r) => ({
      title: r.plan_title,
      label: ws.runTitle(r.id, r.plan_title),
      baseline: r.is_baseline,
    })) || []
  );
});
const contextLabel = computed(() => {
  const step = props.step;
  const extra =
    step >= 4
      ? [
          selection.value.length + ' 套方案',
          step === 4 && ws.compareSetup.setupMode
            ? '准备对比'
            : ws.comparisonCategory || '全部任务',
        ]
      : step === 3
        ? [selection.value[0]?.label]
        : step === 2
          ? [ws.model ? '模型 V' + ws.model.version : '等待建模']
          : [draft.value.scenario || '课题草稿'];
  return ['①②③④⑤'[step - 1] + ' ' + steps[step - 1], ...extra].filter(Boolean).join(' · ');
});
watch(
  () => props.step,
  () => (contextOpen.value = false),
);
const contextRows = computed(() => {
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
      ['待确认项', ws.model?.issues.join('、')],
    ];
  if (props.step === 3)
    return [
      ['当前方案', selection.value[0]?.label],
      ['方案说明', ws.plan?.change_note],
      ['配置状态', ws.plan && (ws.plan.status === 'frozen' ? '已定版' : '草稿')],
    ];
  if (props.step === 4 && ws.compareSetup.setupMode)
    return [
      ['当前操作', '准备新对比'],
      ['参选方案', selection.value.map((p) => p.label).join('、')],
      ['参照', selection.value.find((p) => p.baseline)?.label],
    ];
  return [
    ['对比任务', ws.trial?.title],
    ['统计范围', ws.comparisonCategory || '全部任务'],
    [
      '任务记录',
      props.step === 5 && ws.evidenceFilter.page
        ? '第 ' + ws.evidenceFilter.page + ' 页'
        : undefined,
    ],
    ['对比方案', selection.value.map((p) => p.label).join('、')],
    ['基线', selection.value.find((p) => p.baseline)?.label],
    ['所选记录', targetRun.value && ws.runTitle(targetRun.value.id, targetRun.value.plan_title)],
  ];
});
const summary = computed(() => contextRows.value.filter(([, value]) => !!value));
function bottom(force = false) {
  if (force) readingHistory.value = false;
  nextTick(() => {
    if (area.value && !readingHistory.value) area.value.scrollTop = area.value.scrollHeight;
  });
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
  s.addEventListener('workflow', (e) => {
    item.context = { ...item.context, workflow: JSON.parse(e.data) };
    bottom();
  });
  s.addEventListener('citations', (e) => (item.citations = JSON.parse(e.data)));
  s.addEventListener('actions', (e) => (item.actions = JSON.parse(e.data)));
  async function done(status: string) {
    s.close();
    item!.status = status;
    // SSE carries the trace, but the handoffs and ledger live in saved message context.
    const expertReview = status === 'done' && item!.context?.workflow?.name === 'expert_review';
    if (expertReview) {
      try {
        const page = list.value.indexOf(item!) + 1;
        const { items } = await api<{ items: ChatMessage[] }>(
          chat.value + '?page_size=1&page=' + page,
        );
        const saved =
          items[0]?.id === id
            ? items[0]
            : (await all<ChatMessage>(chat.value)).find((m) => m.id === id);
        if (!saved) throw Error();
        item!.context = saved.context;
      } catch {
        error.value = '未能读取评审交接记录，请重新加载对话';
      }
      if (!alive || source !== s) return;
    }
    pending.value = false;
    bottom(expertReview);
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
function uiState(step: number) {
  const s = ws.compareSetup;
  const preparing = step === 4 && s.setupMode;
  const titles = selection.value.map((p) => p.title);
  const actions = [ws.guided ? '详细设置' : '返回简明视图'];
  if (step !== 4 || (!s.importing && !['queued', 'running'].includes(ws.compareStatus)))
    actions.push(props.primaryAction);
  if (step === 4) {
    if (!preparing) actions.push('新建对比');
    if (preparing && ws.trial) actions.push(ws.guided ? '返回已有结果' : '返回结果');
    if (preparing && ws.choices.length >= 2) {
      if (ws.guided)
        actions.push(
          s.inputsConfirmed ? '重新整理条件' : 'AI 整理运行条件',
          '补充业务数据',
          '选择方案与参照',
        );
      else actions.push('业务量表格式与更多设置');
      if (ws.csvFiles.length && !s.importing)
        actions.push(ws.guided ? '重新读取业务量表' : '从资料填入');
      if (ws.compareStatus === 'ready') {
        if (!s.inputsConfirmed) actions.push('仅保存条件');
        actions.push(ws.guided ? '确认条件并启动仿真' : '开始对比');
      }
    }
  }
  return {
    stage_name: steps[step - 1],
    view_mode: ws.guided ? 'guided' : 'detailed',
    selected_plan_titles: titles,
    baseline_title: selection.value.find((p) => p.baseline)?.title || null,
    plan_display_names: Object.fromEntries(selection.value.map((p) => [p.title, p.label])),
    inputs_confirmed: preparing ? s.inputsConfirmed : !!ws.trial,
    csv_detected: ws.csvFiles.length > 0,
    simulation_status: preparing ? ws.compareStatus : ws.trial?.status || 'not_started',
    available_actions: actions,
    footer_button: { label: props.primaryAction, disabled: !actions.includes(props.primaryAction) },
    ...(preparing
      ? {
          seed: s.seed,
          csv_source: s.csvSource,
          hours: s.hours,
          loads: s.loads.map(({ enabled, ...row }) => ({ ...row, ai_allowed: enabled })),
        }
      : {}),
  };
}
async function organize(ids: string[]) {
  if (pending.value || !chat.value) {
    app.tell('助手正在准备或回答，请稍后再试', true);
    return;
  }
  return send(
    '请根据当前问题和所选资料整理课题，提出业务场景、目标、评估重点和约束，生成一张可编辑的建议卡。',
    ids,
  );
}
function generateBundle(modelId: string) {
  return send(
    '请生成三套候选方案，分别为人工参照、AI 全量和部分预审。岗位人数不变，仅调整允许 AI 的任务，附上设计理由、收益和风险。',
    selected.value,
    modelId,
  );
}
let previewRequested = false;
function openReview(preview = false) {
  if (!canReview.value) {
    app.tell('请先在模拟对比或追因复盘中选择已完成的实验');
    return;
  }
  previewRequested = preview;
  reviewDialog.value = true;
  if (preview && !filtered.value) void sendReview(false);
}
function clearReviewFilters() {
  ws.comparisonCategory = '';
  delete ws.evidenceFilter.business_category;
  delete ws.evidenceFilter.time_bucket;
  if (previewRequested) void sendReview(false);
}
async function sendReview(confirm: boolean) {
  if (
    !canReview.value ||
    !reviewDialog.value ||
    filtered.value ||
    pending.value ||
    !chat.value ||
    ws.busy
  )
    return;
  if (confirm && (app.provider !== 'http' || app.orchestrator !== 'openjiuwen')) return;
  if (confirm) reviewDialog.value = false;
  // Whole experiment only. Never include the active run, plans, evidence filters or attachments.
  pending.value = true;
  error.value = '';
  await postMessage(confirm ? confirmText : previewText, { experiment_id: ws.trial!.id });
}
defineExpose({ organize, send, focus, generateBundle, openReview });
async function send(text = input.value, documents = selected.value, bundleModel = '') {
  if (!chat.value || pending.value || !text.trim()) {
    if (!chat.value || pending.value) app.tell('请等待助手就绪');
    return false;
  }
  if ([previewText, confirmText].includes(text.trim())) {
    openReview(text.trim() === previewText);
    return;
  }
  error.value = '';
  if (!bundleModel && props.step === 3 && /(生成|设计|创建|拟定).*(多套|三套|3\s*套)/.test(text))
    bundleModel = ws.model?.id || '';
  pending.value = true;
  attach.value = false;
  try {
    await flush();
    const step = props.step;
    if (!bundleModel && ws.guided && !(await prepareChat())) {
      pending.value = false;
      return;
    }
    if (props.step !== step || !alive) {
      pending.value = false;
      return;
    }
    const context =
      step === 2
        ? { model_id: ws.model?.id }
        : step === 3
          ? bundleModel
            ? { model_id: bundleModel, request_plan_bundle: true }
            : { plan_id: ws.plan?.id, model_id: ws.plan?.model_version_id || ws.model?.id }
          : step === 4 && ws.compareSetup.setupMode
            ? {
                model_id: ws.compareSetup.modelId || undefined,
                comparison_plan_ids: [...ws.compareSetup.selectedPlans],
              }
            : step >= 4
              ? {
                  experiment_id: ws.trial?.id,
                  ...(step >= 4 && ws.comparisonCategory
                    ? { comparison: { business_category: ws.comparisonCategory } }
                    : {}),
                  run_id: ws.runId || undefined,
                  ...(step === 5 ? { events: { ...ws.evidenceFilter, page_size: 8 } } : {}),
                }
              : {};
    return await postMessage(text, context, documents);
  } catch (e) {
    pending.value = false;
    error.value = (e as Error).message;
  }
}
async function postMessage(
  text: string,
  context: NonNullable<ChatMessage['context']>,
  documents?: string[],
) {
  const step = props.step;
  try {
    const body = {
      text: text.trim(),
      client_id: crypto.randomUUID(),
      step,
      ...context,
      ...(documents
        ? {
            document_ids: documents,
            auto_attach_documents: documents.length > 0,
            ui_state: uiState(step),
          }
        : { auto_attach_documents: false }),
    };
    const res = await post<{ reply_id: string }>(chat.value, body);
    if (text === input.value) input.value = '';

    list.value.push(
      {
        id: body.client_id,
        role: 'user',
        text: body.text,
        status: 'done',
        citations: [],
        actions: [],
      },
      {
        id: res.reply_id,
        context: { step, ...context },
        role: 'assistant',
        text: '',
        status: 'generating',
        citations: [],
        actions: [],
      },
    );
    if (alive) {
      connect(res.reply_id);
      bottom(true);
    }
    return true;
  } catch (e) {
    pending.value = false;
    error.value = (e as Error).message;
  }
}
async function upload() {
  if (!fileInput.value?.files?.length) return;
  const doc = await ws.upload(fileInput.value.files[0]);
  fileInput.value.value = '';
  if (doc.status !== 'ready') app.tell(doc.error || '无法提取文字', true);
}
const form = ref<Record<string, any>>({});
function describe(v: unknown) {
  if (!v || typeof v !== 'object') return display(v);
  const o = v as Record<string, any>;
  const role = (id: string) =>
    ws.models.flatMap((m) => m.content.roles).find((r) => r.id === id)?.name || '岗位';
  if (o.tasks)
    return [
      o.duration_minutes + ' 分钟内',
      ...o.tasks.map(
        (a: any) =>
          a.task_type +
          ' · ' +
          a.count +
          ' 件，人工 ' +
          a.human_minutes +
          ' 分钟' +
          (a.ai_minutes == null
            ? ''
            : '，AI ' + a.ai_minutes + ' 分钟，转人工 ' + a.handoff_percent + '%') +
          (a.review_minutes ? '，复核 ' + a.review_minutes + ' 分钟' : ''),
      ),
      o.hourly_rate == null ? '未提供时薪' : '人工 ' + o.hourly_rate + ' 元/小时',
      o.ai_price == null ? '未提供 AI 单价' : 'AI ' + o.ai_price + ' 元/次',
      o.basis,
    ].join('\n');
  if (o.single_change) {
    const s = o.single_change;
    const [path, id] = s.path.split('.');
    const showValue = (value: unknown) =>
      s.path.endsWith('.ai_share') ? Number((Number(value) * 100).toFixed(2)) + '%' : String(value);
    return (
      (o.plan_title || o.title || '复验') +
      '\n' +
      (path === 'role_capacities'
        ? role(id) + '人数'
        : '调整' + (fields[s.path.split('.').at(-1)] || '分工')) +
      ' · ' +
      showValue(s.old_value) +
      ' → ' +
      showValue(s.new_value) +
      '\n' +
      s.reason
    );
  }
  if (o.workflow)
    return [
      o.summary,
      ...o.roles.map((r: any) => r.name + ' × ' + o.capacities[r.id]),
      ...o.rules.map((r: any) => r.task_type + ' · ' + r.description),
      ...(o.assumptions || []).map((x: string) => '假设 · ' + x),
      ...(o.unresolved || []).map((x: string) => '待确认 · ' + x),
    ].join('\n');
  if (o.task_allocations || o.role_capacities || o.review_rules)
    return [
      ...Object.entries(o.role_capacities || {}).map(([r, n]) => role(r) + ' × ' + n),
      ...(o.task_allocations || []).map(
        (r: any) =>
          r.task_type +
          ' · ' +
          (r.ai_share ? 'AI ' + Math.round(100 * r.ai_share) + '%' : '人工') +
          ' · ' +
          role(r.role_id),
      ),
      ...(o.review_rules || []).map(
        (r: any) =>
          role(r.reviewer_role_id) +
          '复核 · ' +
          (r.trigger === 'ai_handled'
            ? 'AI 经手的任务'
            : r.trigger === 'all'
              ? '全部任务'
              : r.trigger.replace(/^ai_task:/, 'AI 经手的')),
      ),
    ].join('\n');
  return display(v);
}
function entries(e: Event) {
  return (e.target as HTMLTextAreaElement).value
    .split('\n')
    .map((s) => s.trim())
    .filter(Boolean);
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
  if (Array.isArray(v)) return v.map(display).join('\n');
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
  const raw = c.edited ?? c.proposed;
  if (typeof raw === 'string') value.value = raw;
  else form.value = JSON.parse(JSON.stringify(raw));
}
type Candidate = {
  title: string;
  design_goal: string;
  expected_benefit: string;
  potential_risk: string;
  guard_check: { valid: boolean };
  config: Plan['config'];
};
function candidates(c: Card) {
  return ((c.edited ?? c.proposed) as { plans: Candidate[] }).plans;
}
async function saveEdit() {
  const c = edit.value;
  if (!c || saving.value) return;
  saving.value = true;
  formError.value = '';
  try {
    const edited_value = typeof c.proposed === 'string' ? value.value : form.value;
    Object.assign(c, await patch<Card>('assistant-actions/' + c.id, { edited_value }));
    edit.value = undefined;
  } catch (e) {
    formError.value = (e as Error).message;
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
    const result = await post<{ target: { type: string; id: string; plan_ids?: string[] } }>(
      key + '/apply',
      c.kind === 'retest' ? { confirm_start: true } : { expected_revision: c.base_revision },
    );
    c.status = 'applied';
    c.receipt = result;
    if (c.kind === 'prepare_inputs') {
      const context = list.value.find((m) => m.actions.includes(c))?.context;
      const s = ws.compareSetup;
      if (
        context?.model_id === s.modelId &&
        [...(context.comparison_plan_ids || [])].sort().join() ===
          [...s.selectedPlans].sort().join()
      ) {
        ws.acceptInputs(result.target.id, (c.edited ?? c.proposed) as Inputs);
      }
    }
    await ws.refresh(result.target);
    const next = ['', 'project', 'model', 'plan', 'experiment'].indexOf(result.target.type);
    if (result.target.type === 'plan_bundle' && props.step !== 3) emit('move', 3);
    if (next > 0 && next !== props.step) emit('move', next);
    if (result.target.type === 'plan_bundle' && result.target.plan_ids) {
      const count = result.target.plan_ids.length;
      app.tell(`已建 ${count} 套新草稿（跳过 ${candidates(c).length - count} 套重复配置）`);
    } else app.tell(c.kind === 'retest' ? '已启动复验' : '已采纳，主区域已更新');
  } finally {
    saving.value = false;
  }
}
</script>
<template>
  <aside class="assistant" :class="{ guided: ws.guided }">
    <div class="assistant-head row">
      <Sparkles /><strong>AI 助手</strong
      ><button
        class="model-pill"
        :title="'切换模型 · ' + app.activeModelLabel + (effort ? ' · 推理：' + effort : '')"
        @click="app.modelPicker = true"
      >
        <ModelBrandIcon :family="app.activeModel?.family" />
        <span class="truncate">{{ app.activeModelLabel }}</span>
        <span v-if="effort" class="effort-badge" :aria-label="'推理强度：' + effort">{{
          effort
        }}</span>
        <ChevronDown /></button
      ><button class="icon ml" aria-label="收起 AI 助手" @click="emit('close')">
        <ChevronsRight />
      </button>
    </div>
    <div class="context-strip">
      <button :aria-expanded="contextOpen" @click="contextOpen = !contextOpen">
        <ScanText /><span>{{ contextLabel }}</span
        ><ChevronDown />
      </button>
      <div v-if="contextOpen" class="context-panel">
        <div v-for="[key, val] in summary" :key="key">
          <b>{{ key }}</b> · {{ val }}
        </div>
        <p v-if="followup || !summary.length">{{ followup || introductions[step - 1] }}</p>
      </div>
    </div>
    <div class="chat-window">
      <div class="conversation" ref="area" @scroll="scrollPosition">
        <div v-if="!list.length" class="greet">
          <span class="robot"><Bot /></span>
          <div class="bubble">{{ followup || introductions[step - 1] }}</div>
        </div>
        <article
          v-for="m in list"
          :key="m.id"
          :class="['message', m.role === 'user' ? 'user' : 'reply']"
        >
          <div v-if="m.role === 'user'" class="bubble pre">{{ m.text }}</div>
          <AssistantReply v-else :message="m" :bank="matches(m) ? bank : undefined" />
          <div
            v-for="c in m.actions"
            :key="c.id"
            class="proposal"
            :class="{ processed: c.status !== 'pending' }"
          >
            <h4 v-if="c.status === 'pending'" class="row"><Sparkles />{{ names[c.kind] }}</h4>
            <button
              v-else
              class="decision"
              :aria-expanded="expanded.has(c.id)"
              @click="toggleCard(c.id)"
            >
              <Check v-if="c.status === 'applied'" /><X v-else />
              <span
                >{{ c.status === 'applied' ? '已采纳' : '已略过' }} · {{ names[c.kind]
                }}{{
                  c.kind === 'create_plan_bundle' ? '（' + candidates(c).length + ' 套）' : ''
                }}</span
              >
              <small>{{ expanded.has(c.id) ? '收起' : '查看详情' }}</small><ChevronDown />
            </button>
            <template v-if="c.status === 'pending' || expanded.has(c.id)">
              <p>{{ c.reason }}</p>
              <details v-if="c.old_value != null">
                <summary>查看原值</summary>
                <div class="pre">{{ describe(c.old_value) }}</div>
              </details>
              <div v-if="c.kind === 'create_plan_bundle'">
                <CapacityBadge :plans="candidates(c)" />
                <section v-for="(p, i) in candidates(c)" :key="i" class="guide-note">
                  <b>{{ p.title }}</b> · {{ p.guard_check?.valid ? '合规通过' : '需核对' }}
                  <small
                    v-if="c.status === 'pending' && ws.hasPlanConfig(c.target_id, p.config)"
                    class="chip"
                    >与已有方案配置相同，采纳时自动跳过</small
                  >
                  <p v-for="a in p.config.task_allocations" :key="a.task_type">
                    {{ a.task_type }} · AI {{ Number((a.ai_share * 100).toFixed(2)) }}%
                  </p>
                  <p>目标 · {{ p.design_goal }}</p>
                  <p>预期收益 · {{ p.expected_benefit }}</p>
                  <p>风险 · {{ p.potential_risk }}</p>
                </section>
              </div>
              <div v-else class="pre proposed">{{ describe(c.edited ?? c.proposed) }}</div>
              <div class="row wrap" v-if="c.status === 'pending'">
                <button @click="apply(c, true)" :disabled="saving">略过</button
                ><button v-if="c.kind !== 'prepare_inputs'" class="btn ml" @click="editing(c)">
                  <Pencil />编辑</button
                ><button class="primary" :disabled="saving" @click="apply(c)">
                  <Check />{{
                    c.kind === 'create_plan_bundle'
                      ? '一键全部建为草稿'
                      : c.kind === 'retest'
                        ? '确认启动复验'
                        : c.kind === 'prepare_inputs'
                          ? '保存条件'
                          : '采纳'
                  }}
                </button>
              </div>
            </template>
          </div>
        </article>
      </div>
      <button v-if="readingHistory" class="back-down" @click="bottom(true)">
        回到底部<ArrowDown />
      </button>
    </div>
    <div class="suggestions">
      <div v-if="quickOpen" class="quick" @wheel="slide">
        <button
          v-for="s in quick"
          :key="s"
          :disabled="pending || !chat || (s === previewText && ws.busy)"
          @click="send(s)"
        >
          {{ s }}
        </button>
      </div>
      <button
        class="quick-toggle"
        :aria-expanded="quickOpen"
        :aria-label="quickOpen ? '收起快捷提问' : '展开快捷提问'"
        @click="quickOpen = !quickOpen"
      >
        <template v-if="!quickOpen">快捷提问<ChevronUp /></template><ChevronDown v-else />
      </button>
    </div>
    <div class="composer">
      <p class="error" v-if="error">{{ error }}<button @click="load">重新加载</button></p>
      <div v-if="attach" class="attachments">
        <label v-for="doc in ws.docs.filter((d) => d.status === 'ready')" :key="doc.id"
          ><input
            type="checkbox"
            :disabled="selected.length >= 12 && !selected.includes(doc.id)"
            v-model="selected"
            :value="doc.id"
          />{{ doc.name }} V{{ doc.version }}</label
        ><button class="btn" @click="fileInput?.click()"><FilePlus />上传并附加</button
        ><input hidden ref="fileInput" type="file" @change="upload" />
      </div>
      <div v-if="ws.readyDocs.length" class="references" @wheel="slide">
        <small>{{ selected.length ? '参考' : '未附加资料' }}</small>
        <button
          v-for="doc in ws.readyDocs.filter((d) => selected.includes(d.id))"
          :key="doc.id"
          :title="'取消参考 ' + doc.name"
          @click="selected = selected.filter((id) => id !== doc.id)"
        >
          <FileText /><span>{{ doc.name }}</span> V{{ doc.version }}<X />
        </button>
      </div>
      <textarea
        ref="entry"
        v-model="input"
        rows="1"
        maxlength="12000"
        @keydown.enter.exact="submit"
        aria-label="向 AI 助手提问"
        placeholder="输入问题或补充信息…"
      ></textarea>
      <div class="compose-actions row">
        <small>{{ pending ? '正在生成…' : 'Enter 发送 · Shift+Enter 换行' }}</small>
        <button class="icon ml" @click="attach = !attach" :aria-expanded="attach" title="附加资料">
          <Paperclip />
        </button>
        <button
          class="primary"
          aria-label="发送"
          :disabled="pending || !input.trim() || !chat"
          @click="send()"
        >
          <LoaderCircle v-if="pending" class="spin" /><Send v-else />
        </button>
      </div>
    </div>
    <SwarmReviewDialog
      v-if="reviewDialog"
      :filtered="filtered"
      :pending="pending || !chat || ws.busy"
      @clear="clearReviewFilters"
      @confirm="sendReview(true)"
      @close="reviewDialog = false"
    />
    <Modal v-if="edit" title="编辑建议" @close="edit = undefined">
      <textarea v-if="typeof edit.proposed === 'string'" v-model="value" rows="4" />
      <template v-else-if="edit.kind === 'edit_topic'">
        <label v-for="(_, k) in form" :key="k"
          >{{ fields[k]
          }}<textarea
            v-if="Array.isArray(form[k])"
            rows="3"
            :value="form[k].join('\n')"
            @change="form[k] = entries($event)" /><input v-else v-model="form[k]"
        /></label>
      </template>
      <template v-else-if="edit.kind === 'retest'">
        <label>复验方案名称<input v-model="form.plan_title" /></label>
        <label
          >调整后的值<input
            v-if="typeof form.single_change.old_value === 'number'"
            type="number"
            v-model.number="form.single_change.new_value" /><input
            v-else-if="typeof form.single_change.old_value === 'boolean'"
            type="checkbox"
            v-model="form.single_change.new_value" /><input
            v-else
            v-model="form.single_change.new_value"
        /></label>
        <label>复验理由<textarea v-model="form.single_change.reason" rows="3" /></label>
        <label class="row"
          ><input type="checkbox" v-model="form.compare_with_source" />与改动前的方案直接对比</label
        >
      </template>
      <template v-else-if="edit.kind === 'create_plan_bundle'">
        <label v-for="(p, i) in form.plans" :key="i">方案名称<input v-model="p.title" /></label>
      </template>
      <template v-else-if="edit.kind === 'edit_model'"
        ><label>流程概述<textarea v-model="form.summary" /></label>
        <label v-for="r in form.roles" :key="r.id"
          >{{ r.name }}人数<input type="number" min="0" v-model.number="form.capacities[r.id]"
        /></label>
        <label v-for="r in form.rules" :key="r.id"
          >{{ r.task_type }}<textarea v-model="r.description" /></label
      ></template>
      <template v-else>
        <label v-for="(_, r) in form.role_capacities" :key="r"
          >{{ ws.model?.content.roles.find((x) => x.id === r)?.name || r }}人数<input
            type="number"
            min="0"
            v-model.number="form.role_capacities[r]"
        /></label>
        <label v-for="a in form.task_allocations" :key="a.task_type"
          >{{ a.task_type }} · AI 比例（0 到 1）<input
            type="number"
            min="0"
            max="1"
            step=".01"
            v-model.number="a.ai_share"
            @change="
              a.handler_type = a.ai_share === 0 ? 'human' : a.ai_share === 1 ? 'ai' : 'hybrid'
            "
        /></label>
        <label v-for="r in form.review_rules" :key="r.name"
          >{{ r.name
          }}<select v-model="r.reviewer_role_id">
            <option v-for="role in ws.model?.content.roles" :value="role.id" :key="role.id">
              {{ role.name }}
            </option>
          </select></label
        >
      </template>
      <p v-if="formError" class="error">{{ formError }}</p>
      <button class="primary" @click="saveEdit" :disabled="saving">保存建议</button></Modal
    >
  </aside>
</template>
