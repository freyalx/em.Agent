export type User = { user_id: string; email: string; nickname: string };
export type Topic = {
  question: string;
  scenario: string;
  goals: string[];
  evaluation: string[];
  constraints: string[];
};
type Versioned = { id: string; revision: number; saved_at: string };
export type Project = Versioned & { name: string; step: number; draft: Topic };
export type Doc = {
  id: string;
  name: string;
  status: string;
  size: number;
  version: number;
  error: string | null;
};
export type Rule = {
  id: string;
  task_type: string;
  role_id: string;
  description: string;
  human_only: boolean;
  ai_allowed: boolean;
  ai_reviewer_id?: string | null;
  manual_basis: string;
};
export type Content = {
  summary: string;
  roles: { id: string; name: string; description: string }[];
  capacities: Record<string, number>;
  rules: Rule[];
  workflow: { steps: string[]; edges: { source: string; target: string; condition: string }[] };
  evidence: { rule_id: string; document_id: string; locator: string; quote: string }[];
  assumptions: string[];
  unresolved: string[];
};
export type Model = Versioned & {
  version: number;
  content: Content;
  status: string;
  issues: string[];
};
export type PlanHead = Versioned & {
  title: string;
  model_version_id: string;
  series_id: string;
  created_at: string;
  change_note: string;
  status: string;
  version: number | null;
};
export type Plan = PlanHead & {
  config: {
    role_capacities: Record<string, number>;
    task_allocations: {
      task_type: string;
      handler_type: string;
      role_id: string | null;
      ai_share: number;
      ai_model_version?: string | null;
      ai_unit_cost?: number | null;
    }[];
    review_rules: { name: string; trigger: string; reviewer_role_id: string; required: boolean }[];
    notes: Record<string, unknown>;
    assumptions: string[];
  };
};
export type Run = {
  started_at?: string | null;
  id: string;
  execution?: {
    engine: 'mock' | 'agentsociety2';
    reused_from_run_id?: string | null;
    version?: string;
    steps?: number;
    events?: number;
  } | null;
  engine_run_id?: string | null;
  plan_title: string;
  plan_version_id: string;
  is_baseline: boolean;
  status: string;
  failure_reason?: string;
};
export type Trial = {
  parent_experiment_id?: string | null;
  id: string;
  snapshot_id: string;
  baseline_plan_version_id: string | null;
  title: string;
  model_version_id: string;
  status: string;
  created_at: string;
  total_runs: number;
  completed_runs: number;
  runs: Run[];
  snapshot?: {
    conditions: {
      extra_conditions?: {
        topic?: Topic;
        source?: string;
        priorities?: string[];
        prepared_for?: string[];
      };
      horizon_minutes: number;
      unit_costs?: {
        human_hourly_cost?: number | null;
        default_ai_unit_cost?: number | null;
        currency: string;
      };
      seed: number;
      workloads: {
        task_type: string;
        count: number;
        base_human_minutes: number;
        base_ai_minutes: number;
        ai_error_rate: number;
        review_minutes: number;
      }[];
    };
  };
  single_change?: { path: string; old_value: unknown; new_value: unknown; reason: string };
  project_id: string;
};
export type ExperimentReview = {
  experiment_id: string;
  status: 'verified' | 'returned';
  basis: string;
  roles: { role: string; summary: string; elapsed_ms: number | null }[];
  checkpoints: Record<string, { reused: boolean; dependencies: Record<string, string> }>;
  remediation: { recheck: string[]; reusable: string[] };
  feedback: { stage: string; owner: string; reason: string }[];
  history?: {
    values: {
      metric: string;
      unit: string;
      actual: number;
      estimate: number;
      relative_error: number | null;
    }[];
  };
  calibration_note?: string;
};
export type Metric = {
  metric_key: string;
  time_bucket: string;
  business_category: string;
  value: number | null;
  unit: string;
  sample_count: number;
  calculation_basis: string;
  missing_reason: string | null;
};
type Series = {
  run_id: string;
  plan_title: string;
  plan_version_id: string;
  metrics: Metric[];
  is_baseline: boolean;
};
export type Comparison = {
  summary: Series[];
  trends: Series[];
  category_breakdown: Series[];
  available_business_categories: string[];
  available_time_buckets: string[];
  stage_distribution: {
    staffing?: {
      people: number;
      scheduled_minutes: number;
      human_minutes: number;
      after_hours_minutes: number;
      shift_payroll: number | null;
      ai_charge: number | null;
      shift_budget: number | null;
      currency: string;
    } | null;
    run_id: string;
    plan_title: string;
    stages: {
      stage: string;
      event_count: number;
      total_wait_minutes: number;
      human_ops: number;
      total_work_minutes: number;
      actor_roles: string[];
      longest_wait_task_id?: string | null;
      longest_wait_minutes: number;
    }[];
  }[];
};
export type Report = {
  experiment_id?: string;
  run_ids?: string[];
  id: string;
  title: string;
  project_id: string;
  created_at: string;
  body: string;
};
export type Inputs = {
  duration_minutes: number;
  tasks: {
    task_type: string;
    count: number;
    human_minutes: number;
    ai_minutes: number | null;
    handoff_percent: number | null;
    review_minutes: number | null;
  }[];
  hourly_rate: number | null;
  ai_price: number | null;
  priorities: string[];
  basis: string;
};
export type Card = {
  receipt?: { target: { type: string; id: string } } | null;
  target_id?: string;

  id: string;
  kind: string;
  base_revision: number | null;
  old_value: unknown;
  proposed: unknown;
  edited: unknown;
  reason: string;
  status: string;
};
export type WorkflowStep = {
  name: string;
  type?: string;
  status: 'running' | 'failed' | 'done';
  duration_ms: number;
  summary?: string;
};
export type WorkflowTrace = {
  name?: string;
  transitions?: WorkflowStep[];
  provider: string;
  version: string;
  plan: string[];
  steps: WorkflowStep[];
};
export type ReviewTeam = {
  engine: string;
  skill: string;
  accepted: boolean;
  trial_decision?: string;
  handoffs: { role: string; result: string }[];
};
export type ModelBudget = {
  requests: number;
  tokens: number | null;
  elapsed_ms: number;
};
export type ChatMessage = {
  context?: {
    team?: ReviewTeam;
    budget?: ModelBudget;
    workflow?: WorkflowTrace;
    latest_report_id?: string;
    comparison_plan_ids?: string[];
    model_id?: string;
    step?: number;
    experiment_id?: string;
    run_id?: string;
    comparison?: { business_category?: string; time_bucket?: string };
  };
  id: string;
  text: string;
  role: string;
  status: string;
  actions: Card[];
  citations: Record<string, string>[];
};
export const steps = ['提出问题', '业务建模', '方案共创', '模拟对比', '追因复盘'];
export const statuses: Record<string, string> = {
  draft: '草稿',
  confirmed: '已确认',
  frozen: '已定版',
  completed: '已完成',
  queued: '排队中',
  running: '进行中',
  failed: '失败',
  partial_failed: '部分失败',
  partially_failed: '部分失败',
};
export function date(value: string) {
  return new Date(value).toLocaleString('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  });
}
export const clone = <T>(v: T): T => JSON.parse(JSON.stringify(v));
export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
    public code?: string,
  ) {
    super(message);
  }
}
export async function api<T>(
  path: string,
  method = 'GET',
  data?: unknown,
  signal?: AbortSignal,
): Promise<T> {
  const opts: RequestInit = { method, credentials: 'same-origin', signal };
  if (data instanceof FormData) opts.body = data;
  else if (data !== undefined) {
    opts.body = JSON.stringify(data);
    opts.headers = { 'Content-Type': 'application/json' };
  }
  const r = await fetch(path === '/health' ? path : '/api/v1/' + path, opts);
  if (r.status === 204) return undefined as T;
  const value = await r.json().catch(() => null);
  if (!r.ok) {
    if (r.status === 401 && !path.startsWith('auth/')) window.dispatchEvent(new Event('expired'));
    const issues = value?.detail?.issues
      ?.map((x: string | { message: string }) => (typeof x === 'string' ? x : x.message))
      .join('，');
    throw new ApiError(
      r.status,
      [value?.message || '服务暂时不可用，请检查后端连接', issues].filter(Boolean).join('。'),
      value?.code,
    );
  }
  return value as T;
}
// Opt in only for reads. A failed write may already have committed.
export async function retryDatabaseRead<T>(
  read: () => Promise<T>,
  notify: (message: string) => void,
  active = () => true,
) {
  let delay = 1000;
  while (active()) {
    try {
      return await read();
    } catch (e) {
      if (!(e instanceof ApiError && e.status === 503 && e.code === 'database_unavailable'))
        throw e;
      if (!active()) return;
      notify('数据库暂时不可用，正在自动重试…');
      await new Promise((resolve) => setTimeout(resolve, delay));
      delay = Math.min(delay * 2, 5000);
    }
  }
}
export async function all<T>(path: string): Promise<T[]> {
  const items: T[] = [];
  for (let page = 1; ; page++) {
    const result = await api<{ items: T[]; total: number }>(
      path + (path.includes('?') ? '&' : '?') + 'page_size=100&page=' + page,
    );
    items.push(...result.items);
    if (!result.items.length || items.length >= result.total) return items;
  }
}
export const post = <T>(p: string, d?: unknown) => api<T>(p, 'POST', d);
export const patch = <T>(p: string, d: unknown) => api<T>(p, 'PATCH', d);
export const del = <T = void>(p: string) => api<T>(p, 'DELETE');
export function download(data: unknown, name: string) {
  const url = URL.createObjectURL(
    new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' }),
  );
  const link = document.createElement('a');
  link.href = url;
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export type ModelFamily = 'qwen' | 'deepseek' | 'gpt' | 'gemini' | 'claude' | 'custom';
export type ReasoningEffort =
  'auto' | 'none' | 'low' | 'medium' | 'high' | 'xhigh' | 'max' | 'ultra';
export type ModelOption = { id: string; label: string; badge?: string; note?: string };
export type EffortOption = { value: ReasoningEffort; label: string; short: string; hint: string };

// Older servers do not include per-provider options in the preset.
const legacyEfforts: EffortOption[] = [
  { value: 'auto', label: '默认', short: '默认', hint: '沿用接口默认策略' },
  { value: 'low', label: '低', short: '低', hint: '响应更快、消耗更低' },
  { value: 'medium', label: '中', short: '中', hint: '速度与推理深度均衡' },
  { value: 'high', label: '高', short: '高', hint: '适合复杂建模与方案推演' },
  { value: 'xhigh', label: '极高', short: '极高', hint: '长链路深度推理，耗时较长' },
];

export function effortOptions(preset?: ModelPreset) {
  return preset?.effort_options?.length ? preset.effort_options : legacyEfforts;
}

export function effortIndexFor(preset?: ModelPreset, value?: ReasoningEffort) {
  const options = effortOptions(preset);
  const selected = options.findIndex((option) => option.value === value);
  if (selected >= 0 && value !== 'auto') return selected;
  return Math.max(
    0,
    options.findIndex((option) => option.value === (preset?.default_effort ?? 'auto')),
  );
}

export function effortLabel(
  value?: ReasoningEffort,
  provider?: ActiveModel['provider'],
  family?: ActiveModel['family'],
  presets?: ModelPreset[],
) {
  if (provider === 'offline') return '';
  const preset = presets?.find((p) => p.family === (provider === 'codex_cli' ? 'gpt' : family));
  return effortOptions(preset)[effortIndexFor(preset, value)].short;
}
export const CODEX_DEFAULT_MODEL = 'GPT · Codex 默认';
export type ModelPreset = {
  family: ModelFamily;
  name: string;
  default_model: string;
  models: string[];
  model_options?: ModelOption[];
  effort_options?: EffortOption[];
  default_effort?: ReasoningEffort;
  api_url: string;
};
export type ActiveModel = {
  provider: 'http' | 'codex_cli' | 'offline';
  family: ModelFamily | 'offline';
  model: string;
  display_name: string;
  source: 'user_api' | 'server_http' | 'codex_cli' | 'offline';
  api_url: string;
  has_api_key: boolean;
  key_hint: string | null;
  codex_available: boolean;
  codex_model: string;
  reasoning_effort: ReasoningEffort;
  has_override: boolean;
  presets: ModelPreset[];
};
