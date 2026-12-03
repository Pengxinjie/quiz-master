<script setup>
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import Icon from '../components/Icon.vue';
import AiExplain from '../components/AiExplain.vue';
import QuestionFeedback from '../components/QuestionFeedback.vue';
import { api } from '../api.js';
import { store, kpList, kpName, refreshStats, toast, savePractice, restorePractice } from '../store.js';
import {
  TYPE_LABEL, TYPE_TAG, DIFF_LABEL, DIFF_TAG, MODE_LABEL, MODE_DESC, VERIFY_LABEL, VERIFY_TAG, pct,
} from '../utils.js';

const route = useRoute();
const router = useRouter();

const MODES = ['sequence', 'random', 'wrong', 'unanswered', 'bookmark', 'weak'];
const AMOUNTS = [10, 20, 30, 50];

const phase = ref('setup');       // setup | quiz | result
const cfg = reactive({
  mode: 'sequence', limit: 20, types: ['single', 'multiple', 'judge'], kp: [], difficulty: [],
});
const customAmount = ref('');
const starting = ref(false);
const submitting = ref(false);
const typeCounts = reactive({ single: 0, multiple: 0, judge: 0 });

// 当前练习会话
const session = ref(null);        // { sessionId, questionIds, index, answers, cache, startedAt }
const current = ref(null);
const pending = ref([]);
const loadingQuestion = ref(false);

const kps = computed(() => kpList.value);
const answeredCount = computed(() => (session.value ? Object.keys(session.value.answers).length : 0));
const correctCount = computed(() => (session.value
  ? Object.values(session.value.answers).filter((a) => a.correct).length : 0));
const currentId = computed(() => session.value?.questionIds?.[session.value.index]);
const currentAnswer = computed(() => (currentId.value ? session.value?.answers?.[currentId.value] : null));
const progressWidth = computed(() => (session.value ? (session.value.index / session.value.questionIds.length) * 100 : 0));

// 当前题作答计时（精确到秒，可暂停）
const now = ref(Date.now());
let ticker = null;

function accMs(id) {
  const s = session.value;
  return (s && id && s.acc?.[id]) || 0;
}

// 该题已开始过、但当前没有正在跑的计时段，即处于暂停状态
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
  if (ans && ans.seconds !== undefined) return ans.seconds;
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
  if (!s || !id || s.answers?.[id] || loadingQuestion.value) return;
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

function fmtDuration(sec) {
  const total = Math.max(0, Math.floor(Number(sec) || 0));
  const m = Math.floor(total / 60);
  const s = total % 60;
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
}

watch(currentAnswer, () => { /* 提交后由 loadQuestion 触发重绘 */ });

function presetFromQuery() {
  const q = route.query;
  if (q.mode && MODES.includes(q.mode)) cfg.mode = q.mode;
  if (q.limit) cfg.limit = Math.max(1, Math.min(200, Number(q.limit)));
  if (q.kp) cfg.kp = String(q.kp).split(',').filter(Boolean);
  if (q.types) cfg.types = String(q.types).split(',').filter((t) => TYPE_LABEL[t]);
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
    session.value = restored;
    phase.value = 'quiz';
    await loadQuestion(restored.index);
  } else if (restored?.finished) {
    savePractice(null);
  }
  loadTypeCounts();
  if (route.query.auto && phase.value === 'setup') await start();
});

onBeforeUnmount(() => {
  document.onkeydown = null;
  if (ticker) { clearInterval(ticker); ticker = null; }
});

async function loadTypeCounts() {
  try {
    const [s, m, j] = await Promise.all([
      api.questions({ page_size: 1, type: 'single' }),
      api.questions({ page_size: 1, type: 'multiple' }),
      api.questions({ page_size: 1, type: 'judge' }),
    ]);
    typeCounts.single = s.total;
    typeCounts.multiple = m.total;
    typeCounts.judge = j.total;
  } catch (e) { /* 统计失败不影响练习 */ }
}

function toggleInArray(arr, value) {
  const idx = arr.indexOf(value);
  if (idx >= 0) arr.splice(idx, 1); else arr.push(value);
}

function toggleType(value) {
  if (value === 'all') {
    cfg.types = ['single', 'multiple', 'judge'];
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
  const n = Math.max(1, Math.min(200, Number(customAmount.value) || 0));
  if (n) cfg.limit = n;
}

async function start() {
  if (starting.value) return;
  starting.value = true;
  try {
    const created = await api.createSession({
      mode: cfg.mode, limit: cfg.limit, types: cfg.types, kp: cfg.kp, difficulty: cfg.difficulty,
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
    // 回到未作答的题即视为继续作答，恢复计时
    if (!session.value.answers[id] && !session.value.started[id]) {
      session.value.started[id] = Date.now();
    }
    current.value = session.value.cache[id];
    const ans = session.value.answers[id];
    if (ans) pending.value = [...ans.user];
  } catch (e) {
    toast(e.message, 'err');
  } finally {
    loadingQuestion.value = false;
  }
}

function pickOption(key) {
  if (currentAnswer.value) return;
  const q = current.value;
  if (q.type === 'multiple') {
    toggleInArray(pending.value, key);
  } else {
    pending.value = [key];
  }
}

async function submit() {
  if (!pending.value.length || submitting.value) return;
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

async function next() {
  const total = session.value.questionIds.length;
  if (session.value.index + 1 >= total) {
    finish();
    return;
  }
  session.value.index += 1;
  savePractice(session.value);
  await loadQuestion(session.value.index);
}

async function jump(index) {
  session.value.index = index;
  savePractice(session.value);
  await loadQuestion(index);
}

function finish() {
  session.value.finished = true;
  savePractice(session.value);
  phase.value = 'result';
  refreshStats().catch(() => {});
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
    const created = await api.createSession({ mode: 'wrong', limit: Math.max(5, wrongIds.length) });
    session.value = {
      sessionId: created.session_id, mode: 'wrong', modeLabel: '错题重练',
      questionIds: created.question_ids, index: 0, answers: {}, cache: {}, started: {}, acc: {},
      startedAt: Date.now(), finished: false,
    };
    savePractice(session.value);
    phase.value = 'quiz';
    await loadQuestion(0);
  } catch (e) {
    toast(e.message, 'err');
  }
}

function exitPractice() {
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
    if (currentAnswer.value) next(); else submit();
    return;
  }
  const n = Number(e.key);
  if (n >= 1 && n <= 9) {
    const opt = current.value.options?.[n - 1];
    if (opt) pickOption(opt.key);
  }
}

onMounted(() => { document.onkeydown = handleKey; });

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
    used: Math.round((Date.now() - (session.value.startedAt || Date.now())) / 1000),
  };
});

function isCorrectOpt(q, key) {
  const ans = session.value?.answers?.[q.id];
  return ans && ans.answer.includes(key);
}
function isWrongPick(q, key) {
  const ans = session.value?.answers?.[q.id];
  return ans && !ans.correct && ans.user.includes(key);
}
</script>

<template>
  <div class="page">
    <!-- ================= 组卷设置 ================= -->
    <template v-if="phase === 'setup'">
      <div class="page-head">
        <div>
          <h1 class="page-title">开始练习</h1>
          <p class="page-desc">按知识点、题型、题量自由组卷；不选知识点即覆盖全部</p>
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
              <button v-for="m in MODES" :key="m" class="chip" :class="{ on: cfg.mode === m }" @click="cfg.mode = m">
                {{ MODE_LABEL[m] }}
              </button>
            </div>
          </div>

          <div class="setup-block">
            <div class="setup-head">
              <span class="setup-label">题量</span>
              <span class="small muted">当前 {{ cfg.limit }} 题</span>
            </div>
            <div class="setup-hint">支持 1 ~ 200 题，题库共 {{ store.overview?.total_questions || 0 }} 题</div>
            <div class="chip-row">
              <button v-for="n in AMOUNTS" :key="n" class="chip" :class="{ on: cfg.limit === n && !customAmount }" @click="setAmount(n)">
                {{ n }} 题
              </button>
              <input
                v-model="customAmount" class="input amount-input" type="number" min="1" max="200"
                placeholder="自定义" @input="applyCustomAmount" @keydown.stop
              />
            </div>
          </div>

          <div class="setup-block">
            <div class="setup-head"><span class="setup-label">题型</span><span class="small muted">可多选</span></div>
            <div class="chip-row">
              <button class="chip" :class="{ on: cfg.types.length === 3 }" @click="toggleType('all')">全部题型</button>
              <button
                v-for="t in ['single', 'multiple', 'judge']" :key="t" class="chip"
                :class="{ on: cfg.types.includes(t) && cfg.types.length < 3 }" @click="toggleType(t)"
              >
                {{ TYPE_LABEL[t] }}<span class="chip-count">{{ typeCounts[t] }}</span>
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
            <div class="row-between small" style="padding: 4px 0"><span class="muted">模式</span><b>{{ MODE_LABEL[cfg.mode] }}</b></div>
            <div class="row-between small" style="padding: 4px 0"><span class="muted">题量</span><b>{{ cfg.limit }} 题</b></div>
            <div class="row-between small" style="padding: 4px 0">
              <span class="muted">题型</span>
              <b style="text-align: right">{{ cfg.types.length === 3 ? '全部' : cfg.types.map((t) => TYPE_LABEL[t]).join('、') }}</b>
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
              开始练习
            </button>
            <p class="small muted" style="margin-top: 9px; line-height: 1.6">
              练习中可用 1-9 选答案、Enter 提交；每题提交后展示解析与原文依据。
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
              还没有作答记录。建议先从「顺序练习 · 20 题」热身，系统会自动记录错题。
            </div>
          </div>
        </div>
      </div>
    </template>

    <!-- ================= 答题 ================= -->
    <template v-else-if="phase === 'quiz' && session">
      <div class="quiz-bar">
        <span class="tag tag-blue">{{ MODE_LABEL[session.mode] }}</span>
        <span class="small muted">第 {{ session.index + 1 }} / {{ session.questionIds.length }} 题</span>
        <div class="progress"><i :style="{ width: `${progressWidth}%` }" /></div>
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
                class="q-timer" :class="{ done: !!currentAnswer, paused }"
                :title="currentAnswer ? '本题作答用时' : (paused ? '计时已暂停' : '本题作答计时中')"
              >
                <Icon name="clock" :size="11" /> {{ fmtDuration(currentSeconds) }}
              </span>
              <button
                v-if="!currentAnswer" class="btn btn-sm btn-ghost q-pause"
                :title="paused ? '继续计时（空格）' : '暂停计时（空格）'" @click.stop="togglePause"
              >
                <Icon :name="paused ? 'play' : 'pause'" :size="11" /> {{ paused ? '继续' : '暂停' }}
              </button>
            </div>

            <div class="q-stem">{{ current.stem }}</div>
            <p v-if="current.type === 'multiple'" class="small muted" style="margin-top: 7px">
              多选题：选出全部正确项后提交（少选、多选均判错）
            </p>

            <div v-if="current.type === 'judge'" class="judge-grid">
              <button
                v-for="o in [{ key: 'T', text: '正确' }, { key: 'F', text: '错误' }]" :key="o.key"
                class="judge-btn"
                :class="{
                  sel: !currentAnswer && pending.includes(o.key),
                  correct: currentAnswer && isCorrectOpt(current, o.key),
                  wrong: currentAnswer && isWrongPick(current, o.key),
                  locked: !!currentAnswer,
                }"
                @click="pickOption(o.key)"
              >
                <Icon :name="o.key === 'T' ? 'check' : 'x'" :size="17" /> {{ o.text }}
              </button>
            </div>

            <div v-else class="opt-list">
              <div
                v-for="o in current.options" :key="o.key"
                class="opt"
                :class="{
                  sel: !currentAnswer && pending.includes(o.key),
                  correct: currentAnswer && isCorrectOpt(current, o.key),
                  wrong: currentAnswer && isWrongPick(current, o.key),
                  dim: currentAnswer && !isCorrectOpt(current, o.key) && !isWrongPick(current, o.key),
                  locked: !!currentAnswer,
                }"
                @click="pickOption(o.key)"
              >
                <span class="opt-key">{{ o.key }}</span>
                <span class="opt-text">{{ o.text }}</span>
                <span
                  v-if="currentAnswer && isCorrectOpt(current, o.key)" class="opt-mark" style="color: var(--green)"
                >正确答案</span>
                <span
                  v-else-if="currentAnswer && isWrongPick(current, o.key)" class="opt-mark" style="color: var(--red)"
                >你的选择</span>
              </div>
            </div>

            <div class="q-actions">
              <span class="spacer" />
              <button
                v-if="!currentAnswer" class="btn btn-primary" :disabled="!pending.length || submitting" @click="submit"
              >
                <span v-if="submitting" class="spinner" /> 提交答案
              </button>
              <button v-else class="btn btn-primary" @click="next">
                {{ session.index + 1 >= session.questionIds.length ? '查看结果' : '下一题' }}
                <Icon name="arrowRight" :size="14" />
              </button>
            </div>

            <div v-if="currentAnswer" class="answer-panel">
              <div class="banner" :class="currentAnswer.correct ? 'ok' : 'no'">
                <Icon :name="currentAnswer.correct ? 'check' : 'x'" :size="16" />
                {{ currentAnswer.correct ? `回答正确 · +${current.score} 分` : `回答错误 · 正确答案：${currentAnswer.answer_text}` }}
              </div>
              <div class="seg-title"><Icon name="book" :size="12" /> 解析</div>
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
                no: session.answers[id] && !session.answers[id].correct,
                cur: i === session.index,
              }"
              @click="jump(i)"
            >{{ i + 1 }}</div>
          </div>
          <div class="legend">
            <span><i style="background: var(--green-soft)" />正确</span>
            <span><i style="background: var(--red-soft)" />错误</span>
            <span><i style="background: var(--surface-hover)" />未做</span>
          </div>
          <div class="divider" />
          <button class="btn btn-sm btn-block" @click="finish">结束并查看结果</button>
          <p class="small muted" style="margin-top: 8px; line-height: 1.6">快捷键：1-9 选项 · Enter 提交/下一题 · 空格 暂停/继续计时</p>
        </div>
      </div>
    </template>

    <!-- ================= 结果 ================= -->
    <template v-else-if="phase === 'result' && session && result">
      <div class="card" style="margin-bottom: 14px">
        <div class="result-hero">
          <div class="small muted">本次练习完成</div>
          <div
            class="result-score"
            :style="{ color: result.accuracy >= 80 ? 'var(--green)' : result.accuracy >= 60 ? 'var(--orange)' : 'var(--red)' }"
          >
            {{ Math.round(result.accuracy) }}<span>%</span>
          </div>
          <div class="small muted">正确率</div>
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

      <div v-if="result.wrongIds.length" class="card card-pad">
        <div class="card-head">
          <div class="card-title"><Icon name="alert" :size="15" /> 本次错题（{{ result.wrongIds.length }}）</div>
        </div>
        <div v-for="id in result.wrongIds" :key="id" style="padding: 10px 0; border-top: 1px dashed var(--line)">
          <div class="row wrap" style="gap: 6px; margin-bottom: 4px">
            <span class="tag" :class="TYPE_TAG[session.cache[id].type]">{{ TYPE_LABEL[session.cache[id].type] }}</span>
            <span class="small muted">{{ kpName(session.cache[id].kp) }}</span>
          </div>
          <div style="font-size: 13.5px">{{ session.cache[id].stem }}</div>
          <div class="small" style="margin-top: 4px">
            <span style="color: var(--red)">你的答案：{{ session.answers[id].user.join('') }}</span>
            <span class="muted">　正确：{{ session.answers[id].answer_text }}</span>
          </div>
        </div>
      </div>
      <div v-else class="card card-pad empty">
        <div class="empty-title">全部答对</div>
        可以换一组随机题，或用「薄弱攻克」挑战其他知识点。
      </div>
    </template>
  </div>
</template>
