<script setup lang="ts">
import { computed, ref } from 'vue';
import { ChevronDown, Copy, FileText, BookOpen, Paperclip } from '@lucide/vue';
import { api, type ChatMessage, type Report } from '../api';
import { sanitizeEngineText, stageName } from '../domain/metrics';
import { type Insights } from '../domain/insights';
import { useWorkspace, useApp } from '../store';
import AssistantText from './AssistantText.vue';
import SwarmReviewCard from './SwarmReviewCard.vue';
import AgentPipeline from './AgentPipeline.vue';
import Modal from './Modal.vue';
import ReportView from './ReportView.vue';
import DocPreview from './DocPreview.vue';
const props = defineProps<{ message: ChatMessage; bank?: Insights['evidence_bank'] }>();
const displayText = computed(() => sanitizeEngineText(props.message.text));
const ws = useWorkspace(),
  app = useApp();
const reviewScope = computed(() => {
  const id = props.message.context?.experiment_id;
  if (id && id !== ws.trial?.id)
    return '历史评审 · ' + (ws.trials.find((t) => t.id === id)?.title || '此前实验');
  if (ws.comparisonCategory) return '整轮评审 · 包含全部任务';
});
const expanded = ref(false),
  preview = ref<Record<string, string>>(),
  record = ref<Record<string, string>>(),
  report = ref<Report>(),
  busy = ref(false);
const sources = computed(() =>
  Array.from(
    new Map(
      props.message.citations.map((r) => [
        r.document_id ? JSON.stringify([r.document_id, r.locator]) : JSON.stringify(r),
        r,
      ]),
    ).values(),
  ),
);
const fieldNames: Record<string, string> = {
  task_id: '工单',
  seq: '事件序号',
  stage: '环节',
  run_id: '运行编号',
  experiment_id: '对比编号',
  snapshot_id: '输入快照',
  model_id: '模型编号',
  plan_id: '方案编号',
  revision: '修订号',
  title: '名称',
  version: '版本',
  status: '状态',
};
function caption(r: Record<string, string>) {
  if (r.document_id) return [r.name || '原文', r.locator].filter(Boolean).join(' · ');
  if (r.stage) return [stageName(r.stage), r.task_id].filter(Boolean).join(' · ');
  if (r.model_id) return '模型 V' + r.version;
  return r.title || '对比记录';
}
const reportId = computed(() => {
  const m = props.message,
    id = m.context?.experiment_id;
  if (!id || id !== ws.trial?.id || m.status !== 'done') return;
  const reports = ws.projectReports.filter((r) => r.experiment_id === id);
  const link = m.text.match(/\/api\/v1\/reports\/([a-zA-Z0-9_-]+)/);
  if (link) return reports.find((r) => r.id === link[1])?.id;
  if (m.context?.latest_report_id)
    return reports.find((r) => r.id === m.context?.latest_report_id)?.id;
  if (m.text.includes('报告')) return reports[0]?.id;
});
async function openReport() {
  if (!reportId.value || busy.value) return;
  const id = reportId.value;
  busy.value = true;
  try {
    const data = await api<Report>('reports/' + id);
    if (
      id === reportId.value &&
      data.project_id === ws.project?.id &&
      data.experiment_id === ws.trial?.id
    )
      report.value = data;
  } catch (e) {
    app.fail(e);
  } finally {
    busy.value = false;
  }
}
async function copy() {
  try {
    await navigator.clipboard.writeText(
      displayText.value.replace(/\*\*([^*]+)\*\*|`([^`]+)`/g, '$1$2'),
    );
    app.tell('已复制');
  } catch {
    app.tell('无法访问剪贴板，请选中文字复制', true);
  }
}
</script>
<template>
  <div class="bubble">
    <template v-if="message.context?.team?.handoffs?.length">
      <SwarmReviewCard
        :team="message.context.team"
        :budget="message.context.budget"
        :scope="reviewScope"
      />
      <details class="full-review">
        <summary>完整评审结论与执行记录</summary>
        <AssistantText :text="displayText" :bank="bank" />
        <AgentPipeline :message="message" />
      </details>
    </template>
    <template v-else>
      <AgentPipeline :message="message" />
      <AssistantText :text="displayText" :bank="bank" />
    </template>
    <span v-if="message.status === 'generating'" class="thinking">{{
      message.text ? '…' : '正在整理回答…'
    }}</span>
    <div v-else class="tools">
      <button v-if="sources.length" :aria-expanded="expanded" @click="expanded = !expanded">
        <BookOpen />引用 {{ sources.length }} 处<ChevronDown />
      </button>
      <button v-if="reportId" class="open-report" :disabled="busy" @click="openReport">
        <FileText />打开报告
      </button>
      <button class="ml" aria-label="复制回复" title="复制回复" @click="copy"><Copy /></button>
    </div>
    <div v-if="expanded" class="sources">
      <button
        v-for="(r, i) in sources"
        :key="i"
        :title="r.quote || caption(r)"
        @click="r.document_id ? (preview = r) : (record = r)"
      >
        <Paperclip />{{ caption(r) }}
      </button>
    </div>
    <DocPreview
      v-if="preview"
      :id="preview.document_id"
      :name="preview.name"
      :locator="preview.locator"
      @close="preview = undefined"
    />
    <Modal v-if="record" :title="caption(record)" @close="record = undefined">
      <dl>
        <template v-for="(value, k) in record" :key="k"
          ><dt>{{ fieldNames[k] || k }}</dt>
          <dd>{{ value }}</dd></template
        >
      </dl>
    </Modal>
    <Modal v-if="report" document-view :title="report.title" @close="report = undefined">
      <ReportView :body="report.body" :report="report" />
    </Modal>
  </div>
</template>
<style scoped>
.full-review summary {
  color: var(--blue);
  font-size: 0.85rem;
}
.tools,
.sources {
  display: flex;
  gap: 0.55rem;
  align-items: center;
  flex-wrap: wrap;
  margin-top: 0.6rem;
  color: var(--sub);
  font-size: 0.81rem;
}
.tools {
  border-top: 1px solid var(--line);
  padding-top: 0.4rem;
}
.tools button,
.sources button {
  display: flex;
  align-items: center;
  gap: 0.3rem;
  min-height: 1.65rem;
}
.tools svg,
.sources svg {
  width: 1rem;
  height: 1rem;
  flex: none;
}
.tools [aria-expanded='true'] svg:last-child {
  transform: rotate(180deg);
}
.sources button,
.open-report {
  background: var(--surface-soft);
  padding: 0.25rem 0.5rem;
  border-radius: 0.58rem;
  max-width: 100%;
  text-align: left;
}
.sources button:hover,
.open-report:hover {
  background: var(--button-hover);
}
dl {
  display: grid;
  grid-template-columns: auto 1fr;
  gap: 0.65rem;
}
dt {
  color: var(--sub);
}
dd {
  margin: 0;
  overflow-wrap: anywhere;
}
</style>
