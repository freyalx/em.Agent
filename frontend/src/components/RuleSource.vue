<script setup lang="ts">
import { computed } from 'vue';
import type { Content, Rule } from '../api';
const props = defineProps<{ rule: Rule; content: Content }>();
const emit = defineEmits<{ preview: [{ id: string; loc: string }] }>();
const source = computed(() => props.content.evidence.find((e) => e.rule_id === props.rule.id));
const assumed = computed(() =>
  [...props.content.assumptions, ...props.content.unresolved].some((a) =>
    a.includes(props.rule.task_type),
  ),
);
</script>
<template>
  <button
    type="button"
    v-if="source"
    class="chip"
    style="color: var(--success); background: var(--success-soft)"
    :title="source.locator + ' · ' + source.quote"
    @click="emit('preview', { id: source.document_id, loc: source.locator })"
  >
    原文依据 · {{ source.locator }}
  </button>
  <span
    v-else-if="rule.manual_basis"
    class="chip"
    style="color: var(--blue)"
    :title="rule.manual_basis"
    >人工确认</span
  >
  <span
    v-else-if="assumed"
    class="chip"
    style="color: var(--warning); background: var(--warning-soft)"
    >待确认假设</span
  >
  <span v-else class="chip" style="color: var(--danger); background: var(--danger-soft)"
    >缺少依据</span
  >
</template>
