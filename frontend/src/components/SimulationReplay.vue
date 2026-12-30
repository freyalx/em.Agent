<script setup lang="ts">
import InfoTip from '../components/InfoTip.vue';
import ReusedBaselineBadge from './ReusedBaselineBadge.vue';
import { computed, ref, watch } from 'vue';
import { useApp, useWorkspace } from '../store';
import { Maximize2, Layers } from '@lucide/vue';
import { api, type Run } from '../api';
import type { Frame, Timeline } from '../domain/timeline';
import ReplayCanvas from './ReplayCanvas.vue';
import { ENGINE_NAME, stageName, executionSource, sanitizeEngineText } from '../domain/metrics';
const props = defineProps<{ runs: Run[] }>();
const ws = useWorkspace(),
  app = useApp();
const zoom = ref(false);
const now = ref(Date.now());
const active = computed(() =>
  props.runs.some((r) => r.status === 'running' || r.status === 'queued'),
);
watch(
  active,
  (on, _, cleanup) => {
    if (!on) return;
    const timer = window.setInterval(() => (now.value = Date.now()), 1000);
    cleanup(() => clearInterval(timer));
  },
  { immediate: true },
);
function status(r: Run) {
  if (r.status === 'completed') return '已完成 ✓';
  if (r.status === 'queued') return '排队中';
  if (r.status === 'failed') return '运行失败';
  const start = r.started_at ? Date.parse(r.started_at) : NaN;
  const engine =
    app.engine === 'agentsociety' ? ENGINE_NAME : app.engine === 'mock' ? '演示数据' : '';
  return (
    engine +
    ' 推演中' +
    (Number.isFinite(start)
      ? ' · 已用 ' + Math.max(0, Math.floor((now.value - start) / 1000)) + 's'
      : '')
  );
}
function configuredRoles(r: Run): Timeline['roles'] {
  const config = ws.trialPlans[r.id]?.config,
    model = ws.trialModel;
  if (!config || !model) return [];
  const staff = model.roles.map((role) => ({
    id: role.id,
    name: role.name,
    capacity: config.role_capacities[role.id] ?? model.capacities[role.id] ?? null,
    is_ai: false,
  }));
  return config.task_allocations.some((t) => t.ai_share > 0)
    ? [{ id: '@ai', name: 'AI 预审服务', capacity: null, is_ai: true }, ...staff]
    : staff;
}
const selected = ref('');
const cache = ref<Record<string, Timeline>>({}),
  errors = ref<Record<string, string>>({});
const playing = ref(false),
  index = ref(0),
  speed = ref(1);
const current = computed(() => cache.value[selected.value]);
const frame = computed(() => current.value?.frames[index.value]);
const ready = computed(() => props.runs.filter((r) => !!cache.value[r.id]));
const last = computed(() => (cache.value[ready.value[0]?.id]?.frames.length ?? 1) - 1);
const progress = ref<Record<string, number>>({});
const panels = computed(() =>
  props.runs.map((run) => {
    const timeline = cache.value[run.id];
    const n = active.value ? (progress.value[run.id] ?? 0) : index.value;
    const f = timeline?.frames[n];
    const peak = timeline
      ? Math.max(
          0,
          ...timeline.frames
            .slice(0, n + 1)
            .map((item) =>
              Object.values(item.node_states).reduce((s, r) => s + r.waiting_queue, 0),
            ),
        )
      : 0;
    return {
      run,
      timeline,
      n,
      frame: f,
      peak,
      roles: timeline?.roles ?? configuredRoles(run),
      label: ws.runLabel(run.id, run.plan_title),
    };
  }),
);
const inFlight = new Set<string>();

const names: Record<string, string> = {
  task_created: '任务进入',
  human_processed: '人工处理',
  ai_processed: 'AI 预审',
  review_queued: '进入复核',
  review_completed: '完成复核',
  handoff_to_human: '转人工',
  rework_triggered: '触发返工',
  task_completed: '办结',
  task_failed: '失败',
};
async function load(id: string) {
  if (inFlight.has(id) || cache.value[id]) return;
  inFlight.add(id);
  errors.value[id] = '';
  try {
    const data = await api<Timeline>('runs/' + id + '/timeline');
    if (data.run_id !== id || !data.frames.length) throw Error('缺少可用的回放记录');
    progress.value[id] = 0;
    cache.value[id] = data;
  } catch (e) {
    errors.value[id] = (e as Error).message;
  } finally {
    inFlight.delete(id);
  }
}
watch(
  () => props.runs.map((r) => r.id + r.status).join(','),
  () => {
    for (const r of props.runs)
      if (r.status === 'completed' && !errors.value[r.id]) void load(r.id);
  },
  { immediate: true },
);
// Each early finisher starts at its own first frame. Once all requests settle,
// start the common clock once, without overriding later seeks or pauses.
const settled = computed(
  () =>
    !active.value &&
    props.runs.every((r) => r.status !== 'completed' || cache.value[r.id] || errors.value[r.id]),
);
let started = false;
watch([settled, () => ready.value.length], () => {
  if (settled.value && ready.value.length && !started) {
    started = true;
    index.value = 0;
    playing.value = true;
  }
});
watch([active, () => ready.value.length], ([on, count], _, cleanup) => {
  if (!on || !count) return;
  const timer = window.setInterval(() => {
    for (const r of ready.value)
      progress.value[r.id] = Math.min(last.value, progress.value[r.id] + 1);
  }, 1200);
  cleanup(() => clearInterval(timer));
});
function inspect(id: string) {
  selected.value = id;
  zoom.value = true;
}
function seek(n: number) {
  playing.value = false;
  index.value = n;
}
function toggle() {
  if (!playing.value && index.value === last.value) index.value = 0;
  playing.value = !playing.value;
}
watch([playing, speed], ([on, rate], _, cleanup) => {
  if (!on) return;
  const id = window.setInterval(() => {
    if (index.value < last.value) index.value++;
    if (index.value === last.value) playing.value = false;
  }, 1200 / rate);
  cleanup(() => window.clearInterval(id));
});
const cards: [keyof Frame['cumulative_metrics'], string, string][] = [
  ['completed_tasks', '累计办结', '单'],
  ['avg_response_minutes', '平均办结', '分钟'],
  ['cumulative_review_wait', '累计复核等待', '分钟'],
  ['ai_handled', 'AI 处理', '单'],
  ['handoff_count', '转人工', '单'],
  ['human_ops', '人工操作', '次'],
];
function fmt(n: number | null) {
  return n == null ? '—' : Number(n.toFixed(2));
}
const trends = computed(() =>
  cards.map(([key, title, unit]) => {
    const values = current.value?.frames.map((f) => f.cumulative_metrics[key]) || [];
    const max =
      Math.max(
        ...Object.values(cache.value).flatMap((t) =>
          t.frames.map((f) => f.cumulative_metrics[key] ?? 0),
        ),
      ) || 1;
    const y = (n: number) => 29 - (26 * n) / max;
    return {
      title,
      key,
      unit,
      y,
      points: values
        .map((v, i) => (v == null ? '' : (i * 100) / last.value + ',' + y(v)))
        .join(' '),
    };
  }),
);
const cursor = computed(() => (index.value * 100) / (last.value || 1));
</script>
<template>
  <section class="replay">
    <div v-if="!zoom" class="deck" :data-size="runs.length">
      <article
        v-for="p in panels"
        :key="p.run.id"
        class="run-panel"
        :data-frame="p.frame ? p.n + 1 : undefined"
      >
        <div class="card-heading">
          <strong>{{ p.label.title }}</strong>
          <button
            v-if="settled && p.timeline"
            @click="inspect(p.run.id)"
            title="放大详看（事件流 + 趋势图）"
          >
            <Maximize2 /> 放大详看
          </button>
        </div>
        <div class="pills-line">
          <span :class="p.run.status">{{ status(p.run) }}</span>
          <ReusedBaselineBadge :run-id="p.run.id" />
          <span v-if="p.label.badge">{{ p.label.badge }}</span>
          <small v-if="p.label.subtitle">{{ p.label.subtitle }}</small>
          <small v-if="p.frame">{{ p.n + 1 }} / {{ p.timeline?.frames.length }}</small>
        </div>
        <div class="map">
          <ReplayCanvas
            v-if="p.roles.length"
            :title="p.label.title"
            :roles="p.roles"
            :timeline="p.timeline"
            :frame="p.frame"
            :running="p.run.status === 'running'"
            :playing="active ? p.n < last : playing"
          />
          <small v-else>{{ p.timeline ? '本次未记录岗位活动' : '等待岗位配置' }}</small>
        </div>
        <p v-if="errors[p.run.id]" class="error">
          {{ errors[p.run.id] }} <button @click="load(p.run.id)">重试</button>
        </p>
        <div v-else-if="p.frame" class="live-values">
          <div>
            <small>累计办结 · 单</small><b>{{ p.frame.cumulative_metrics.completed_tasks }}</b>
          </div>
          <div>
            <small>平均办结 · 分</small
            ><b>{{ fmt(p.frame.cumulative_metrics.avg_response_minutes) }}</b>
          </div>
          <div>
            <small>累计复核等待 · 分</small
            ><b>{{ fmt(p.frame.cumulative_metrics.cumulative_review_wait) }}</b>
          </div>
          <div>
            <small>排队峰值 · 单</small><b>{{ p.peak }}</b>
          </div>
        </div>
        <small v-else>{{
          sanitizeEngineText(p.run.failure_reason || '') ||
          (p.run.status === 'completed' ? '正在读取业务事件…' : '完成后将自动回放实际业务事件')
        }}</small>
      </article>
    </div>
    <template v-else-if="current && frame">
      <div class="choices">
        <button @click="zoom = false"><Layers /> 多方案同屏对比</button>
        <button
          v-for="r in ready"
          :key="r.id"
          :aria-pressed="selected === r.id"
          @click="selected = r.id"
        >
          {{ ws.runTitle(r.id, r.plan_title) }}
        </button>
      </div>
      <div class="head">
        <b
          >{{ frame.label
          }}<InfoTip label="回放口径"
            >切换回放不改变分析对象。曲线按各方案回放进度对齐，共用同一指标的纵轴。等待按完成复核时入账。事件流仅展示本时段最近记录。</InfoTip
          ></b
        ><small
          >{{ executionSource(runs.find((r) => r.id === selected)) }} · 全部任务 · {{ index + 1 }} /
          {{ last + 1 }}</small
        >
      </div>
      <div class="scene">
        <div class="map">
          <ReplayCanvas
            :roles="current.roles"
            :title="current.plan_title"
            :timeline="current"
            :frame="frame"
            :playing="playing"
          />
          <small>时段末排队 · 橙色有等待，红色超过岗位人数。连线为本时段流转量。</small>
        </div>
        <div class="feed">
          <b>实时事件流</b>
          <div class="stream" :key="selected + ':' + index">
            <small v-if="!frame.recent_events.length">本时段无业务事件</small>
            <article v-for="(e, i) in [...frame.recent_events].reverse()" :key="i">
              <strong>{{ names[e.event_type] || e.event_type }}</strong> ·
              {{ fmt(e.timestamp_minutes) }} 分
              <div>{{ e.task_id }} · {{ e.task_type }}</div>
              <small
                >{{
                  current.roles.find((r) => r.id === e.actor_role_id)?.name || stageName(e.stage)
                }}
                · 等 {{ fmt(e.wait_minutes) }} 分 / 办 {{ fmt(e.work_minutes) }} 分</small
              >
            </article>
          </div>
        </div>
      </div>
      <div class="trends">
        <div v-for="c in trends" :key="c.key" :data-metric="c.key">
          <small>{{ c.title }} · {{ c.unit }}</small>
          <strong>{{ fmt(frame.cumulative_metrics[c.key]) }}</strong>
          <svg viewBox="-3 0 106 34" preserveAspectRatio="none" aria-hidden="true">
            <polyline fill="none" stroke="currentColor" stroke-width="1.8" :points="c.points" />
            <line :x1="cursor" :x2="cursor" y1="0" y2="34" stroke="var(--replay-cursor)" />
            <circle
              v-if="frame.cumulative_metrics[c.key] != null"
              :cx="cursor"
              :cy="c.y(frame.cumulative_metrics[c.key]!)"
              r="2.6"
              fill="var(--replay-cursor)"
            />
          </svg>
        </div>
      </div>
    </template>
    <div class="clock" v-if="settled && ready.length">
      <div class="head" v-if="!zoom">
        <b
          >同步回放 · 时段 {{ index + 1 }} / {{ last + 1
          }}<InfoTip label="同步回放口径">按各方案进度对齐 · 峰值按各时段末排队总数统计</InfoTip></b
        >
      </div>
      <input
        aria-label="回放进度"
        type="range"
        min="0"
        :max="last"
        :value="index"
        @input="seek(($event.target as HTMLInputElement).valueAsNumber)"
      />
      <div class="transport">
        <button @click="seek(0)">回到起点</button>
        <button :disabled="index === 0" @click="seek(index - 1)">上一时段</button>
        <button class="play" @click="toggle">{{ playing ? '暂停' : '播放' }}</button>
        <button :disabled="index === last" @click="seek(index + 1)">下一时段</button>
        <select aria-label="播放速度" v-model.number="speed">
          <option v-for="rate in [0.5, 1, 2, 4]" :key="rate" :value="rate">{{ rate }}x</option>
        </select>
      </div>
    </div>
  </section>
</template>
<style scoped>
.deck {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}
.deck[data-size='1'] {
  grid-template-columns: minmax(0, 540px);
  justify-content: center;
}
.deck[data-size='3'] {
  grid-template-columns: repeat(3, minmax(0, 1fr));
}
.run-panel {
  display: flex;
  flex-direction: column;
  min-width: 0;
  padding: 12px;
  border: 1px solid var(--line);
  border-radius: 14px;
  background: linear-gradient(var(--surface-soft), var(--surface) 29%);
}
.run-panel:nth-child(2) {
  background: linear-gradient(var(--success-soft), var(--surface) 29%);
}
.run-panel:nth-child(3) {
  background: linear-gradient(var(--accent-soft), var(--surface) 29%);
}
.card-heading,
.pills-line {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.card-heading strong {
  font-size: 1.07rem;
  line-height: 1.4;
  flex: 1 1 134px;
}
.replay .card-heading button {
  font-size: 12px;
  padding: 4px 6px;
  color: var(--blue);
}
.replay button svg {
  width: 1em;
  height: 1em;
  vertical-align: -0.12em;
}
.pills-line {
  margin: 8px 0 10px;
  font-size: 0.86rem;
}
.pills-line small:last-child {
  margin-left: auto;
}
.pills-line span {
  border-radius: 7px;
  padding: 2px 7px;
  background: var(--surface-soft);
  color: var(--sub);
}
.pills-line .completed {
  background: var(--success-soft);
  color: var(--success);
}
.pills-line .running {
  background: var(--accent-soft);
  color: var(--accent-text);
}
.pills-line .failed {
  background: var(--danger-soft);
  color: var(--danger);
}
.deck .map {
  flex: 1;
  min-height: 174px;
  margin-bottom: 10px;
  padding: 4px;
}
.live-values {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 6px;
  line-height: 1.4;
}
.live-values div {
  border-radius: 9px;
  background: var(--surface-soft);
  padding: 7px 9px;
}
.live-values div:nth-child(3) {
  background: var(--accent-soft);
  color: var(--accent-text);
}
.live-values small {
  font-size: clamp(11px, 1.3cqw, 13px);
}
.live-values b {
  display: block;
  font-size: 1.18rem;
}
@container (min-width:546px) and (max-width:869px) {
  .deck[data-size='3'] {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .deck[data-size='3'] .run-panel:last-child {
    grid-column: 1/-1;
    width: calc(50% - 6px);
    justify-self: center;
  }
}
@container (max-width:545px) {
  .deck,
  .deck[data-size='3'] {
    grid-template-columns: minmax(0, 1fr);
  }
}

.replay {
  container-type: inline-size;
  min-width: 0;
  overflow-wrap: anywhere;
  font-variant-numeric: tabular-nums;
  background: var(--surface);
  border: 1px solid var(--line);
  padding: 14px;
  border-radius: 16px;
}
.choices,
.head,
.transport {
  display: flex;
  gap: 6px;
  align-items: center;
  flex-wrap: wrap;
}
.head {
  justify-content: space-between;
  margin: 12px 0;
}
.replay button,
.replay select {
  border: 1px solid var(--line-dark);
  border-radius: 10px;
  padding: 7px 10px;
  background: var(--surface);
  font-size: 0.9rem;
  width: auto;
}
.choices button {
  flex: 1 1 130px;
  overflow-wrap: anywhere;
}
.replay button[aria-pressed='true'],
.replay .play {
  background: var(--replay-entry);
  color: var(--on-primary);
}
.scene {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(165px, 29%);
  gap: 10px;
}
.map {
  display: grid;
  align-content: center;
  background:
    radial-gradient(var(--line) 0.9px, transparent 1px) 0 0/13px 13px,
    var(--replay-map);
  border-radius: 12px;
  padding: 6px;
  min-height: 240px;
  min-width: 0;
}
.map small {
  text-align: center;
}
.feed {
  display: flex;
  flex-direction: column;
  min-height: 0;
  background: var(--surface-soft);
  border-radius: 12px;
  padding: 10px;
  gap: 6px;
}
.stream {
  overflow: auto;
  height: 0;
  flex-grow: 1;
  font-size: 0.88rem;
}
.stream article {
  background: var(--surface);
  padding: 8px;
  border-radius: 9px;
  margin-bottom: 6px;
}
.stream strong {
  color: var(--success);
}
.replay input[type='range'] {
  accent-color: var(--accent);
  padding: 0;
  width: 100%;
  margin: 12px 0;
  display: block;
}
.transport {
  justify-content: center;
}
.trends {
  display: grid;
  grid-template-columns: repeat(6, minmax(0, 1fr));
  gap: 6px;
  margin: 12px 0 6px;
}
.trends div {
  background: var(--surface-soft);
  color: var(--blue);
  padding: 8px;
  border-radius: 10px;
}
.trends div:nth-child(3) {
  background: var(--accent-soft);
  color: var(--accent-text);
}
.trends strong {
  display: block;
  font-size: 1.2rem;
}
.trends svg {
  width: 100%;
  height: 34px;
  display: block;
}
@container (max-width:800px) {
  .trends {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}
@container (max-width:570px) {
  .scene {
    grid-template-columns: 100%;
  }
  .feed {
    height: 160px;
  }
  .map {
    min-height: 0;
  }
}
</style>
