<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { api, type Run } from '../api';
import type { Frame, Timeline } from '../domain/timeline';
import ReplayCanvas from './ReplayCanvas.vue';
import { stageName, executionSource } from '../domain/metrics';
const props = defineProps<{ runs: Run[]; initial: string }>();
const selected = ref(props.runs.find((r) => r.id === props.initial)?.id || props.runs[0].id);
const cache = ref<Record<string, Timeline>>({}),
  errors = ref<Record<string, string>>({});
const playing = ref(false),
  index = ref(0),
  speed = ref(1);
const current = computed(() => cache.value[selected.value]);
const frame = computed(() => current.value?.frames[index.value]);
const last = computed(() => (current.value?.frames.length || 1) - 1);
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
  errors.value[id] = '';
  try {
    cache.value[id] = await api<Timeline>('runs/' + id + '/timeline');
  } catch (e) {
    errors.value[id] = (e as Error).message;
  }
}
watch(
  () => props.runs.map((r) => r.id).join(','),
  () => {
    for (const run of props.runs) if (!cache.value[run.id]) void load(run.id);
  },
  { immediate: true },
);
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
const cursor = computed(() => (index.value * 100) / last.value);
</script>
<template>
  <section class="replay">
    <div class="choices">
      <button
        v-for="r in runs"
        :key="r.id"
        :aria-pressed="selected === r.id"
        @click="
          playing = false;
          selected = r.id;
        "
      >
        {{ r.plan_title }}
      </button>
    </div>
    <p v-if="errors[selected]" class="error">
      {{ errors[selected] }} <button class="btn" @click="load(selected)">重试</button>
    </p>
    <p v-else-if="!current">正在读取业务事件…</p>
    <template v-else-if="frame">
      <div class="head">
        <b>{{ frame.label }}</b><small
          >{{ executionSource(runs.find((r) => r.id === selected)) }} · 全部任务 · {{ index + 1 }} /
          {{ last + 1 }}</small
        >
      </div>
      <div class="scene">
        <div class="map">
          <ReplayCanvas :timeline="current" :frame="frame" :playing="playing" />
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
      <div class="trends">
        <div v-for="c in trends" :key="c.key" :data-metric="c.key">
          <small>{{ c.title }} · {{ c.unit }}</small>
          <strong>{{ fmt(frame.cumulative_metrics[c.key]) }}</strong>
          <svg viewBox="-3 0 106 34" preserveAspectRatio="none" aria-hidden="true">
            <polyline fill="none" stroke="currentColor" stroke-width="1.8" :points="c.points" />
            <line :x1="cursor" :x2="cursor" y1="0" y2="34" stroke="#d38033" />
            <circle
              v-if="frame.cumulative_metrics[c.key] != null"
              :cx="cursor"
              :cy="c.y(frame.cumulative_metrics[c.key]!)"
              r="2.6"
              fill="#bc5a13"
            />
          </svg>
        </div>
      </div>
      <small
        >切换回放不改变分析对象。曲线按各方案回放进度对齐，共用同一指标的纵轴。等待按完成复核时入账。事件流仅展示本时段最近记录。</small
      >
    </template>
  </section>
</template>
<style scoped>
.replay {
  container-type: inline-size;
  min-width: 0;
  overflow-wrap: anywhere;
  font-variant-numeric: tabular-nums;
  background: #fff;
  border: 1px solid #d5e2ef;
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
  border: 1px solid #d8e2ee;
  border-radius: 10px;
  padding: 7px 10px;
  background: white;
  font-size: 0.9rem;
  width: auto;
}
.choices button {
  flex: 1 1 130px;
  overflow-wrap: anywhere;
}
.replay button[aria-pressed='true'],
.replay .play {
  background: #35557a;
  color: white;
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
    radial-gradient(#dfe8f2 0.9px, transparent 1px) 0 0/13px 13px,
    #f6f9fd;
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
  background: #f2f6fb;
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
  background: white;
  padding: 8px;
  border-radius: 9px;
  margin-bottom: 6px;
}
.stream strong {
  color: #205f61;
}
.replay input[type='range'] {
  accent-color: #36577e;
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
  background: #f3f7fb;
  color: #296489;
  padding: 8px;
  border-radius: 10px;
}
.trends div:nth-child(3) {
  background: #fff5e9;
  color: #a6541c;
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
