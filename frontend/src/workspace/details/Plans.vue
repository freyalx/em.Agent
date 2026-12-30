<script setup lang="ts">
import PlanComparison from '../PlanComparison.vue';
import { ref, computed, watch } from 'vue';
import {
  Layers,
  Plus,
  Check,
  Settings,
  Target,
  ShieldCheck,
  UsersRound,
  History,
  Download,
  Copy,
  FileText,
  Minus,
  LockKeyhole,
  Save,
} from '@lucide/vue';
import { clone, date, api, post, patch, download, type Plan, type Model } from '../../api';
import { useApp, useWorkspace } from '../../store';
import Modal from '../../components/Modal.vue';
const emit = defineEmits<{ move: [n: number] }>();
const ws = useWorkspace(),
  app = useApp();
const plan = ref<Plan>(),
  tab = ref(0),
  modal = ref(''),
  name = ref(''),
  mid = ref(''),
  error = ref(''),
  working = ref(false);
const available = computed(() => ws.models.filter((x) => x.status === 'confirmed'));
const model = computed(
  () => available.value.find((m) => m.id === plan.value?.model_version_id) || available.value[0],
);
const locked = computed(() => plan.value?.status === 'frozen');
const versions = computed(() => ws.plans.filter((x) => x.model_version_id === model.value?.id));
const latest = computed(() =>
  [...versions.value].sort((a, b) => a.created_at.localeCompare(b.created_at)),
);
const dirty = computed(() => JSON.stringify(plan.value) !== JSON.stringify(ws.plan));
watch(
  () => ws.plan,
  (v) => {
    plan.value = v && clone(v);
  },
  { immediate: true },
);
function config(m: Model) {
  const roles = m.content.capacities;
  return {
    role_capacities: roles,
    task_allocations: m.content.rules.map((r) => ({
      task_type: r.task_type,
      handler_type: 'human',
      role_id: r.role_id,
      ai_share: 0,
    })),
    review_rules: [],
    notes: {},
    assumptions: m.content.assumptions,
  };
}
async function flush() {
  if (!dirty.value || locked.value || !plan.value) return;
  if (working.value) throw Error('正在保存方案');
  const p = plan.value;
  working.value = true;
  ws.saving = true;
  try {
    ws.setPlan(
      await patch<Plan>('plans/' + p.id, {
        expected_revision: p.revision,
        title: p.title,
        config: p.config,
        change_note: p.change_note,
      }),
    );
  } finally {
    working.value = false;
    ws.saving = false;
  }
}
async function choose(id: string) {
  await flush();
  await ws.selectPlan(id);
  tab.value = 0;
  modal.value = '';
}
async function open(createNew: boolean) {
  await flush();
  modal.value = createNew ? '新建方案' : '另存为新版本';
  mid.value = available.value.find((m) => m.id === ws.modelId)?.id || model.value!.id;
  name.value = createNew ? '' : plan.value!.title;
  error.value = '';
}
async function create() {
  working.value = true;
  error.value = '';
  try {
    const payload =
      modal.value === '新建方案'
        ? {
            title: name.value.trim(),
            model_version_id: mid.value,
            config: config(available.value.find((m) => m.id === mid.value)!),
          }
        : { title: name.value.trim(), previous_version_id: plan.value!.id };
    ws.setPlan(await post<Plan>(ws.root + '/plans', payload));
    modal.value = '';
    tab.value = 0;
  } catch (e) {
    error.value = (e as Error).message;
  } finally {
    working.value = false;
  }
}
function allowed(task: string) {
  return model
    .value!.content.rules.filter((r) => r.task_type === task)
    .every((r) => r.ai_allowed && !r.human_only);
}
function share(i: number, n: number) {
  const config = plan.value!.config;
  const t = config.task_allocations[i];
  t.ai_share = n;
  t.handler_type = n === 0 ? 'human' : n === 1 ? 'ai' : 'hybrid';
  const trigger = 'ai_task:' + t.task_type;
  const reviewers = new Set(
    model
      .value!.content.rules.filter((r) => r.task_type === t.task_type && r.ai_reviewer_id)
      .map((r) => r.ai_reviewer_id!),
  );
  if (!reviewers.size) return;
  config.review_rules = config.review_rules.filter((r) => r.trigger !== trigger);
  for (const required of reviewers)
    if (
      n &&
      !config.review_rules.some(
        (r) =>
          r.required &&
          r.reviewer_role_id === required &&
          ['ai_handled', 'all', t.task_type].includes(r.trigger),
      )
    ) {
      config.review_rules.push({
        name: t.task_type + ' · AI 复核',
        trigger,
        reviewer_role_id: required,
        required: true,
      });
    }
}
function requiredReview(trigger: string) {
  return (
    trigger.startsWith('ai_task:') &&
    model.value!.content.rules.some((r) => r.task_type === trigger.slice(8) && r.ai_reviewer_id)
  );
}
function toggleReview() {
  const rules = plan.value!.config.review_rules;
  if (rules.length)
    plan.value!.config.review_rules = rules.filter((r) => requiredReview(r.trigger));
  else
    rules.push({
      name: '人工复核',
      trigger: 'ai_handled',
      reviewer_role_id: model.value!.content.roles.at(-1)!.id,
      required: true,
    });
}
async function save() {
  await flush();
  app.tell('草稿已保存');
}
async function freeze() {
  await flush();
  working.value = true;
  try {
    const p = plan.value!;
    ws.setPlan(
      await post<Plan>('plans/' + p.id + '/freeze', {
        expected_revision: p.revision,
      }),
    );
    modal.value = '';
    app.tell('方案已定版，可参与对比');
  } catch (e) {
    error.value = (e as Error).message;
  } finally {
    working.value = false;
  }
}
async function exportPlan() {
  await flush();
  download(await api('plans/' + plan.value!.id + '/export'), plan.value!.title + '.json');
}
async function next() {
  if (!plan.value) {
    if (model.value) await open(true);
    else app.tell('请先确认业务模型', true);
    return false;
  }
  if (!locked.value && plan.value) {
    modal.value = '确认定版';
    error.value = '';
    return false;
  }
  return !!plan.value;
}
defineExpose({ flush, next });
</script>
<template>
  <div class="stack">
    <div v-if="!model" class="empty panel">
      <Layers />
      <h3>请先确认业务模型</h3>
      <button class="primary" @click="emit('move', 2)">前往业务建模</button>
    </div>
    <template v-else>
      <PlanComparison :model="model" />
      <section class="panel row wrap model-band">
        <h3 class="row"><Layers />基于业务模型 V{{ model.version }}</h3>
        <small>业务场景 · {{ ws.project?.draft.scenario || '自定义' }}</small
        ><small class="truncate"
          >核心任务 · {{ model.content.rules.map((r) => r.task_type).join('、') }}</small
        ><button
          class="btn ml"
          @click="
            ws.modelId = model.id;
            emit('move', 2);
          "
        >
          查看业务模型
        </button>
      </section>
      <section class="panel">
        <div class="row wrap">
          <h3 class="row"><Layers />方案选择与版本</h3>
          <button class="row ml" @click="modal = '版本历史'"><History />版本历史</button
          ><button class="btn" @click="open(true)"><Plus />新建方案</button>
        </div>
        <div v-if="latest.length" class="plan-cards grid">
          <button
            v-for="p in latest"
            :key="p.id"
            class="option-card"
            :class="{ selected: p.id === plan?.id }"
            @click="choose(p.id)"
          >
            <h4 class="row">
              <Layers />{{ p.title }} <span class="radio ml"><Check /></span>
            </h4>
            <p v-if="p.change_note">{{ p.change_note }}</p>
            <div class="row">
              <small>{{ p.version ? '版本 V' + p.version : '编辑中' }}</small><small class="ml"
                >更新于 {{ date(p.saved_at) }}</small
              >
            </div>
          </button>
        </div>
        <p v-else class="muted">
          从已确认的业务模型创建一个方案，先保留人工基线，再另存不同的 AI 分工版本。
        </p>
      </section>
      <section v-if="plan" class="panel plan-editor">
        <div class="row wrap">
          <div class="tabs">
            <button
              v-for="(t, i) in ['方案配置', '方案说明与预期', '变更记录']"
              :key="t"
              :class="{ active: tab === i }"
              @click="tab = i"
            >
              <component :is="[Settings, FileText, History][i]" />{{ t }}
            </button>
          </div>
          <button class="btn ml" @click="open(false)"><Copy />另存为新版本</button
          ><button class="btn" @click="exportPlan"><Download />导出方案</button>
        </div>
        <fieldset :disabled="locked || working" v-if="tab === 0" class="grid plan-config">
          <div>
            <h3 class="row"><Target />任务分配 <em>*</em></h3>
            <div class="allocation" v-for="(task, i) in plan.config.task_allocations" :key="i">
              <b>{{ task.task_type }}</b><select
                :aria-label="task.task_type + '处理方式'"
                :disabled="!allowed(task.task_type)"
                :value="task.ai_share"
                @change="share(i, Number(($event.target as HTMLSelectElement).value))"
              >
                <option
                  v-for="n in [
                    ...new Set([0, 0.25, 0.5, 0.65, 0.75, 0.8, 0.9, 0.95, 1, task.ai_share]),
                  ].sort((a, b) => a - b)"
                  :key="n"
                  :value="n"
                >
                  {{ n ? 'AI 处理 ' + Math.round(n * 100) + '%' : '人工处理 100%' }}
                </option>
              </select>
              <select
                v-model="task.role_id"
                :title="task.handler_type === 'ai' ? 'AI 失败后接手的岗位' : '负责岗位'"
                aria-label="负责岗位"
              >
                <option v-for="r in model.content.roles" :value="r.id" :key="r.id">
                  {{ r.name }}
                </option>
              </select>
            </div>
          </div>
          <div>
            <h3 class="row">
              <ShieldCheck />人工审核
              <label class="row ml"
                ><input
                  type="checkbox"
                  :checked="!!plan.config.review_rules.length"
                  :disabled="plan.config.review_rules.some((r) => requiredReview(r.trigger))"
                  @change="toggleReview"
                />启用复核</label
              >
            </h3>
            <small v-if="plan.config.review_rules.some((r) => requiredReview(r.trigger))"
              >制度要求，已自动启用复核</small
            ><template v-if="plan.config.review_rules.length"
              ><div class="stack" v-for="(rule, i) in plan.config.review_rules" :key="i">
                <label
                  >审核范围<select v-model="rule.trigger" :disabled="requiredReview(rule.trigger)">
                    <option v-if="rule.trigger.startsWith('ai_task:')" :value="rule.trigger">
                      AI 经手的{{ rule.trigger.slice(8) }}
                    </option>
                    <option value="ai_handled">所有 AI 经手的任务</option>
                    <option value="all">全部任务</option>
                    <option
                      v-for="a in plan.config.task_allocations"
                      :key="a.task_type"
                      :value="a.task_type"
                    >
                      {{ a.task_type }}
                    </option>
                  </select></label
                ><label
                  >复核岗位<select
                    v-model="rule.reviewer_role_id"
                    :disabled="requiredReview(rule.trigger)"
                  >
                    <option v-for="role in model.content.roles" :value="role.id" :key="role.id">
                      {{ role.name }}
                    </option>
                  </select></label
                >
              </div></template
            >
            <p v-else class="hint">仅限人工的任务始终由人处理。这里可以另加复核环节。</p>
          </div>
          <div>
            <h3 class="row"><UsersRound />人员配置 <em>*</em></h3>
            <div class="row capacity" v-for="r in model.content.roles" :key="r.id">
              <b>{{ r.name }}</b>
              <div class="row spinner">
                <button
                  @click="
                    plan.config.role_capacities[r.id] = Math.max(
                      0,
                      (plan.config.role_capacities[r.id] ?? model.content.capacities[r.id]) - 1,
                    )
                  "
                >
                  <Minus /></button
                ><input
                  type="number"
                  min="0"
                  :value="plan.config.role_capacities[r.id] ?? model.content.capacities[r.id]"
                  @change="
                    plan.config.role_capacities[r.id] = Math.max(
                      0,
                      Math.floor(Number(($event.target as HTMLInputElement).value)),
                    )
                  "
                /><button
                  @click="
                    plan.config.role_capacities[r.id] =
                      (plan.config.role_capacities[r.id] ?? model.content.capacities[r.id]) + 1
                  "
                >
                  <Plus />
                </button>
              </div>
              <small>人</small>
            </div>
          </div>
          <div>
            <h3 class="row"><Layers />业务约束</h3>
            <p class="scope" v-for="r in model.content.rules" :key="r.id">
              <b>{{ r.task_type }}</b> ·
              {{
                !allowed(r.task_type)
                  ? '仅限人工'
                  : r.ai_reviewer_id
                    ? 'AI 经手后需' +
                      model.content.roles.find((x) => x.id === r.ai_reviewer_id)?.name +
                      '复核'
                    : '允许 AI 参与'
              }}
            </p>
          </div>
        </fieldset>
        <fieldset v-else-if="tab === 1" :disabled="locked || working" class="stack">
          <label>方案标题<input v-model="plan.title" /></label
          ><label>方案说明与预期<textarea v-model="plan.change_note" rows="6" /></label>
        </fieldset>
        <div v-else class="stack">
          <p v-for="v in versions.filter((v) => v.series_id === plan!.series_id)" :key="v.id">
            {{ date(v.saved_at) }} · {{ v.title }}{{ v.change_note ? ' · ' + v.change_note : '' }}
          </p>
        </div>
        <div class="row wrap">
          <span class="chip">{{
            locked ? '已定版 · V' + plan.version : dirty ? '未保存' : '草稿'
          }}</span><small v-if="locked">如需修改，请另存新版本。</small>
          <template v-else
            ><button class="btn ml" @click="save" :disabled="working"><Save />保存草稿</button
            ><button
              class="btn"
              @click="
                modal = '确认定版';
                error = '';
              "
            >
              <LockKeyhole />定版
            </button></template
          >
        </div>
      </section></template
    >
  </div>
  <Modal v-if="modal" :title="modal" @close="modal = ''">
    <div v-if="modal === '版本历史'" class="stack">
      <button class="btn" v-for="p in ws.plans" :key="p.id" @click="choose(p.id)">
        {{ p.title }} · {{ p.version ? 'V' + p.version : '草稿' }} ·
        {{ date(p.saved_at) }}
      </button>
    </div>
    <template v-else-if="modal === '确认定版'"
      ><p>定版后可参与对比，当前版本将转为只读。</p>
      <button class="primary" :disabled="working" @click="freeze">确认定版</button></template
    >
    <form v-else @submit.prevent="create">
      <label v-if="modal === '新建方案'"
        >业务模型<select v-model="mid">
          <option v-for="m in available" :key="m.id" :value="m.id">
            业务模型 V{{ m.version }}
          </option>
        </select></label
      ><label>方案名称<input v-model="name" required placeholder="如：标准工单优先使用 AI" /></label
      ><button class="primary" :disabled="!name.trim() || working">创建草稿</button>
    </form>
    <p class="error" v-if="error">{{ error }}</p></Modal
  >
</template>
