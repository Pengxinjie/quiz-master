<script setup>
import { computed } from 'vue';
import { renderMarkdown } from '../markdown.js';

const props = defineProps({
  text: { type: String, default: '' },
  streaming: { type: Boolean, default: false },
});

const html = computed(() => renderMarkdown(props.text));
</script>

<template>
  <div class="md" :class="{ 'md-streaming': streaming }" v-html="html" />
</template>
