<script setup lang="ts">
import { ref, computed } from 'vue';
import {
  FileText,
  Layers,
  Network,
  Pencil,
  Maximize,
  UserRound,
  Bot,
  ShieldCheck,
  CircleHelp,
  Plus,
  Trash2,
  Sparkles,
  Check,
  Copy,
  Database,
} from '@lucide/vue';
import { useApp, useWorkspace } from '../../store';
import { clone, post, patch, type Content, type Model } from '../../api';
import RuleSource from '../../components/RuleSource.vue';
import Flow from '../../components/Flow.vue';
import DocPreview from '../../components/DocPreview.vue';
import Modal from '../../components/Modal.vue';
const ws = useWorkspace(),
  app = useApp(),
  m = computed(() => ws.model),
  c = computed(() => m.value?.content),
  frozen = computed(() => m.value?.status === 'confirmed');
const sources = computed(() =>
  Array.from(
    new Map(c.value?.evidence.map((e) => [JSON.stringify([e.document_id, e.locator]), e])).values(),
  ),
);
const panel = ref(''),
  error = ref(''),
  preview = ref<{ id: string; loc: string }>();
const draft = ref<Content>(),
  stepsText = ref(''),
  revision = ref(0);
const files = computed(() => ws.docs.filter((d) => d.status === 'ready'));
const selected = ref(files.value.slice(0, 12).map((d) => d.id));
function show(title: string) {
  panel.value = title;
  error.value = '';
}
function edit() {
  draft.value = clone(c.value!);
  stepsText.value = draft.value.workflow.steps.join('\n');
  revision.value = m.value!.revision;
  show('编辑业务模型');
}
async function act(fn: () => Promise<Model>) {
  if (ws.busy) return;
  ws.busy = true;
  error.value = '';
  try {
    ws.setModel(await fn());
    panel.value = '';
  } catch (e) {
    error.value = (e as Error).message;
    if (!panel.value) app.fail(e);
  } finally {
    ws.busy = false;
  }
}
async function create(extract = false, copy = false) {
  await act(() =>
    post<Model>(
      ws.root + '/models',
      extract
        ? { extract: true, document_ids: selected.value }
        : copy
          ? { previous_version_id: m.value!.id }
          : {},
    ),
  );
  if (!extract && !error.value) edit();
}
function addRole() {
  const d = draft.value!,
    id = 'role_' + crypto.randomUUID().slice(0, 6);
  d.roles.push({ id, name: '', description: '' });
  d.capacities[id] = 1;
}
function addRule() {
  const d = draft.value!;
  d.rules.push({
    id: crypto.randomUUID(),
    description: '',
    task_type: '',
    role_id: d.roles[0]?.id || '',
    ai_allowed: false,
    human_only: true,
    manual_basis: '',
  });
}
const steps = computed(() =>
  stepsText.value
    .split('\n')
    .map((s) => s.trim())
    .filter(Boolean),
);
async function save() {
  const data = clone(draft.value!);
  data.workflow.steps = steps.value;
  data.evidence = data.evidence.filter((e) => data.rules.some((r) => r.id === e.rule_id));
  if (
    data.workflow.edges.some(
      (e) => !steps.value.includes(e.source) || !steps.value.includes(e.target),
    )
  ) {
    error.value = '请核对连线的起点和终点';
    return;
  }
  await act(() =>
    patch<Model>('models/' + m.value!.id, {
      expected_revision: revision.value,
      content: data,
    }),
  );
}
async function confirm() {
  await act(() =>
    post<Model>('models/' + m.value!.id + '/confirm', {
      expected_revision: m.value!.revision,
    }),
  );
  if (!error.value) app.tell('已确认模型，后续修改可另存新版');
}
async function next() {
  if (!m.value) {
    app.tell('请先创建业务模型', true);
    return false;
  }
  if (!frozen.value) {
    if (m.value.issues.length) {
      edit();
      error.value = '请解决待确认项再继续';
    } else show('确认业务模型');
    return false;
  }
  if (ws.plan?.model_version_id !== m.value.id) {
    const head = ws.plans.find((p) => p.model_version_id === m.value!.id);
    if (head) await ws.selectPlan(head.id);
    else ws.plan = undefined;
  }
  return true;
}
defineExpose({ next });
</script>
<template>
  <div class="modeling stack">
    <section class="panel">
      <div class="row wrap">
        <h3 class="row"><FileText />业务模型概述 <em>*</em></h3>
        <select v-if="m" class="ml auto" aria-label="业务模型版本" v-model="ws.modelId">
          <option v-for="v in ws.models" :value="v.id" :key="v.id">
            业务模型 V{{ v.version }} ·
            {{ v.status === 'confirmed' ? '已确认' : '草稿' }}
          </option>
        </select>
        <button class="btn" :class="{ ml: !m }" @click="show('从资料生成模型')" :disabled="ws.busy">
          <Sparkles />从资料生成
        </button>
        <button v-if="m && frozen" class="btn" @click="create(false, true)">
          <Copy />另存新版
        </button>
        <button v-else class="btn" @click="m ? edit() : create()">
          <Pencil />{{ m ? '编辑模型' : '手动建模' }}
        </button>
      </div>
      <div class="summary">
        {{ c?.summary || ws.project?.draft.question || '请先填写课题内容。' }}
      </div>
    </section>
    <div class="panel empty" v-if="!m || !c">
      <Network />
      <h3>开始梳理业务模型</h3>
      <p>从已上传的材料中提取岗位、流程和规则，也可以手动填写。</p>
      <button
        class="primary"
        @click="app.provider === 'offline' ? create() : show('从资料生成模型')"
      >
        {{ app.provider === 'offline' ? '手动建模' : '选择资料' }}
      </button>
    </div>
    <template v-else>
      <section class="panel">
        <div class="row wrap">
          <h3 class="row"><Layers />岗位与分工</h3>
          <small>业务流程中参与的主要角色及职责</small>
        </div>
        <div class="roles grid">
          <div class="role" v-for="r in c.roles" :key="r.id">
            <i
              ><component
                :is="
                  r.name.includes('AI') ? Bot : /审|主管/.test(r.name) ? ShieldCheck : UserRound
                "
            /></i>
            <div>
              <h4>
                {{ r.name }} <small>× {{ c.capacities[r.id] ?? '待定' }}</small>
              </h4>
              <p>
                {{
                  r.description ||
                  c.rules
                    .filter((v) => v.role_id === r.id)
                    .map((v) => v.task_type)
                    .join('、') ||
                  '待补充职责'
                }}
              </p>
            </div>
          </div>
        </div>
      </section>
      <div class="grid model-layout">
        <section class="panel flow-panel">
          <div class="row wrap">
            <h3 class="row"><Network />业务流程模型</h3>
            <button v-if="!frozen" class="btn ml" @click="edit"><Pencil />编辑流程</button
            ><button
              class="btn"
              :class="{ ml: frozen }"
              title="放大流程"
              @click="show('业务流程图')"
            >
              <Maximize />
            </button>
          </div>

          <Flow :workflow="c.workflow" :rules="c.rules" />
          <div v-if="c.workflow.edges.some((e) => e.condition)" class="flow-keys">
            <small
              v-for="e in c.workflow.edges.filter((e) => e.condition)"
              :key="e.source + e.target"
              >{{ e.source }} → {{ e.target }} · {{ e.condition }}</small
            >
          </div>
        </section>
        <aside class="stack model-right">
          <section class="panel">
            <h3 class="row"><FileText />关键业务规则 <em>*</em></h3>
            <p v-for="r in c.rules" :key="r.id" class="row">
              <Check />{{ r.description }}
              <RuleSource :rule="r" :content="c" @preview="preview = $event" />
            </p>
          </section>
          <section class="panel">
            <h3 class="row"><Database />数据依据</h3>
            <button
              v-for="(e, i) in sources"
              :key="i"
              class="row"
              @click="preview = { id: e.document_id, loc: e.locator }"
            >
              <FileText />{{ ws.docs.find((d) => d.id === e.document_id)?.name || '历史原文' }}
              ·
              {{ e.locator }}
            </button>
            <p v-for="r in c.rules.filter((r) => r.manual_basis)" :key="r.id">
              {{ r.manual_basis }}
            </p>
            <small v-if="!c.evidence.length && !c.rules.some((r) => r.manual_basis)"
              >暂无依据</small
            >
          </section>
          <section class="panel">
            <h3 class="row">
              <CircleHelp />待确认项
              <small class="ml">{{ m.issues.length }} 项</small>
            </h3>
            <p v-for="item in m.issues" :key="item">{{ item }}</p>
            <p v-for="a in c.assumptions" :key="a">假设 · {{ a }}</p>
            <small v-if="!m.issues.length">{{
              frozen ? '已确认并保存版本' : '请核对规则和原文后确认。'
            }}</small>
            <button
              v-if="!frozen"
              class="primary"
              @click="m.issues.length ? edit() : show('确认业务模型')"
            >
              {{ m.issues.length ? '处理待确认项' : '确认模型' }}
            </button>
          </section>
        </aside>
      </div></template
    >
  </div>
  <Modal
    v-if="panel"
    :title="panel"
    :wide="['编辑业务模型', '业务流程图'].includes(panel)"
    @close="!ws.busy && (panel = '')"
  >
    <template v-if="panel === '从资料生成模型'"
      ><p>选择要提供给模型的已解析资料，生成新的可编辑草稿。</p>
      <div class="stack">
        <label class="row" v-for="d in files" :key="d.id"
          ><input type="checkbox" v-model="selected" :value="d.id" />{{ d.name }} V{{
            d.version
          }}</label
        >
      </div>
      <p v-if="!files.length" class="muted">未选资料，将仅依据课题生成。</p>
      <p v-if="app.provider === 'offline'" class="hint">
        当前为离线模式。配置 Codex CLI 或模型 API 并重启后端后可自动提取，也可先手动建模。
      </p>
      <button
        class="primary"
        :disabled="ws.busy || app.provider === 'offline' || selected.length > 12"
        @click="create(true)"
      >
        {{ ws.busy ? '正在提取…' : '生成草稿' }}
      </button></template
    >
    <template v-else-if="panel === '确认业务模型'"
      ><p>
        确认后 V{{ m?.version }}
        将只读，方案会引用此版本。请核实岗位容量和关键规则来源。
      </p>
      <button class="primary" @click="confirm">确认并保存</button></template
    >
    <Flow v-else-if="panel === '业务流程图' && c" :workflow="c.workflow" :rules="c.rules" />
    <form v-else-if="draft" @submit.prevent="save" class="editor">
      <label>业务模型概述<textarea v-model="draft.summary" rows="3" maxlength="600" /></label>
      <h4 class="row">
        岗位与并行容量<button type="button" class="btn ml" @click="addRole">
          <Plus />添加岗位
        </button>
      </h4>
      <div class="row" v-for="(r, i) in draft.roles" :key="r.id">
        <input required v-model="r.name" placeholder="岗位名称" /><input
          required
          type="number"
          min="0"
          v-model="draft.capacities[r.id]"
          aria-label="容量"
        /><input v-model="r.description" placeholder="主要职责" /><button
          type="button"
          @click="
            delete draft.capacities[r.id];
            draft.roles.splice(i, 1);
          "
          aria-label="移除岗位"
        >
          <Trash2 />
        </button>
      </div>
      <label
        >流程环节 · 每行一项，未设置连线时按顺序连接<textarea
          v-model="stepsText"
          required
          rows="4"
        />
      </label>
      <div class="row" v-for="(edge, i) in draft.workflow.edges" :key="i">
        <select v-model="edge.source" required>
          <option v-for="s in steps" :key="s">{{ s }}</option></select
        >→<select v-model="edge.target" required>
          <option v-for="s in steps" :key="s">{{ s }}</option></select
        ><input v-model="edge.condition" placeholder="条件（选填）" /><button
          type="button"
          @click="draft.workflow.edges.splice(i, 1)"
        >
          <Trash2 />
        </button>
      </div>
      <button
        type="button"
        class="btn"
        @click="draft.workflow.edges.push({ source: '', target: '', condition: '' })"
      >
        添加连线
      </button>
      <h4 class="row">
        关键规则<button type="button" class="btn ml" @click="addRule"><Plus />添加规则</button>
      </h4>
      <div v-for="(r, i) in draft.rules" :key="r.id" class="hint stack">
        <div class="row">
          <input placeholder="任务类别" v-model="r.task_type" required /><select
            v-model="r.role_id"
            required
          >
            <option v-for="role in draft.roles" :key="role.id" :value="role.id">
              {{ role.name }}
            </option></select
          ><label class="row"
            ><input
              type="checkbox"
              v-model="r.ai_allowed"
              @change="
                r.human_only = !r.ai_allowed;
                if (!r.ai_allowed) r.ai_reviewer_id = null;
              "
            />允许 AI</label
          ><button type="button" @click="draft.rules.splice(i, 1)">
            <Trash2 />
          </button>
        </div>
        <label v-if="r.ai_allowed"
          >AI 经手后必须复核的岗位<select v-model="r.ai_reviewer_id">
            <option :value="null">无强制复核</option>
            <option v-for="role in draft.roles" :key="role.id" :value="role.id">
              {{ role.name }}
            </option>
          </select></label
        >
        <input required v-model="r.description" placeholder="具体规则" /><input
          v-model="r.manual_basis"
          placeholder="人工确认依据（无原文引用时必填）"
        />
      </div>
      <div class="row" v-for="(u, i) in draft.unresolved" :key="i">
        <span>{{ u }}</span><button
          type="button"
          class="btn ml"
          @click="draft.unresolved.splice(i, 1)"
        >
          已解决
        </button>
      </div>
      <label
        >假设 · 每行一项<textarea
          :value="draft.assumptions.join('\n')"
          @change="
            draft.assumptions = ($event.target as HTMLTextAreaElement).value
              .split('\n')
              .filter((v) => v.trim())
          "
        />
      </label>
      <button class="primary" :disabled="ws.busy">保存模型草稿</button>
    </form>
    <p v-if="error" class="error">{{ error }}</p>
  </Modal>
  <DocPreview v-if="preview" :id="preview.id" :locator="preview.loc" @close="preview = undefined" />
</template>
