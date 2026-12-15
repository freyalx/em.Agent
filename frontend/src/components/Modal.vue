<script setup lang="ts">
import { ref, onMounted } from 'vue';
import { X } from '@lucide/vue';
defineProps<{ title: string; wide?: boolean }>();
const emit = defineEmits<{ close: [] }>();
const el = ref<HTMLDialogElement>();
onMounted(() => el.value?.showModal());
</script>
<template>
  <dialog ref="el" :class="{ wide }" @cancel.prevent="emit('close')" @click.self="emit('close')">
    <div class="dialog-inner">
      <header class="row">
        <h2>{{ title }}</h2>
        <button class="icon ml" aria-label="关闭" @click="emit('close')"><X /></button>
      </header>
      <slot />
    </div>
  </dialog>
</template>
