import { ENGINE_NAME } from './metrics';

export type Scene = 'service' | 'warehouse';
export type Department = Scene | 'research' | 'people';
export const departments = [
  {
    id: 'service',
    name: '客户服务部',
    work: '咨询答复与工单审核',
    ai: 'AI 起草，主管复核',
    action: '进入方案推演',
  },
  {
    id: 'warehouse',
    name: '仓储出库部',
    work: '单证分拣与出库复核',
    ai: 'AI 预审，人工逐单把关',
    action: '进入方案推演',
  },
  {
    id: 'research',
    name: '研发交付部',
    work: '工程开发与代码评审',
    ai: 'AI 协同编码，工程师评审',
    action: '查看研发场景',
  },
  {
    id: 'people',
    name: '组织与人才部',
    work: '新人培训与能力评估',
    ai: 'AI 辅助练习，导师评估',
    action: '查看员工视角',
  },
] as const;

export const scenarios = [
  {
    id: 'service',
    name: '客户服务 · 工单分流与高额赔付',
    badge: '内置可运行示例',
    question: 'AI 写好回复，谁来把最后一关？',
    description:
      '3 名客服坐席与 2 名审核主管协作，普通咨询与标准工单引入 AI 辅助，>800 元高额赔付严禁 AI 越权。',
    action: '在线试推演',
  },
  {
    id: 'warehouse',
    name: '电商仓储 · 出库单预审与逐单复核',
    badge: '推荐内置案例',
    question: '全量 AI 预审，为何反而让复核排起长队？',
    description:
      '2 名单证员与 1 名复核员处理 96 笔普通单与 24 笔易碎品单，对比 0% / 50% / 100% 预审比例的真实瓶颈。',
    action: '在线试推演',
  },
  {
    id: 'store',
    name: '门店运营 · 技术支持与收银排障',
    badge: '系统标准素材',
    question: 'AI 分担日常咨询后，收银故障能提前多久恢复？',
    description:
      '2 名技术专员同时承接操作咨询与紧急故障排查，在保持排障 100% 人工把关的前提下测算咨询分担比例。',
    action: '查看实测结果',
  },
  {
    id: 'research',
    name: '研发与人才 · AI 协同编码与新人培养',
    badge: '组织演进研究',
    question: '当 AI 接管常规编码，工程师与新人的价值在哪里？',
    description:
      '评估研发团队引入 AI 编码助手后的代码评审负荷转移、复杂架构决策占比以及初级员工独立成长路径。',
    action: '查看多视角洞察',
  },
] as const;

// Offline BusinessEnvironment event aggregates, seed 42, 480 minutes. Inputs from
// domain/example.ts. Load = work minutes / staffed minutes. Wait includes manual
// exceptions at the review desk. Peak counts exclude tasks already being processed.
interface Scheme {
  title: string;
  steps: [string, string][];
  observation: string;
  metrics: [duration: number, frontLoad: number, reviewWait: number, budget: number];
  reviewLoad: number;
  peaks: [front: number, review: number];
  aiCount: number;
  handoffs: number;
}
export const schemes: Record<Scene, Scheme[]> = {
  service: [
    {
      title: '纯人工',
      steps: [
        ['人工阅读工单', '人工'],
        ['人工撰写回复', '人工'],
        ['人工确认发送', '人工'],
      ],
      observation:
        '坐席处理全部 145 件咨询和工单，负荷超过九成。主管只接收高额赔付，坐席高峰排队达 12 件。',
      metrics: [17.26, 93.06, 0.51, 2400],
      reviewLoad: 23.44,
      peaks: [12, 1],
      aiCount: 0,
      handoffs: 0,
    },
    {
      title: 'AI 辅助',
      steps: [
        ['AI 分析工单', 'AI'],
        ['AI 生成草稿', 'AI'],
        ['人工审核发送', '人工把关 · 高额赔付直通主管'],
      ],
      observation:
        'AI 分担 65% 的咨询与 35% 的工单，坐席负荷降至 45%。主管逐单复核，平均等待增至 1.42 分钟。',
      metrics: [9.16, 45, 1.42, 2410.68],
      reviewLoad: 54.38,
      peaks: [3, 5],
      aiCount: 89,
      handoffs: 9,
    },
    {
      title: 'AI 主办',
      steps: [
        ['AI 分析工单', 'AI'],
        ['AI 自动生成并发送回复', 'AI · 主管放行后发送'],
        ['人工处理异常情况', '人工兜底异常与高额赔付'],
      ],
      observation:
        'AI 分担 90% 的咨询与 80% 的标准工单，经手单仍须主管复核。主管排队延长，平均办结反而比辅助方案多 0.72 分钟。',
      metrics: [9.88, 25.83, 2.97, 2414.52],
      reviewLoad: 67.71,
      peaks: [1, 6],
      aiCount: 121,
      handoffs: 14,
    },
  ],
  warehouse: [
    {
      title: '纯人工（0% AI）',
      steps: [
        ['单证员人工核对 96 笔普通单', '人工'],
        ['复核员人工核对 24 笔易碎品', '人工'],
        ['核对完成直接归档', '人工'],
      ],
      observation:
        '两名单证员分担普通单，复核员只处理易碎品。普通单集中到达时，单证员队列最多积压 10 单。',
      metrics: [13.25, 80, 0.76, 1200],
      reviewLoad: 30,
      peaks: [10, 1],
      aiCount: 0,
      handoffs: 0,
    },
    {
      title: 'AI 辅助（50% 预审）',
      steps: [
        ['AI 并行预审 50% 普通单，单证员分担其余 50%', '人机并行'],
        ['识别失败单转回单证员兜底', '人机接管'],
        ['AI 经手单由复核员逐单复核归档', '人工复核'],
      ],
      observation:
        '按 50% 概率分流，本轮 52 单进入预审，5 单转回人工。复核员还需处理易碎品，平均等待升至 3.30 分钟。',
      metrics: [8.34, 40.83, 3.3, 1210.4],
      reviewLoad: 51.67,
      peaks: [3, 4],
      aiCount: 52,
      handoffs: 5,
    },
    {
      title: 'AI 主办（100% 全量预审）',
      steps: [
        ['96 笔普通单全量进入 AI 并行预审', 'AI'],
        ['识别失败件转单证员处理后仍须复核', 'AI 转人工'],
        ['全部 96 笔集中涌向 1 名复核员逐单把关', '复核闸口过载！'],
      ],
      observation:
        '单证员负荷降至 10%，但唯一的复核员必须兼顾 96 笔预审单与 24 笔易碎品单。高峰积压 9 单，办结比半量预审慢 1.85 分钟。',
      metrics: [10.19, 10, 5.79, 1219.2],
      reviewLoad: 70,
      peaks: [0, 9],
      aiCount: 96,
      handoffs: 12,
    },
  ],
};

export const impacts = [
  {
    title: '员工视角',
    headline: '把重复工作交出去，留下判断能力',
    source: '客服 · 纯人工与 AI 辅助',
    bars: [
      ['纯人工坐席负荷', 93.06],
      ['辅助后坐席负荷', 45],
    ],
    cards: [
      ['异常处理占比', '本轮 65 件坐席任务中有 9 件由 AI 转入。复盘这些异常需要的判断能力。'],
      ['新人成长路径', '保留独立起草、对照 AI 答案和导师点评环节，让新人练习关键决策。'],
      ['审核注意力', '主管开始高频复核，按时段跟踪连续审单数和返工记录，安排轮换。'],
    ],
  },
  {
    title: '团队视角',
    headline: '前端省下来的时间，在哪里排队？',
    source: '仓储 · 复核员班次负荷',
    bars: [
      ['半量预审', 51.67],
      ['全量预审', 70],
    ],
    cards: [
      ['跨岗位交接', '预审比例从一半提到全量，复核交接从 52 单增至 96 单。'],
      ['复核闸口', '省了前端，堵了后端。复核员还要核对易碎品，高峰队列从 4 单增至 9 单。'],
      ['排班与容量', '在相同来单时序下只调整复核人数，对照增加人手和降低预审比例的效果。'],
    ],
  },
  {
    title: '企业视角',
    headline: '用交付、预算和制度划定试点边界',
    source: '仓储 · 全量预审权限核查',
    bars: [
      ['AI 经手单复核覆盖率', 100],
      ['易碎品人工把关率', 100],
    ],
    cards: [
      ['交付周期与 SLA', '同时检查平均办结和高峰排队，对照服务时限，判断交付是否稳定。'],
      [
        '整班综合预算',
        '按在岗人数与时薪计入整班人工费用，再加每次 AI 尝试的成本，包括识别失败件。',
      ],
      ['合规红线', '高额赔付、易碎品等高风险任务禁用 AI，逐单复查是否零越权。'],
    ],
  },
] as const;

// examples/README.md. Each trend point averages per-task waiting minutes
// grouped by arrival quarter of the shift (all orders / checkout incidents only).
export const cases = [
  {
    title: '订单与出库审核',
    question: '为什么「AI 全量预审」反而变慢 3 倍？',
    metric: '平均办结',
    secondary: '整班预算',
    interval: 45,
    plans: ['纯人工基线', 'AI 全量预审 · 单主管复核', '单因素复验 · 增配双主管'],
    comparison: [4.7, 30.99, 2.14],
    core: [11.43, 35.45, 6.59],
    extra: ['¥495.00', '¥503.10', '¥668.10'],
    trend: [
      [3.53, 5.38, 3.7, 6.18],
      [11.18, 27.55, 31.67, 49.4],
      [2.98, 3.62, 0.41, 2.05],
    ],
    setup:
      '订单审核高峰 3 小时，2 名专员核对 54 笔标准订单，主管另审 12 笔特约订单。AI 经手单需逐单复核。',
    finding:
      '单主管复核时，平均办结从 11.43 分钟升至 35.45 分钟。增配一名主管后降至 6.59 分钟，比纯人工提速 42.3%。',
    advice: '先核对主管余量，再试点全量预审。双主管整班预算达 ¥668.10，需权衡交付提速与增员成本。',
    evidence:
      '标准订单 task-50 在第 131.39 分钟到达，132.39 分钟完成预审。单主管到第 174.56 分钟才完成复核，双主管在第 136.24 分钟办结。',
    retest:
      '固定标准订单全量预审和到达顺序，只将主管从 1 人增至 2 人。复查 12 笔特约订单的等待，预算不含班后工资。',
  },
  {
    title: '门店技术支持',
    question: 'AI 分担咨询如何释放核心排障产能？',
    metric: '收银故障平均排队',
    secondary: '平均办结',
    interval: 30,
    plans: ['全人工', 'AI 分担 50% 咨询', 'AI 分担 75% 咨询'],
    comparison: [13.14, 9.24, 9],
    core: [4.14, 0.24, 0],
    extra: ['13.14 分钟', '9.24 分钟', '9.00 分钟'],
    trend: [
      [0, 2.77, 0, 7.93],
      [0, 0.37, 0, 0.35],
      [0, 0, 0, 0],
    ],
    setup:
      '晚班 2 小时，2 名技术专员共接 36 件咨询与 9 件收银故障。故障全程人工处理，6 件账号解锁由权限管理员负责。',
    finding:
      'AI 分担一半咨询后，故障平均排队从 4.14 分钟降至 0.24 分钟，降幅 94.2%。每件故障仍需 9 分钟排查。',
    advice:
      '先以 50% 分担比例试点，现场核对答复质量与转人工率，再评估 75% 方案的零排队结果能否复现。',
    evidence:
      '收银故障 task-39 在第 109.52 分钟报障。全人工到第 130.28 分钟办结，分担一半咨询后在第 118.86 分钟办结。',
    retest:
      '仅将咨询分担概率从 50% 提至 75%，锁定两名专员与相同 9 件故障。核查转接和等待，避免混入咨询用时。',
  },
];
export const pillars = [
  [
    '多智能体专家团',
    'openJiuwen Swarm',
    '决策负责人、业务建模专家、方案推演专家、分析写作专家、独立复核专家协同，把自然语言制度转成结构化规则并编排实验。',
  ],
  [
    '组织级仿真引擎',
    ENGINE_NAME,
    '统一业务模型编译器与岗位容量约束算法，锁定输入快照与随机种子，模拟多岗位交接、接管、返工与排队动态。',
  ],
  [
    '全流程可信验证与增量演进',
    '证据溯源与单因素复验',
    '每条业务规则绑定原文出处与行号，关键指标可下钻至逐单运行事件。通过单因素复验检验判断，沉淀跨场景技能。',
  ],
];
export const workflow = [
  ['提出问题', '上传企业制度和业务量表，说明希望改善的指标及不能突破的边界。'],
  ['业务建模', '核对岗位、人数、任务和制度原文，确认业务模型。'],
  ['方案共创', '保留人工基线，调整 AI 分担比例、转人工条件与复核人，逐一确认定版。'],
  ['模拟对比', '选定同一份业务量、随机种子与基线，启动实验并对比办结、排队与成本。'],
  ['追因复盘', '下钻逐单事件，只改一个变量复验，保存决策报告并在「我的」中查看。'],
];
