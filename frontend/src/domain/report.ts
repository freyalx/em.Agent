import { sanitizeEngineText, titles } from './metrics';
export type Group = {
  title: string;
  runId: string;
  source?: string;
  staffing?: string[];
  entries: Record<string, { value: string; raw: number | null; unit: string }>;
};
const suffix: Record<string, string> = { ratio: '%', minutes: ' 分钟', CNY: ' 元', ops: ' 次' };
const measurements = '## 运行数据（来自沙盘实测）';
const sections = [
  '关键发现摘要',
  '成本三口径说明',
  '按决策目标推荐方案',
  '复盘发现',
  '助手原因解释（非实测数据）',
  '助手预估（非实测数据）',
];

// Only the frozen Markdown supplies numbers. Older or custom bodies use the text view.
export function parseReport(body: string) {
  const lines = body.split(/\r?\n/);
  const start = lines.indexOf(measurements);
  if (!lines[0]?.startsWith('# ') || start < 1) return;
  const groups: Group[] = [];
  let section = '';
  const content: Record<string, string[]> = {};
  for (const line of lines.slice(start + 1)) {
    if (line.startsWith('## ')) {
      section = line.slice(3);
      content[section] = [];
    } else if (section) {
      const text = line.replace(/^- /, '').trim();
      if (text && text !== '暂无')
        content[section].push(section === '复盘发现' ? text.split('（运行 ')[0] : text);
    } else if (line.startsWith('### ')) {
      groups.push({ title: line.slice(4), runId: '', entries: {} });
    } else {
      const group = groups.at(-1);
      if (!group) continue;
      if (line.startsWith('运行 ')) group.runId = line.split('`')[1] || '';
      if (line.startsWith('执行来源 · ')) group.source = sanitizeEngineText(line.split(' · ')[1]);
      if (line.startsWith('排班试算 · ')) group.staffing = line.split(' · ').slice(1);
      const match = line.match(/^- .+?（(\w+)）：(.+?) (\w+)，样本数 /);
      if (!match || !Object.hasOwn(titles, match[1])) continue;
      const [, key, num, unit] = match;
      const raw = Number.isFinite(+num) ? +num : null;
      const value =
        raw == null
          ? num
          : (unit === 'CNY'
              ? raw.toFixed(2)
              : Number((raw * (unit === 'ratio' ? 100 : 1)).toFixed(2))) + (suffix[unit] ?? unit);
      group.entries[key] = { raw, value, unit };
    }
  }
  if (
    !groups.length ||
    groups.some((g) => Object.keys(g.entries).length !== Object.keys(titles).length)
  )
    return;
  const note = lines.slice(1, start).join('\n').trim();
  const parts = note.split(/(?:^|\s)解读 · /);
  const sentences = (text: string) =>
    text
      .split(/(?<=[。！？；])\s*|\n+/)
      .map((x) => x.trim())
      .filter(Boolean);
  return {
    title: lines[0].slice(2),
    note,
    groups,
    summary: sentences(parts[0]),
    interpretation: sentences(parts.slice(1).join(' ')),
    sections: sections
      .filter((k) => content[k]?.length || k === '复盘发现')
      .map((title) => ({ title, items: content[title] ?? [] })),
  };
}
export function winners(groups: Group[], key: string) {
  const values = groups.map((g) => g.entries[key]);
  if (values.some((e) => e.raw == null || e.unit !== values[0].unit)) return [];
  const best = (key === 'resolution_rate' ? Math.max : Math.min)(...values.map((e) => e.raw!));
  return groups.filter((g) => g.entries[key].raw === best);
}
