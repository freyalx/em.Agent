<script setup lang="ts">
import { useApp } from './store';
import { CircleCheck, TriangleAlert, X } from '@lucide/vue';
const app = useApp();
</script>
<template>
  <RouterView />
  <Transition name="toast"
    ><div v-if="app.notice" class="toast" :class="{ failure: app.error }" role="status">
      <TriangleAlert v-if="app.error" /><CircleCheck v-else />{{ app.notice
      }}<button aria-label="关闭消息" @click="app.notice = ''"><X /></button></div
  ></Transition>
</template>
