<script setup>
import { computed, onMounted, ref, watch } from 'vue';
import { useRouter } from 'vue-router';
import Icon from '../components/Icon.vue';
import AiExplain from '../components/AiExplain.vue';
import { api } from '../api.js';
import { store, kpList, kpName, toast, refreshStats, savePractice, activeExam } from '../store.js';
import { TYPE_LABEL, TYPE_TAG, DIFF_LABEL, relativeTime } from '../utils.js';

const router = useRouter();
const items = ref([]);
const loading = ref(true);
const filterKp = ref('');
const expanded = ref('');
const starting = ref(false);

const filtered = computed(() => (filterKp.value ? items.value.filter((q) => q.kp === filterKp.value) : items.value));
const kpWithWrong = computed(() => {
  const ids = new Set(items.value.map((q) => q.kp));
  return kpList.value.filter((k) => ids.has(k.id));
});

async function load() {
  loading.value = true;
  try {
    const res = await api.wrong(200, '', activeExam.value);
    items.value = res.items;
    await refreshStats();
  } catch (e) {
    toast(e.message, 'err');
  } finally {
    loading.value = false;
  }
}

async function startRetry() {
  if (starting.value) return;
  starting.value = true;
  try {
    const created = await api.createSession({
      mode: 'wrong', limit: Math.max(items.value.length, 10), exam_id: activeExam.value,
    });
    savePractice({
      sessionId: created.session_id, mode: 'wrong', modeLabel: '错题重练',
      questionIds: created.question_ids, index: 0, answers: {}, cache: {}, started: {},
      startedAt: Date.now(), finished: false,
    });
    toast(`已生成 ${created.total} 题错题重练`, 'ok');
    router.push('/practice');
  } catch (e) {
    toast(e.message, 'err');
  } finally {
    starting.value = false;
  }
}

onMounted(load);

watch(activeExam, () => {
  filterKp.value = '';
  expanded.value = '';
  load();
});
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h1 class="page-title">错题本</h1>
        <p class="page-desc">
          最近一次作答错误的题目（{{ items.length }} 题），答对后会自动移出
        </p>
      </div>
      <div class="head-actions">
        <button class="btn" :disabled="!items.length" @click="load"><Icon name="refresh" :size="13" /> 刷新</button>
        <button class="btn btn-primary" :disabled="!items.length || starting" @click="startRetry">
          <Icon name="play" :size="13" /> 错题重练
        </button>
      </div>
    </div>

    <div v-if="items.length" class="filters">
      <button class="chip" :class="{ on: !filterKp }" @click="filterKp = ''">全部（{{ items.length }}）</button>
      <button
        v-for="k in kpWithWrong" :key="k.id" class="chip" :class="{ on: filterKp === k.id }"
        @click="filterKp = k.id"
      >
        {{ k.name }}
        <span class="chip-count">{{ items.filter((q) => q.kp === k.id).length }}</span>
      </button>
    </div>

    <div class="card list-card">
      <div v-if="loading" class="card-pad">
        <div v-for="i in 4" :key="i" class="skeleton" style="height: 50px; margin-bottom: 10px" />
      </div>
      <div v-else-if="!items.length" class="empty">
        <div class="empty-title">还没有错题</div>
        去练习几组题，做错的题会自动收进这里。
        <div style="margin-top: 14px">
          <button class="btn btn-primary btn-sm" @click="router.push('/practice')">开始练习</button>
        </div>
      </div>
      <template v-else>
        <div v-for="q in filtered" :key="q.id" class="q-row" @click="expanded = expanded === q.id ? '' : q.id">
          <div class="q-row-top">
            <span class="tag" :class="TYPE_TAG[q.type]">{{ TYPE_LABEL[q.type] }}</span>
            <span class="tag tag-line">{{ kpName(q.kp) }}</span>
            <span class="tag tag-red">错 {{ q.wrong_count }} 次</span>
            <span class="q-id">
              {{ DIFF_LABEL[q.difficulty] }} · {{ relativeTime(q.last_at) }}
              <template v-if="q.last_seconds"> · 用时 {{ q.last_seconds }}s</template>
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
              <b style="color: var(--green)">{{ q.answer_text }}</b>
            </div>
            <AiExplain
              :question-id="q.id" mode="wrong" :label="'讲讲错在哪'"
              initial="让模型结合正确答案与原文依据，讲清这道题的错因和记忆点。"
              style="margin-top: 10px"
            />
            <div class="row" style="margin-top: 10px">
              <button class="btn btn-sm" @click="router.push({ path: '/practice', query: { kp: q.kp, limit: 10, mode: 'wrong', auto: 1 } })">
                <Icon name="play" :size="13" /> 练该知识点错题
              </button>
            </div>
          </div>
        </div>
      </template>
    </div>

    <p v-if="items.length" class="small muted" style="margin-top: 12px">
      统计口径：每题以最近一次作答结果为准，答对即视为已掌握并移出错题本。
    </p>
  </div>
</template>
