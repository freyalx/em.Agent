<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, nextTick } from 'vue';
import { useRouter } from 'vue-router';
import {
  ArrowDown,
  ArrowRight,
  ChevronDown,
  Network,
  Boxes,
  ShieldCheck,
  FileText,
  Warehouse,
  Headset,
  Store,
  ClipboardCheck,
  UserRound,
} from '@lucide/vue';
import { useApp } from '../store';
import { createExample, createWarehouseExample } from '../domain/example';
import { ENGINE_NAME } from '../domain/metrics';
import { isSample } from '../domain/navigation';
import {
  cases,
  impacts,
  pillars,
  scenarios,
  workflow,
  type Scene,
  type Department,
} from '../domain/landingData';
import Modal from '../components/Modal.vue';
import EnterpriseSandboxHero from '../components/landing/EnterpriseSandboxHero.vue';
import DepartmentScene from '../components/landing/DepartmentScene.vue';
import HomepageSchemeSandbox from '../components/landing/HomepageSchemeSandbox.vue';
import ExperimentChart from '../components/landing/ExperimentChart.vue';
import LandingTabs from '../components/landing/LandingTabs.vue';
import '../styles/landing.css';

const app = useApp(),
  router = useRouter();
const scrolled = ref(false),
  progress = ref<HTMLDivElement>(),
  menu = ref(false),
  trigger = ref<HTMLButtonElement>(),
  dropdown = ref<HTMLElement>();
const scene = ref<Scene>('service'),
  view = ref(0),
  caseIndex = ref(0),
  highlight = ref('');
const impact = computed(() => impacts[view.value]),
  experiment = computed(() => cases[caseIndex.value]);
const step = ref(0);
const kpis = computed(() => {
  const { core, extra } = experiment.value;
  return [
    core[0].toFixed(2) + ' → ' + core[1].toFixed(2),
    core[2].toFixed(2),
    extra[2].replace(/ 分钟$/, ''),
  ];
});
const modal = ref<'report' | 'docs' | null>(null),
  creating = ref<Scene | null>(null);
const menuGroups = [
  {
    title: '可交互试运行场景',
    items: [
      ['warehouse', '电商仓储出库审核', Warehouse],
      ['service', '客户服务工单分流', Headset],
    ],
  },
  {
    title: '行业专题研究',
    items: [
      ['store', '门店技术支持', Store],
      ['order', '订单审核与组织培养', ClipboardCheck],
    ],
  },
] as const;
function scroll() {
  scrolled.value = window.scrollY > 24;
  const range = document.documentElement.scrollHeight - window.innerHeight;
  const ratio = range > 0 ? Math.min(1, Math.max(0, window.scrollY / range)) : 0;
  if (progress.value) progress.value.style.transform = 'scaleX(' + ratio + ')';
}
function moveStep(event: KeyboardEvent, current: number) {
  const count = workflow.length;
  const target: Record<string, number> = {
    ArrowLeft: (current + count - 1) % count,
    ArrowRight: (current + 1) % count,
    Home: 0,
    End: count - 1,
  };
  if (!Object.hasOwn(target, event.key)) return;
  event.preventDefault();
  const list = (event.currentTarget as HTMLElement).closest('ol')!;
  list.querySelectorAll('button')[target[event.key]].focus();
}
function outside(event: Event) {
  if (!dropdown.value?.contains(event.target as Node)) menu.value = false;
}
function leaveMenu() {
  if (!dropdown.value?.querySelector('[role="menuitem"]:focus')) menu.value = false;
}
function escape(event: KeyboardEvent) {
  if (event.key !== 'Escape') return;
  if (!menu.value) return;
  menu.value = false;
  trigger.value?.focus();
}
async function menuKey(direction: number) {
  menu.value = true;
  await nextTick();
  const items = Array.from(dropdown.value!.querySelectorAll<HTMLButtonElement>('[role=menuitem]'));
  const at = items.findIndex((item) => item === document.activeElement);
  items[
    at < 0
      ? direction === 1
        ? 0
        : items.length - 1
      : (at + direction + items.length) % items.length
  ].focus();
}
let observer: IntersectionObserver | undefined;
let resize: ResizeObserver | undefined;
onMounted(() => {
  scroll();
  resize = new ResizeObserver(scroll);
  resize.observe(document.documentElement);
  window.addEventListener('resize', scroll);
  window.addEventListener('scroll', scroll, { passive: true });
  document.addEventListener('pointerdown', outside);
  document.addEventListener('keydown', escape);
  document.addEventListener('focusin', outside);
  observer = new IntersectionObserver((entries) => {
    for (const entry of entries)
      if (entry.isIntersecting) {
        entry.target.classList.add('lp-revealed');
        observer?.unobserve(entry.target);
      }
  });
  document.querySelectorAll('.landing-page .lp-section').forEach((node) => observer?.observe(node));
});
onUnmounted(() => {
  resize?.disconnect();
  window.removeEventListener('resize', scroll);
  window.removeEventListener('scroll', scroll);
  document.removeEventListener('pointerdown', outside);
  document.removeEventListener('keydown', escape);
  document.removeEventListener('focusin', outside);
  observer?.disconnect();
});
async function go(id: string) {
  menu.value = false;
  await nextTick();
  const target = document.getElementById(id);
  target?.focus({ preventScroll: true });
  target?.scrollIntoView({
    behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth',
  });
}
function select(id: Department | 'store' | 'order') {
  highlight.value = id;
  if (isSample(id)) {
    scene.value = id;
    go('schemes');
  } else if (id === 'research') go('scenarios');
  else if (id === 'people') {
    view.value = 0;
    go('impacts');
  } else {
    caseIndex.value = Number(id === 'store');
    go('cases');
  }
}
async function start(sample: Scene) {
  if (creating.value) return;
  if (!app.user) return router.push({ path: '/login', query: { redirect: '/workbench', sample } });
  creating.value = sample;
  try {
    const project = await (sample === 'warehouse' ? createWarehouseExample() : createExample());
    await app.load();
    await router.push('/projects/' + project.id + (sample === 'warehouse' ? '/4' : '/1'));
  } catch (e) {
    app.fail(e);
  } finally {
    creating.value = null;
  }
}
</script>

<template>
  <div class="landing-page">
    <header class="lp-nav" :class="{ scrolled }">
      <div class="lp-wrap">
        <a class="lp-logo" href="#hero" @click.prevent="go('hero')"
          ><img src="/mark.svg" alt="" />算境 <small>AI 入企沙盘</small></a
        >
        <nav aria-label="官网导航">
          <a href="#hero" @click.prevent="go('hero')">首页</a>
          <div
            ref="dropdown"
            class="lp-dropdown"
            @mouseenter="menu = true"
            @mouseleave="leaveMenu"
            @keydown.down.prevent="menuKey(1)"
            @keydown.up.prevent="menuKey(-1)"
          >
            <button
              ref="trigger"
              aria-haspopup="menu"
              aria-controls="scene-menu"
              :aria-expanded="menu"
              @click="menu = true"
            >
              沙盘场景 <ChevronDown />
            </button>
            <div v-show="menu" role="menu" aria-label="沙盘场景" id="scene-menu">
              <div
                v-for="group in menuGroups"
                :key="group.title"
                role="group"
                :aria-label="group.title"
              >
                <small>{{ group.title }}</small>
                <button
                  v-for="[id, title, icon] in group.items"
                  :key="id"
                  role="menuitem"
                  @click="select(id)"
                >
                  <component :is="icon" />{{ title }}
                </button>
              </div>
            </div>
          </div>
          <a href="#methodology" @click.prevent="go('methodology')">推演方法</a>
          <a href="#cases" @click.prevent="go('cases')">示例报告</a>
        </nav>
        <div class="lp-actions">
          <RouterLink v-if="app.user" class="lp-user" to="/me"
            ><UserRound /><span>{{ app.user.nickname }}</span></RouterLink
          >
          <RouterLink v-else to="/login">登录</RouterLink>
          <RouterLink class="lp-action" to="/workbench">进入工作台 <ArrowRight /></RouterLink>
        </div>
      </div>
      <div class="lp-progress" ref="progress" aria-hidden="true"></div>
    </header>
    <main>
      <section id="hero" tabindex="-1">
        <div class="lp-wrap">
          <div class="lp-pitch">
            <div class="lp-eyebrow">多智能体企业仿真决策平台 · openJiuwen × {{ ENGINE_NAME }}</div>
            <h1>AI 进入企业后，<br />工作会怎样改变？</h1>
            <p>先在沙盘试运行，再决定如何引入 AI。</p>
            <div class="lp-actions">
              <button class="lp-action" :disabled="!!creating" @click="start('warehouse')">
                {{ creating === 'warehouse' ? '创建中…' : '体验示例沙盘' }} <ArrowRight />
              </button>
              <button class="lp-action secondary" @click="go('schemes')">
                查看推演流程 <ArrowDown />
              </button>
            </div>
            <div class="lp-facts">
              <div><b>5</b>专家智能体</div>
              <div><b>3</b>方案对照</div>
              <div><b>100%</b>事件可溯源</div>
            </div>
          </div>
          <EnterpriseSandboxHero @select="select" />
        </div>
      </section>
      <section id="scenarios" class="lp-section" tabindex="-1">
        <div class="lp-wrap">
          <div class="lp-heading">
            <span>业务场景</span>
            <h2>聚焦真实企业业务场景</h2>
          </div>
          <div class="lp-grid">
            <article
              v-for="(item, i) in scenarios"
              :key="item.id"
              :style="{ '--order': i }"
              class="lp-panel lp-card"
              :class="{ highlighted: highlight === item.id }"
            >
              <div class="lp-picture">
                <svg viewBox="0 0 580 180" aria-hidden="true">
                  <g transform="translate(290 108) scale(.92)">
                    <DepartmentScene :kind="item.id" />
                  </g>
                  <path
                    class="lp-track"
                    d="M55 82l67 39 87 -50M380 76l77 45 69 -40"
                    fill="none"
                    stroke="#8fbef9"
                    stroke-width="1.5"
                    stroke-dasharray="6 5"
                  />
                  <circle v-for="x in [55, 526]" :key="x" :cx="x" cy="82" r="5" fill="#00b8d9" />
                </svg>
                <span>{{ item.badge }}</span>
              </div>
              <div class="lp-copy">
                <h3>{{ item.name }}</h3>
                <p>{{ item.question }}</p>
                <div class="lp-chips">
                  <span v-for="chip in item.chips" :key="chip">{{ chip }}</span>
                </div>
                <div class="lp-actions">
                  <button
                    class="lp-link"
                    @click="select(item.id === 'research' ? 'people' : item.id)"
                  >
                    {{ item.action }} <ArrowRight />
                  </button>
                  <button
                    v-if="isSample(item.id)"
                    :disabled="!!creating"
                    @click="isSample(item.id) && start(item.id)"
                  >
                    {{ creating === item.id ? '创建中…' : '启动真实项目' }}
                  </button>
                </div>
              </div>
            </article>
          </div>
        </div>
      </section>
      <HomepageSchemeSandbox v-model="scene" />
      <section id="impacts" class="lp-section" tabindex="-1">
        <div class="lp-wrap">
          <div class="lp-section-head">
            <div class="lp-heading">
              <span>组织影响</span>
              <h2>谁减负，谁承压？</h2>
            </div>
            <LandingTabs v-model="view" label="组织视角" :options="impacts.map((i) => i.title)" />
          </div>
          <div :key="view" class="lp-impacts" aria-live="polite">
            <div class="lp-insight">
              <small>{{ impact.source }}</small>
              <h3>{{ impact.headline }}</h3>
              <div
                v-for="([label, value], i) in impact.bars"
                :key="label"
                :style="{ '--order': i }"
              >
                {{ label }}<b>{{ value }}%</b>
                <div><i :style="{ width: value + '%' }" /></div>
              </div>
            </div>
            <div class="lp-list">
              <article
                v-for="([title, detail], i) in impact.cards"
                :key="title"
                class="lp-panel"
                :style="{ '--order': i + 1 }"
              >
                <span>0{{ i + 1 }}</span>
                <div>
                  <h4>{{ title }}</h4>
                  <p>{{ detail }}</p>
                </div>
              </article>
            </div>
          </div>
        </div>
      </section>
      <section id="cases" class="lp-section" tabindex="-1">
        <div class="lp-wrap">
          <div class="lp-section-head">
            <div class="lp-heading">
              <span>实测案例</span>
              <h2>用数据验证决策</h2>
            </div>
            <LandingTabs
              v-model="caseIndex"
              label="实测案例"
              :options="cases.map((c, i) => '案例 ' + 'AB'[i] + ' · ' + c.title)"
            />
          </div>
          <div class="lp-panel lp-case">
            <ExperimentChart :experiment="experiment" />
            <article :key="caseIndex" class="lp-change">
              <h3>{{ experiment.headline }}</h3>
              <div class="lp-kpis">
                <div v-for="(label, i) in experiment.kpiLabels" :key="label">
                  <strong>{{ kpis[i] }}</strong><small>{{ label }}</small>
                </div>
              </div>
              <p><b>发现</b>{{ experiment.takeaway }}</p>
              <p><b>建议</b>{{ experiment.pilot }}</p>
              <button class="lp-action" @click="modal = 'report'">
                <FileText />预览示例决策报告
              </button>
            </article>
          </div>
        </div>
      </section>
      <section id="methodology" class="lp-section" tabindex="-1">
        <div class="lp-wrap">
          <div class="lp-heading">
            <span>技术架构</span>
            <h2>推演如何运转？</h2>
          </div>
          <div class="lp-pillars">
            <article
              v-for="([name, engine, body], i) in pillars"
              :key="name"
              :style="{ '--order': i }"
            >
              <component :is="[Network, Boxes, ShieldCheck][i]" />
              <h3>{{ name }}</h3>
              <b>{{ engine }}</b>
              <p>{{ body }}</p>
            </article>
          </div>
          <ol class="lp-steps" aria-label="5 步沙盘推演闭环">
            <li v-for="([name], i) in workflow" :key="name" :style="{ '--order': i }">
              <button
                :aria-pressed="step === i"
                aria-controls="step-detail"
                @mouseenter="step = i"
                @focus="step = i"
                @click="step = i"
                @keydown="moveStep($event, i)"
              >
                <b>0{{ i + 1 }}</b
                >{{ name }}
              </button>
              <i v-if="i < workflow.length - 1" aria-hidden="true"></i>
            </li>
          </ol>
          <p id="step-detail" aria-live="polite">
            <span :key="step">{{ workflow[step][2] }}</span>
          </p>
        </div>
      </section>
      <section class="lp-end">
        <h2>试推演你的方案</h2>
        <div class="lp-actions">
          <RouterLink class="lp-action" to="/workbench">进入工作台 <ArrowRight /></RouterLink
          ><button class="lp-action secondary" @click="modal = 'docs'">查看使用文档</button>
        </div>
      </section>
    </main>
    <footer>
      <div class="lp-wrap">
        <div>
          <a class="lp-logo" href="#hero" @click.prevent="go('hero')"
            ><img src="/mark.svg" alt="" />算境 <small>AI 入企沙盘</small></a
          >
        </div>
        <div>
          <b>探索沙盘</b>
          <a
            v-for="(label, id) in {
              scenarios: '沙盘场景',
              schemes: '方案对比',
              cases: '实测案例',
              methodology: '技术架构',
            }"
            :key="id"
            :href="'#' + id"
            @click.prevent="go(id)"
            >{{ label }}</a
          >
        </div>
        <div>
          <b>工作台</b><RouterLink to="/workbench">进入工作台</RouterLink
          ><button @click="modal = 'docs'">使用文档</button
          ><RouterLink to="/login">登录 / 注册</RouterLink>
        </div>
        <small>算境 · AI 入企沙盘 · em.Agent · 基于 openJiuwen 与 {{ ENGINE_NAME }} 构建</small>
      </div>
    </footer>
    <Modal
      v-if="modal"
      :title="modal === 'docs' ? '快速上手与使用文档' : '示例决策报告 · ' + experiment.title"
      @close="modal = null"
    >
      <template v-if="modal === 'docs'">
        <div v-for="([step, detail], i) in workflow" :key="step">
          <h4>0{{ i + 1 }} · {{ step }}</h4>
          <p>{{ detail }}</p>
        </div>
        <div class="lp-note">
          <h4>示例资料格式</h4>
          <p>
            制度可用 TXT、Markdown、PDF 或 DOCX，写明人数、权限和复核条件。业务量表可用 CSV 或
            XLSX，每行一种任务。
          </p>
          <small
            >任务类型、单量、人工分钟、AI分钟、转人工百分比、复核分钟、到达小时、人工时薪、AI单价</small
          >
        </div>
      </template>
      <template v-else>
        <div>
          <small>只读预览 · 同输入快照 · seed=42</small>
          <h3>{{ experiment.question }}</h3>
          <p>{{ experiment.setup }}</p>
        </div>
        <div>
          <h4>摘要结论</h4>
          <p>{{ experiment.finding }}</p>
        </div>
        <table>
          <caption>
            三方案指标对照
          </caption>
          <thead>
            <tr>
              <th>方案</th>
              <th>{{ experiment.metric }}</th>
              <th>{{ experiment.secondary }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(plan, i) in experiment.plans" :key="plan">
              <td>{{ 'ABC'[i] }} · {{ plan }}</td>
              <td>{{ experiment.core[i].toFixed(2) }} 分钟</td>
              <td>{{ experiment.extra[i] }}</td>
            </tr>
          </tbody>
        </table>
        <div class="lp-note">
          <h4>逐单证据溯源</h4>
          <p>{{ experiment.evidence }}</p>
        </div>
        <div>
          <h4>单因素复验建议</h4>
          <p>{{ experiment.retest }}</p>
          <p>{{ experiment.advice }}</p>
        </div>
        <RouterLink class="lp-action" to="/workbench"
          >进入工作台生成我的报告 <ArrowRight
        /></RouterLink>
      </template>
    </Modal>
  </div>
</template>
