<script setup lang="ts">
import { ref, onMounted } from 'vue';
import { Download } from '@lucide/vue';
import Modal from './Modal.vue';
import { api } from '../api';
const props = defineProps<{ id: string; name?: string; locator?: string }>();
defineEmits<{ close: [] }>();
const parts = ref<{ locator: string; text: string }[]>([]),
  total = ref(0),
  loaded = ref(false);
async function more() {
  const res = await api<{ items: typeof parts.value; total: number }>(
    'documents/' + props.id + '/fragments?page_size=100&page=' + (parts.value.length / 100 + 1),
  );
  parts.value.push(...res.items);
  total.value = res.total;
  loaded.value = true;
}
onMounted(async () => {
  await more();
  while (
    props.locator &&
    !parts.value.some((p) => p.locator === props.locator) &&
    parts.value.length < total.value
  )
    await more();
  document.querySelector('dialog .highlight')?.scrollIntoView({ block: 'center' });
});
</script>
<template>
  <Modal :title="name || '资料原文'" wide @close="$emit('close')"
    ><a class="btn" :href="'/api/v1/documents/' + id + '/content'"><Download />下载原件</a>
    <img
      class="preview-img"
      v-if="name?.match(/\.(jpg|jpeg|png)$/i)"
      :src="'/api/v1/documents/' + id + '/content?preview=true'"
    />
    <p v-else-if="!parts.length">{{ loaded ? '此资料没有可提取的文字。' : '加载中…' }}</p>
    <article
      class="evidence-text"
      v-for="p in parts"
      :key="p.locator"
      :class="{ highlight: locator === p.locator }"
    >
      <b>{{ p.locator }}</b> {{ p.text }}
    </article>
    <button v-if="total > parts.length" class="btn" @click="more">继续阅读</button></Modal
  >
</template>
