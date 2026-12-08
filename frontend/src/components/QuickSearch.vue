<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue';
import { useRouter } from 'vue-router';
import Icon from './Icon.vue';
import { api } from '../api.js';
import { activeExamName } from '../store.js';
import { TYPE_LABEL, TYPE_TAG, highlight, debounce } from '../utils.js';

const router = useRouter();
const visible = ref(false);
const keyword = ref('');
const items = ref([]);
const terms = ref([]);
const total = ref(0);
const loading = ref(false);
const cursor = ref(0);
const inputEl = ref(null);
const panelEl = ref(null);

const hasQuery = computed(() => keyword.value.trim().length > 0);

const runSearch = debounce(async () => {
  const q = keyword.value.trim();
  if (!q) {
    items.value = [];
    total.value = 0;
    terms.value = [];
    return;
  }
  loading.value = true;
  try {
    const res = await api.searchQuestions(q, 12);
    items.value = res.items || [];
    terms.value = res.terms || q.split(/\s+/);
    total.value = res.total || items.value.length;
    cursor.value = 0;
  } catch (e) {
    items.value = [];
    total.value = 0;
  } finally {
    loading.value = false;
  }
}, 180);

function onInput() {
  runSearch();
}

function open() {
  visible.value = true;
  nextTick(() => {
    inputEl.value?.focus();
    inputEl.value?.select();
  });
}

function close() {
  visible.value = false;
  keyword.value = '';
  items.value = [];
  terms.value = [];
}

function move(delta) {
  if (!items.value.length) return;
  cursor.value = (cursor.value + delta + items.value.length) % items.value.length;
  const node = panelEl.value?.querySelector('.qs-item.on');
  node?.scrollIntoView({ block: 'nearest' });
}

function openItem(item, keepSearch = true) {
  const query = { q: item.id };
  if (keepSearch && keyword.value.trim()) query.search = keyword.value.trim();
  close();
  router.push({ path: '/bank', query });
}

function openAll() {
  const q = keyword.value.trim();
  if (!q) return;
  close();
  router.push({ path: '/bank', query: { search: q } });
}

function onKeydown(e) {
  if (!visible.value) return;
  if (e.key === 'Escape') { e.preventDefault(); close(); }
  else if (e.key === 'ArrowDown') { e.preventDefault(); move(1); }
  else if (e.key === 'ArrowUp') { e.preventDefault(); move(-1); }
  else if (e.key === 'Enter') {
    e.preventDefault();
    if (items.value[cursor.value]) openItem(items.value[cursor.value]);
    else if (hasQuery.value) openAll();
  }
}

// 全局快捷键：⌘K / Ctrl+K 打开，或由顶栏按钮触发事件
function onGlobalKey(e) {
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
    e.preventDefault();
    if (visible.value) close(); else open();
  }
}

onMounted(() => {
  window.addEventListener('keydown', onGlobalKey);
  window.addEventListener('qb:quick-search', open);
});

onBeforeUnmount(() => {
  window.removeEventListener('keydown', onGlobalKey);
  window.removeEventListener('qb:quick-search', open);
});
</script>

<template>
  <div v-if="visible" class="qs-mask" @click.self="close">
    <div class="qs-panel" @keydown="onKeydown">
      <div class="qs-head">
        <Icon name="search" :size="15" />
        <input
          ref="inputEl" v-model="keyword" class="qs-input"
          placeholder="搜题干、选项、答案、解析或标签…（多个关键词用空格分隔）"
          @input="onInput"
          @keydown.stop="onKeydown"
        />
        <span class="qs-kbd">Esc 关闭</span>
        <button class="btn btn-sm btn-ghost" @click="close"><Icon name="x" :size="13" /></button>
      </div>

      <div ref="panelEl" class="qs-body">
        <div v-if="!hasQuery" class="qs-tip">
          <p>输入关键词立即检索当前考试「{{ activeExamName }}」的全部题目。</p>
          <ul>
            <li>支持多关键词，空格分隔（同时命中才返回）</li>
            <li>题干、选项、答案、解析、标签、知识点都会参与匹配</li>
            <li>↑ ↓ 选择，Enter 打开，⌘/Ctrl + K 随时唤起</li>
          </ul>
        </div>

        <div v-else-if="loading" class="qs-loading">
          <span class="spinner" /> 正在检索…
        </div>

        <template v-else>
          <div v-if="!items.length" class="qs-empty">
            没有找到与「{{ keyword }}」相关的题目，换个关键词试试。
          </div>
          <button
            v-for="(item, i) in items" :key="item.id"
            class="qs-item" :class="{ on: i === cursor }"
            @mouseenter="cursor = i"
            @click="openItem(item)"
          >
            <div class="qs-item-top">
              <span class="tag" :class="TYPE_TAG[item.type]">{{ TYPE_LABEL[item.type] }}</span>
              <span class="tag tag-line">{{ item.kp_name }}</span>
              <span class="small muted">{{ item.id }}</span>
              <span v-if="item.last_correct === false" class="tag tag-red">最近做错</span>
              <span v-else-if="item.last_correct === true" class="tag tag-green">最近做对</span>
            </div>
            <div class="qs-snippet" v-html="highlight(item.snippet, terms)" />
            <div class="qs-answer">答案：{{ item.answer_text }}</div>
          </button>

          <div v-if="items.length" class="qs-foot">
            <span class="small muted">命中 {{ total }} 题，当前显示 {{ items.length }} 题</span>
            <span class="grow" />
            <button class="btn btn-sm btn-ghost" @click="openAll">在题库中查看全部</button>
          </div>
        </template>
      </div>
    </div>
  </div>
</template>
