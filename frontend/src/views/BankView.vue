<script setup>
import { computed, onMounted, reactive, ref } from 'vue';
import { useRouter } from 'vue-router';
import Icon from '../components/Icon.vue';
import AiExplain from '../components/AiExplain.vue';
import { api } from '../api.js';
import { store, kpList, kpName, toast } from '../store.js';
import { TYPE_LABEL, TYPE_TAG, DIFF_LABEL, DIFF_TAG, VERIFY_LABEL, VERIFY_TAG, debounce } from '../utils.js';

const router = useRouter();
const items = ref([]);
const total = ref(0);
const page = ref(1);
const pageSize = 20;
const loading = ref(true);
const expanded = ref('');
const query = reactive({ search: '', kp: '', type: '', status: 'all', origin: '', verify: '' });

const verifyOptions = computed(() => Object.entries(store.meta?.verify_labels || {})
  .filter(([k]) => k !== 'custom')
  .map(([value, label]) => ({ value, label })));

const totalPages = computed(() => Math.max(1, Math.ceil(total.value / pageSize)));

async function load() {
  loading.value = true;
  try {
    const params = { page: page.value, page_size: pageSize, status: query.status };
    if (query.kp) params.kp = query.kp;
    if (query.type) params.type = query.type;
    if (query.search) params.search = query.search;
    if (query.origin) params.origin = query.origin;
    if (query.verify) params.verify = query.verify;
    const res = await api.questions(params);
    items.value = res.items;
    total.value = res.total;
  } catch (e) {
    toast(e.message, 'err');
  } finally {
    loading.value = false;
  }
}

const reload = debounce(() => { page.value = 1; load(); }, 260);

function changePage(delta) {
  const next = page.value + delta;
  if (next < 1 || next > totalPages.value) return;
  page.value = next;
  load();
}

function toggleExpand(id) {
  expanded.value = expanded.value === id ? '' : id;
}

async function toggleBookmark(q) {
  try {
    await api.bookmark(q.id, !q.bookmarked);
    q.bookmarked = !q.bookmarked;
    toast(q.bookmarked ? '已收藏' : '已取消收藏', 'ok');
  } catch (e) {
    toast(e.message, 'err');
  }
}

onMounted(load);
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h1 class="page-title">题库</h1>
        <p class="page-desc">共 {{ total }} 题 · 每题附原文依据与核对状态</p>
      </div>
      <div class="head-actions">
        <button class="btn btn-sm" @click="router.push('/practice')"><Icon name="play" :size="13" /> 去练习</button>
      </div>
    </div>

    <div class="filters">
      <input
        v-model="query.search" class="input" placeholder="搜索题干或标签…"
        @input="reload"
      />
      <select v-model="query.kp" class="select" @change="reload">
        <option value="">全部知识点</option>
        <option v-for="k in kpList" :key="k.id" :value="k.id">{{ k.name }}</option>
      </select>
      <select v-model="query.type" class="select" @change="reload">
        <option value="">全部题型</option>
        <option value="single">单选题</option>
        <option value="multiple">多选题</option>
        <option value="judge">判断题</option>
      </select>
      <select v-model="query.status" class="select" @change="reload">
        <option value="all">全部状态</option>
        <option value="unanswered">未做过</option>
        <option value="wrong">最近做错</option>
        <option value="correct">最近做对</option>
        <option value="bookmarked">已收藏</option>
      </select>
      <select v-model="query.origin" class="select" @change="reload">
        <option value="">全部来源</option>
        <option value="docs">考试资料（含 AI 扩写）</option>
        <option value="sample">风格参考题库</option>
        <option value="custom">自定义导入</option>
      </select>
      <select v-model="query.verify" class="select" @change="reload">
        <option value="">全部核对状态</option>
        <option v-for="v in verifyOptions" :key="v.value" :value="v.value">{{ v.label }}</option>
      </select>
      <button class="btn btn-sm btn-ghost" @click="() => { Object.assign(query, { search: '', kp: '', type: '', status: 'all', origin: '', verify: '' }); reload(); }">
        <Icon name="refresh" :size="13" /> 重置
      </button>
    </div>

    <div class="card list-card">
      <div v-if="loading" class="card-pad">
        <div v-for="i in 5" :key="i" class="skeleton" style="height: 46px; margin-bottom: 10px" />
      </div>
      <div v-else-if="!items.length" class="empty">
        <div class="empty-title">没有符合条件的题目</div>
        换个知识点或清空筛选试试。
      </div>
      <template v-else>
        <div v-for="q in items" :key="q.id" class="q-row" @click="toggleExpand(q.id)">
          <div class="q-row-top">
            <span class="tag" :class="TYPE_TAG[q.type]">{{ TYPE_LABEL[q.type] }}</span>
            <span class="tag" :class="DIFF_TAG[q.difficulty]">{{ DIFF_LABEL[q.difficulty] }}</span>
            <span class="tag tag-line">{{ kpName(q.kp) }}</span>
            <span class="tag" :class="VERIFY_TAG[q.verify_status]">{{ VERIFY_LABEL[q.verify_status] }}</span>
            <span v-if="q.bookmarked" class="tag tag-orange">已收藏</span>
            <span class="q-id">
              {{ q.id }}
              <template v-if="q.wrong_count"> · 错 {{ q.wrong_count }} 次</template>
            </span>
          </div>
          <div class="q-row-stem">{{ q.stem }}</div>

          <div v-if="expanded === q.id" class="q-row-detail" @click.stop>
            <div v-if="q.type !== 'judge'" class="opt-list" style="margin-top: 0; gap: 2px">
              <div
                v-for="o in q.options" :key="o.key" class="opt-mini"
                :class="{ ok: (q.answer || []).includes(o.key) }"
              >
                <b style="width: 14px">{{ o.key }}</b>{{ o.text }}
              </div>
            </div>
            <div style="margin-top: 8px" class="small">
              <span class="muted">正确答案：</span>
              <b style="color: var(--green)">{{ q.type === 'judge' ? (q.answer[0] === 'T' ? '正确' : '错误') : q.answer_text }}</b>
            </div>
            <div class="seg-title" style="margin-top: 10px"><Icon name="book" :size="12" /> 解析</div>
            <div class="explain-text" style="font-size: 13px">{{ q.explanation }}</div>
            <div v-if="q.source?.file" class="source-box">
              <div class="source-head">
                <Icon name="file" :size="12" />
                原文依据 · {{ q.source.file }}<template v-if="q.source.locator">（{{ q.source.locator }}）</template>
              </div>
              {{ q.source.quote || '—' }}
            </div>
            <AiExplain :question-id="q.id" mode="explain" :label="'AI 解析'" style="margin-top: 10px" />
            <div class="row" style="margin-top: 10px">
              <button class="btn btn-sm" @click="toggleBookmark(q)">
                <Icon name="star" :size="13" /> {{ q.bookmarked ? '取消收藏' : '收藏' }}
              </button>
              <button
                class="btn btn-sm"
                @click="router.push({ path: '/practice', query: { kp: q.kp, limit: 10, mode: 'random', auto: 1 } })"
              >
                <Icon name="play" :size="13" /> 练同类题
              </button>
            </div>
          </div>
        </div>
      </template>
    </div>

    <div v-if="!loading && total" class="pager">
      <button class="btn btn-sm" :disabled="page <= 1" @click="changePage(-1)"><Icon name="arrowLeft" :size="13" /></button>
      <span class="pager-info">第 {{ page }} / {{ totalPages }} 页 · 共 {{ total }} 题</span>
      <button class="btn btn-sm" :disabled="page >= totalPages" @click="changePage(1)"><Icon name="arrowRight" :size="13" /></button>
    </div>
  </div>
</template>
