<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import {
  ArrowRight,
  Lightbulb,
  Inbox,
  CircleCheckBig,
  Cpu,
  UserRound,
  ShieldCheck,
} from '@lucide/vue';
import { schemes, type Scene } from '../../domain/landingData';
import FlowPath from './FlowPath.vue';
import LandingTabs from './LandingTabs.vue';

const scene = defineModel<Scene>({ required: true });
const sceneIndex = computed({
  get: () => Number(scene.value === 'warehouse'),
  set: (i) => (scene.value = i ? 'warehouse' : 'service'),
});
const warehouse = computed(() => scene.value === 'warehouse');
const plan = ref(0);
watch(scene, () => (plan.value = 0));
const data = computed(() => schemes[scene.value][plan.value]);
const labels = ['平均办结时长', '一线负荷', '复核等待', '整班预算'];
function delta(i: number) {
  const base = schemes[scene.value][0].metrics[i];
  const diff = (data.value.metrics[i] / base - 1) * 100;
  return (diff > 0 ? '+' : '') + diff.toFixed(1) + '%';
}
const blue = '#0055ff';
const aiColor = computed(() => ['#5d6b80', '#007785', blue][plan.value]);
const split = computed(() => (warehouse.value ? [0, 50, 100] : [0, 65, 90])[plan.value]);
const roles = computed(() => [
  {
    name: warehouse.value ? '单证员' : '客服坐席',
    icon: UserRound,
    x: 133,
    y: 176,
    load: data.value.metrics[1],
    peak: data.value.peaks[0],
  },
  {
    name: warehouse.value ? '复核员' : '审核主管',
    icon: ShieldCheck,
    x: 328,
    y: 92,
    load: data.value.reviewLoad,
    peak: data.value.peaks[1],
  },
]);
function status(peak: number) {
  return peak >= 9
    ? { color: '#b42318', label: '排队瓶颈' }
    : peak >= 4
      ? { color: '#945005', label: '繁忙' }
      : { color: '#047452', label: '流畅' };
}
</script>
<template>
  <section id="schemes" class="lp-section lp-pale" tabindex="-1">
    <div class="lp-wrap">
      <div class="lp-heading">
        <span>方案推演</span>
        <h2>AI 分担多少？</h2>
      </div>
      <div class="lp-scheme-controls">
        <LandingTabs
          v-model="sceneIndex"
          label="业务场景"
          :options="['客户服务场景', '电商仓储 · 出库审核']"
        />
        <LandingTabs
          v-model="plan"
          label="引入方案"
          :options="schemes[scene].map((s) => s.title)"
        />
      </div>
      <div class="lp-panel lp-scheme">
        <div class="lp-division">
          <h3>人机分工</h3>
          <ol :key="data.title" class="lp-change" aria-live="polite">
            <li v-for="([step, tag], i) in data.steps" :key="step">
              <i>0{{ i + 1 }}</i>
              <div>
                <b>{{ step }}</b>
                <small v-if="plan" :class="{ warning: tag.includes('过载') }">{{ tag }}</small>
              </div>
            </li>
          </ol>
          <div class="lp-note">
            <b><Lightbulb />发现</b>
            <p>{{ data.observation }}</p>
          </div>
        </div>
        <div class="lp-simulation">
          <div class="lp-control">
            <h3>任务流转</h3>
            <small>8 小时 · {{ warehouse ? 120 : 160 }} 件 · 种子 42</small>
          </div>
          <svg viewBox="0 0 580 280" aria-label="任务分流、岗位负荷与排队峰值">
            <g :key="data.title" class="lp-change">
              <FlowPath
                v-if="split"
                d="M49 132V51H202L392 51V126"
                :color="plan === 1 ? '#00b8d9' : blue"
                :width="3 + split / 12"
              />
              <FlowPath
                v-if="split < 100"
                d="M49 132V215H198H528V139"
                :color="blue"
                :width="3 + (100 - split) / 12"
              />
              <FlowPath d="M49 139H395H528" color="#6987b8" :width="4" />
              <template v-if="split">
                <FlowPath d="M203 70V199" color="#7792b8" :width="4" />
                <FlowPath d="M243 196L325 157H390" :color="blue" :width="4" />
              </template>
              <FlowPath d="M398 139H530" :color="blue" :width="4 + data.aiCount / 14" />
              <g font-size="12" font-weight="600" text-anchor="middle" fill="#255290">
                <text x="66" y="35">
                  {{ split ? (warehouse ? '普通单' : '咨询') + split + '% AI 分流' : '100% 人工' }}
                </text>
                <text v-if="split" x="394" y="35">{{ data.aiCount }} 单集中复核</text>
                <text v-if="split" x="212" y="115" text-anchor="start">
                  {{ data.handoffs }} 单转人工
                </text>
                <text x="283" y="131">
                  {{ warehouse ? '易碎品' : '高额赔付' }}
                </text>
                <text v-if="split < 100" x="413" y="237">人工直办</text>
              </g>
            </g>
            <g
              v-for="(name, i) in ['任务接入', '办结交付']"
              :key="name"
              :transform="`translate(${i ? 530 : 49} 139)`"
            >
              <rect
                x="-43"
                y="-34"
                width="86"
                height="68"
                rx="10"
                fill="#ebf2ff"
                stroke="#ccddff"
              />
              <component :is="i ? CircleCheckBig : Inbox" x="-12" y="-24" color="#0055ff" />
              <text text-anchor="middle" y="21" font-size="15" font-weight="600">
                {{ name }}
              </text>
            </g>
            <g
              transform="translate(133 17)"
              :aria-label="'AI 处理节点 · ' + ['未启用', '辅助', '主办'][plan]"
              role="img"
            >
              <rect width="140" height="69" rx="10" :fill="aiColor" />
              <Cpu x="10" y="12" color="white" />
              <text x="41" y="29" font-size="15" font-weight="600" fill="white">AI 处理节点</text>
              <text x="70" y="53" text-anchor="middle" fill="white" font-size="14">
                {{ plan ? data.aiCount + ' 单 · ' + (plan === 1 ? '辅助' : '主办') : '未启用' }}
              </text>
            </g>
            <g
              v-for="role in roles"
              :key="role.x"
              class="lp-role"
              :transform="`translate(${role.x} ${role.y})`"
              :color="status(role.peak).color"
              role="img"
              :aria-label="role.name + ' · ' + status(role.peak).label"
            >
              <rect width="140" height="88" rx="10" fill="white" stroke="currentColor" />
              <component :is="role.icon" x="10" y="9" />
              <text x="37" y="26" font-weight="600" font-size="15">
                {{ role.name }}
              </text>
              <rect x="11" y="39" width="118" height="7" rx="3.5" fill="#eef3fc" />
              <rect
                class="lp-load"
                x="11"
                y="39"
                :width="role.load * 1.18"
                height="7"
                rx="3.5"
                fill="currentColor"
              />
              <text x="129" y="26" font-size="12" text-anchor="end">
                {{ Math.round(role.load) }}%
              </text>
              <g class="lp-queue" fill="currentColor">
                <rect
                  x="8"
                  y="55"
                  :width="role.peak >= 9 ? 61 : 37"
                  height="24"
                  rx="6"
                  opacity=".1"
                />
                <text :key="data.title" x="14" y="72" font-size="12">
                  {{ status(role.peak).label }}
                </text>
              </g>
              <text x="129" y="72" font-size="12" text-anchor="end">峰值 {{ role.peak }} 件</text>
            </g>
          </svg>
          <div class="lp-metrics" role="group" aria-live="polite" aria-label="指标与相对纯人工变化">
            <div v-for="(value, i) in data.metrics" :key="labels[i]">
              <small>{{ labels[i] }}</small>
              <b :key="data.title"
                >{{ i === 3 ? '¥' : '' }}{{ value.toFixed(2)
                }}<span>{{ [' 分', '%', ' 分', ''][i] }}</span></b
              >
              <small v-if="plan" :class="{ saving: delta(i).startsWith('-') }"
                >较基线 {{ delta(i) }}</small
              >
            </div>
          </div>
          <small>排队 ≥4 件繁忙，≥9 件为瓶颈。复核含人工专办件。</small>
        </div>
      </div>
      <div class="lp-convert">
        试用你的数据
        <RouterLink class="lp-action" to="/workbench">进入工作台 <ArrowRight /></RouterLink>
      </div>
    </div>
  </section>
</template>

<style scoped>
.lp-note {
  align-self: stretch;
}
@media (prefers-reduced-motion: no-preference) {
  .lp-role {
    transition: color 320ms var(--ease-out);
  }
  .lp-load,
  .lp-queue rect {
    transition: width 480ms var(--ease-out);
  }
  .lp-metrics b,
  .lp-queue text {
    transform-box: fill-box;
    transform-origin: center;
    animation: lp-refresh 400ms var(--ease-out);
  }
}
@keyframes lp-refresh {
  from {
    transform: translateY(4px) scale(0.92);
  }
  50% {
    transform: translateY(-1px) scale(1.025);
  }
  to {
    transform: none;
  }
}
</style>
