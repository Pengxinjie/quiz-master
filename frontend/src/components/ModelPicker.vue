<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import Icon from './Icon.vue';
import { store, loadCatalog, defaultPick, toast } from '../store.js';

const props = defineProps({
  modelValue: { type: Object, default: () => ({}) },
  placement: { type: String, default: 'up' },   // up: 浮层在上方；down: 在下方
  showThink: { type: Boolean, default: true },
  thinkLabelOn: { type: String, default: '深度思考' },
  thinkLabelOff: { type: String, default: '快速模式' },
});

const emit = defineEmits(['update:modelValue']);

const open = ref(false);
const loading = ref(false);

const groups = computed(() => store.catalog?.groups || []);
const current = computed(() => props.modelValue || {});

const currentLabel = computed(() => current.value.label || current.value.model || '选择模型');

const thinkSupported = computed(() => {
  const cur = current.value;
  const hit = groups.value
    .flatMap((g) => g.models)
    .find((m) => (cur.profileId && m.profile_id === cur.profileId)
      || (!cur.profileId && m.provider === cur.provider && m.model === cur.model));
  if (hit) return !!hit.think;
  return /qwen3|qwq|r1|reason|think|o1|o3|o4|gpt-5/i.test(cur.model || '');
});

async function refresh(force = true) {
  loading.value = true;
  try {
    await loadCatalog(force);
  } catch (e) {
    toast(e.message, 'err');
  } finally {
    loading.value = false;
  }
}

function choose(item) {
  emit('update:modelValue', {
    profileId: item.profile_id || '',
    provider: item.provider,
    model: item.model,
    label: item.label || item.model,
    think: item.think ? !!current.value.think : false,
  });
  open.value = false;
}

function toggleThink() {
  if (!thinkSupported.value) {
    toast('当前模型不支持深度思考', 'err');
    return;
  }
  emit('update:modelValue', { ...current.value, think: !current.value.think });
}

function onKey(e) {
  if (e.key === 'Escape') open.value = false;
}

// 切到不支持思考的模型时，把残留的 think 状态归零，避免界面显示「深度思考」但后端已忽略
watch(thinkSupported, (ok) => {
  if (!ok && current.value.think) {
    emit('update:modelValue', { ...current.value, think: false });
  }
});

onMounted(async () => {
  window.addEventListener('keydown', onKey);
  // 每次挂载都拉一次清单，确保显示的是服务端当前的默认模型（10 秒内自动复用）
  await refresh(true);
  if (!current.value.model && store.catalog) {
    const pick = defaultPick();
    emit('update:modelValue', { ...pick, think: !!pick.think && !!thinkSupported.value });
  }
  if (!thinkSupported.value && current.value.think) {
    emit('update:modelValue', { ...current.value, think: false });
  }
});

onBeforeUnmount(() => window.removeEventListener('keydown', onKey));
</script>

<template>
  <div class="mp">
    <div class="mp-pills">
      <button class="pill" :title="currentLabel" @click="open = !open">
        <Icon name="spark" :size="12" />
        <span class="pill-text">{{ currentLabel }}</span>
        <Icon name="chevronDown" :size="11" class="mp-caret" :class="{ rot: open }" />
      </button>
      <button
        v-if="showThink"
        class="pill"
        :class="{ on: current.think, disabled: !thinkSupported }"
        :title="thinkSupported ? '开启后模型先推理再作答' : '当前模型不支持深度思考'"
        @click="toggleThink"
      >
        <span class="mini-switch" :class="{ on: current.think }" />
        <span class="pill-text">{{ current.think ? thinkLabelOn : thinkLabelOff }}</span>
      </button>
    </div>

    <div v-if="open" class="picker-mask" @click="open = false" />
    <div
      v-if="open" class="picker" :class="`picker-${placement}`"
      @click.stop
    >
      <div class="picker-head">
        <span>选择模型</span>
        <button class="btn btn-sm btn-ghost" :disabled="loading" @click="refresh(true)">
          <span v-if="loading" class="spinner" /><Icon v-else name="refresh" :size="12" /> 刷新
        </button>
      </div>
      <div class="picker-body">
        <div v-for="g in groups" :key="g.provider" class="picker-group">
          <div class="picker-group-head">
            <i class="picker-dot" :class="g.ok ? 'ok' : 'bad'" />
            {{ g.label }}
            <span class="picker-group-msg">{{ g.message }}</span>
          </div>
          <button
            v-for="m in g.models" :key="`${m.provider}-${m.profile_id || m.model}`"
            class="picker-item"
            :class="{ on: current.profileId ? current.profileId === m.profile_id : (current.provider === m.provider && current.model === m.model) }"
            @click="choose(m)"
          >
            <Icon v-if="current.profileId ? current.profileId === m.profile_id : (current.provider === m.provider && current.model === m.model)" name="check" :size="13" />
            <span v-else class="picker-item-blank" />
            <span class="picker-item-name">{{ m.label || m.model }}</span>
            <span v-if="!m.saved" class="tag tag-line" style="margin-left: auto">未保存</span>
            <span v-else-if="m.is_default" class="tag tag-blue" style="margin-left: auto">默认</span>
            <span v-if="m.think" class="tag tag-purple" style="margin-left: 4px">支持思考</span>
          </button>
          <div v-if="!g.models.length" class="picker-empty">
            还没有配置模型
            <router-link to="/models" @click="open = false">去添加</router-link>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>
