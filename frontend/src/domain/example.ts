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
