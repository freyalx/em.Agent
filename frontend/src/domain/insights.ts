import { api, type Comparison, type Trial, type Metric } from '../api';
import { titles, metric, fmt, change } from './metrics';
const extra: Record<string, string> = {
  wait: '累计排队时间',
  review: '复核累计等待',
  work: '人工总工时',
  budget: '整班预算',
};
export const metricTitle = { ...titles, ...extra };
export function measures(trial: Trial, results: Comparison, category = '') {
  const initial = trial.snapshot?.conditions.extra_conditions;
  const subject = initial?.topic;
  const selected = subject?.evaluation.join(' ') || '';
  const matches: Record<string, RegExp> = {
    response_time_minutes: /时长|耗时|速度|办结时间|响应|时效/,
    human_operations: /操作|次数/,
    relative_human_load: /负担|工作量|负荷/,
    operating_cost: /费用|运营成本|开支|成本/,
    resolution_rate: /解决率|办结率/,
    review: /复核/,
    wait: /等待|排队/,
    work: /工时/,
    budget: /预算/,
  };
  const requested = initial?.priorities?.length
    ? initial.priorities
    : Object.keys(matches).filter((k) => matches[k].test(selected));
  const baseline = results.summary.find((r) => r.is_baseline);
  const rows = results.summary.filter((r) =>
    trial.runs.some((u) => u.id === r.run_id && u.status === 'completed'),
  );
  function read(row: (typeof rows)[number], key: string): Metric | undefined {
    if (category && !extra[key])
      return results.category_breakdown
        .find((r) => r.run_id === row.run_id)
        ?.metrics.find((m) => m.metric_key === key && m.business_category === category);
    if (!extra[key]) return metric(row, key);
    const stage = results.stage_distribution.find((s) => s.run_id === row.run_id);
    if (!stage?.stages.length || (category && key === 'budget')) return;
    const value =
      key === 'work'
        ? category
          ? stage.stages
              .filter((x) => x.stage === 'human' || x.stage === 'review')
              .reduce((s, t) => s + t.total_work_minutes, 0)
          : stage.staffing?.human_minutes
        : key === 'budget'
          ? stage.staffing?.shift_budget
          : stage.stages
              .filter((s) => key === 'wait' || s.stage === 'review')
              .reduce((s, t) => s + t.total_wait_minutes, 0);
    if (value == null) return;
    return {
      metric_key: key,
      value,
      unit: key === 'budget' ? stage.staffing!.currency : 'minutes',
      time_bucket: 'ALL',
      business_category: 'ALL',
      sample_count: 0,
      calculation_basis: extra[key],
      missing_reason: null,
    };
  }
  const series = [...new Set([...requested, ...Object.keys(metricTitle)])]
    .map((key) => {
      const base = baseline ? read(baseline, key) : undefined;
      const samples = rows.map((row) => {
        const m = read(row, key);
        return {
          row,
          m,
          formatted: fmt(m),
          difference: row.is_baseline ? '参照' : change(m, base),
        };
      });
      const max = Math.max(0, ...samples.map((s) => s.m?.value ?? 0));
      return {
        key,
        label: metricTitle[key],
        requested: requested.includes(key),
        base,
        samples,
        max,
      };
    })
    .filter((s) => s.samples.some((x) => x.m?.value != null));
  const top = series.filter((s) => s.requested);
  if (!top.length)
    top.push(
      ...series.filter((s) =>
        s.samples.some(
          (x) =>
            x.m?.value != null &&
            s.base?.value != null &&
            Math.abs(x.m.value - s.base.value) > 0.00001,
        ),
      ),
    );
  if (!top.length) top.push(...series.slice(0, 1));
  return {
    series,
    top: top.slice(0, 3),
    missing: requested.filter((k) => !series.some((s) => s.key === k)).map((k) => metricTitle[k]),
  };
}
export const mins = (v: number) => Number(v.toFixed(2)) + ' 分钟';

export type Evidence = {
  run_id: string;
  source: string;
  plan_title: string;
  task_id?: string;
  wait_minutes?: number | null;
  metrics?: Record<string, number | null>;
  manual?: number;
  handoff?: number;
  review?: number;
  other?: number;
  human_minutes?: number;
  seed?: number;
  currency?: string;
  arrivals?: Record<string, number>;
  routed?: Record<string, number>;
  shift_budget?: number | null;
  target_share?: Record<string, number | null>;
  actual_share?: Record<string, number | null>;
};
export type Base = { plan_title: string; run_id: string; evidence_ids: string[] };
export type Retest = {
  base_plan_version_id: string;
  single_change: { path: string; old_value: number; new_value: number; reason: string };
};
type Finding = {
  kind: string;
  observation: string;
  hypothesis: string;
  evidence_ids: string[];
  suggested_retest: Retest | null;
};
export type Insights = {
  allocation_actuals: (Base & {
    task_type: string;
    target_share: number | null;
    actual_share: number;
    ai_count: number;
    total: number;
    seed: number;
  })[];
  human_ops_breakdown: (Base & {
    manual: number;
    handoff: number;
    review: number;
    other: number;
    total: number;
    verified: boolean;
  })[];
  cost_perspectives: (Base & {
    currency: string;
    operating_cost: number | null;
    shift_budget: number | null;
    released_hours: number | null;
    human_cost: number | null;
    ai_charge: number | null;
    shift_payroll: number | null;
    missing_reason: string | null;
  })[];
  key_findings: Finding[];
  decision_matrix: (Base & {
    goal: string;
    reason: string;
    alternatives: string[];
    assumptions: string;
    pilot: string;
  })[];
  evidence_bank: Record<string, Evidence>;
};

// A finished trial is immutable. Share the request with the briefing, scoped to
// this workspace's trial object and category. Failed reads must remain retryable.
const insights = new WeakMap<Trial, Map<string, Promise<Insights>>>();
export function loadInsights(trial: Trial, category = '') {
  const cache = insights.get(trial) ?? new Map<string, Promise<Insights>>();
  insights.set(trial, cache);
  let result = cache.get(category);
  if (!result) {
    result = api<Insights>(
      'experiments/' +
        trial.id +
        '/insights' +
        (category ? '?business_category=' + encodeURIComponent(category) : ''),
    ).catch((error) => {
      cache.delete(category);
      throw error;
    });
    cache.set(category, result);
  }
  return result;
}
