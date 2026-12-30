<script setup lang="ts">
import { computed } from 'vue';
import type { Plan } from '../api';
import InfoTip from './InfoTip.vue';

const props = defineProps<{ plans: { config: Plan['config']; assumptions?: string[] }[] }>();
// Only screened bundles carry this assumption. The preset example uses fixed percentages.
const screened = computed(() =>
  props.plans.some(({ config, assumptions }) => {
    const notes = Object.values(config.notes ?? {});
    return [...config.assumptions, ...(assumptions ?? []), ...notes].some(
      (value) => typeof value === 'string' && /按整段平均工时初筛|自适应容量筛选/.test(value),
    );
  }),
);
</script>
<template>
  <span v-if="screened" class="chip capacity-badge">
    自适应容量筛选<InfoTip label="自适应容量筛选说明"
      >依据岗位可用工时、转人工与逐单复核负担求解分流比例，比例随业务量和岗位配置变化。</InfoTip
    >
  </span>
</template>
<style scoped>
.capacity-badge {
  display: inline-flex;
  background: var(--success-soft);
  color: var(--success);
  padding: 0.15rem 0.28rem 0.15rem 0.72rem;
  gap: 0.1rem;
  font-size: 0.82rem;
}
</style>
