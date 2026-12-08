<script setup>
import { computed, ref } from 'vue';
import Icon from './Icon.vue';
import { toast } from '../store.js';
import { imageToDataURL } from '../utils.js';

const props = defineProps({
  modelValue: { type: Array, default: () => [] },
  max: { type: Number, default: 4 },
  disabled: { type: Boolean, default: false },
  compact: { type: Boolean, default: false },
  hint: { type: String, default: '' },
});
const emit = defineEmits(['update:modelValue']);

const inputEl = ref(null);
const busy = ref(false);
const dragging = ref(false);

const canAdd = computed(() => !props.disabled && props.modelValue.length < props.max);

function setImages(list) {
  emit('update:modelValue', list.slice(0, props.max));
}

async function addFiles(files) {
  if (!canAdd.value) {
    toast(`最多 ${props.max} 张图片`, 'err');
    return;
  }
  const picked = [...files].filter((f) => f.type.startsWith('image/')).slice(0, props.max - props.modelValue.length);
  if (!picked.length) {
    toast('请选择图片文件', 'err');
    return;
  }
  busy.value = true;
  try {
    const encoded = [];
    for (const file of picked) {
      encoded.push(await imageToDataURL(file));
    }
    setImages([...props.modelValue, ...encoded]);
  } catch (e) {
    toast(e.message || '图片处理失败', 'err');
  } finally {
    busy.value = false;
    if (inputEl.value) inputEl.value.value = '';
  }
}

function onPick(event) {
  addFiles(event.target.files || []);
}

function onDrop(event) {
  dragging.value = false;
  if (props.disabled) return;
  addFiles(event.dataTransfer?.files || []);
}

/** 支持从剪贴板粘贴截图 */
function onPaste(event) {
  if (props.disabled) return;
  const files = [...(event.clipboardData?.items || [])]
    .filter((it) => it.type.startsWith('image/'))
    .map((it) => it.getAsFile())
    .filter(Boolean);
  if (files.length) {
    event.preventDefault();
    addFiles(files);
  }
}

function removeAt(index) {
  setImages(props.modelValue.filter((_, i) => i !== index));
}

defineExpose({ onPaste });
</script>

<template>
  <div class="img-attach" :class="{ compact }">
    <div v-if="modelValue.length" class="img-thumbs">
      <div v-for="(src, i) in modelValue" :key="i" class="img-thumb">
        <img :src="src" alt="附图" />
        <button class="img-del" title="移除" @click.stop="removeAt(i)">
          <Icon name="x" :size="10" />
        </button>
      </div>
    </div>

    <div class="img-actions">
      <button
        class="btn btn-sm btn-ghost img-pick"
        :disabled="!canAdd || busy"
        :title="disabled ? '当前模型不支持图片' : '添加图片（可粘贴/拖拽）'"
        @click="inputEl?.click()"
      >
        <Icon name="upload" :size="12" />
        {{ busy ? '处理中…' : `图片${modelValue.length ? `（${modelValue.length}/${max}）` : ''}` }}
      </button>
      <span v-if="hint" class="small muted">{{ hint }}</span>
      <span v-else-if="modelValue.length" class="small muted">发送时会一并提交给模型</span>
    </div>

    <div
      v-if="!compact" class="img-drop"
      :class="{ over: dragging, off: disabled }"
      tabindex="0"
      @click="canAdd && inputEl?.click()"
      @dragover.prevent="dragging = true"
      @dragleave="dragging = false"
      @drop.prevent="onDrop"
      @paste="onPaste"
      @keydown.enter.prevent="canAdd && inputEl?.click()"
    >
      <Icon name="upload" :size="16" />
      <span>{{ disabled ? '当前模型不支持图片输入' : '拖入图片、粘贴截图，或点击选择' }}</span>
    </div>

    <input
      ref="inputEl" type="file" accept="image/*" multiple hidden
      @change="onPick"
    />
  </div>
</template>
