<script setup lang="ts">
import InfoTip from '../components/InfoTip.vue';
import { computed, inject, ref } from 'vue';
import { FileText, Paperclip, Sparkles, MessageSquareText, Check, FolderOpen } from '@lucide/vue';
import { post, patch, clone, type Model, type Plan } from '../api';
import { useApp, useWorkspace } from '../store';
import PlanComparison from './PlanComparison.vue';
import RuleSource from '../components/RuleSource.vue';
import Flow from '../components/Flow.vue';
import DocPreview from '../components/DocPreview.vue';
const props = defineProps<{ step: number }>();
const ws = useWorkspace(),
  app = useApp();
const discuss = inject<(s?: string, files?: boolean) => Promise<boolean | undefined>>('discuss')!;
const topic = computed(() => ws.project!.draft);
const m = computed(() => ws.model),
  c = computed(() => m.value?.content);
const drafts = computed(() => ws.plans.filter((p) => p.model_version_id === m.value?.id));
const plan = computed(() => (drafts.value.some((x) => x.id === ws.plan?.id) ? ws.plan : undefined));
const fixed = computed(() => drafts.value.filter((x) => x.status === 'frozen'));
const ready = computed(() => ws.docs.filter((d) => d.status === 'ready'));
const typing = ref(''),
  file = ref<HTMLInputElement>(),
  preview = ref<{ id: string; loc?: string }>();
const disabled = computed(() => ws.busy || ws.answering);
const role = (id?: string | null) => c.value?.roles.find((x) => x.id === id)?.name || '待确认';
const explanation = computed(
  () =>
    c.value?.rules.filter(
      (r) => !r.manual_basis && !c.value?.evidence.some((e) => e.rule_id === r.id),
    ) || [],
);
async function upload() {
  const files = Array.from(file.value?.files || []);
  if (!files.length) return;
  ws.busy = true;
  try {
    for (const f of files) await ws.upload(f);
  } finally {
    ws.busy = false;
    if (file.value) file.value.value = '';
  }
}
async function askTopic() {
  if (!typing.value.trim() && !ready.value.length && !topic.value.question) {
    return discuss();
  }
  const accepted = await discuss(
    (typing.value.trim() || '请根据本项目资料') +
      '\n请整理为可保存的业务问题、目标、评估指标和限制。',
    true,
  );
  if (accepted) typing.value = '';
}
async function createModel() {
  if (m.value?.status === 'draft') return;
  const model = await post<Model>(
    ws.root + '/models',
    m.value ? { previous_version_id: m.value.id } : {},
  );
  ws.setModel(model);
}
async function modelFromChat() {
  await discuss(
    '根据课题、我描述的流程和所附资料建立业务模型。画出分支与交接，列明各类任务的主责、AI 权限和必要的复核。标注假设，给出可采纳的模型草稿。',
    true,
  );
}
async function approveOral() {
  if (!m.value || !c.value) return;
  const content = clone(c.value);
  for (const r of content.rules)
    if (explanation.value.some((x) => x.id === r.id))
      r.manual_basis = '负责人核对口述规则并确认：' + r.description;
  ws.setModel(
    await patch<Model>('models/' + m.value.id, { expected_revision: m.value.revision, content }),
  );
}
function baseline() {
  const model = c.value!;
  const roles = new Map<string, string>();
  for (const r of model.rules) {
    if (roles.has(r.task_type) && roles.get(r.task_type) !== r.role_id)
      throw Error('同一类任务有多个主责，请先在模型中核对。');
    roles.set(r.task_type, r.role_id);
  }
  return {
    role_capacities: model.capacities,
    assumptions: model.assumptions,
    task_allocations: Array.from(roles, ([task_type, role_id]) => ({
      task_type,
      role_id,
      handler_type: 'human',
      ai_share: 0,
    })),
  };
}
async function freeze(p: Plan) {
  const saved = await post<Plan>('plans/' + p.id + '/freeze', { expected_revision: p.revision });
  ws.setPlan(saved);
  return saved;
}
function trialName() {
  const task =
    c.value?.rules.find((r) => r.ai_allowed && !r.human_only)?.task_type ||
    c.value?.rules[0]?.task_type ||
    '业务';
  const prefix = task.slice(0, 24) + ' · 分工试点 ';
  let number = drafts.value.length + 1;
  while (drafts.value.some((p) => p.title === prefix + number)) number++;
  return prefix + number;
}
async function makePlan(title: string, source?: string) {
  const data = source
    ? { title, previous_version_id: source }
    : { title, model_version_id: m.value!.id, config: baseline() };
  const saved = await post<Plan>(ws.root + '/plans', data);
  ws.setPlan(saved);
  return saved;
}
async function compareHuman() {
  if (disabled.value) return;
  ws.busy = true;
  try {
    let base = fixed.value.at(-1);
    if (!base) {
      const existing = drafts.value.find((p) => p.title === '人工参照');
      if (existing) {
        await ws.selectPlan(existing.id);
        return;
      }
      base = await freeze(await makePlan('人工参照'));
    }
    if (plan.value?.status !== 'draft') await makePlan(trialName(), base.id);
  } finally {
    ws.busy = false;
  }
  await discuss(
    '根据课题目标提出一套可执行的试点分工。符合原有权限，保留异常接手岗位，人员数量不变。请生成方案配置建议。',
    true,
  );
}
async function prepare() {
  if (props.step === 2 && !m.value) await createModel();
  if (props.step === 3) {
    if (m.value?.status !== 'confirmed') throw Error('请先确认业务模型');
    if (!plan.value) await makePlan(trialName(), fixed.value[0]?.id);
  }
  return true;
}
async function next() {
  if (props.step === 1) {
    const d = topic.value;
    if (typing.value.trim()) {
      await askTopic();
      return false;
    }
    if (!d.question || !d.goals.length || !d.evaluation.length || !d.scenario) {
      app.tell('先描述业务问题，采纳助手整理的课题后继续。');
      await discuss();
      return false;
    }
    return true;
  }
  if (props.step === 2) {
    if (!m.value || m.value.issues.length) {
      app.tell('请核对模型中的待确认项，或直接向助手补充信息。');
      return false;
    }
    if (m.value.status !== 'confirmed')
      ws.setModel(
        await post<Model>('models/' + m.value.id + '/confirm', {
          expected_revision: m.value.revision,
        }),
      );
    if (!plan.value) {
      if (drafts.value.length) await ws.selectPlan(drafts.value[0].id);
      else ws.plan = undefined;
    }
    return true;
  }
  if (!plan.value) {
    app.tell('请先建立需要比较的方案');
    return false;
  }
  if (plan.value.status === 'draft') await freeze(plan.value);
  if (fixed.value.length < 2) {
    app.tell('已定版。请再准备一套分工，作为对照。');
    return false;
  }
  ws.initCompare(ws.modelId, true);
  return true;
}
defineExpose({ next, prepare });
</script>
<template>
  <div class="guide">
    <p class="guide-note" v-if="app.provider === 'offline'">
      当前为离线模式，可使用详细设置。自然语言建模需要连接大模型。
    </p>
    <template v-if="step === 1">
      <section class="brief">
        <div class="kicker">
          <Sparkles />决策课题<InfoTip label="整理资料说明"
            >整理时附上右侧已选的 {{ ws.attachedIds.length }} 份资料，最多 12 份。</InfoTip
          >
        </div>
        <template v-if="!topic.question">
          <h2>你希望 AI 帮团队解决什么问题？</h2>
          <div class="micro-steps">
            <span>1. 描述或上传资料</span> → <span>2. AI 整理课题</span> →
            <span>3. 进入业务建模</span>
          </div>
          <textarea
            class="describe"
            v-model="typing"
            aria-label="描述业务需求"
            placeholder="用自己的话描述业务，也可以直接向右侧助手提问"
            rows="4"
            maxlength="11000"
            @keydown.ctrl.enter.prevent="askTopic"
          ></textarea>
        </template>
        <template v-else>
          <h2>{{ topic.question }}</h2>
          <p>{{ topic.scenario }}</p>
          <div
            v-for="[key, values] in [
              ['希望改善', topic.goals],
              ['判断依据', topic.evaluation],
              ['业务限制', topic.constraints],
            ] as const"
            :key="key"
            class="key-value"
          >
            <b>{{ key }}</b>
            <div
              class="topic-points"
              :class="{ 'goal-list': key === '希望改善', limits: key === '业务限制' }"
            >
              <span v-for="v in values" :key="v">{{ v }}</span>
              <span v-if="!values.length" class="muted">未提供</span>
            </div>
          </div></template
        >
        <div class="row wrap actions">
          <input type="file" hidden multiple ref="file" @change="upload" />
          <button class="btn" :disabled="disabled" @click="file?.click()">
            <Paperclip />添加资料
          </button>
          <button class="primary" :disabled="disabled" @click="askTopic">
            <Sparkles />{{ topic.question ? '重新整理课题' : '请 AI 整理课题' }}
          </button>
          <button v-if="topic.question" class="btn" @click="discuss()">
            <MessageSquareText />补充说明
          </button>
        </div>
        <div v-if="ws.docs.length" class="sources-list">
          <button v-for="d in ws.docs" :key="d.id" @click="preview = { id: d.id }" class="row">
            <FileText />{{ d.name }}
            <small>{{ d.status === 'ready' ? '可引用' : d.error || d.status }}</small>
          </button>
        </div>
      </section>
    </template>
    <template v-else-if="step === 2">
      <section class="brief">
        <div class="row wrap">
          <div class="kicker"><FolderOpen />现行业务流程</div>
          <select
            v-if="ws.models.length > 1"
            class="ml auto"
            v-model="ws.modelId"
            aria-label="模型版本"
          >
            <option v-for="v in ws.models" :key="v.id" :value="v.id">
              V{{ v.version }} · {{ v.status === 'confirmed' ? '已确认' : '草稿' }}
            </option>
          </select>
        </div>
        <template v-if="c?.rules.length">
          <h2>{{ topic.scenario || '业务流程' }}</h2>
          <details v-if="c.summary">
            <summary>查看流程说明</summary>
            <p>{{ c.summary }}</p>
          </details>
          <Flow :workflow="c.workflow" :rules="c.rules" />
          <div class="people roles">
            <span v-for="r in c.roles" :key="r.id"
              >{{ r.name }} <b>{{ c.capacities[r.id] ?? '待确认' }} 人</b></span
            >
          </div>
          <div v-for="r in c.rules" :key="r.id" class="rule-card">
            <b>{{ r.task_type }}</b>
            <span v-if="r.human_only || !r.ai_allowed" class="permission manual">仅限人工</span>
            <span v-else-if="r.ai_reviewer_id" class="permission review">AI 预审 + 须复核</span>
            <span v-else class="permission">允许 AI</span>
            <span class="owner">{{ role(r.role_id) }}负责</span>
            <RuleSource :rule="r" :content="c" @preview="preview = $event" />
            <details>
              <summary>详情</summary>
              <p v-if="r.ai_reviewer_id">AI 处理后由{{ role(r.ai_reviewer_id) }}复核</p>
              <p>{{ r.description }}</p>
              <p v-if="r.manual_basis">{{ r.manual_basis }}</p>
              <button
                class="source-text"
                v-for="e in c.evidence.filter((x) => x.rule_id === r.id)"
                :key="e.quote"
                @click="preview = { id: e.document_id, loc: e.locator }"
              >
                {{ e.locator }} · {{ e.quote }}
              </button>
            </details>
          </div>
          <details v-if="c.assumptions.length">
            <summary>核对推演假设（{{ c.assumptions.length }}）</summary>
            <p v-for="a in c.assumptions" :key="a">{{ a }}</p>
          </details>
          <div v-if="m?.issues.length" class="guide-note">
            <b>待确认</b>
            <p v-for="issue in m.issues" :key="issue">{{ issue }}</p>
            <button
              class="primary"
              v-if="ready.length && explanation.length"
              :disabled="disabled"
              @click="
                discuss(
                  '请用已选择的上传资料回溯原文依据，补齐每条规则的逐字引文、定位和资料关联，提供完整的模型修改卡。',
                  true,
                )
              "
            >
              用已上传资料回溯原文依据
            </button>
            <button class="btn" v-if="explanation.length" :disabled="disabled" @click="approveOral">
              按口述规则人工确认（{{ explanation.length }} 条）
            </button>
          </div>
          <div class="row actions">
            <button v-if="m?.status === 'confirmed'" class="btn" @click="createModel">
              另存为新草稿</button
            ><button v-else class="btn" @click="discuss()">
              <MessageSquareText />向助手补充或纠正
            </button>
          </div>
        </template>
        <template v-else>
          <h2>{{ topic.question || '梳理现有工作方式' }}</h2>
          <p>助手会依据已确认的课题、对话和资料，生成流程图。请核对职责分配、交接关系和权限。</p>
          <div class="row wrap actions">
            <button class="primary" @click="modelFromChat" :disabled="disabled">
              <Sparkles />生成业务模型</button
            ><button class="btn" @click="discuss()">口述现有流程</button>
          </div>
        </template>
      </section>
    </template>
    <template v-else>
      <section v-if="!c || m?.status !== 'confirmed'" class="brief">
        <h2>需要已确认的业务模型</h2>
        <p>返回业务建模，核实岗位和权限。</p>
      </section>
      <PlanComparison v-else :model="m" />
      <section v-if="c && m?.status === 'confirmed'" class="brief plan-focus">
        <details :key="drafts.length > 0 ? 'plans' : 'empty'" :open="!drafts.length">
          <summary>
            {{
              plan
                ? '当前选中：' +
                  ws.choiceTitle(plan) +
                  ' · ' +
                  (plan.status === 'draft' ? '草稿' : '已定版') +
                  ' · 点击展开详情或用右侧助手微调'
                : '人机分工详情与微调'
            }}
          </summary>
          <div class="row wrap">
            <div class="kicker"><Sparkles />人机分工</div>
            <select
              v-if="drafts.length"
              class="auto ml"
              aria-label="选择分工方案"
              :value="plan?.id"
              @change="ws.selectPlan(($event.target as HTMLSelectElement).value)"
            >
              <option v-for="v in drafts" :key="v.id" :value="v.id">
                {{ v.title }} · {{ v.status === 'draft' ? '草稿' : '已定版' }}
              </option>
            </select>
          </div>
          <h2>{{ plan?.title || '以现有岗位的人工处理方式作为参照' }}</h2>
          <p v-if="!plan">可生成三套候选方案，核对差异后再决定是否建稿。</p>
          <p v-else>
            {{ fixed.length ? '对照方案 · ' + fixed.at(-1)?.title : '尚未建立参照方案' }}　{{
              plan.status === 'draft' ? '可通过对话修改' : '已定版'
            }}
          </p>
          <div v-for="r in c.rules" :key="r.id" class="key-value">
            <b>{{ r.task_type }}</b>
            <div v-if="plan">
              <template
                v-for="a in plan.config.task_allocations.filter((x) => x.task_type === r.task_type)"
                :key="a.task_type"
              >
                <strong v-if="a.ai_share"
                  >AI 处理 {{ Number((a.ai_share * 100).toFixed(1)) }}%</strong
                >
                <span v-if="a.ai_share"> · {{ role(a.role_id) }}接手异常任务</span>
                <span v-else>{{ role(a.role_id) }}处理</span>
                <span
                  v-for="v in plan.config.review_rules.filter(
                    (x) =>
                      x.required &&
                      (['all', r.task_type].includes(x.trigger) ||
                        (a.ai_share > 0 &&
                          ['ai_handled', 'ai_task:' + r.task_type].includes(x.trigger))),
                  )"
                  :key="v.name"
                >
                  · {{ role(v.reviewer_role_id) }}复核</span
                >
              </template>
            </div>
            <div v-else>
              {{ role(r.role_id) }}负责 ·
              {{ r.human_only || !r.ai_allowed ? '仅限人工' : '可评估 AI 参与' }}
            </div>
          </div>
          <div class="people">
            <span v-for="r in c.roles" :key="r.id"
              >{{ r.name }} ·
              {{ plan?.config.role_capacities[r.id] ?? c.capacities[r.id] }} 人</span
            >
          </div>
          <div class="row wrap actions">
            <button v-if="!fixed.length" class="primary" :disabled="disabled" @click="compareHuman">
              定版人工参照，请 AI 设计试点
            </button>
            <button
              v-if="plan?.status === 'frozen'"
              class="btn"
              @click="makePlan(trialName(), plan.id)"
              :disabled="disabled"
            >
              复制为新草稿
            </button>
            <button v-else class="btn" @click="discuss()"><MessageSquareText />描述分工要求</button>
          </div>
        </details>
      </section>
    </template>
    <DocPreview
      v-if="preview"
      :id="preview.id"
      :locator="preview.loc"
      @close="preview = undefined"
    />
  </div>
</template>
