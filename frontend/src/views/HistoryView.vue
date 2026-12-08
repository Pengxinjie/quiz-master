<script setup>
import { computed, onMounted, ref, watch } from 'vue';
import { useRouter } from 'vue-router';
import Icon from '../components/Icon.vue';
import AiExplain from '../components/AiExplain.vue';
import QuestionFeedback from '../components/QuestionFeedback.vue';
import { api } from '../api.js';
import { activeExam, activeExamName, savePractice, toast } from '../store.js';
import { TYPE_LABEL, TYPE_TAG, clockText } from '../utils.js';

const router = useRouter();
const items = ref([]);
const loading = ref(true);
const allExams = ref(false);
const openId = ref('');
const reports = ref({});
const loadingReport = ref('');

const groups = computed(() => {
  const map = new Map();
  items.value.forEach((s) => {
    const key = (s.created_at || '').slice(0, 10) || '更早';
    if (!map.has(key)) map.set(key, []);
    map.get(key).push(s);
  });
  return [...map.entries()].map(([key, list]) => ({ key, list }));
});

const isChoice = (q) => ['single', 'multiple', 'judge'].includes(q.type);

function fmtPicked(q, keys = []) {
  if (!keys || !keys.length) return '未作答';
  if (q?.type === 'judge') return keys.includes('T') ? '正确' : '错误';
  return keys.join(' / ');
}

function accuracyClass(v) {
  if (v >= 80) return 'tag-green';
  if (v >= 60) return 'tag-orange';
  return 'tag-red';
}

function usedText(ms) {
  if (!ms) return '—';
  return clockText(Math.round(ms / 1000));
}

async function load() {
  loading.value = true;
  try {
    const res = await api.sessions(60, allExams.value ? 1 : 0);
    items.value = res.items;
  } catch (e) {
    toast(e.message, 'err');
  } finally {
    loading.value = false;
  }
}

async function toggle(session) {
  if (openId.value === session.id) { openId.value = ''; return; }
  openId.value = session.id;
  if (reports.value[session.id]) return;
  loadingReport.value = session.id;
  try {
    reports.value = { ...reports.value, [session.id]: await api.sessionReport(session.id) };
  } catch (e) {
    toast(e.message, 'err');
  } finally {
    loadingReport.value = '';
  }
}

async function retry(session) {
  try {
    const res = await api.retrySession(session.id);
    savePractice({
      sessionId: res.session_id, mode: 'wrong', modeLabel: '错题重练',
      questionIds: res.question_ids, index: 0, answers: {}, cache: {}, started: {}, acc: {},
      startedAt: Date.now(), durationSec: 0, finished: false,
    });
    toast(`已生成 ${res.total} 题错题重练`, 'ok');
    router.push('/practice');
  } catch (e) {
    toast(e.message, 'err');
  }
}

onMounted(load);
watch(allExams, load);
watch(activeExam, () => { if (!allExams.value) load(); });
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h1 class="page-title">练习记录</h1>
        <p class="page-desc">
          每次练习与模拟考试都会留档：正确率、用时、逐题作答与解析，可随时回看
        </p>
      </div>
      <div class="head-actions">
        <div class="segmented">
          <button :class="{ on: !allExams }" @click="allExams = false">{{ activeExamName }}</button>
          <button :class="{ on: allExams }" @click="allExams = true">全部考试</button>
        </div>
        <button class="btn btn-sm" @click="load"><Icon name="refresh" :size="13" /> 刷新</button>
      </div>
    </div>

    <div v-if="loading" class="card card-pad">
      <div v-for="i in 4" :key="i" class="skeleton" style="height: 54px; margin-bottom: 10px" />
    </div>

    <div v-else-if="!items.length" class="card card-pad empty">
      <div class="empty-title">还没有练习记录</div>
      去「练习」做一组题，结束后这里会自动留档。
    </div>

    <div v-else class="history">
      <div v-for="g in groups" :key="g.key" class="hist-group">
        <div class="tl-month">{{ g.key }}</div>
        <div v-for="s in g.list" :key="s.id" class="card hist-item">
          <div class="hist-head" @click="toggle(s)">
            <div class="hist-main">
              <div class="row wrap" style="gap: 6px">
                <span class="tag" :class="s.mode === 'exam' ? 'tag-purple' : 'tag-blue'">{{ s.mode_label }}</span>
                <span v-if="allExams" class="tag tag-line">{{ s.exam_name }}</span>
                <span class="tag" :class="accuracyClass(s.accuracy)">正确率 {{ s.accuracy }}%</span>
                <span v-if="!s.finished_at" class="tag tag-orange">未完成</span>
              </div>
              <div class="small muted" style="margin-top: 4px">
                {{ s.created_at.slice(5, 16) }} · {{ s.answered }}/{{ s.total }} 题 · 错 {{ s.wrong }} 题
                · 用时 {{ usedText(s.duration_ms) }}
              </div>
            </div>
            <Icon :name="openId === s.id ? 'chevronDown' : 'arrowRight'" :size="13" />
          </div>

          <div v-if="openId === s.id" class="hist-body">
            <div v-if="loadingReport === s.id" class="skeleton" style="height: 100px" />
            <template v-else-if="reports[s.id]">
              <div class="hist-stats">
                <div><b>{{ reports[s.id].session.answered }}</b><span>已作答</span></div>
                <div><b style="color: var(--green)">{{ reports[s.id].session.correct }}</b><span>答对</span></div>
                <div><b style="color: var(--red)">{{ reports[s.id].session.wrong }}</b><span>答错</span></div>
                <div><b>{{ reports[s.id].session.unanswered }}</b><span>未作答</span></div>
                <div><b>{{ usedText(reports[s.id].session.duration_ms) }}</b><span>用时</span></div>
              </div>
              <div class="row" style="margin: 8px 0 4px">
                <button class="btn btn-sm" :disabled="!reports[s.id].session.wrong" @click="retry(s)">
                  <Icon name="refresh" :size="12" /> 重练这组错题（{{ reports[s.id].session.wrong }}）
                </button>
              </div>

              <div v-for="(q, i) in reports[s.id].items" :key="q.id" class="review-item">
                <div class="row wrap" style="gap: 6px; padding: 9px 0 4px">
                  <span class="small muted">第 {{ i + 1 }} 题</span>
                  <span class="tag" :class="TYPE_TAG[q.type]">{{ TYPE_LABEL[q.type] }}</span>
                  <span class="small muted">{{ q.kp_name }}</span>
                  <span
                    class="tag"
                    :class="q.is_correct === null ? 'tag-line' : (q.is_correct ? 'tag-green' : 'tag-red')"
                  >
                    {{ q.is_correct === null ? '未作答' : (q.is_correct ? '答对' : '答错') }}
                  </span>
                  <span class="small muted" style="margin-left: auto">{{ usedText(q.duration_ms) }}</span>
                </div>
                <div class="review-stem">{{ q.stem }}</div>
                <div v-if="isChoice(q)" class="opt-list" style="margin-top: 8px; gap: 4px">
                  <div
                    v-for="o in q.options" :key="o.key" class="opt-mini"
                    :class="{ ok: (q.answer || []).includes(o.key), no: q.is_correct === false && (q.user_answer || []).includes(o.key) }"
                  >
                    <b style="width: 16px">{{ o.key }}</b>{{ o.text }}
                    <span v-if="(q.answer || []).includes(o.key)" class="small" style="margin-left: auto; color: var(--green)">正确</span>
                    <span v-else-if="q.is_correct === false && (q.user_answer || []).includes(o.key)" class="small" style="margin-left: auto; color: var(--red)">你的选择</span>
                  </div>
                </div>
                <div class="review-ans">
                  <span class="tag" :class="q.is_correct === false ? 'tag-red' : 'tag-line'">你的答案</span>
                  {{ fmtPicked(q, q.user_answer) }}
                  <span class="tag tag-green" style="margin-left: 8px">正确答案</span>
                  {{ q.type === 'judge' ? ((q.answer || [])[0] === 'T' ? '正确' : '错误') : (q.answer_text || (q.answer || []).join(' / ')) }}
                </div>
                <div class="explain-text" style="margin-top: 6px">
                  {{ q.explanation || '该题题库中没有解析，可让 AI 现场讲一遍。' }}
                </div>
                <div class="row wrap" style="margin-top: 8px; gap: 8px">
                  <button class="btn btn-sm btn-ghost" @click="router.push({ path: '/bank', query: { q: q.id } })">
                    <Icon name="gear" :size="12" /> 去题库编辑
                  </button>
                  <QuestionFeedback :question-id="q.id" :user-answer="q.user_answer" />
                </div>
                <AiExplain :question-id="q.id" :mode="q.is_correct === false ? 'wrong' : 'explain'" :user-answer="q.user_answer" />
              </div>
            </template>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>
