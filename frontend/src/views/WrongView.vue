<script setup>
import { computed, onMounted, ref, watch } from 'vue';
import { useRouter } from 'vue-router';
import Icon from '../components/Icon.vue';
import AiExplain from '../components/AiExplain.vue';
import { api } from '../api.js';
import {
  store, kpList, kpName, toast, refreshStats, savePractice, activeExam, activeExamName,
} from '../store.js';
import { TYPE_LABEL, TYPE_TAG, DIFF_LABEL, relativeTime } from '../utils.js';

const router = useRouter();
const tab = ref('wrong');            // wrong | partial
const items = ref([]);
const loading = ref(true);
const filterKp = ref('');
const expanded = ref('');
const starting = ref(false);

// 多选题少选
const partial = ref(null);
const partialLoading = ref(false);
const partialKp = ref('');
const partialOpen = ref('');

const filtered = computed(() => (filterKp.value ? items.value.filter((q) => q.kp === filterKp.value) : items.value));
const kpWithWrong = computed(() => {
  const ids = new Set(items.value.map((q) => q.kp));
  return kpList.value.filter((k) => ids.has(k.id));
});

const partialItems = computed(() => {
  const list = partial.value?.items || [];
  return partialKp.value ? list.filter((q) => q.kp === partialKp.value) : list;
});
const partialKps = computed(() => (partial.value?.by_kp || []).slice(0, 6));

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

async function loadPartial() {
  if (partialLoading.value) return;
  partialLoading.value = true;
  try {
    partial.value = await api.partialQuestions();
  } catch (e) {
    toast(e.message, 'err');
  } finally {
    partialLoading.value = false;
  }
}

function switchTab(next) {
  tab.value = next;
  if (next === 'partial' && !partial.value) loadPartial();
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
      questionIds: created.question_ids, index: 0, answers: {}, cache: {}, started: {}, acc: {},
      startedAt: Date.now(), durationSec: 0, finished: false,
    });
    toast(`已生成 ${created.total} 题错题重练`, 'ok');
    router.push('/practice');
  } catch (e) {
    toast(e.message, 'err');
  } finally {
    starting.value = false;
  }
}

async function startPartial() {
  if (starting.value) return;
  starting.value = true;
  try {
    const created = await api.createSession({
      mode: 'partial', limit: Math.max(partialItems.value.length || 10, 10), exam_id: activeExam.value,
    });
    savePractice({
      sessionId: created.session_id, mode: 'partial', modeLabel: '少选专项',
      questionIds: created.question_ids, index: 0, answers: {}, cache: {}, started: {}, acc: {},
      startedAt: Date.now(), durationSec: 0, finished: false,
    });
    toast(`已生成 ${created.total} 题少选专项`, 'ok');
    router.push('/practice');
  } catch (e) {
    toast(e.message, 'err');
  } finally {
    starting.value = false;
  }
}

function missingText(q) {
  return (q.missing || []).map((k) => {
    const hit = (q.options || []).find((o) => o.key === k);
    return hit ? `${k}. ${hit.text}` : k;
  }).join('；');
}

onMounted(load);

watch(activeExam, () => {
  filterKp.value = '';
  expanded.value = '';
  partialKp.value = '';
  partial.value = null;
  load();
  if (tab.value === 'partial') loadPartial();
});
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h1 class="page-title">错题本</h1>
        <p class="page-desc">
          <template v-if="tab === 'wrong'">
            最近一次作答错误的题目（{{ items.length }} 题），答对后会自动移出 · 当前考试：{{ activeExamName }}
          </template>
          <template v-else>
            多选题只选了部分正确项（少选）的题目（{{ partial?.total || 0 }} 题）· 当前考试：{{ activeExamName }}
          </template>
        </p>
      </div>
      <div class="head-actions">
        <div class="segmented">
          <button :class="{ on: tab === 'wrong' }" @click="switchTab('wrong')">做错的题</button>
          <button :class="{ on: tab === 'partial' }" @click="switchTab('partial')">
            多选少选{{ partial ? `（${partial.total}）` : '' }}
          </button>
        </div>
        <button class="btn" @click="tab === 'wrong' ? load() : loadPartial()">
          <Icon name="refresh" :size="13" /> 刷新
        </button>
        <button
          v-if="tab === 'wrong'" class="btn btn-primary" :disabled="!items.length || starting" @click="startRetry"
        >
          <Icon name="play" :size="13" /> 错题重练
        </button>
        <button
          v-else class="btn btn-primary" :disabled="!partialItems.length || starting" @click="startPartial"
        >
          <Icon name="play" :size="13" /> 少选专项练习
        </button>
      </div>
    </div>

    <!-- ================= 做错的题 ================= -->
    <template v-if="tab === 'wrong'">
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
    </template>

    <!-- ================= 多选少选 ================= -->
    <template v-else>
      <div v-if="partial?.total" class="card card-pad" style="margin-bottom: 12px">
        <div class="row wrap" style="gap: 8px">
          <span class="tag tag-orange">共 {{ partial.total }} 题少选</span>
          <span
            v-for="item in partial.by_kp.slice(0, 4)" :key="item.kp" class="tag tag-line"
          >{{ item.name }} {{ item.count }}</span>
        </div>
        <div v-if="partial.missing_options.length" class="small muted" style="margin-top: 8px">
          最常漏选的选项：
          <span
            v-for="m in partial.missing_options.slice(0, 6)" :key="m.key"
            class="tag tag-red" style="margin-left: 4px"
          >{{ m.key }}（{{ m.count }} 次）</span>
          —— 说明选项本身不难，问题在于没选全，建议用「少选专项」强化筛选习惯。
        </div>
      </div>

      <div v-if="partialKps.length" class="filters">
        <button class="chip" :class="{ on: !partialKp }" @click="partialKp = ''">全部（{{ partial?.total || 0 }}）</button>
        <button
          v-for="k in partialKps" :key="k.kp" class="chip" :class="{ on: partialKp === k.kp }"
          @click="partialKp = k.kp"
        >{{ k.name }}<span class="chip-count">{{ k.count }}</span></button>
      </div>

      <div class="card list-card">
        <div v-if="partialLoading" class="card-pad">
          <div v-for="i in 4" :key="i" class="skeleton" style="height: 50px; margin-bottom: 10px" />
        </div>
        <div v-else-if="!partial?.total" class="empty">
          <div class="empty-title">没有被少选的多选题</div>
          最近一次作答中，所有多选题要么选全了，要么选错了项。继续保持！
        </div>
        <template v-else>
          <div
            v-for="q in partialItems" :key="q.id" class="q-row"
            @click="partialOpen = partialOpen === q.id ? '' : q.id"
          >
            <div class="q-row-top">
              <span class="tag tag-purple">多选</span>
              <span class="tag tag-line">{{ kpName(q.kp) }}</span>
              <span class="tag tag-orange">漏选 {{ q.missing.length }} 项</span>
              <span class="q-id">{{ relativeTime(q.last_at) }}<template v-if="q.last_seconds"> · 用时 {{ q.last_seconds }}s</template></span>
            </div>
            <div class="q-row-stem">{{ q.stem }}</div>
            <div class="small" style="margin-top: 5px">
              <span style="color: var(--red)">你选了：{{ q.user_answer.join('') || '未作答' }}</span>
              <span class="muted">　正确：{{ q.answer.join('') }}</span>
              <span style="color: var(--orange)">　漏选：{{ q.missing.join('') }}</span>
            </div>

            <div v-if="partialOpen === q.id" class="q-row-detail" @click.stop>
              <div class="opt-list" style="margin-top: 0; gap: 2px">
                <div
                  v-for="o in q.options" :key="o.key" class="opt-mini"
                  :class="{
                    ok: (q.answer || []).includes(o.key),
                    no: (q.missing || []).includes(o.key),
                  }"
                >
                  <b style="width: 14px">{{ o.key }}</b>{{ o.text }}
                  <span v-if="(q.missing || []).includes(o.key)" class="small" style="margin-left: auto; color: var(--orange)">漏选</span>
                </div>
              </div>
              <div class="small" style="margin-top: 8px">
                <span class="muted">漏选项：</span>{{ missingText(q) }}
              </div>
              <AiExplain
                :question-id="q.id" mode="wrong" :user-answer="q.user_answer"
                :label="'为什么这些项也要选'"
                initial="让模型说明每个正确选项的依据，以及为什么容易漏选。"
                style="margin-top: 10px"
              />
            </div>
          </div>
        </template>
      </div>

      <p v-if="partial?.total" class="small muted" style="margin-top: 12px">
        判定规则：多选题中你选了非空子集且没有选全（少选），且最近一次作答仍是如此；选错项不计入这里。
      </p>
    </template>
  </div>
</template>
