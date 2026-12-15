import type { Comparison, Trial, Metric } from '../api';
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
