export type HighlightKind = 'text' | 'bold' | 'evidence' | 'good' | 'warn' | 'metric' | 'ref';
type Token = { kind: HighlightKind; text: string; bold: boolean; ids?: string[] };
type Block = { tag: 'p' | 'ol' | 'ul'; lines: { number?: number; tokens: Token[] }[] };

const evidence = /[【\[]\s*E\d+(?:\s*[,，、]\s*E\d+)*\s*[】\]]/;
const reference =
  /《[^》\n]+》(?:\s*第\s*\d+(?:\s*[至到\-–—~]\s*\d+)?\s*[行页条段节])?|(?:工单|任务)\s*#?\d+|\btask-\d+\b/;
const amount = /(?<!\d)\d+(?:,\d{3})*(?:\.\d+)?/;
const unit = /分钟|小时|秒|万元|元|%|单|件|次|人|名|倍|笔/;
const quantity = new RegExp(
  '(?:¥|CNY)\\s*' + amount.source + '|' + amount.source + '\\s*(?:' + unit.source + ')',
);
const risk = /瓶颈|排队积压|过载|严重排队|越权|缺少[^，。；,;\n]{2,14}?对照/g;
// Consume references and quantities whole before looking for risks in the gaps.
const inline = new RegExp(
  [evidence, reference, quantity].map((r) => '(' + r.source + ')').join('|'),
  'g',
);

function polarity(prefix: string): HighlightKind {
  const clause = prefix
    .slice(-24)
    .split(/[，,。！!？?；;\n]/)
    .at(-1)!;
  const higher = /解决率|办结率|达标率|完成率|通过率|满意度|效率|吞吐|释放/.test(clause);
  const before = clause.replace(/(?:\s|大幅|显著|约|大约|近|至多)+$/u, '');
  if (
    /(?:降至|跌至|缩短至|减少至|减至|下降至|压降至|降低至|节省|缩短|下降|减少|降低)$/.test(before)
  )
    return higher ? 'warn' : 'good';
  if (/(?:升至|提高到|提升至|增至|增加至|延长至|高达|涨至|增加|提升|上升)$/.test(before))
    return higher ? 'good' : 'warn';
  return higher && before.endsWith('达到') ? 'good' : 'metric';
}

function tokenize(line: string) {
  const tokens: Token[] = [];
  let context = '';
  let bold = false;
  function prose(value: string) {
    let start = 0;
    for (const match of value.matchAll(risk)) {
      if (match.index > start)
        tokens.push({ kind: bold ? 'bold' : 'text', text: value.slice(start, match.index), bold });
      tokens.push({ kind: 'warn', text: match[0], bold });
      start = match.index + match[0].length;
    }
    if (start < value.length)
      tokens.push({ kind: bold ? 'bold' : 'text', text: value.slice(start), bold });
    context = (context + value).slice(-24);
  }
  // Formatting and citation IDs do not change the direction of a comparison.
  for (const part of line.split(/(\*\*)/)) {
    if (part === '**') {
      bold = !bold;
      continue;
    }
    let start = 0;
    for (const match of part.matchAll(inline)) {
      prose(part.slice(start, match.index));
      const text = match[0];
      if (match[1]) tokens.push({ kind: 'evidence', text, ids: text.match(/E\d+/g)!, bold });
      else if (match[2]) tokens.push({ kind: 'ref', text, bold });
      else {
        tokens.push({ kind: polarity(context), text, bold });
        context += text.replaceAll(',', '');
      }
      start = match.index + text.length;
    }
    prose(part.slice(start));
  }
  return tokens;
}

export function highlight(text: string): Block[] {
  const blocks: Block[] = [];
  let block: Block | undefined;
  for (const line of text.split(/\r?\n/)) {
    if (!line.trim()) {
      block = undefined;
      continue;
    }
    const marker = line.match(/^\s*(?:-|(\d+)\.)\s+/);
    const tag = marker ? (marker[1] ? 'ol' : 'ul') : 'p';
    if (block?.tag !== tag) {
      block = { tag, lines: [] };
      blocks.push(block);
    }
    block.lines.push({
      number: marker?.[1] ? Number(marker[1]) : undefined,
      tokens: tokenize(line.slice(marker?.[0].length ?? 0)),
    });
  }
  return blocks;
}
