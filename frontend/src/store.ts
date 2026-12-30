import { capacityLabel, describeRun, readFrozenPlans, planLabel } from './domain/planLabel';
import { applyTheme, DEFAULT_THEME, type WorkbenchTheme } from './domain/theme';
import { defineStore } from 'pinia';
import { importLoads, type Load } from './domain/loads';
import { ref, computed, reactive, watch } from 'vue';
import {
  all,
  api,
  post,
  patch,
  CODEX_DEFAULT_MODEL,
  type ActiveModel,
  type Inputs,
  type User,
  type Topic,
  type Project,
  type Report,
  type Doc,
  type Model,
  type PlanHead,
  type Plan,
  type Trial,
  type Comparison,
  type ChatMessage,
} from './api';

// Keep in sync with assistant.bundles.config_fingerprint.
function configFingerprint(model: Model, config: Plan['config']) {
  const sorted = (rows: unknown[][]) => rows.map((row) => JSON.stringify(row)).sort();
  return JSON.stringify([
    sorted(Object.entries({ ...model.content.capacities, ...config.role_capacities })),
    sorted(
      config.task_allocations.map((a) => [
        a.task_type,
        a.handler_type,
        a.role_id ?? '',
        a.ai_share,
      ]),
    ),
    sorted(config.review_rules.map((r) => [r.reviewer_role_id, r.trigger, r.required])),
  ]);
}

export const useApp = defineStore('session', () => {
  const theme = ref<WorkbenchTheme>(DEFAULT_THEME);
  function setTheme(next: WorkbenchTheme) {
    theme.value = applyTheme(next);
  }

  const user = ref<User | null>(null),
    projects = ref<Project[]>([]),
    notice = ref(''),
    error = ref(false),
    activeModel = ref<ActiveModel>(),
    modelPicker = ref(false),
    provider = computed(() => activeModel.value?.provider ?? 'offline'),
    activeModelLabel = computed(() => {
      const active = activeModel.value;
      if (!active) return '未连接';
      if (active.provider === 'offline') return '离线模式';
      const { model, display_name, presets } = active;
      if (model === CODEX_DEFAULT_MODEL || display_name === CODEX_DEFAULT_MODEL) {
        return (
          presets.find((p) => p.family === 'gpt')?.model_options?.[0]?.label || 'GPT-6.3 Astra'
        );
      }
      for (const preset of presets) {
        const option = preset.model_options?.find((o) => o.id === model);
        if (option) return option.label;
      }
      return display_name || model || '未连接';
    }),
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
    const status = await api<{
      engine: string;
      orchestrator?: string;
    }>('/health');
    engine.value = status.engine;
    orchestrator.value = status.orchestrator || 'direct';
    const profile = await api<User>('me');
    activeModel.value = await api<ActiveModel>('me/model');
    user.value = profile;
    await load();
  }
  watch(user, (profile) => {
    if (!profile) {
      activeModel.value = undefined;
      modelPicker.value = false;
    }
  });
  return {
    theme,
    setTheme,
    user,
    projects,
    notice,
    error,
    provider,
    activeModel,
    activeModelLabel,
    modelPicker,
    orchestrator,
    engine,
    tell,
    fail,
    init,
    load,
  };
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
    attachedIds = ref<string[]>([]),
    guided = ref(true),
    answering = ref(false);
  const comparisonCategory = ref('');
  const readyDocs = computed(() => docs.value.filter((d) => d.status === 'ready'));
  watch(
    readyDocs,
    (next, prev) => {
      const available = new Set(next.map((d) => d.id));
      const latest = next.filter(
        (d) => !next.some((other) => other.name === d.name && other.version > d.version),
      );
      const added = latest.filter((d) => !prev.some((old) => old.id === d.id));
      attachedIds.value = [
        ...added.map((d) => d.id),
        ...attachedIds.value.filter(
          (id) =>
            available.has(id) && !added.some((d) => d.name === prev.find((x) => x.id === id)?.name),
        ),
      ].slice(0, 12);
    },
    { flush: 'sync' },
  );
  const csvFiles = computed(() => readyDocs.value.filter((d) => /\.csv$/i.test(d.name)));
  function blankSetup() {
    return {
      modelId: '',
      selectedPlans: [] as string[],
      baselineId: '',
      seed: 42,
      hours: '' as number | '',
      cost: '' as number | '',
      aiCost: '' as number | '',
      loads: [] as Load[],
      csvSource: '',
      sourceId: '',
      snapshotId: '',
      inputsConfirmed: false,
      setupMode: false,
      dirty: false,
      importing: false,
      attempted: '',
      csvError: '',
      planKey: '',
      basis: '',
    };
  }
  const compareSetup = reactive(blankSetup());
  const s = compareSetup;
  const choices = computed(() =>
    plans.value
      .filter((p) => p.status === 'frozen' && p.model_version_id === s.modelId)
      .sort((a, b) => a.created_at.localeCompare(b.created_at)),
  );
  const frozenPlans = computed(() =>
    plans.value
      .filter((p) => p.status === 'frozen')
      .sort((a, b) => b.created_at.localeCompare(a.created_at)),
  );
  // Share the same config-based names between the sidebar and comparison setup.
  const visiblePlans = computed(() => {
    const recent = frozenPlans.value.slice(0, 4);
    const selected = plan.value;
    if (selected?.status === 'frozen' && !recent.some((p) => p.id === selected.id))
      return [...recent.slice(0, 3), selected];
    return recent;
  });
  const labelPlans = computed(() => [
    ...visiblePlans.value,
    ...choices.value,
    ...plans.value.filter((p) => p.model_version_id === modelId.value),
  ]);
  const checks = ref<Record<string, { config: Plan['config'] }>>({});
  let defaultsPending = false;
  watch(
    () => [...new Set(labelPlans.value.map((p) => p.id + ':' + p.revision))].sort().join(),
    async (key, _, cleanup) => {
      checks.value = {};
      if (!key) return;
      let live = true;
      cleanup(() => (live = false));
      const ids = new Set(labelPlans.value.map((p) => p.model_version_id));
      await Promise.allSettled(
        Array.from(ids, async (id) => {
          const model = await api<{ plan_checks: typeof checks.value }>('models/' + id);
          if (!live) return;
          Object.assign(checks.value, model.plan_checks);
          if (defaultsPending && id === s.modelId) selectDefaults();
        }),
      ); // Keep original titles if a model is unavailable.
    },
  );
  function hasPlanConfig(id: string | undefined, config: Plan['config']) {
    const m = models.value.find((m) => m.id === id);
    if (!m) return false;
    const key = configFingerprint(m, config);
    return plans.value.some(
      (p) =>
        p.model_version_id === id &&
        checks.value[p.id] &&
        configFingerprint(m, checks.value[p.id].config) === key,
    );
  }
  function choiceTitle(p: PlanHead) {
    const config = checks.value[p.id]?.config;
    const m = models.value.find((m) => m.id === p.model_version_id);
    const l = planLabel(p.title, config, [], capacityLabel(config, m?.content));
    return [l.title, l.badge].filter(Boolean).join(' · ');
  }
  let changing = false;
  let request = 0;
  function invalidate() {
    s.snapshotId = '';
    s.inputsConfirmed = false;
    s.basis = '';
  }
  watch(
    () => [s.seed, s.hours, s.cost, s.aiCost, s.loads],
    () => {
      if (changing) return;
      s.dirty = true;
      invalidate();
    },
    { deep: true, flush: 'sync' },
  );
  watch(
    () => [...s.selectedPlans],
    (ids) => {
      defaultsPending = false;
      if (!ids.includes(s.baselineId)) s.baselineId = ids[0] || '';
      invalidate();
    },
    { flush: 'sync' },
  );
  function selectDefaults() {
    const m = models.value.find((m) => m.id === s.modelId);
    if (!m || choices.value.some((p) => !checks.value[p.id])) return;
    const seen = new Set<string>();
    const unique = choices.value.filter((p) => {
      const key = configFingerprint(m, checks.value[p.id].config);
      if (seen.has(key)) return false;
      seen.add(key);
      return true;
    });
    const defaults = unique.slice(0, 4);
    const base = unique.find((p) => /人工|参照|基线/.test(p.title)) || defaults[0];
    if (base && !defaults.includes(base)) defaults[3] = base;
    s.selectedPlans = defaults.map((p) => p.id);
    s.baselineId = base?.id || '';
  }
  function initCompare(id = modelId.value, setup = s.setupMode || !trial.value) {
    if (s.modelId !== id) {
      changing = true;
      request++;
      Object.assign(s, blankSetup(), { modelId: id });
      const rules = models.value.find((m) => m.id === id)?.content.rules || [];
      s.loads = [...new Set(rules.map((r) => r.task_type))].map((task_type) => ({
        task_type,
        count: '',
        base_human_minutes: '',
        review_minutes: '',
        base_ai_minutes: '',
        error: '',
        enabled: rules
          .filter((r) => r.task_type === task_type)
          .every((r) => r.ai_allowed && !r.human_only),
      }));
      changing = false;
    }
    const key = choices.value.map((p) => p.id).join(',');
    if (key !== s.planKey) {
      s.planKey = key;
      s.selectedPlans = [];
      // Plan summaries omit configs. Wait for plan_checks unless the user selects first.
      defaultsPending = true;
      selectDefaults();
    }
    s.setupMode = setup;
  }
  async function readTable(auto = false) {
    const d = csvFiles.value.find((x) => x.id === s.sourceId);
    if (!d || s.importing || (auto && (s.dirty || s.inputsConfirmed || s.attempted === d.id)))
      return;
    const token = ++request;
    s.importing = true;
    s.attempted = d.id;
    s.csvError = '';
    try {
      const data = await importLoads(d, s.loads);
      if (token !== request || s.sourceId !== d.id || (auto && (s.dirty || s.inputsConfirmed)))
        return;
      changing = true;
      invalidate();
      Object.assign(s, data, { csvSource: d.name + ' V' + d.version, dirty: false });
    } catch (e) {
      if (token === request) s.csvError = (e as Error).message;
    } finally {
      changing = false;
      if (token === request) s.importing = false;
    }
  }
  watch(
    () => [s.setupMode, s.modelId, csvFiles.value],
    () => {
      if (!s.setupMode || !s.modelId || !csvFiles.value.length) return;
      if (!csvFiles.value.some((d) => d.id === s.sourceId)) s.sourceId = csvFiles.value[0].id;
      void readTable(true);
    },
  );
  function acceptInputs(id: string, v: Inputs) {
    changing = true;
    s.hours = v.duration_minutes / 60;
    s.seed = 42;
    s.cost = v.hourly_rate ?? '';
    s.aiCost = v.ai_price ?? '';
    s.loads = s.loads.map((row) => {
      const t = v.tasks.find((t) => t.task_type === row.task_type)!;
      return {
        ...row,
        count: t.count,
        base_human_minutes: t.human_minutes,
        base_ai_minutes: t.ai_minutes ?? '',
        error: t.handoff_percent ?? '',
        review_minutes: t.review_minutes ?? 0,
      };
    });
    changing = false;
    Object.assign(s, {
      dirty: true,
      snapshotId: id,
      inputsConfirmed: true,
      basis: v.basis,
      csvSource: '',
      csvError: '',
    });
  }
  const inputsReady = computed(
    () =>
      s.inputsConfirmed ||
      (Number.isInteger(s.seed) &&
        s.seed >= 0 &&
        Number.isInteger(s.hours) &&
        +s.hours >= 1 &&
        +s.hours <= 24 &&
        s.cost !== '' &&
        s.cost >= 0 &&
        s.aiCost !== '' &&
        s.aiCost >= 0 &&
        s.loads.some((t) => +t.count > 0) &&
        s.loads.every(
          (t) =>
            Number.isInteger(t.count) &&
            +t.count >= 0 &&
            +t.count <= 2000 &&
            +t.base_human_minutes > 0 &&
            t.review_minutes !== '' &&
            t.review_minutes >= 0 &&
            (!t.enabled ||
              (+t.base_ai_minutes > 0 && t.error !== '' && t.error >= 0 && t.error <= 100)),
        )),
  );
  const compareStatus = computed(() => {
    if (!s.setupMode && trial.value) return trial.value.status;
    if (choices.value.length < 2) return 'needs_plans';
    if (s.importing || s.selectedPlans.length < 2 || !s.baselineId || !inputsReady.value)
      return 'incomplete';
    return 'ready';
  });
  const compareLabel = computed(() => {
    switch (compareStatus.value) {
      case 'needs_plans':
        return '返回补充方案';
      case 'ready':
        return '启动仿真对比';
      case 'running':
      case 'queued':
        return '仿真进行中…';
      case 'completed':
        return '查看追因复盘';
      case 'failed':
      case 'partial_failed':
        return '查看失败原因并重试';
      default:
        return '整理 / 补全运行条件';
    }
  });
  async function launch(saveOnly = false) {
    if (busy.value || answering.value || compareStatus.value !== 'ready') return;
    busy.value = true;
    try {
      if (!s.snapshotId) {
        const workloads = s.loads.map(({ error, enabled, ...t }) => ({
          ...t,
          business_category: t.task_type,
          base_ai_minutes: enabled ? t.base_ai_minutes : t.base_human_minutes,
          ai_error_rate: enabled ? Number(error) / 100 : 0,
        }));
        const snap = await post<{ id: string }>(root.value + '/snapshots', {
          model_version_id: s.modelId,
          conditions: {
            seed: s.seed,
            workloads,
            horizon_minutes: +s.hours * 60,
            unit_costs: { human_hourly_cost: s.cost, default_ai_unit_cost: s.aiCost },
            extra_conditions: {
              topic: project.value?.draft,
              source: s.csvSource ? s.csvSource + (s.dirty ? '（已调整）' : '') : '手动输入',
            },
          },
        });
        s.snapshotId = snap.id;
        s.inputsConfirmed = true;
      }
      if (saveOnly) return;
      const row = await post<Trial>(root.value + '/experiments', {
        title: '方案对比 ' + (trials.value.length + 1),
        model_version_id: s.modelId,
        plan_version_ids: s.selectedPlans,
        baseline_plan_version_id: s.baselineId,
        snapshot_id: s.snapshotId,
      });
      await selectTrial(row.id);
      s.setupMode = false;
    } finally {
      busy.value = false;
    }
  }
  const liveDraft = ref<Topic>(),
    saveError = ref(false);
  const model = computed(() => models.value.find((x) => x.id === modelId.value));
  const root = computed(() => 'projects/' + project.value?.id);
  const projectReports = ref<Pick<Report, 'id' | 'project_id' | 'experiment_id'>[]>([]);
  const reportCount = computed(() => projectReports.value.length);
  let reportRequest = 0;
  async function refreshReportCount() {
    const id = project.value?.id;
    if (!id) return;
    const request = ++reportRequest;
    try {
      const rows = await all<Pick<Report, 'id' | 'project_id' | 'experiment_id'>>('me/reports');
      if (request === reportRequest) projectReports.value = rows.filter((r) => r.project_id === id);
    } catch {
      if (request === reportRequest) projectReports.value = [];
    }
  }
  const completedSteps = computed(() => {
    const topic = project.value?.draft;
    return [
      !!(
        topic?.question.trim() &&
        topic.scenario.trim() &&
        topic.goals.length &&
        topic.evaluation.length
      ),
      models.value.some((m) => m.status === 'confirmed'),
      frozenPlans.value.filter((p) => p.model_version_id === modelId.value).length >= 2,
      trials.value.some((t) => t.status === 'completed'),
      reportCount.value > 0,
    ];
  });
  let version = 0;
  const next = () => ++version;
  function clear() {
    next();
    reportRequest++;
    projectReports.value = [];
    conversation.value = [];
    attachedIds.value = [];
    request++;
    changing = true;
    Object.assign(s, blankSetup());
    changing = false;
    answering.value = false;
    guided.value = true;
    evidenceFilter.value = {};
    comparisonCategory.value = '';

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
    void refreshReportCount();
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
  const trialPlans = ref<Record<string, Plan>>({});
  const trialModel = computed(
    () => models.value.find((m) => m.id === trial.value?.model_version_id)?.content,
  );
  watch(
    () => trial.value?.id,
    async (id, _, cleanup) => {
      let active = true;
      cleanup(() => (active = false));
      trialPlans.value = {};
      if (!id || !trial.value) return;
      const plans = await readFrozenPlans(trial.value);
      if (active) trialPlans.value = plans;
    },
  );
  function runLabel(
    id: string,
    title: string,
    actuals?: { target_share: number | null; task_type: string }[],
  ) {
    const t = trial.value;
    const r = t?.runs.find((r) => r.id === id);
    return t && r
      ? describeRun(t, r, trialPlans.value[id], trialModel.value, actuals)
      : { title, badge: '', subtitle: '' };
  }
  function runTitle(id: string, title: string) {
    const label = runLabel(id, title);
    return [label.title, label.badge].filter(Boolean).join(' · ');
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
  async function refresh(target: { type: string; id: string; plan_ids?: string[] }) {
    if (target.type === 'plan_bundle') {
      plans.value = await all<PlanHead>(root.value + '/plans');
      modelId.value = target.id;
      if (target.plan_ids?.length) await selectPlan(target.plan_ids[0]);
    }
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
    reportCount,
    projectReports,
    refreshReportCount,
    completedSteps,
    frozenPlans,
    visiblePlans,
    guided,
    answering,
    conversation,
    attachedIds,
    readyDocs,
    compareSetup,
    choices,
    hasPlanConfig,
    initCompare,
    readTable,
    csvFiles,
    acceptInputs,
    compareStatus,
    compareLabel,
    launch,
    evidenceFilter,
    comparisonCategory,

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
    trialPlans,
    trialModel,
    runLabel,
    runTitle,
    choiceTitle,
    refresh,
  };
});
