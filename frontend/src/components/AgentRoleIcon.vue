<script setup lang="ts">
import { computed } from 'vue';

const props = withDefaults(defineProps<{ role: string; size?: 'md' | 'sm' }>(), { size: 'md' });
const kinds = new Map([
  ['决策负责人', 'lead'],
  ['业务建模专家', 'modeling'],
  ['方案推演专家', 'simulation'],
  ['分析写作专家', 'analyst'],
  ['独立复核专家', 'reviewer'],
]);
const kind = computed(() => kinds.get(props.role) ?? 'default');
</script>

<template>
  <span class="role-icon" :class="size" :data-role="kind" aria-hidden="true">
    <svg
      viewBox="0 0 20 20"
      fill="none"
      stroke="currentColor"
      stroke-width="1.7"
      stroke-linecap="round"
      stroke-linejoin="round"
    >
      <g v-if="kind === 'lead'">
        <circle cx="10" cy="10" r="8.4" />
        <path d="M14.6 5.4 12 12 5.4 14.6 8 8Z" />
        <path d="M14.6 5.4 12 12 8 8Z" fill="currentColor" stroke="none" opacity=".4" />
        <circle cx="10" cy="10" r="1" fill="currentColor" stroke="none" />
      </g>
      <g v-else-if="kind === 'modeling'">
        <rect
          x="6.5"
          y="1.5"
          width="7"
          height="5"
          rx="1.4"
          fill="currentColor"
          fill-opacity=".16"
        />
        <path d="M10 6.5V10M4.5 13.5V10h11v3.5" />
        <rect x="1.5" y="13.5" width="6" height="5" rx="1.3" />
        <rect x="12.5" y="13.5" width="6" height="5" rx="1.3" />
      </g>
      <g v-else-if="kind === 'simulation'">
        <circle cx="3.5" cy="10" r="2.1" fill="currentColor" fill-opacity=".16" />
        <path d="M5.6 10C10 10 8 5 12 5H18m-3-3 3 3-3 3M5.6 10C10 10 8 15 12 15H18m-3-3 3 3-3 3" />
      </g>
      <g v-else-if="kind === 'analyst'">
        <path d="M11.5 1.5H5a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V7Z" />
        <path d="M11.5 1.5V7H17" fill="currentColor" fill-opacity=".16" />
        <path d="M6.5 15v-2.5M10 15v-5M13.5 15v-3.5" />
      </g>
      <g v-else-if="kind === 'reviewer'">
        <path
          d="M10 1.5Q7 3.7 2.7 4.5V9Q2.7 15.5 10 18.5Q17.3 15.5 17.3 9V4.5Q13 3.7 10 1.5Z"
          fill="currentColor"
          fill-opacity=".16"
        />
        <path d="m6.6 10 2.3 2.3 4.7-5" />
      </g>
      <g v-else>
        <path d="m10 1.5 7.4 4.25v8.5L10 18.5l-7.4-4.25v-8.5Z" />
        <circle cx="10" cy="10" r="2.2" fill="currentColor" />
      </g>
    </svg>
  </span>
</template>

<style scoped>
.role-icon {
  display: inline-grid;
  place-items: center;
  flex: none;
  width: 22px;
  height: 22px;
  border-radius: 6px;
  color: var(--light-ink, var(--blue));
  background: var(--light-bg, var(--accent-soft));
}
.role-icon svg {
  width: 14px;
  height: 14px;
}
.sm {
  width: 20px;
  height: 20px;
  border-radius: 5.5px;
}
.sm svg {
  width: 13px;
  height: 13px;
}
:root[data-theme='midnight'] .role-icon {
  color: var(--night-ink, var(--accent-text));
  background: var(--night-bg, var(--accent-soft));
}
[data-role='lead'] {
  --light-ink: #0055ff;
  --light-bg: #e8f1ff;
  --night-ink: #60a5fa;
  --night-bg: rgba(59, 130, 246, 0.22);
}
[data-role='modeling'] {
  --light-ink: #0891b2;
  --light-bg: #e5f7fb;
  --night-ink: #38bdf8;
  --night-bg: rgba(56, 189, 248, 0.2);
}
[data-role='simulation'] {
  --light-ink: #6d28d9;
  --light-bg: #f2ecff;
  --night-ink: #a78bfa;
  --night-bg: rgba(139, 92, 246, 0.22);
}
[data-role='analyst'] {
  --light-ink: #059669;
  --light-bg: #e6f8f0;
  --night-ink: #34d399;
  --night-bg: rgba(16, 185, 129, 0.2);
}
[data-role='reviewer'] {
  --light-ink: #d97706;
  --light-bg: #fef3e2;
  --night-ink: #fbbf24;
  --night-bg: rgba(245, 158, 11, 0.2);
}
</style>
