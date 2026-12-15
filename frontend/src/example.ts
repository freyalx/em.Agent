import { api, post, type Project, type Model, type Plan, type Doc } from './api';

// A user-created example uses the same endpoints and permissions as a blank project.
export async function createExample() {
  const draft = {
    question:
      '我们计划在客户服务场景引入 AI（如智能问答、工单助理等），以提升客户问题的响应效率，减轻人工坐席压力，并提升客户服务体验。需要评估在现有业务场景下，AI 的可行方案、实施路径与预期效果。',
    goals: ['提升客户问题响应效率', '降低人工坐席工作负荷'],
    scenario: '客户服务',
    evaluation: ['服务效果', '落地可行性', '投入与成本'],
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
    { id: 'bot', name: 'AI 助手', description: '处理政策、流程、进度查询等普通咨询，辅助答复。' },
    { id: 'manager', name: '审核主管', description: '审核高额赔付和高风险投诉，负责最终确认。' },
  ];
  const specs = [
    ['普通咨询', 'agent', '普通咨询由客服坐席受理，允许 AI 协助答复。'],
    ['工单处理', 'agent', '标准工单允许 AI 分类，复杂问题由客服坐席处理。'],
    ['高额赔付', 'manager', '超过 800 元的赔付仅限审核主管人工复核，禁止 AI 处理。'],
  ];
  const rules = specs.map(([task_type, role_id, description], i) => ({
    id: 'rule' + i,
    task_type,
    role_id,
    description,
    ai_allowed: i !== 2,
    human_only: i === 2,
  }));
  const source = [
    '本示例仅用于体验。客服坐席 3 人，审核主管 2 人，AI 助手并行容量为 4。',
    ...rules.map((r) => r.description),
    '业务流程为受理分类、按任务类型分别处理、办结。',
  ].join('\n');
  const form = new FormData();
  form.set('file', new File([source], '客户服务处理制度（示例）.txt', { type: 'text/plain' }));
  const doc = await post<Doc>(root + '/documents', form);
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
      { source: name, target: ['AI 辅助答复', '人工处理', '主管审核'][i] },
      { source: ['AI 辅助答复', '人工处理', '主管审核'][i], target: '办结' },
    ]),
  ];
  const steps = [...new Set(edges.flatMap((e) => [e.source, e.target]))];
  const content = {
    summary:
      '用户通过多渠道提交咨询、问题反馈或投诉。客服坐席进行受理与分类，普通咨询可由 AI 助手辅助答复，复杂问题由坐席处理。超过 800 元的赔付提交主管审核，确认后办结。',
    roles,
    capacities: { agent: 3, bot: 4, manager: 2 },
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
        ai_unit_cost: 0.12,
      })),
      review_rules: i ? [{ name: '人工复核', trigger: '高风险事项', reviewer_role_id: 'manager' }] : [],
    };
    const plan = await post<Plan>(root + '/plans', {
      model_version_id: m.id,
      title: ['方案 A 人工为主', '方案 B AI 处理低风险任务', '方案 C 扩大 AI 处理范围'][i],
      change_note: [
        '以人工为主导，保留当前服务流程作为基线。',
        '由 AI 处理低风险、规则清晰的任务，减轻人工负担。',
        '在保证高风险业务人工审核的前提下，扩大 AI 应用范围。',
      ][i],
      config,
    });
    if (i < 2) await post('plans/' + plan.id + '/freeze', { expected_revision: plan.revision });
  }
  return api<Project>(root);
}
