<script setup>
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import Icon from '../components/Icon.vue';
import AiExplain from '../components/AiExplain.vue';
import QuestionFeedback from '../components/QuestionFeedback.vue';
import { api } from '../api.js';
import {
  store, kpList, kpName, qTypes, activeExam, activeExamName,
  refreshStats, toast, savePractice, restorePractice,
} from '../store.js';
import {
  TYPE_LABEL, TYPE_TAG, DIFF_LABEL, DIFF_TAG, MODE_LABEL, MODE_DESC, VERIFY_LABEL, VERIFY_TAG,
  pct, clockText,
} from '../utils.js';

const route = useRoute();
const router = useRouter();

const MODES = ['sequence', 'random', 'wrong', 'unanswered', 'bookmark', 'weak', 'partial'];
const AMOUNTS = [10, 20, 30, 50];
const EXAM_AMOUNTS = [20, 50, 100];
const EXAM_MINUTES = [30, 60, 90, 120];

const phase = ref('setup');       // setup | quiz | result
const cfg = reactive({
  mode: 'sequence', limit: 20, types: ['single', 'multiple', 'judge', 'blank', 'short'],
  kp: [], difficulty: [], durationMin: 60, onlyUnanswered: false,
});
const customAmount = ref('');
const starting = ref(false);
const submitting = ref(false);
const typeCounts = reactive({ single: 0, multiple: 0, judge: 0, blank: 0, short: 0 });

// 当前练习会话
const session = ref(null);
const current = ref(null);
const pending = ref([]);
const loadingQuestion = ref(false);
const autoSubmitting = ref(false);
const resumeSession = ref(null);

const kps = computed(() => kpList.value);
const types = computed(() => (qTypes.value.length
  ? qTypes.value
  : Object.keys(TYPE_LABEL).map((v) => ({ value: v, label: TYPE_LABEL[v], count: 0 }))));
const isExam = computed(() => (session.value?.mode === 'exam'));
const answeredCount = computed(() => (session.value ? Object.keys(session.value.answers).length : 0));
const correctCount = computed(() => (session.value
  ? Object.values(session.value.answers).filter((a) => a.correct).length : 0));
const currentId = computed(() => session.value?.questionIds?.[session.value.index]);
const currentAnswer = computed(() => (currentId.value ? session.value?.answers?.[currentId.value] : null));
// 已判分（普通练习提交后 / 模拟考试交卷后）
const revealed = computed(() => !!currentAnswer.value && !currentAnswer.value.pending);
const locked = computed(() => revealed.value);
const progressWidth = computed(() => (session.value ? (session.value.index / session.value.questionIds.length) * 100 : 0));

// 当前题作答计时（精确到秒，可暂停）
const now = ref(Date.now());
let ticker = null;

function accMs(id) {
  const s = session.value;
  return (s && id && s.acc?.[id]) || 0;
}

const paused = computed(() => {
  const s = session.value;
  const id = currentId.value;
  if (!s || !id || s.answers?.[id]) return false;
  return s.started?.[id] === 0;
});

const currentSeconds = computed(() => {
  const s = session.value;
  const id = currentId.value;
  if (!s || !id) return 0;
  const ans = s.answers?.[id];
  if (ans && !ans.pending && ans.seconds !== undefined) return ans.seconds;
  const base = s.started?.[id];
  const acc = accMs(id);
  if (!base) return Math.floor(acc / 1000);
  return Math.max(0, Math.floor((acc + (now.value - base)) / 1000));
});

function elapsedMsOf(id) {
  const base = session.value?.started?.[id] || 0;
  return accMs(id) + (base ? Date.now() - base : 0);
}

function togglePause() {
  const s = session.value;
  const id = currentId.value;
  if (!s || !id || revealed.value || loadingQuestion.value) return;
  if (!s.acc) s.acc = {};
  const base = s.started?.[id] || 0;
  if (base) {
    s.acc[id] = accMs(id) + (Date.now() - base);
    s.started[id] = 0;
  } else {
    s.started[id] = Date.now();
    now.value = Date.now();
  }
  savePractice(s);
}

// 模拟考试倒计时
const remainingSec = computed(() => {
  const s = session.value;
  if (!s || !isExam.value || !s.durationSec || !s.startedAt) return 0;
  return Math.max(0, Math.round((s.startedAt + s.durationSec * 1000 - now.value) / 1000));
});

const hasAnswer = computed(() => {
  const q = current.value;
  if (!q) return false;
  if (q.type === 'blank') {
    const need = q.blank_count || 1;
    for (let i = 0; i < need; i += 1) if (!String(pending.value[i] || '').trim()) return false;
    return true;
  }
  if (q.type === 'short') return !!String(pending.value[0] || '').trim();
  return pending.value.length > 0;
});

watch(currentAnswer, () => { /* 提交后由 loadQuestion 触发重绘 */ });

function presetFromQuery() {
  const q = route.query;
  if (q.mode && (MODES.includes(q.mode) || q.mode === 'exam')) cfg.mode = q.mode;
  if (q.limit) cfg.limit = Math.max(1, Math.min(500, Number(q.limit)));
  if (q.kp) cfg.kp = String(q.kp).split(',').filter(Boolean);
  if (q.types) cfg.types = String(q.types).split(',').filter((t) => TYPE_LABEL[t]);
  if (q.duration) cfg.durationMin = Math.max(1, Math.min(600, Number(q.duration)));
  if (cfg.mode === 'exam') cfg.onlyUnanswered = q.only_unanswered !== '0';
}

onMounted(async () => {
  ticker = setInterval(() => {
    if (phase.value === 'quiz' && !loadingQuestion.value) now.value = Date.now();
  }, 250);
  const hasPreset = !!(route.query.mode || route.query.kp || route.query.limit || route.query.types);
  const restored = restorePractice();
  if (hasPreset) {
    // 带参数的入口（如从概览点“练该知识点”）以新配置为准，丢弃旧会话
    savePractice(null);
    presetFromQuery();
  } else if (restored && !restored.finished) {
    // 不直接跳进答题：先让用户决定继续还是重新组卷，避免看不到题量/难度设置
    resumeSession.value = restored;
  } else if (restored?.finished) {
    savePractice(null);
  }
  syncTypeCounts();
  if (route.query.auto && phase.value === 'setup') await start();
});

onBeforeUnmount(() => {
  document.onkeydown = null;
  if (ticker) { clearInterval(ticker); ticker = null; }
});

function syncTypeCounts() {
  types.value.forEach((t) => { typeCounts[t.value] = t.count || 0; });
}

watch(types, syncTypeCounts, { immediate: true });

watch(activeExam, () => {
  if (phase.value !== 'setup') {
    savePractice(null);
    session.value = null;
    current.value = null;
    phase.value = 'setup';
  }
});

function toggleInArray(arr, value) {
  const idx = arr.indexOf(value);
  if (idx >= 0) arr.splice(idx, 1); else arr.push(value);
}

function toggleType(value) {
  if (value === 'all') {
    cfg.types = types.value.map((t) => t.value);
    return;
  }
  toggleInArray(cfg.types, value);
  if (!cfg.types.length) cfg.types = [value];
}

function setAmount(n) {
  cfg.limit = n;
  customAmount.value = '';
}

function applyCustomAmount() {
  const n = Math.max(1, Math.min(500, Number(customAmount.value) || 0));
  if (n) cfg.limit = n;
}

function pickMode(mode) {
  cfg.mode = mode;
  if (mode === 'exam') {
    cfg.limit = 50;
    cfg.durationMin = 60;
    cfg.kp = [];
    cfg.onlyUnanswered = true;   // 模拟考试默认只抽没做过的题，避免重复
  }
  if (mode === 'partial') {
    cfg.types = ['multiple'];    // 少选只可能出现在多选题
    cfg.kp = [];
    cfg.difficulty = [];
  }
}

function continuePractice() {
  const s = resumeSession.value;
  if (!s) return;
  resumeSession.value = null;
  session.value = s;
  phase.value = 'quiz';
  loadQuestion(s.index);
}

function discardPractice() {
  savePractice(null);
  resumeSession.value = null;
}

async function start() {
  if (starting.value) return;
  resumeSession.value = null;
  starting.value = true;
  try {
    const created = await api.createSession({
      exam_id: activeExam.value,
      mode: cfg.mode, limit: cfg.limit,
      types: cfg.mode === 'partial' ? ['multiple'] : cfg.types, kp: cfg.kp,
      difficulty: cfg.difficulty, duration_min: cfg.mode === 'exam' ? cfg.durationMin : 0,
      only_unanswered: cfg.onlyUnanswered,
    });
    session.value = {
      sessionId: created.session_id,
      mode: created.mode,
      modeLabel: created.mode_label,
      questionIds: created.question_ids,
      index: 0,
      answers: {},
      cache: {},
      started: {},
      acc: {},
      startedAt: Date.now(),
      durationSec: created.duration_sec || 0,
      finished: false,
    };
    savePractice(session.value);
    phase.value = 'quiz';
    pending.value = [];
    await loadQuestion(0);
  } catch (e) {
    toast(e.message, 'err');
  } finally {
    starting.value = false;
  }
}

async function loadQuestion(index) {
  const id = session.value?.questionIds?.[index];
  if (!id) return;
  loadingQuestion.value = true;
  pending.value = [];
  try {
    if (!session.value.cache[id]) {
      session.value.cache[id] = await api.question(id, 0);   // 练习态不返回答案
    }
    if (!session.value.acc) session.value.acc = {};
    const ans = session.value.answers[id];
    const suspended = !!ans && !ans.pending;   // 已判分
    if (!suspended && !session.value.started?.[id]) {
      // 回到未作答的题即视为继续作答，恢复计时
      session.value.started[id] = Date.now();
    }
    current.value = session.value.cache[id];
    if (ans) pending.value = [...ans.user];
  } catch (e) {
    toast(e.message, 'err');
  } finally {
    loadingQuestion.value = false;
  }
}

function pickOption(key) {
  if (locked.value) return;
  const q = current.value;
  if (q.type === 'multiple') {
    toggleInArray(pending.value, key);
  } else {
    pending.value = [key];
  }
}

function setBlank(i, value) {
  const next = [...pending.value];
  while (next.length < i) next.push('');
  next[i] = value;
  pending.value = next;
}

function setShort(value) {
  pending.value = [value];
}

function requireAnswer() {
  if (!hasAnswer.value) {
    toast('请先作答', 'err');
    return false;
  }
  return true;
}

/** 模拟考试：只记录答案，不判分 */
function saveExamAnswer() {
  if (!requireAnswer()) return;
  const q = current.value;
  session.value.answers[q.id] = {
    user: [...pending.value], correct: null, pending: true, seconds: currentSeconds.value,
  };
  session.value.acc[q.id] = elapsedMsOf(q.id);
  session.value.started[q.id] = 0;
  savePractice(session.value);
}

async function nextQuestion() {
  if (isExam.value) saveExamAnswer();
  const total = session.value.questionIds.length;
  if (session.value.index + 1 >= total) {
    if (isExam.value) await submitExam();
    else finish();
    return;
  }
  session.value.index += 1;
  savePractice(session.value);
  await loadQuestion(session.value.index);
}

async function submit() {
  if (!requireAnswer() || submitting.value) return;
  submitting.value = true;
  const q = current.value;
  const elapsedMs = elapsedMsOf(q.id);
  try {
    const res = await api.attempt({
      question_id: q.id,
      session_id: session.value.sessionId,
      user_answer: pending.value,
      duration_ms: elapsedMs,
    });
    session.value.answers[q.id] = {
      user: res.user_answer, correct: res.correct, answer: res.answer, answer_text: res.answer_text,
      explanation: res.explanation, grade: res.grade,
      seconds: Math.max(0, Math.round(elapsedMs / 1000)),
    };
    if (session.value.acc) session.value.acc[q.id] = elapsedMs;
    session.value.started[q.id] = 0;
    session.value.cache[q.id] = { ...q, ...res.detail };
    current.value = session.value.cache[q.id];
    pending.value = [...res.user_answer];
    savePractice(session.value);
  } catch (e) {
    toast(e.message, 'err');
  } finally {
    submitting.value = false;
  }
}

/** 交卷：批量判分，进入结果页 */
async function submitExam() {
  if (submitting.value || autoSubmitting.value) return;
  const s = session.value;
  if (!s) return;
  autoSubmitting.value = true;
  submitting.value = true;
  try {
    const items = Object.entries(s.answers)
      .filter(([, ans]) => ans.pending)
      .map(([qid, ans]) => ({ question_id: qid, user_answer: ans.user, duration_ms: (ans.seconds || 0) * 1000 }));
    if (!items.length) {
      toast('还没有作答任何题目', 'err');
      return;
    }
    const res = await api.batchAttempt({ session_id: s.sessionId, items });
    const byId = Object.fromEntries(res.items.map((it) => [it.question_id, it]));
    s.answers = Object.fromEntries(Object.entries(s.answers).map(([qid, ans]) => {
      const graded = byId[qid];
      if (!graded) return [qid, ans];
      return [qid, {
        user: graded.user_answer, correct: graded.correct, answer: graded.answer,
        answer_text: graded.answer_text, explanation: graded.explanation,
        seconds: ans.seconds, grade: graded.grade,
      }];
    }));
    s.score = res.score;
    s.scoreFull = res.score_full;
    s.examAccuracy = res.accuracy;
    s.finished = true;
    savePractice(s);
    phase.value = 'result';
    api.finishSession(s.sessionId, Date.now() - (s.startedAt || Date.now())).catch(() => {});
    refreshStats().catch(() => {});
    review.value = [];
    loadReview();
  } catch (e) {
    toast(e.message, 'err');
  } finally {
    submitting.value = false;
    autoSubmitting.value = false;
  }
}

async function jump(index) {
  if (isExam.value && phase.value === 'quiz') saveExamAnswer();
  session.value.index = index;
  savePractice(session.value);
  await loadQuestion(index);
}

async function finish() {
  session.value.finished = true;
  savePractice(session.value);
  phase.value = 'result';
  // 落库练习记录：用时与结束时间，供「练习记录」页回放
  const usedMs = Date.now() - (session.value.startedAt || Date.now());
  api.finishSession(session.value.sessionId, usedMs).catch(() => {});
  refreshStats().catch(() => {});
  loadReview();
}

// ---------- 交卷后的逐题回顾 ----------
const review = ref([]);
const reviewLoading = ref(false);
const reviewOpen = ref({});

// 本组错题（带解析的完整回顾）
const wrongReview = computed(() => review.value.filter((q) => {
  const a = session.value?.answers?.[q.id];
  return !!a && !a.correct;
}));

const isChoiceType = (q) => ['single', 'multiple', 'judge'].includes(q.type);

// 判断题的 T/F 要翻成中文，避免结果页出现 "T / 错误" 这种看不懂的对照
function fmtPicked(q, keys = []) {
  if (!keys || !keys.length) return '未作答';
  if (q?.type === 'judge') return keys.includes('T') ? '正确' : '错误';
  return keys.join(' / ');
}
const reviewAns = (q) => session.value?.answers?.[q.id];
const ansLabel = (q) => {
  const a = reviewAns(q);
  if (!a) return '未作答';
  return a.correct ? '答对' : '答错';
};
const ansClass = (q) => {
  const a = reviewAns(q);
  if (!a) return 'tag-line';
  return a.correct ? 'tag-green' : 'tag-red';
};
const ansPicked = (q, key) => {
  const a = reviewAns(q);
  return !!a && !a.correct && (a.user || []).includes(key);
};

function toggleReview(id) {
  reviewOpen.value = { ...reviewOpen.value, [id]: !reviewOpen.value[id] };
}

function expandAll(flag) {
  const map = {};
  review.value.forEach((q) => { map[q.id] = flag; });
  reviewOpen.value = map;
}

function goEdit(id) {
  router.push({ path: '/bank', query: { q: id } });
}

async function loadReview() {
  if (!session.value || reviewLoading.value) return;
  if (review.value.length === session.value.questionIds.length) return;
  reviewLoading.value = true;
  try {
    const res = await api.questionsBatch(session.value.questionIds, 1);
    review.value = res.items;
    const openMap = {};
    res.items.forEach((q) => {
      const a = session.value.answers[q.id];
      if (!a || !a.correct) openMap[q.id] = true;   // 默认展开错题与未作答
    });
    reviewOpen.value = openMap;
  } catch (e) {
    toast(e.message, 'err');
  } finally {
    reviewLoading.value = false;
  }
}

function restart() {
  savePractice(null);
  session.value = null;
  current.value = null;
  phase.value = 'setup';
}

async function retryWrong() {
  const wrongIds = session.value.questionIds.filter((id) => session.value.answers[id] && !session.value.answers[id].correct);
  if (!wrongIds.length) return;
  try {
    const created = await api.createSession({
      mode: 'wrong', limit: Math.max(5, wrongIds.length), exam_id: activeExam.value,
    });
    session.value = {
      sessionId: created.session_id, mode: 'wrong', modeLabel: '错题重练',
      questionIds: created.question_ids, index: 0, answers: {}, cache: {}, started: {}, acc: {},
      startedAt: Date.now(), durationSec: 0, finished: false,
    };
    savePractice(session.value);
    phase.value = 'quiz';
    await loadQuestion(0);
  } catch (e) {
    toast(e.message, 'err');
  }
}

function exitPractice() {
  if (isExam.value && phase.value === 'quiz' && answeredCount.value) {
    if (!window.confirm('考试尚未交卷，退出后本次作答不会判分，确定退出？')) return;
  }
  savePractice(null);
  session.value = null;
  phase.value = 'setup';
}

function handleKey(e) {
  if (phase.value !== 'quiz' || !current.value) return;
  if (e.target.matches('input, textarea')) return;
  if (e.code === 'Space') {
    e.preventDefault();
    togglePause();
    return;
  }
  if (e.key === 'Enter') {
    e.preventDefault();
    if (locked.value) nextQuestion();
    else if (hasAnswer.value) (isExam.value ? nextQuestion() : submit());
    return;
  }
  const n = Number(e.key);
  if (n >= 1 && n <= 9) {
    const opt = current.value.options?.[n - 1];
    if (opt) pickOption(opt.key);
  }
}

onMounted(() => { document.onkeydown = handleKey; });

// 倒计时归零自动交卷
watch(remainingSec, (val) => {
  if (phase.value === 'quiz' && isExam.value && val === 0 && !autoSubmitting.value) {
    toast('考试时间到，正在自动交卷', 'err');
    submitExam();
  }
});

// 结果统计
const result = computed(() => {
  if (!session.value) return null;
  const answers = Object.values(session.value.answers);
  const correct = answers.filter((a) => a.correct).length;
  const total = session.value.questionIds.length;
  const wrongIds = session.value.questionIds.filter((id) => session.value.answers[id] && !session.value.answers[id].correct);
  const accuracy = answers.length ? (correct / answers.length) * 100 : 0;
  return {
    total, answered: answers.length, correct, wrongIds, accuracy,
    unanswered: total - answers.length,
    score: session.value.score,
    scoreFull: session.value.scoreFull,
    used: Math.round((Date.now() - (session.value.startedAt || Date.now())) / 1000),
  };
});

function isCorrectOpt(q, key) {
  const ans = session.value?.answers?.[q.id];
  return ans && (ans.answer || []).includes(key);
}
function isWrongPick(q, key) {
  const ans = session.value?.answers?.[q.id];
  return ans && ans.correct === false && (ans.user || []).includes(key);
}
</script>

<template>
  <div class="page">
    <!-- ================= 组卷设置 ================= -->
    <template v-if="phase === 'setup'">
      <div v-if="resumeSession" class="card card-pad resume-banner">
        <Icon name="clock" :size="15" />
        <div>
          有一组未完成的练习：<b>{{ resumeSession.modeLabel || MODE_LABEL[resumeSession.mode] }}</b>
          · 已答 {{ Object.keys(resumeSession.answers || {}).length }} /
          {{ resumeSession.questionIds.length }} 题
        </div>
        <span class="grow" />
        <button class="btn btn-sm btn-primary" @click="continuePractice">继续练习</button>
        <button class="btn btn-sm btn-ghost" @click="discardPractice">放弃并重新组卷</button>
      </div>

      <div class="page-head">
        <div>
          <h1 class="page-title">开始练习</h1>
          <p class="page-desc">
            当前考试：<b>{{ activeExamName }}</b> · 按知识点、题型、题量自由组卷；不选知识点即覆盖全部
          </p>
        </div>
        <div class="head-actions">
          <button class="btn" @click="() => { cfg.mode = 'weak'; cfg.limit = 20; cfg.kp = []; start(); }">
            <Icon name="target" :size="14" /> 攻克薄弱项
          </button>
          <button class="btn" @click="() => { cfg.mode = 'wrong'; cfg.limit = 20; start(); }">
            <Icon name="alert" :size="14" /> 只练错题
          </button>
        </div>
      </div>

      <div class="setup-grid">
        <div class="card card-pad">
          <div class="setup-block">
            <div class="setup-head"><span class="setup-label">练习模式</span></div>
            <div class="setup-hint">{{ MODE_DESC[cfg.mode] }}</div>
            <div class="chip-row">
              <button v-for="m in MODES" :key="m" class="chip" :class="{ on: cfg.mode === m }" @click="pickMode(m)">
                {{ MODE_LABEL[m] }}
              </button>
              <button class="chip chip-exam" :class="{ on: cfg.mode === 'exam' }" @click="pickMode('exam')">
                {{ MODE_LABEL.exam }}
              </button>
            </div>
          </div>

          <div class="setup-block">
            <div class="setup-head">
              <span class="setup-label">题量</span>
              <span class="small muted">当前 {{ cfg.limit }} 题</span>
            </div>
            <div class="setup-hint">支持 1 ~ 500 题</div>
            <div class="chip-row">
              <button
                v-for="n in (cfg.mode === 'exam' ? EXAM_AMOUNTS : AMOUNTS)" :key="n" class="chip"
                :class="{ on: cfg.limit === n && !customAmount }" @click="setAmount(n)"
              >
                {{ n }} 题
              </button>
              <input
                v-model="customAmount" class="input amount-input" type="number" min="1" max="500"
                placeholder="自定义" @input="applyCustomAmount" @keydown.stop
              />
            </div>
          </div>

          <div v-if="cfg.mode === 'exam'" class="setup-block">
            <div class="setup-head">
              <span class="setup-label">考试时长</span>
              <span class="small muted">{{ cfg.durationMin }} 分钟</span>
            </div>
            <div class="setup-hint">倒计时结束后自动交卷</div>
            <div class="chip-row">
              <button
                v-for="m in EXAM_MINUTES" :key="m" class="chip" :class="{ on: cfg.durationMin === m }"
                @click="cfg.durationMin = m"
              >{{ m }} 分钟</button>
            </div>
          </div>

          <div class="setup-block">
            <div class="setup-head">
              <span class="setup-label">选题范围</span>
              <span class="small muted">{{ cfg.onlyUnanswered ? '只抽未做过' : '全部题目' }}</span>
            </div>
            <div class="setup-hint">勾选后只从没做过的题里抽，适合第一次模考</div>
            <div class="chip-row">
              <button class="chip" :class="{ on: !cfg.onlyUnanswered }" @click="cfg.onlyUnanswered = false">
                全部题目
              </button>
              <button class="chip" :class="{ on: cfg.onlyUnanswered }" @click="cfg.onlyUnanswered = true">
                只用未做过的新题
              </button>
            </div>
          </div>

          <div class="setup-block">
            <div class="setup-head"><span class="setup-label">题型</span><span class="small muted">可多选</span></div>
            <div class="chip-row">
              <button class="chip" :class="{ on: cfg.types.length === types.length }" @click="toggleType('all')">全部题型</button>
              <button
                v-for="t in types" :key="t.value" class="chip"
                :class="{ on: cfg.types.includes(t.value) && cfg.types.length < types.length }"
                @click="toggleType(t.value)"
              >
                {{ t.label }}<span class="chip-count">{{ t.count }}</span>
              </button>
            </div>
          </div>

          <div class="setup-block">
            <div class="setup-head"><span class="setup-label">难度</span><span class="small muted">不选＝全部</span></div>
            <div class="chip-row">
              <button
                v-for="(label, key) in DIFF_LABEL" :key="key" class="chip"
                :class="{ on: cfg.difficulty.includes(key) }" @click="toggleInArray(cfg.difficulty, key)"
              >
                {{ label }}
              </button>
            </div>
          </div>

          <div class="setup-block">
            <div class="setup-head">
              <span class="setup-label">知识点</span>
              <span class="row" style="gap: 4px">
                <button class="btn btn-sm btn-ghost" @click="cfg.kp = kps.map((k) => k.id)">全选</button>
                <button class="btn btn-sm btn-ghost" @click="cfg.kp = []">清空</button>
              </span>
            </div>
            <div class="setup-hint">不选＝全部知识点，可指定多个</div>
            <div class="chip-row">
              <button
                v-for="k in kps" :key="k.id" class="chip" :class="{ on: cfg.kp.includes(k.id) }"
                @click="toggleInArray(cfg.kp, k.id)"
              >
                {{ k.name }}<span class="chip-count">{{ k.question_count }}</span>
              </button>
            </div>
          </div>
        </div>

        <div class="grid">
          <div class="card card-pad">
            <div class="card-head"><div class="card-title"><Icon name="list" :size="15" /> 本次练习</div></div>
            <div class="row-between small" style="padding: 4px 0"><span class="muted">考试</span><b>{{ activeExamName }}</b></div>
            <div class="row-between small" style="padding: 4px 0"><span class="muted">模式</span><b>{{ MODE_LABEL[cfg.mode] }}</b></div>
            <div class="row-between small" style="padding: 4px 0"><span class="muted">题量</span><b>{{ cfg.limit }} 题</b></div>
            <div v-if="cfg.mode === 'exam'" class="row-between small" style="padding: 4px 0">
              <span class="muted">时长</span><b>{{ cfg.durationMin }} 分钟</b>
            </div>
            <div class="row-between small" style="padding: 4px 0">
              <span class="muted">选题范围</span>
              <b>{{ cfg.onlyUnanswered ? '只抽未做过的题' : '全部题目' }}</b>
            </div>
            <div class="row-between small" style="padding: 4px 0">
              <span class="muted">题型</span>
              <b style="text-align: right">{{ cfg.types.length === types.length ? '全部' : cfg.types.map((t) => TYPE_LABEL[t]).join('、') }}</b>
            </div>
            <div class="row-between small" style="padding: 4px 0">
              <span class="muted">知识点</span>
              <b style="text-align: right; max-width: 160px">
                {{ !cfg.kp.length || cfg.kp.length === kps.length ? '全部' : cfg.kp.map(kpName).join('、') }}
              </b>
            </div>
            <div class="divider" />
            <button class="btn btn-primary btn-lg btn-block" :disabled="starting" @click="start">
              <span v-if="starting" class="spinner" />
              <Icon v-else name="play" :size="14" />
              {{ cfg.mode === 'exam' ? '开始考试' : '开始练习' }}
            </button>
            <p class="small muted" style="margin-top: 9px; line-height: 1.6">
              练习中可用 1-9 选答案、Enter 提交；模拟考试交卷后统一判分。
            </p>
          </div>

          <div class="card card-pad">
            <div class="card-head"><div class="card-title"><Icon name="bulb" :size="15" /> 建议</div></div>
            <div v-if="store.knowledge?.weak?.filter((w) => w.attempts > 0).length" class="small" style="line-height: 1.9; color: var(--text-2)">
              <div>正确率偏低：</div>
              <div class="row wrap" style="gap: 6px; margin: 6px 0">
                <span
                  v-for="w in store.knowledge.weak.filter((x) => x.attempts > 0).slice(0, 3)" :key="w.id"
                  class="tag tag-orange"
                >{{ w.name }} {{ pct(w.accuracy) }}</span>
              </div>
              <div class="muted">建议用「错题重练」先把这些知识点的错题消化掉。</div>
            </div>
            <div v-else class="small muted" style="line-height: 1.8">
              本考试还没有作答记录。建议先做一组顺序练习热身，系统会自动记录错题与进度。
            </div>
          </div>
        </div>
      </div>
    </template>

    <!-- ================= 答题 ================= -->
    <template v-else-if="phase === 'quiz' && session">
      <div class="quiz-bar">
        <span class="tag" :class="isExam ? 'tag-purple' : 'tag-blue'">{{ MODE_LABEL[session.mode] }}</span>
        <span class="small muted">第 {{ session.index + 1 }} / {{ session.questionIds.length }} 题</span>
        <div class="progress"><i :style="{ width: `${progressWidth}%` }" /></div>
        <span v-if="isExam" class="exam-countdown" :class="{ urgent: remainingSec <= 300 }">
          <Icon name="clock" :size="12" /> {{ clockText(remainingSec) }}
        </span>
        <span class="small muted">已答 {{ answeredCount }} · 正确 {{ correctCount }}</span>
        <button class="btn btn-sm btn-ghost" @click="exitPractice"><Icon name="arrowLeft" :size="13" /> 退出</button>
      </div>

      <div class="quiz-layout">
        <div>
          <div v-if="loadingQuestion || !current" class="card card-pad">
            <div class="skeleton" style="height: 22px; width: 62%; margin-bottom: 12px" />
            <div class="skeleton" style="height: 90px" />
          </div>

          <div v-else class="card q-card">
            <div class="q-top">
              <span class="tag" :class="TYPE_TAG[current.type]">{{ TYPE_LABEL[current.type] }}</span>
              <span class="tag" :class="DIFF_TAG[current.difficulty]">{{ DIFF_LABEL[current.difficulty] }}</span>
              <span class="tag tag-line">{{ kpName(current.kp) }}</span>
              <span v-if="current.verify_status" class="tag" :class="VERIFY_TAG[current.verify_status]">
                {{ VERIFY_LABEL[current.verify_status] }}
              </span>
              <span class="q-id">{{ current.id }} · {{ current.score }} 分</span>
              <span
                class="q-timer" :class="{ done: revealed, paused }"
                :title="revealed ? '本题作答用时' : (paused ? '计时已暂停' : '本题作答计时中')"
              >
                <Icon name="clock" :size="11" /> {{ clockText(currentSeconds) }}
              </span>
              <button
                v-if="!revealed && !isExam" class="btn btn-sm btn-ghost q-pause"
                :title="paused ? '继续计时（空格）' : '暂停计时（空格）'" @click.stop="togglePause"
              >
                <Icon :name="paused ? 'play' : 'pause'" :size="11" /> {{ paused ? '继续' : '暂停' }}
              </button>
            </div>

            <div class="q-stem">{{ current.stem }}</div>
            <p v-if="current.type === 'multiple'" class="small muted" style="margin-top: 7px">
              多选题：选出全部正确项后提交（少选、多选均判错）
            </p>
            <p v-else-if="current.type === 'blank'" class="small muted" style="margin-top: 7px">
              填空题：共 {{ current.blank_count || 1 }} 空，逐空填写，全部正确才得分
            </p>
            <p v-else-if="current.type === 'short'" class="small muted" style="margin-top: 7px">
              简答题：写出关键要点即可，交卷后按关键词命中率判分
            </p>

            <div v-if="current.type === 'judge'" class="judge-grid">
              <button
                v-for="o in [{ key: 'T', text: '正确' }, { key: 'F', text: '错误' }]" :key="o.key"
                class="judge-btn"
                :class="{
                  sel: !locked && pending.includes(o.key),
                  correct: revealed && isCorrectOpt(current, o.key),
                  wrong: revealed && isWrongPick(current, o.key),
                  locked: locked,
                }"
                @click="pickOption(o.key)"
              >
                <Icon :name="o.key === 'T' ? 'check' : 'x'" :size="17" /> {{ o.text }}
              </button>
            </div>

            <div v-else-if="current.type === 'blank'" class="blank-list">
              <label
                v-for="i in (current.blank_count || 1)" :key="i" class="blank-item"
                :class="{
                  ok: revealed && currentAnswer?.grade?.blanks?.[i - 1]?.ok,
                  no: revealed && currentAnswer?.grade?.blanks && !currentAnswer.grade.blanks[i - 1]?.ok,
                }"
              >
                <span class="blank-no">{{ i }}</span>
                <input
                  class="input blank-input" :value="pending[i - 1] || ''" :disabled="locked"
                  :placeholder="`第 ${i} 空`" @input="setBlank(i - 1, $event.target.value)" @keydown.stop
                />
              </label>
            </div>

            <div v-else-if="current.type === 'short'" class="short-wrap">
              <textarea
                class="textarea short-input" rows="5" :value="pending[0] || ''" :disabled="locked"
                placeholder="写下你的要点，尽量覆盖关键概念…" @input="setShort($event.target.value)" @keydown.stop
              />
              <div class="small muted" style="margin-top: 6px">{{ (pending[0] || '').length }} 字</div>
            </div>

            <div v-else class="opt-list">
              <div
                v-for="o in current.options" :key="o.key"
                class="opt"
                :class="{
                  sel: !locked && pending.includes(o.key),
                  correct: revealed && isCorrectOpt(current, o.key),
                  wrong: revealed && isWrongPick(current, o.key),
                  dim: revealed && !isCorrectOpt(current, o.key) && !isWrongPick(current, o.key),
                  locked: locked,
                }"
                @click="pickOption(o.key)"
              >
                <span class="opt-key">{{ o.key }}</span>
                <span class="opt-text">{{ o.text }}</span>
                <span v-if="revealed && isCorrectOpt(current, o.key)" class="opt-mark" style="color: var(--green)">正确答案</span>
                <span v-else-if="revealed && isWrongPick(current, o.key)" class="opt-mark" style="color: var(--red)">你的选择</span>
              </div>
            </div>

            <div class="q-actions">
              <span class="spacer" />
              <template v-if="isExam">
                <button v-if="!revealed" class="btn btn-primary" :disabled="!hasAnswer" @click="nextQuestion">
                  {{ session.index + 1 >= session.questionIds.length ? '保存并交卷' : '保存并下一题' }}
                  <Icon name="arrowRight" :size="14" />
                </button>
                <button v-else class="btn btn-primary" @click="nextQuestion">
                  {{ session.index + 1 >= session.questionIds.length ? '查看结果' : '下一题' }}
                  <Icon name="arrowRight" :size="14" />
                </button>
              </template>
              <template v-else>
                <button v-if="!revealed" class="btn btn-primary" :disabled="!hasAnswer || submitting" @click="submit">
                  <span v-if="submitting" class="spinner" /> 提交答案
                </button>
                <button v-else class="btn btn-primary" @click="nextQuestion">
                  {{ session.index + 1 >= session.questionIds.length ? '查看结果' : '下一题' }}
                  <Icon name="arrowRight" :size="14" />
                </button>
              </template>
            </div>

            <!-- 模拟考试未判分时也能反馈题目问题 -->
            <div v-if="isExam && !revealed" class="exam-fb">
              <QuestionFeedback :question-id="current.id" :user-answer="pending" />
            </div>

            <div v-if="revealed" class="answer-panel">
              <div class="banner" :class="currentAnswer.correct ? 'ok' : 'no'">
                <Icon :name="currentAnswer.correct ? 'check' : 'x'" :size="16" />
                <template v-if="currentAnswer.correct">回答正确 · +{{ current.score }} 分</template>
                <template v-else>回答错误 · 正确答案：{{ currentAnswer.answer_text || current.answer_text }}</template>
              </div>
              <div class="explain-text">{{ current.explanation || '暂无解析' }}</div>
              <div v-if="current.source?.file" class="source-box">
                <div class="source-head">
                  <Icon name="file" :size="12" />
                  原文依据 · {{ current.source.file }}<template v-if="current.source.locator">（{{ current.source.locator }}）</template>
                </div>
                {{ current.source.quote || '—' }}
              </div>
              <AiExplain
                :question-id="current.id"
                :mode="currentAnswer.correct ? 'extend' : 'wrong'"
                :user-answer="currentAnswer.user"
                :label="currentAnswer.correct ? '延伸考点' : '讲讲错在哪'"
              />
              <QuestionFeedback :question-id="current.id" :user-answer="currentAnswer.user" />
            </div>
          </div>
        </div>

        <div class="card sheet-card">
          <div class="row-between">
            <div class="card-title" style="font-size: 12.5px">答题卡</div>
            <span class="small muted">{{ answeredCount }}/{{ session.questionIds.length }}</span>
          </div>
          <div class="sheet-grid">
            <div
              v-for="(id, i) in session.questionIds" :key="id" class="sheet-cell"
              :class="{
                ok: session.answers[id]?.correct,
                no: session.answers[id] && session.answers[id].correct === false,
                done: session.answers[id]?.pending,
                cur: i === session.index,
              }"
              @click="jump(i)"
            >{{ i + 1 }}</div>
          </div>
          <div class="legend">
            <span><i style="background: var(--green-soft)" />正确</span>
            <span><i style="background: var(--red-soft)" />错误</span>
            <span v-if="isExam"><i style="background: var(--blue-soft)" />已答</span>
            <span><i style="background: var(--surface-hover)" />未做</span>
          </div>
          <div class="divider" />
          <button v-if="isExam" class="btn btn-sm btn-primary btn-block" :disabled="submitting || !answeredCount" @click="submitExam">
            <Icon name="check" :size="13" /> 交卷（{{ answeredCount }}/{{ session.questionIds.length }}）
          </button>
          <button v-else class="btn btn-sm btn-block" @click="finish">结束并查看结果</button>
          <p class="small muted" style="margin-top: 8px; line-height: 1.6">
            {{ isExam ? '交卷后统一判分，未作答题目不计分' : '快捷键：1-9 选项 · Enter 提交/下一题 · 空格 暂停/继续计时' }}
          </p>
        </div>
      </div>
    </template>

    <!-- ================= 结果 ================= -->
    <template v-else-if="phase === 'result' && session && result">
      <div class="card" style="margin-bottom: 14px">
        <div class="result-hero">
          <div class="small muted">{{ isExam ? `${MODE_LABEL.exam}完成` : '本次练习完成' }} · {{ activeExamName }}</div>
          <div
            v-if="isExam && result.scoreFull"
            class="result-score" style="color: var(--blue)"
          >
            {{ result.score }}<span>/{{ result.scoreFull }}</span>
          </div>
          <div v-else class="result-score"
            :style="{ color: result.accuracy >= 80 ? 'var(--green)' : result.accuracy >= 60 ? 'var(--orange)' : 'var(--red)' }">
            {{ Math.round(result.accuracy) }}<span>%</span>
          </div>
          <div class="small muted">{{ isExam ? `得分 · 正确率 ${Math.round(result.accuracy)}%` : '正确率' }}</div>
          <div class="result-meta">
            <div><b>{{ result.answered }}</b><span>已作答</span></div>
            <div><b style="color: var(--green)">{{ result.correct }}</b><span>答对</span></div>
            <div><b style="color: var(--red)">{{ result.answered - result.correct }}</b><span>答错</span></div>
            <div><b>{{ result.total }}</b><span>本次题量</span></div>
            <div><b>{{ Math.floor(result.used / 60) }}′{{ result.used % 60 }}″</b><span>用时</span></div>
          </div>
          <div class="row wrap" style="justify-content: center; margin-top: 20px">
            <button class="btn btn-primary" @click="restart">再练一组</button>
            <button v-if="result.wrongIds.length" class="btn" @click="retryWrong">
              重练本次错题（{{ result.wrongIds.length }}）
            </button>
            <button class="btn" @click="router.push('/wrong')">去错题本</button>
            <button class="btn btn-ghost" @click="router.push('/dashboard')">返回概览</button>
          </div>
        </div>
      </div>

      <!-- 本组错题回顾：没答对的题逐题给正确项与解析 -->
      <div v-if="result.wrongIds.length" class="card card-pad">
        <div class="card-head">
          <div class="card-title"><Icon name="alert" :size="15" /> 本组错题回顾（{{ result.wrongIds.length }}）</div>
          <div class="row" style="gap: 6px; align-items: center">
            <span class="card-sub">{{ reviewLoading ? '解析加载中…' : '含正确答案与解析' }}</span>
            <button class="btn btn-sm" @click="retryWrong"><Icon name="refresh" :size="12" /> 重练这组错题</button>
          </div>
        </div>

        <div v-if="reviewLoading" class="skeleton" style="height: 110px" />

        <div v-for="(q, i) in wrongReview" :key="q.id" class="wrong-item">
          <div class="row wrap" style="gap: 6px; margin-bottom: 5px">
            <span class="tag tag-red">错 {{ i + 1 }}</span>
            <span class="tag" :class="TYPE_TAG[q.type]">{{ TYPE_LABEL[q.type] }}</span>
            <span class="small muted">{{ kpName(q.kp) }} · {{ q.id }}</span>
          </div>
          <div class="review-stem">{{ q.stem }}</div>

          <div v-if="isChoiceType(q)" class="opt-list" style="margin-top: 8px; gap: 4px">
            <div
              v-for="o in q.options" :key="o.key" class="opt-mini"
              :class="{ ok: (q.answer || []).includes(o.key), no: ansPicked(q, o.key) }"
            >
              <b style="width: 16px">{{ o.key }}</b>{{ o.text }}
              <span v-if="(q.answer || []).includes(o.key)" class="small" style="margin-left: auto; color: var(--green)">正确</span>
              <span v-else-if="ansPicked(q, o.key)" class="small" style="margin-left: auto; color: var(--red)">你的选择</span>
            </div>
          </div>

          <div class="review-ans">
            <span class="tag tag-red">你的答案</span>
            {{ fmtPicked(q, session.answers[q.id]?.user) }}
            <span class="tag tag-green" style="margin-left: 8px">正确答案</span>
            {{ q.type === 'judge' ? ((q.answer || [])[0] === 'T' ? '正确' : '错误') : (q.answer_text || (q.answer || []).join(' / ')) }}
          </div>

          <div class="explain-text" style="margin-top: 7px">
            {{ q.explanation || '该题题库中没有解析，可让 AI 现场讲一遍，或到题库页补充解析。' }}
          </div>

          <div class="row wrap" style="margin-top: 8px; gap: 8px">
            <button class="btn btn-sm btn-ghost" @click="goEdit(q.id)">
              <Icon name="gear" :size="12" /> 去题库编辑
            </button>
            <QuestionFeedback :question-id="q.id" :user-answer="session.answers[q.id]?.user || []" />
          </div>
          <AiExplain :question-id="q.id" mode="wrong" :user-answer="session.answers[q.id]?.user || []" label="AI 讲讲这题" />
        </div>

        <div v-if="!reviewLoading && !wrongReview.length" class="small muted">
          错题解析加载失败，可在下方「逐题解析」里查看。
        </div>
      </div>
      <div v-else class="card card-pad empty">
        <div class="empty-title">全部答对</div>
        可以换一组随机题，或用「薄弱攻克」挑战其他知识点。
      </div>

      <!-- 逐题解析：交卷后可回看全部题目（含未作答） -->
      <div class="card card-pad" style="margin-top: 14px">
        <div class="card-head">
          <div class="card-title"><Icon name="book" :size="15" /> 逐题解析（{{ session.questionIds.length }} 题）</div>
          <div class="row" style="gap: 6px">
            <button class="btn btn-sm" @click="expandAll(true)">全部展开</button>
            <button class="btn btn-sm btn-ghost" @click="expandAll(false)">全部收起</button>
          </div>
        </div>
        <div v-if="reviewLoading" class="skeleton" style="height: 120px" />
        <div v-else-if="!review.length" class="small muted">解析加载失败，可稍后在题库页查看该题。</div>
        <div v-for="(q, i) in review" :key="q.id" class="review-item">
          <div class="review-head" @click="toggleReview(q.id)">
            <span class="tag" :class="TYPE_TAG[q.type]">{{ TYPE_LABEL[q.type] }}</span>
            <span class="small muted">第 {{ i + 1 }} 题 · {{ q.id }}</span>
            <span class="tag" :class="ansClass(q)">{{ ansLabel(q) }}</span>
            <span class="review-stem-line">{{ q.stem }}</span>
            <Icon :name="reviewOpen[q.id] ? 'chevronDown' : 'arrowRight'" :size="12" />
          </div>
          <div v-if="reviewOpen[q.id]" class="review-body">
            <div class="review-stem">{{ q.stem }}</div>
            <div v-if="isChoiceType(q)" class="opt-list" style="margin-top: 8px; gap: 4px">
              <div
                v-for="o in q.options" :key="o.key" class="opt-mini"
                :class="{ ok: (q.answer || []).includes(o.key), no: ansPicked(q, o.key) }"
              >
                <b style="width: 16px">{{ o.key }}</b>{{ o.text }}
              </div>
            </div>
            <div class="review-ans">
              <span class="tag tag-green">正确答案</span>
              {{ q.type === 'judge' ? ((q.answer || [])[0] === 'T' ? '正确' : '错误') : (q.answer_text || (q.answer || []).join(' / ')) }}
            </div>
            <div class="review-ans">
              <span class="tag" :class="ansClass(q)">你的答案</span>
              {{ fmtPicked(q, session.answers[q.id]?.user) }}
            </div>
            <div class="explain-text" style="margin-top: 6px">
              {{ q.explanation || '该题题库中没有解析，可让 AI 现场讲一遍，或到题库页补充解析。' }}
            </div>
            <AiExplain
              :question-id="q.id" mode="explain"
              :label="q.explanation ? 'AI 深入讲解' : 'AI 补一段解析'"
            />
            <div v-if="q.source?.file" class="source-box" style="margin-top: 8px">
              <div class="source-head"><Icon name="file" :size="12" /> {{ q.source.file }}<template v-if="q.source.locator">（{{ q.source.locator }}）</template></div>
              {{ q.source.quote || '—' }}
            </div>
            <div class="row wrap" style="margin-top: 8px; gap: 8px">
              <button class="btn btn-sm btn-ghost" @click="goEdit(q.id)">
                <Icon name="gear" :size="12" /> 去题库编辑
              </button>
              <QuestionFeedback :question-id="q.id" :user-answer="session.answers[q.id]?.user || []" />
            </div>
          </div>
        </div>
      </div>
    </template>
  </div>
</template>
