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
export type Model = Versioned & { version: number; content: Content; status: string; issues: string[] };
export type PlanHead = Versioned & {
  title: string;
  model_version_id: string;
  series_id: string;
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
  id: string;
  plan_title: string;
  plan_version_id: string;
  is_baseline: boolean;
  status: string;
  failure_reason?: string;
};
export type Trial = {
  id: string;
  title: string;
  model_version_id: string;
  status: string;
  created_at: string;
  total_runs: number;
  completed_runs: number;
  runs: Run[];
  project_id: string;
};
export type Metric = {
  metric_key: string;
  time_bucket: string;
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
  available_time_buckets: string[];
  stage_distribution: {
    run_id: string;
    plan_title: string;
    stages: { stage: string; event_count: number; total_wait_minutes: number; human_ops: number }[];
  }[];
};
export type Report = {
  id: string;
  title: string;
  project_id: string;
  created_at: string;
  body: string;
};
export type Card = {
  id: string;
  kind: string;
  base_revision: number | null;
  old_value: unknown;
  proposed: unknown;
  edited: unknown;
  reason: string;
  status: string;
};
export type ChatMessage = {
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
  ) {
    super(message);
  }
}
export async function api<T>(path: string, method = 'GET', data?: unknown): Promise<T> {
  const opts: RequestInit = { method, credentials: 'same-origin' };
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
    );
  }
  return value as T;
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
