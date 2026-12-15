import { defineStore } from 'pinia';
import { ref, computed } from 'vue';
import {
  all,
  api,
  post,
  patch,
  type User,
  type Topic,
  type Project,
  type Doc,
  type Model,
  type PlanHead,
  type Plan,
  type Trial,
  type Comparison,
  type ChatMessage,
} from './api';
export const useApp = defineStore('session', () => {
  const user = ref<User | null>(null),
    projects = ref<Project[]>([]),
    notice = ref(''),
    error = ref(false),
    provider = ref('offline'),
    orchestrator = ref('direct'),
    engine = ref('');
  let timeout: number;
  function tell(message: string, failed = false) {
    notice.value = message;
    error.value = failed;
    clearTimeout(timeout);
    timeout = window.setTimeout(() => (notice.value = ''), failed ? 6500 : 2800);
  }
  function fail(e: unknown) {
    tell(e instanceof Error ? e.message : String(e), true);
  }
  async function load() {
    projects.value = await all<Project>('projects');
  }
  async function init() {
    const status = await api<{ llm_provider: string; engine: string; orchestrator?: string }>(
      '/health',
    );
    provider.value = status.llm_provider;
    engine.value = status.engine;
    orchestrator.value = status.orchestrator || 'direct';
    user.value = await api<User>('me');
    await load();
  }
  return { user, projects, notice, error, provider, orchestrator, engine, tell, fail, init, load };
});
export const useWorkspace = defineStore('workspace', () => {
  const project = ref<Project>(),
    docs = ref<Doc[]>([]),
    models = ref<Model[]>([]),
    modelId = ref(''),
    plans = ref<PlanHead[]>([]),
    plan = ref<Plan>(),
    trials = ref<Trial[]>([]),
    trial = ref<Trial>(),
    comparison = ref<Comparison>(),
    runId = ref(''),
    saving = ref(false),
    busy = ref(false),
    ready = ref(false);
  const evidenceFilter = ref<Record<string, string | number>>({});
  const conversation = ref<ChatMessage[]>([]),
    selectedPlans = ref<string[]>([]),
    guided = ref(true),
    answering = ref(false);
  const comparisonCategory = ref('');
  const comparingNew = ref(false);
  const liveDraft = ref<Topic>(),
    saveError = ref(false);
  const model = computed(() => models.value.find((x) => x.id === modelId.value));
  const root = computed(() => 'projects/' + project.value?.id);
  let version = 0;
  const next = () => ++version;
  function clear() {
    next();
    conversation.value = [];
    selectedPlans.value = [];
    answering.value = false;
    guided.value = true;
    evidenceFilter.value = {};
    comparisonCategory.value = '';
    comparingNew.value = false;
    liveDraft.value = undefined;
    saveError.value = false;
    project.value = undefined;
    docs.value = [];
    models.value = [];
    modelId.value = '';
    plan.value = undefined;
    plans.value = [];
    trial.value = undefined;
    trials.value = [];
    comparison.value = undefined;
    runId.value = '';
    ready.value = false;
    saving.value = false;
    busy.value = false;
  }
  async function open(id: string) {
    clear();
    const gen = version;
    const prefix = 'projects/' + id;
    const [p, d, m, l, t] = await Promise.all([
      api<Project>(prefix),
      all<Doc>(prefix + '/documents'),
      all<Model>(prefix + '/models'),
      all<PlanHead>(prefix + '/plans'),
      all<Trial>(prefix + '/experiments'),
    ]);
    if (gen !== version) return;
    project.value = p;
    docs.value = d;
    models.value = m;
    modelId.value = m[0]?.id || '';
    plans.value = l;
    trials.value = t;
    const head = l.find((x) => x.model_version_id === m[0]?.id) || l[0];
    if (head) await selectPlan(head.id);
    if (gen !== version) return;
    if (t.length) await selectTrial(t[0].id);
    if (gen === version) ready.value = true;
  }
  async function changeProject(values: Partial<Project> & { clear_draft?: boolean }) {
    const current = project.value;
    if (!current) return;
    const row = await patch<Project>(root.value, {
      expected_revision: current.revision,
      ...values,
    });
    if (current.id !== project.value?.id) return;
    project.value = row;
    const app = useApp();
    app.projects = [row, ...app.projects.filter((p) => p.id !== row.id)];
  }
  async function upload(file: File) {
    const form = new FormData();
    form.set('file', file);
    const doc = await post<Doc>(root.value + '/documents', form);
    docs.value = [doc, ...docs.value];
    return doc;
  }
  function setModel(row: Model) {
    models.value = [row, ...models.value.filter((x) => x.id !== row.id)].sort(
      (a, b) => b.version - a.version,
    );
    modelId.value = row.id;
  }
  async function selectPlan(id: string) {
    const gen = version;
    const row = await api<Plan>('plans/' + id);
    if (gen === version) setPlan(row);
  }
  function setPlan(row: Plan) {
    plan.value = row;
    plans.value = [row, ...plans.value.filter((x) => x.id !== row.id)];
  }
  let lastTrialRequest = 0;
  async function selectTrial(id: string) {
    const request = ++lastTrialRequest;
    const gen = version;
    const [row, metrics] = await Promise.all([
      api<Trial>('experiments/' + id),
      api<Comparison>('experiments/' + id + '/comparison'),
    ]);
    if (gen !== version || request !== lastTrialRequest) return;
    trial.value = row;
    comparison.value = metrics;
    trials.value = [row, ...trials.value.filter((x) => x.id !== row.id)].sort((a, b) =>
      b.created_at.localeCompare(a.created_at),
    );
    if (!row.runs.some((x) => x.id === runId.value))
      runId.value = (row.runs.find((x) => !x.is_baseline) || row.runs[0])?.id || '';
  }
  async function refresh(target: { type: string; id: string }) {
    if (target.type === 'project') project.value = await api<Project>(root.value);
    if (target.type === 'model') setModel(await api<Model>('models/' + target.id));
    if (target.type === 'plan') await selectPlan(target.id);
    if (target.type === 'experiment') {
      plans.value = await all<PlanHead>(root.value + '/plans');
      await selectTrial(target.id);
    }
  }
  return {
    project,
    guided,
    answering,
    conversation,
    selectedPlans,
    evidenceFilter,
    comparisonCategory,
    comparingNew,
    liveDraft,
    saveError,
    docs,
    models,
    modelId,
    model,
    plans,
    plan,
    trials,
    trial,
    comparison,
    runId,
    root,
    ready,
    saving,
    busy,
    open,
    clear,
    changeProject,
    upload,
    setModel,
    selectPlan,
    setPlan,
    selectTrial,
    refresh,
  };
});
