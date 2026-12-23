import { api, post, type Project, type Model, type Plan, type Doc } from '../api';

import { columns } from './loads';

// A user-created example uses the same endpoints and permissions as a blank project.
export async function createExample() {
  const draft = {
    question:
      '让 AI 协助答复普通咨询和处理标准工单，能否缩短平均办结时长、降低人工负荷？高额赔付仍然交给审核主管。',
    goals: ['提升客户问题响应效率', '降低人工坐席工作负荷'],
    scenario: '客户服务',
    evaluation: ['平均办结时长', '人工工作负荷', '运营成本', '复核累计等待时长'],
    constraints: ['高额赔付必须由主管人工审核'],
  };
  const project = await post<Project>('projects', { name: '客户服务 AI 应用工作区', draft });
  const root = 'projects/' + project.id;
  const roles = [
    {
      id: 'agent',
      name: '客服坐席',
      description: '受理工单、问题分流，处理复杂问题，补充材料并配合审核。',
    },
    { id: 'manager', name: '审核主管', description: '审核高额赔付和高风险投诉，负责最终确认。' },
  ];
  const specs = [
    ['普通咨询', 'agent', '普通咨询由客服坐席受理，AI 协助答复后须由审核主管复核。'],
    [
      '工单处理',
      'agent',
      '标准工单允许 AI 分类，AI 经手后须由审核主管复核。复杂问题由客服坐席处理。',
    ],
    ['高额赔付', 'manager', '超过 800 元的赔付仅限审核主管人工复核，禁止 AI 处理。'],
  ];
  const rules = specs.map(([task_type, role_id, description], i) => ({
    id: 'rule' + i,
    task_type,
    role_id,
    description,
    ai_allowed: i !== 2,
    human_only: i === 2,
    ai_reviewer_id: i !== 2 ? 'manager' : null,
  }));
  const source = [
    '本示例仅用于体验。客服坐席 3 人，审核主管 2 人，凡 AI 经手的业务，均须由审核主管复核。',
    ...rules.map((r) => r.description),
    '业务流程为受理分类、按任务类型分别处理、办结。',
  ].join('\n');
  const form = new FormData();
  form.set('file', new File([source], '客户服务处理制度（示例）.txt', { type: 'text/plain' }));
  const doc = await post<Doc>(root + '/documents', form);
  const table = new FormData();
  const csv = [
    columns.split(' ').join(','),
    '普通咨询,100,8,1,10,3,8,60,0.12',
    '工单处理,45,12,2,15,5,8,60,0.12',
    '高额赔付,15,15,0,0,0,8,60,0.12',
  ].join('\n');
  table.set('file', new File([csv], '客服业务量（示例）.csv', { type: 'text/csv' }));
  await post<Doc>(root + '/documents', table);
  const evidence = rules.map((r, i) => ({
    document_id: doc.id,
    rule_id: r.id,
    locator: '第' + (i + 2) + '行',
    quote: r.description,
  }));
  const edges = [
    { source: '接收请求', target: '受理与分流' },
    ...specs.flatMap(([name], i) => [
      { source: '受理与分流', target: name },
      { source: name, target: ['咨询答复', '工单处理与复核', '主管审核'][i] },
      { source: ['咨询答复', '工单处理与复核', '主管审核'][i], target: '办结' },
    ]),
  ];
  const steps = [...new Set(edges.flatMap((e) => [e.source, e.target]))];
  const content = {
    summary:
      '用户通过多渠道提交咨询、问题反馈或投诉。客服坐席进行受理与分类，普通咨询可由 AI 助手辅助答复，复杂问题由坐席处理。超过 800 元的赔付提交主管审核，确认后办结。',
    roles,
    capacities: { agent: 3, manager: 2 },
    rules,
    workflow: { steps, edges },
    evidence,
  };
  const m = await post<Model>(root + '/models', { content });
  await post('models/' + m.id + '/confirm', { expected_revision: m.revision });
  for (const i of [0, 1, 2]) {
    const config = {
      role_capacities: content.capacities,
      task_allocations: rules.map((r, j) => ({
        task_type: r.task_type,
        role_id: r.role_id,
        handler_type: i > 0 && j < 2 ? 'hybrid' : 'human',
        ai_share:
          j === 2
            ? 0
            : [
                [0, 0],
                [0.65, 0.35],
                [0.9, 0.8],
              ][i][j],
        ai_unit_cost: null,
      })),
      review_rules: i
        ? [{ name: '人工复核', trigger: 'ai_handled', reviewer_role_id: 'manager' }]
        : [],
    };
    const plan = await post<Plan>(root + '/plans', {
      model_version_id: m.id,
      title: ['方案 A 全人工', '方案 B 部分使用 AI', '方案 C 扩大 AI 处理范围'][i],
      change_note: [
        '以人工为主导，保留当前服务流程作为基线。',
        'AI 处理 65% 的普通咨询、35% 的工单，主管复核 AI 经手的任务。',
        'AI 处理 90% 的普通咨询、80% 的工单，保持主管复核和高额赔付限制。',
      ][i],
      config,
    });
    if (i < 2) await post('plans/' + plan.id + '/freeze', { expected_revision: plan.revision });
  }
  return api<Project>(root);
}

// Keep the uploaded materials identical to examples/出库审核, including line breaks.
const policy = `出库审核制度（虚构联调资料）
本轮只处理普通出库单和易碎品出库单。收单、分类和归档自动完成，不占用人手，出库单均审核通过后归档。
单证员共2人，负责普通出库单。现行由单证员人工核对。试点允许 AI 预审。识别失败由单证员接手。凡 AI 经手的普通出库单，包括转人工的，必须在归档前由复核员逐单复核。
复核员共1人，负责易碎品出库单。易碎品出库单一律由复核员人工核对，禁止使用 AI。
希望缩短平均办结时长，同时观察复核排队和人工工时。
`;
const volumes = `任务类型,单量,人工分钟,AI分钟,转人工百分比,复核分钟,到达小时,人工时薪,AI单价
普通出库单,96,8,1,10,2,8,50,0.2
易碎品出库单,24,6,0,0,0,8,50,0.2
`;

export async function createWarehouseExample() {
  const project = await post<Project>('projects', {
    name: '电商仓储中心 AI 出库审核（推荐案例）',
    draft: {
      question: '不增加人员，怎样分配普通出库单的 AI 预审比例，才能缩短办结时间？',
      scenario: '电商仓储 · 出库审核',
      goals: ['缩短出库单平均办结时间', '减少复核环节排队'],
      evaluation: ['平均办结时长', '复核累计等待', '运营成本', '整班预算'],
      constraints: ['易碎品仅限人工', 'AI 经手逐单复核', '不增加编制'],
    },
  });
  const root = 'projects/' + project.id;
  async function upload(file: File) {
    const form = new FormData();
    form.set('file', file);
    return post<Doc>(root + '/documents', form);
  }
  const doc = await upload(new File([policy], '出库审核制度.txt', { type: 'text/plain' }));
  const csv = await upload(new File([volumes], '出库审核业务量.csv', { type: 'text/csv' }));
  const capacities = { document_clerk: 2, reviewer: 1 };
  const lines = policy.split('\n');
  const rules = ['普通出库单', '易碎品出库单'].map((task_type, i) => ({
    id: 'rule' + i,
    task_type,
    role_id: i ? 'reviewer' : 'document_clerk',
    description: lines[i + 2],
    ai_allowed: !i,
    human_only: !!i,
    ai_reviewer_id: i ? null : 'reviewer',
  }));
  const evidence = rules.flatMap((r, i) => [
    { document_id: doc.id, rule_id: r.id, locator: '第' + (3 + i) + '行', quote: r.description },
    {
      document_id: csv.id,
      rule_id: r.id,
      locator: '第' + (2 + i) + '行',
      quote: volumes.split('\n')[1 + i].replaceAll(',', ' '),
    },
  ]);
  const edges = [
    ['收单分类', '普通出库单人工审核'],
    ['收单分类', '普通出库单 AI 预审'],
    ['普通出库单 AI 预审', '识别失败转人工'],
    ['识别失败转人工', '复核员逐单复核'],
    ['普通出库单 AI 预审', '复核员逐单复核'],
    ['收单分类', '易碎品出库单人工核对'],
    ...['普通出库单人工审核', '复核员逐单复核', '易碎品出库单人工核对'].map((step) => [
      step,
      '归档',
    ]),
  ].map(([source, target]) => ({ source, target }));
  const steps = [...new Set(edges.flatMap((e) => [e.source, e.target]))];
  const content = {
    summary: lines[1],
    roles: [
      { id: 'document_clerk', name: '单证员', description: '处理普通单和 AI 识别失败的普通单' },
      { id: 'reviewer', name: '复核员', description: '复核 AI 经手的普通单，人工核对易碎品单' },
    ],
    capacities,
    rules,
    evidence,
    workflow: { steps, edges },
  };
  const model = await post<Model>(root + '/models', { content });
  await post('models/' + model.id + '/confirm', { expected_revision: model.revision });
  for (const [title, share] of [
    ['A · 现状人工审核（0%）', 0],
    ['B · AI 全量预审（100%）', 1],
    ['C · AI 部分预审（50%）', 0.5],
  ] as const) {
    const config = {
      role_capacities: capacities,
      task_allocations: rules.map((r) => ({
        task_type: r.task_type,
        role_id: r.role_id,
        handler_type: r.human_only || !share ? 'human' : share === 1 ? 'ai' : 'hybrid',
        ai_share: r.human_only ? 0 : share,
      })),
      review_rules: share
        ? [
            {
              name: '普通出库单逐单复核',
              trigger: 'ai_task:普通出库单',
              reviewer_role_id: 'reviewer',
              required: true,
            },
          ]
        : [],
    };
    const plan = await post<Plan>(root + '/plans', {
      model_version_id: model.id,
      title,
      change_note: '普通单 AI 预审 ' + share * 100 + '%，易碎品全部人工核对。',
      config,
    });
    await post('plans/' + plan.id + '/freeze', { expected_revision: plan.revision });
  }
  return api<Project>(root);
}
