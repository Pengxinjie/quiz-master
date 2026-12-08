<script setup>
import { computed } from 'vue';

const props = defineProps({
  name: { type: String, required: true },
  size: { type: [Number, String], default: 17 },
  stroke: { type: [Number, String], default: 1.75 },
});

const PATHS = {
  home: '<path d="M3 10.4 12 3l9 7.4"/><path d="M5.6 9.4V20h12.8V9.4"/>',
  play: '<path d="M7 4.6 19 12 7 19.4z"/>',
  book: '<path d="M4 5.6A2.6 2.6 0 0 1 6.6 3H20v18H6.6A2.6 2.6 0 0 1 4 18.4z"/><path d="M8.4 3v18"/>',
  alert: '<path d="M12 3.4 2.9 20h18.2z"/><path d="M12 9.4v4.6"/><path d="M12 17.2v.1"/>',
  spark: '<path d="M12 3v4.2"/><path d="M12 16.8V21"/><path d="M3 12h4.2"/><path d="M16.8 12H21"/><path d="m6.2 6.2 3 3"/><path d="m14.8 14.8 3 3"/><path d="m17.8 6.2-3 3"/><path d="m9.2 14.8-3 3"/>',
  wand: '<path d="M15 4V2"/><path d="M15 22v-2"/><path d="M8.5 8.5 7 7"/><path d="M22 15h-2"/><path d="M3 15H1"/><path d="m19 9-1.5 1.5"/><path d="M5 5 3.5 6.5"/><path d="m14 7 3 3-9 9-3-3z"/>',
  gear: '<circle cx="12" cy="12" r="3.1"/><path d="M19.2 14.6a1.6 1.6 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.6 1.6 0 0 0-1.8-.3 1.6 1.6 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.6 1.6 0 0 0-1-1.5 1.6 1.6 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.6 1.6 0 0 0 .3-1.8 1.6 1.6 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.6 1.6 0 0 0 1.5-1 1.6 1.6 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.6 1.6 0 0 0 1.8.3h.1a1.6 1.6 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.6 1.6 0 0 0 1 1.5 1.6 1.6 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.6 1.6 0 0 0-.3 1.8v.1a1.6 1.6 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.6 1.6 0 0 0-1.5 1z"/>',
  check: '<path d="m4.5 12.6 4.7 4.7L19.5 7"/>',
  x: '<path d="M5.5 5.5l13 13"/><path d="m18.5 5.5-13 13"/>',
  refresh: '<path d="M20 11.4A8 8 0 1 0 17.6 17"/><path d="M20 4.4v7h-7"/>',
  arrowLeft: '<path d="M19.2 12H4.8"/><path d="m11 5.8-6.2 6.2 6.2 6.2"/>',
  arrowRight: '<path d="M4.8 12h14.4"/><path d="m13 5.8 6.2 6.2-6.2 6.2"/>',
  arrowUp: '<path d="M12 19.2V4.8"/><path d="m5.8 11 6.2-6.2 6.2 6.2"/>',
  star: '<path d="m12 3.6 2.7 5.5 6.1.9-4.4 4.3 1 6.1-5.4-2.9-5.4 2.9 1-6.1L3.2 10l6.1-.9z"/>',
  file: '<path d="M14 3H7.6A2 2 0 0 0 5.6 5v14a2 2 0 0 0 2 2h9a2 2 0 0 0 2-2V7.6z"/><path d="M14 3v4.6h4.6"/>',
  chart: '<path d="M4.5 20V10"/><path d="M10 20V4.5"/><path d="M15.5 20v-6.6"/><path d="M21 20H2.6"/>',
  bulb: '<path d="M9.4 18h5.2"/><path d="M10.4 21h3.2"/><path d="M12 3a6 6 0 0 0-3.6 10.8c.5.4.9 1 .9 1.6v.6h5.4v-.6c0-.6.4-1.2.9-1.6A6 6 0 0 0 12 3z"/>',
  upload: '<path d="M12 16.5V4"/><path d="m6.6 9.6 5.4-5.4 5.4 5.4"/><path d="M4 17v2.6A1.4 1.4 0 0 0 5.4 21h13.2a1.4 1.4 0 0 0 1.4-1.4V17"/>',
  send: '<path d="M21 3.6 3.6 10.8l6.9 2.7 2.7 6.9z"/>',
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2.6v2.2"/><path d="M12 19.2v2.2"/><path d="M2.6 12h2.2"/><path d="M19.2 12h2.2"/><path d="m5.4 5.4 1.5 1.5"/><path d="m17.1 17.1 1.5 1.5"/><path d="m18.6 5.4-1.5 1.5"/><path d="m6.9 17.1-1.5 1.5"/>',
  moon: '<path d="M20 14.4A8.6 8.6 0 1 1 9.6 4a6.8 6.8 0 0 0 10.4 10.4z"/>',
  clock: '<circle cx="12" cy="12" r="8.6"/><path d="M12 7.4V12l3.2 2"/>',
  layers: '<path d="m12 3 8.4 4.6L12 12.2 3.6 7.6z"/><path d="m3.6 12.4 8.4 4.6 8.4-4.6"/><path d="m3.6 16.8 8.4 4.6 8.4-4.6"/>',
  target: '<circle cx="12" cy="12" r="8.6"/><circle cx="12" cy="12" r="4.6"/><circle cx="12" cy="12" r=".9"/>',
  list: '<path d="M8 6h12"/><path d="M8 12h12"/><path d="M8 18h12"/><path d="M4 6v.1"/><path d="M4 12v.1"/><path d="M4 18v.1"/>',
  trash: '<path d="M4.6 6.6h14.8"/><path d="M9.4 6.6V4.4h5.2v2.2"/><path d="M6.4 6.6 7.4 20h9.2l1-13.4"/>',
  plus: '<path d="M12 5v14"/><path d="M5 12h14"/>',
  chevronDown: '<path d="m6.4 9.4 5.6 5.6 5.6-5.6"/>',
  upload2: '<path d="M12 16.5V4"/><path d="m6.6 9.6 5.4-5.4 5.4 5.4"/><path d="M4 17v2.6A1.4 1.4 0 0 0 5.4 21h13.2a1.4 1.4 0 0 0 1.4-1.4V17"/>',
  info: '<circle cx="12" cy="12" r="8.6"/><path d="M12 11v5.4"/><path d="M12 7.6v.1"/>',
  pause: '<path d="M9 4.8v14.4"/><path d="M15 4.8v14.4"/>',
  search: '<circle cx="11" cy="11" r="6.6"/><path d="m16.2 16.2 4.2 4.2"/>',
};

const html = computed(() => PATHS[props.name] || '');
</script>

<template>
  <svg
    :width="size" :height="size" viewBox="0 0 24 24" fill="none" stroke="currentColor"
    :stroke-width="stroke" stroke-linecap="round" stroke-linejoin="round"
    aria-hidden="true" v-html="html"
  />
</template>
