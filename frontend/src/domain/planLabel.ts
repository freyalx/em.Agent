import { api, type Comparison, type Content, type Plan, type Trial, type Run } from '../api';
import { fmt, metric } from './metrics';

type Allocation = { target_share: number | null; task_type: string };
export type Label = { title: string; badge: string; subtitle: string };
const percent = (v: number) => Number((v * 100).toFixed(2)) + '%';
const generated =
  /^(?:人工参照|协作试点|(?:.+ · )?分工试点(?: \d+)?|[ABC] · (?:现状人工审核|AI (?:全量|部分)预审)（[\d.]+%）)(?: · (?:调整|复验.*|.+\d+人))*$/;

export function planLabel(
  title: string,
  config?: Plan['config'],
  actuals: Allocation[] = [],
  capacityChange = '',
): Label {
  const shares =
    config?.task_allocations.map((t) => (t.handler_type === 'human' ? 0 : t.ai_share)) ??
    actuals.map((t) => t.target_share);
  const positive = [...new Set(shares.filter((v): v is number => v != null && v > 0))].sort(
    (a, b) => b - a,
  );
  const known = shares.length > 0 && !shares.includes(null);
  const ratio = positive.map(percent).join(' / ');
  const preset = generated.test(title) || !title;
  const derived = ratio ? 'AI 预审 ' + ratio : '人工参照（0% AI）';
  const name = known && preset ? derived : title;
  return {
    title: [
      name || '方案',
      capacityChange && !name.replaceAll(' ', '').includes(capacityChange.replaceAll(' ', ''))
        ? capacityChange
        : '',
    ]
      .filter(Boolean)
      .join(' · '),
    badge: known && !preset ? (ratio ? 'AI ' + ratio : '0% AI') : '',
    subtitle: config?.review_rules.some((r) => r.required) ? '含人工复核' : '',
  };
}
// A retest version can later join a regular trial without its single_change.
export function capacityLabel(config?: Plan['config'], model?: Content) {
  if (!model || !config) return '';
  return model.roles
    .flatMap(({ id, name }) => {
      const count = config.role_capacities[id];
      return count != null && count !== model.capacities[id] ? [name + ' ' + count + ' 人'] : [];
    })
    .join(' · ');
}
export function describeRun(
  trial: Trial,
  run: Run,
  plan?: Plan,
  model?: Content,
  actuals?: Allocation[],
) {
  const change = trial.single_change;
  let extra = capacityLabel(plan?.config, model);
  if (change?.path.startsWith('role_capacities.') && !run.is_baseline) {
    const id = change.path.split('.')[1];
    extra = (model?.roles.find((r) => r.id === id)?.name || id) + ' ' + change.new_value + ' 人';
  }
  return planLabel(run.plan_title, plan?.config, actuals, extra);
}
export async function readFrozenPlans(trial: Trial) {
  const result: Record<string, Plan> = {};
  // A missing historic version must not block the other cards or the frozen report.
  await Promise.allSettled(
    trial.runs.map(async (r) => {
      const plan = await api<Plan>('plans/' + r.plan_version_id);
      if (plan.status === 'frozen') result[r.id] = plan;
    }),
  );
  return result;
}
export const retestQuestion =
  '当前实验本身就是单因素受控复验，请围绕本轮唯一改动判断结果是否支持原假设，说明收益与代价（含整班预算变化），证据不足请明确指出，不要再次建议重复同一项改动。';
export function retestSummary(trial?: Trial, c?: Comparison, model?: Content) {
  const change = trial?.single_change;
  if (!trial?.parent_experiment_id || !change) return '';
  const role = model?.roles.find((r) => change.path === 'role_capacities.' + r.id);
  const share = change.path.endsWith('.ai_share');
  const value = (v: unknown) => (share ? percent(Number(v)) : String(v) + (role ? ' 人' : ''));
  const lines = [
    '单因素复验 · ' +
      (role?.name ?? (share ? 'AI 分流比例' : change.path)) +
      ' ' +
      value(change.old_value) +
      ' → ' +
      value(change.new_value) +
      '。',
  ];
  const base = c?.summary.find((r) => r.is_baseline),
    other = c?.summary.find((r) => !r.is_baseline);
  if (!base || !other) return lines.join('') + '缺少同轮对照，无法判断改动收益。';
  const staffing = (id: string) => c?.stage_distribution.find((x) => x.run_id === id)?.staffing;
  const budget = (id: string) => {
    const s = staffing(id);
    return s?.shift_budget == null
      ? '未提供'
      : s.shift_budget.toFixed(2) + ' ' + (s.currency === 'CNY' ? '元' : s.currency);
  };
  const wait = (id: string) => {
    const stages = c?.stage_distribution.find((x) => x.run_id === id)?.stages;
    if (!stages?.length) return '未提供';
    const minutes = stages
      .filter((x) => x.stage === 'review')
      .reduce((n, x) => n + x.total_wait_minutes, 0);
    return minutes.toFixed(2) + ' 分钟';
  };
  const pair = (k: string) => fmt(metric(base, k)) + ' → ' + fmt(metric(other, k));
  lines.push(
    '相对本轮参照，平均办结时长 ' +
      pair('response_time_minutes') +
      '，累计复核等待 ' +
      wait(base.run_id) +
      ' → ' +
      wait(other.run_id) +
      '。',
    '运营成本 ' +
      pair('operating_cost') +
      '，整班预算 ' +
      budget(base.run_id) +
      ' → ' +
      budget(other.run_id) +
      '。',
  );
  return lines.join('\n');
}
