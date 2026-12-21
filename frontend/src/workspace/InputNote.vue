<script setup lang="ts">
import { useWorkspace } from '../store';
const ws = useWorkspace();
const s = ws.compareSetup;
</script>
<template>
  <div aria-live="polite">
    <p v-if="s.importing">正在读取业务量表…</p>
    <p v-else-if="s.csvError" class="error">{{ s.csvError }} 请重新选择资料或手工填写。</p>
    <p v-if="s.csvSource" class="guide-note">
      {{ s.dirty ? '已手动调整，原始资料为' : '已自动识别并预填' }}《{{ s.csvSource }}》，共
      {{ s.loads.length }} 类任务 /
      {{ s.loads.reduce((n, t) => n + Number(t.count), 0) }} 单，请核对后确认启动。
    </p>
    <p v-if="s.inputsConfirmed">条件已保存。{{ s.basis }}</p>
    <div class="row wrap">
      <button
        v-if="ws.guided && s.sourceId"
        class="btn"
        :disabled="s.importing || ws.busy"
        @click="ws.readTable()"
      >
        重新读取业务量表
      </button>
      <template v-if="ws.compareStatus === 'ready'">
        <button
          v-if="!s.inputsConfirmed"
          type="button"
          class="btn"
          :disabled="ws.busy || ws.answering"
          @click="ws.launch(true)"
        >
          仅保存条件
        </button>
        <button
          v-if="ws.guided"
          class="primary"
          :disabled="ws.busy || ws.answering"
          @click="ws.launch()"
        >
          确认条件并启动仿真
        </button>
      </template>
    </div>
  </div>
</template>
