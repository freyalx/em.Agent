<script setup lang="ts">
import { ref, onMounted } from 'vue';
import { X } from '@lucide/vue';
defineProps<{ title: string; wide?: boolean; documentView?: boolean }>();
const emit = defineEmits<{ close: [] }>();
const el = ref<HTMLDialogElement>();
onMounted(() => el.value?.showModal());
</script>
<template>
  <dialog
    ref="el"
    :class="{ wide, 'document-view': documentView }"
    @cancel.prevent="emit('close')"
    @click.self="emit('close')"
  >
    <div class="dialog-inner">
      <header class="row">
        <h2>{{ title }}</h2>
        <button class="icon ml" aria-label="关闭" @click="emit('close')"><X /></button>
      </header>
      <slot />
    </div>
  </dialog>
</template>

<style scoped>
dialog.document-view {
  width: min(960px, 92vw);
  max-height: 94dvh;
  background: var(--surface-soft);
  scrollbar-gutter: stable;
}
.document-view .dialog-inner {
  padding: 1.2rem 1.5rem;
  gap: 0.9rem;
}
.document-view .dialog-inner > header {
  padding-bottom: 0.6rem;
}
.document-view h2 {
  font-size: 1.07rem;
  color: var(--sub);
}
</style>
