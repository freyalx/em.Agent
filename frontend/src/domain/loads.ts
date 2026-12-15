import type { Doc } from '../api';
import { api } from '../api';

export type Load = {
  task_type: string;
  count: number | '';
  base_human_minutes: number | '';
  base_ai_minutes: number | '';
  enabled: boolean;
  error: number | '';
  review_minutes: number | '';
};
export const columns =
  '任务类型 单量 人工分钟 AI分钟 转人工百分比 复核分钟 到达小时 人工时薪 AI单价';
export async function importLoads(doc: Doc, rows: Load[]) {
  const parts = await api<{ items: { text: string }[]; total: number }>(
    'documents/' + doc.id + '/fragments?page_size=100',
  );
  if (
    parts.total !== parts.items.length ||
    parts.items[0]?.text.trim().split(/\s+/).join(' ') !== columns
  )
    throw Error('业务量表的列名或行数不匹配，请对照格式核对。');
  const input = new Map<string, number[]>();
  let shared: number[] | undefined;
  for (const row of parts.items.slice(1)) {
    const words = row.text.trim().split(/\s+/),
      vals = words.slice(-8).map(Number);
    const task = words.slice(0, -8).join(' ');
    if (
      !rows.some((x) => x.task_type === task) ||
      input.has(task) ||
      vals.some((n) => !Number.isFinite(n) || n < 0)
    )
      throw Error('任务名称必须与模型逐项对应，不能重复，数值不能缺失或为负。');
    if (shared && shared.some((v, i) => v !== vals[5 + i])) throw Error('请统一时段和单价。');
    shared = vals.slice(5);
    input.set(task, vals);
  }
  if (!shared || input.size !== rows.length) throw Error('业务量表没有覆盖当前模型的全部任务。');
  const next = rows.map((x) => {
    const [count, human, ai, error, review] = input.get(x.task_type)!;
    if (
      !Number.isInteger(count) ||
      count > 2000 ||
      !human ||
      error > 100 ||
      (x.enabled && !ai) ||
      (!x.enabled && (ai || error))
    )
      throw Error('请核对「' + x.task_type + '」的数量、人工和 AI 耗时以及转人工比例。');
    return {
      ...x,
      count,
      base_human_minutes: human,
      base_ai_minutes: ai,
      error,
      review_minutes: review,
    };
  });
  if (!Number.isInteger(shared[0]) || shared[0] < 1 || shared[0] > 24)
    throw Error('到达时段需为 1 至 24 小时。');
  return { loads: next, hours: shared[0], cost: shared[1], aiCost: shared[2] };
}
