import type { Metric } from './api';
export const titles: Record<string, string> = {
  response_time_minutes: '平均响应时长',
  resolution_rate: '问题解决率',
  human_operations: '人工操作量',
  relative_human_load: '人工工作负荷',
  operating_cost: '运营成本',
};
export function stageName(id: string) {
  return (
    (
      {
        human: '人工处理',
        ai: 'AI 处理',
        task: '任务接收与办结',
        handoff: '任务转交',
        rework: '返工',
        review: '人工复核',
        routing: '任务分配',
        queue: '等待分配',
      } as Record<string, string>
    )[id] || id
  );
}
export const keys = Object.keys(titles);
export const palette = ['#8eb1f8', '#416fca', '#ed9f50', '#3ba18a', '#8c70cd', '#af5a69'];
export function metric(row: { metrics: Metric[] } | undefined, key: string) {
  return row?.metrics.find((m) => m.metric_key === key);
}
export function fmt(m?: Metric) {
  return m?.value == null
    ? '—'
    : Number((m.value * (m.unit === 'ratio' ? 100 : 1)).toFixed(2)).toLocaleString('zh-CN') +
        unit(m.unit);
}
const unit = (key: string) =>
  (({ minutes: ' 分钟', ratio: '%', ops: ' 次', CNY: ' 元' }) as Record<string, string>)[key] || key;
export function change(current?: Metric, base?: Metric) {
  if (current?.value == null || base?.value == null) return '暂无基线';
  const n = current.value - base.value;
  if (!n) return '持平';
  return (
    (n > 0 ? '+' : '') +
    Number((n * (current.unit === 'ratio' ? 100 : 1)).toFixed(2)) +
    (current.unit === 'ratio' ? ' 个百分点' : unit(current.unit))
  );
}
