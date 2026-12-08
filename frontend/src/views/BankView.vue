<script setup>
import { computed, onMounted, reactive, ref, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import Icon from '../components/Icon.vue';
import AiExplain from '../components/AiExplain.vue';
import QuestionEditor from '../components/QuestionEditor.vue';
import { api } from '../api.js';
import { store, kpList, kpName, qTypes, activeExam, activeExamName, toast } from '../store.js';
import {
  TYPE_LABEL, TYPE_TAG, DIFF_LABEL, DIFF_TAG, VERIFY_LABEL, VERIFY_TAG, debounce, highlight, escapeHtml,
} from '../utils.js';

const router = useRouter();
const route = useRoute();
const editing = ref(null);
const items = ref([]);
const total = ref(0);
const page = ref(1);
const pageSize = 20;
const loading = ref(true);
const expanded = ref('');
const tags = ref([]);
const counts = reactive({
  partial: 0, multi_not_all: 0, multi_all: 0, judge_wrong: 0, judge_false: 0,
});
const query = reactive({ search: '', kp: '', type: '', tag: '', status: 'all', origin: '', verify: '' });
const edits = reactive({});       // { [qid]: { note, tags } }
const savingId = ref('');

const verifyOptions = computed(() => Object.entries(store.meta?.verify_labels || {})
  .filter(([k]) => k !== 'custom')
  .map(([value, label]) => ({ value, label })));

const totalPages = computed(() => Math.max(1, Math.ceil(total.value / pageSize)));
const isChoice = (t) => t === 'single' || t === 'multiple' || t === 'judge';

async function load() {
  loading.value = true;
  try {
    const params = { page: page.value, page_size: pageSize, status: query.status, exam: activeExam.value };
    if (query.kp) params.kp = query.kp;
    if (query.type) params.type = query.type;
    if (query.tag) params.tag = query.tag;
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

async function loadTags() {
  try {
    const res = await api.tags();
    tags.value = res.items;
  } catch (e) {
    tags.value = [];
  }
}

async function loadFacets() {
  const keys = Object.keys(counts);
  await Promise.all(keys.map(async (key) => {
    try {
      const res = await api.questions({
        status: key, page: 1, page_size: 1, exam: activeExam.value,
      });
      counts[key] = res.total || 0;
    } catch (e) {
      counts[key] = 0;
    }
  }));
}

// 每个筛选的判定口径，显示在列表上方
const STATUS_HINT = {
  partial: '我做过、且只选了部分正确项的多选题（选错项不算）',
  multi_not_all: '全部多选题中，正确答案没有覆盖所有选项的题（答案数 < 选项数）',
  multi_all: '全部多选题中，所有选项都是正确答案的题（答案数 = 选项数）',
  judge_wrong: '判断题中，最近一次作答错误的题',
  judge_false: '全部判断题中，正确答案为「错误」的题',
};
const statusHint = computed(() => STATUS_HINT[query.status] || '');

const reload = debounce(() => { page.value = 1; load(); }, 260);

function changePage(delta) {
  const next = page.value + delta;
  if (next < 1 || next > totalPages.value) return;
  page.value = next;
  load();
}

function toggleExpand(q) {
  expanded.value = expanded.value === q.id ? '' : q.id;
  if (expanded.value === q.id && !edits[q.id]) {
    edits[q.id] = { note: q.note || '', tags: (q.tags || []).join(',') };
  }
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

async function saveExtras(q) {
  const draft = edits[q.id] || { note: '', tags: '' };
  savingId.value = q.id;
  try {
    await api.saveNote(q.id, draft.note);
    const res = await api.saveTags(q.id, draft.tags);
    q.note = draft.note;
    q.tags = res.tags;
    toast('笔记与标签已保存', 'ok');
    loadTags();
  } catch (e) {
    toast(e.message, 'err');
  } finally {
    savingId.value = '';
  }
}

async function openEditor(q) {
  // 列表已带答案，但详情更全（含解析核对信息），优先取详情
  try {
    const detail = await api.question(q.id, 1);
    editing.value = detail;
  } catch (e) {
    editing.value = q;
  }
}

async function openById(id) {
  try {
    editing.value = await api.question(id, 1);
  } catch (e) {
    toast(e.message, 'err');
  }
}

function onSaved() {
  editing.value = null;
  load();
  loadTags();
  toast('题目已更新', 'ok');
}

function onDeleted() {
  editing.value = null;
  load();
  toast('题目已删除', 'ok');
}

function stemHtml(q) {
  const kw = (query.search || '').trim();
  return kw ? highlight(q.stem, kw.split(/\s+/)) : escapeHtml(q.stem);
}

onMounted(() => { load(); loadTags(); loadFacets(); });

// 由快速搜题跳转过来时，带上关键词直接筛选
watch(() => route.query.search, (kw) => {
  if (kw === undefined) return;
  query.search = String(kw);
  page.value = 1;
  load();
}, { immediate: true });

// 从反馈页点「修题」跳过来时，直接打开对应题目
watch(() => route.query.q, (id) => { if (id) openById(String(id)); }, { immediate: true });

watch(activeExam, () => {
  Object.assign(query, { search: '', kp: '', type: '', tag: '', status: 'all', origin: '', verify: '' });
  expanded.value = '';
  load();
  loadTags();
});
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h1 class="page-title">题库</h1>
        <p class="page-desc">{{ activeExamName }} · 共 {{ total }} 题（按当前筛选）</p>
      </div>
      <div class="head-actions">
        <button class="btn btn-sm" @click="router.push('/practice')"><Icon name="play" :size="13" /> 去练习</button>
      </div>
    </div>

    <div class="filters">
      <input v-model="query.search" class="input" placeholder="搜索题干、解析或标签…" @input="reload" />
      <select v-model="query.kp" class="select" @change="reload">
        <option value="">全部知识点</option>
        <option v-for="k in kpList" :key="k.id" :value="k.id">{{ k.name }}</option>
      </select>
      <select v-model="query.type" class="select" @change="reload">
        <option value="">全部题型</option>
        <option v-for="t in qTypes" :key="t.value" :value="t.value">{{ t.label }}（{{ t.count }}）</option>
      </select>
      <select v-model="query.tag" class="select" @change="reload">
        <option value="">全部标签</option>
        <option v-for="t in tags" :key="t.name" :value="t.name">{{ t.name }}（{{ t.count }}）</option>
      </select>
      <select v-model="query.status" class="select" @change="reload">
        <option value="all">全部状态</option>
        <option value="unanswered">未做过</option>
        <option value="wrong">最近做错</option>
        <option value="partial">我做少选的多选题{{ counts.partial ? `（${counts.partial}）` : '' }}</option>
        <option value="multi_not_all">多选·答案未全选{{ counts.multi_not_all ? `（${counts.multi_not_all}）` : '' }}</option>
        <option value="multi_all">多选·答案全选（所有选项都对）{{ counts.multi_all ? `（${counts.multi_all}）` : '' }}</option>
        <option value="judge_wrong">判断题·最近答错{{ counts.judge_wrong ? `（${counts.judge_wrong}）` : '' }}</option>
        <option value="judge_false">判断题·答案为“错”{{ counts.judge_false ? `（${counts.judge_false}）` : '' }}</option>
        <option value="correct">最近做对</option>
        <option value="bookmarked">已收藏</option>
        <option value="noted">有笔记</option>
      </select>
      <select v-model="query.verify" class="select" @change="reload">
        <option value="">全部核对状态</option>
        <option v-for="v in verifyOptions" :key="v.value" :value="v.value">{{ v.label }}</option>
      </select>
      <button class="btn btn-sm btn-ghost" @click="() => { Object.assign(query, { search: '', kp: '', type: '', tag: '', status: 'all', origin: '', verify: '' }); reload(); }">
        <Icon name="refresh" :size="13" /> 重置
      </button>
    </div>

    <div v-if="query.status === 'partial'" class="small muted" style="margin-bottom: 8px">
      当前筛选：多选题中只选了部分正确项（少选）的题，共 {{ total }} 题；选错项的题不在此列。
    </div>
    <div v-else-if="query.status === 'judge_wrong'" class="small muted" style="margin-bottom: 8px">
      当前筛选：判断题中最近一次作答错误的题，共 {{ total }} 题。
    </div>
    <div v-else-if="query.status === 'judge_false'" class="small muted" style="margin-bottom: 8px">
      当前筛选：正确答案为「错误」的判断题，共 {{ total }} 题（只看题目内容，与是否做错无关）。
    </div>

    <div v-if="statusHint" class="small muted" style="margin-bottom: 8px">
      当前筛选：{{ statusHint }} · 共 {{ total }} 题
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
        <div v-for="q in items" :key="q.id" class="q-row" @click="toggleExpand(q)">
          <div class="q-row-top">
            <span class="tag" :class="TYPE_TAG[q.type]">{{ TYPE_LABEL[q.type] }}</span>
            <span class="tag" :class="DIFF_TAG[q.difficulty]">{{ DIFF_LABEL[q.difficulty] }}</span>
            <span class="tag tag-line">{{ kpName(q.kp) }}</span>
            <span v-if="q.verify_status" class="tag" :class="VERIFY_TAG[q.verify_status]">{{ VERIFY_LABEL[q.verify_status] }}</span>
            <span v-if="q.bookmarked" class="tag tag-orange">已收藏</span>
            <span v-if="q.note" class="tag tag-teal">有笔记</span>
            <span v-for="t in q.tags" :key="t" class="tag tag-line">#{{ t }}</span>
            <span class="q-id">
              {{ q.id }}
              <template v-if="q.wrong_count"> · 错 {{ q.wrong_count }} 次</template>
            </span>
          </div>
          <div class="q-row-stem" v-html="stemHtml(q)" />

          <div v-if="expanded === q.id" class="q-row-detail" @click.stop>
            <div v-if="isChoice(q.type) && q.type !== 'judge'" class="opt-list" style="margin-top: 0; gap: 2px">
              <div
                v-for="o in q.options" :key="o.key" class="opt-mini"
                :class="{ ok: (q.answer || []).includes(o.key) }"
              >
                <b style="width: 14px">{{ o.key }}</b>{{ o.text }}
              </div>
            </div>
            <div style="margin-top: 8px" class="small">
              <span class="muted">正确答案：</span>
              <b style="color: var(--green)">
                {{ q.type === 'judge' ? ((q.answer || [])[0] === 'T' ? '正确' : '错误') : (q.answer_text || (q.answer || []).join(' / ')) }}
              </b>
            </div>
            <div class="seg-title" style="margin-top: 10px"><Icon name="book" :size="12" /> 解析</div>
            <div class="explain-text" style="font-size: 13px">{{ q.explanation || '暂无解析' }}</div>
            <div v-if="q.source?.file" class="source-box">
              <div class="source-head">
                <Icon name="file" :size="12" />
                原文依据 · {{ q.source.file }}<template v-if="q.source.locator">（{{ q.source.locator }}）</template>
              </div>
              {{ q.source.quote || '—' }}
            </div>

            <div class="note-editor">
              <div class="seg-title"><Icon name="file" :size="12" /> 我的笔记</div>
              <textarea
                v-model="edits[q.id].note" class="textarea" rows="2"
                placeholder="记下易错点、记忆口诀或复习提醒…" @keydown.stop
              />
              <div class="note-tags">
                <span class="small muted">标签</span>
                <input
                  v-model="edits[q.id].tags" class="input" placeholder="用逗号分隔，例如：重点,易错"
                  @keydown.stop
                />
              </div>
              <div class="row" style="margin-top: 8px; justify-content: flex-end">
                <button class="btn btn-sm btn-primary" :disabled="savingId === q.id" @click="saveExtras(q)">
                  <span v-if="savingId === q.id" class="spinner" /> 保存笔记
                </button>
              </div>
            </div>

            <AiExplain :question-id="q.id" mode="explain" :label="'AI 解析'" style="margin-top: 10px" />
            <div class="row wrap" style="margin-top: 10px; gap: 6px">
              <button class="btn btn-sm" @click="toggleBookmark(q)">
                <Icon name="star" :size="13" /> {{ q.bookmarked ? '取消收藏' : '收藏' }}
              </button>
              <button
                class="btn btn-sm"
                @click="router.push({ path: '/practice', query: { kp: q.kp, limit: 10, mode: 'random', auto: 1 } })"
              >
                <Icon name="play" :size="13" /> 练同类题
              </button>
              <button class="btn btn-sm" @click="openEditor(q)">
                <Icon name="gear" :size="13" /> 编辑题目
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

    <QuestionEditor
      v-if="editing" :question="editing"
      @close="editing = null" @saved="onSaved" @deleted="onDeleted"
    />
  </div>
</template>
