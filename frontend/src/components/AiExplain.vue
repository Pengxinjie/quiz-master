<script setup>
import { computed, nextTick, onBeforeUnmount, reactive, ref, watch } from 'vue';
import Icon from './Icon.vue';
import MarkdownView from './MarkdownView.vue';
import ModelPicker from './ModelPicker.vue';
import ImageAttach from './ImageAttach.vue';
import { streamAI } from '../api.js';
import { toast, visionReady, visionHint } from '../store.js';
import { imageToDataURL } from '../utils.js';

const props = defineProps({
  questionId: { type: String, required: true },
  mode: { type: String, default: 'explain' },
  userAnswer: { type: Array, default: () => [] },
  label: { type: String, default: '让 AI 讲一讲' },
  initial: { type: String, default: '结合你的作答，让模型讲清错因与记忆点。' },
});

const turns = ref([]);          // { id, role, content, reasoning, model, provider, startedAt, latency, fallback, streaming }
const streaming = ref(false);
const sending = ref(false);
const showThink = ref(false);
const followUp = ref('');
const composing = ref(false);
const images = ref([]);
const pick = reactive({ profileId: '', provider: '', model: '', label: '', think: false });

const inputEl = ref(null);
const logEl = ref(null);
let seq = 0;
let controller = null;

const hasResult = computed(() => turns.value.some((t) => t.role === 'assistant'));
const canSend = computed(() => (!!followUp.value.trim() || images.value.length > 0)
  && !streaming.value && !sending.value);
const canAttach = computed(() => visionReady.value);

function fmtTime(ms) {
  if (!ms) return '';
  const d = new Date(ms);
  const p = (n) => String(n).padStart(2, '0');
  return `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
}

function fmtLatency(ms) {
  if (ms === null || ms === undefined) return '';
  return ms >= 1000 ? `${(ms / 1000).toFixed(1)} s` : `${ms} ms`;
}

function modelOf(t) {
  if (t.fallback) return '题库内置解析';
  return t.model || '模型';
}

function override() {
  return {
    profile_id: pick.profileId || undefined,
    provider: pick.profileId ? undefined : (pick.provider || undefined),
    model: pick.profileId ? undefined : (pick.model || undefined),
    think: pick.think,
  };
}

function autosize() {
  const el = inputEl.value;
  if (!el) return;
  el.style.height = 'auto';
  el.style.height = `${Math.min(el.scrollHeight, 132)}px`;
}

let flushTimer = null;

function atBottom() {
  const el = logEl.value;
  if (!el) return true;
  return el.scrollHeight - el.scrollTop - el.clientHeight < 70;
}

function scrollLog() {
  nextTick(() => {
    const el = logEl.value;
    if (el && atBottom()) el.scrollTop = el.scrollHeight;
  });
}

/** 流式渲染节流：每 90ms 才把累积内容刷到界面，避免每个 token 都重排整段 Markdown */
function scheduleFlush(turn) {
  if (flushTimer) return;
  flushTimer = setTimeout(() => {
    flushTimer = null;
    turn.view = turn.content;
    if (atBottom()) scrollLog();
  }, 90);
}

async function ask() {
  if (streaming.value || sending.value) return;
  const attached = [...images.value];
  turns.value = [];
  followUp.value = '';
  images.value = [];
  await runTurn('/api/ai/explain', {
    question_id: props.questionId,
    mode: props.mode,
    user_answer: props.userAnswer,
    images: attached,
    ...override(),
  });
}

/** 在讲解面板任意位置直接粘贴截图都能附图（Ctrl/⌘+V） */
async function onPasteImage(e) {
  if (!visionReady.value || streaming.value) return;
  const files = [...(e.clipboardData?.items || [])]
    .filter((it) => it.type.startsWith('image/'))
    .map((it) => it.getAsFile())
    .filter(Boolean);
  if (!files.length) return;
  e.preventDefault();
  const room = Math.max(0, 4 - images.value.length);
  if (!room) { toast('最多 4 张图片', 'err'); return; }
  for (const file of files.slice(0, room)) {
    try {
      images.value.push(await imageToDataURL(file));
    } catch (err) {
      toast(err.message || '图片处理失败', 'err');
    }
  }
  if (files.length > room) toast('最多 4 张图片', 'err');
}

/** 发送追问：先落一条用户消息，再流式生成回答 */
async function askFollow() {
  const text = followUp.value.trim();
  const attached = [...images.value];
  if ((!text && !attached.length) || streaming.value || sending.value) return;
  sending.value = true;
  try {
    const content = text || '请结合这张图片讲解。';
    const history = turns.value
      .filter((t) => t.content && !t.streaming)
      .map((t) => ({
        role: t.role === 'assistant' ? 'assistant' : 'user',
        content: t.content,
        images: t.images || [],
      }));
    turns.value.push({
      id: ++seq, role: 'user', content, images: attached, startedAt: Date.now(),
    });
    followUp.value = '';
    images.value = [];
    nextTick(autosize);
    scrollLog();
    await runTurn('/api/ai/chat', {
      messages: [...history, { role: 'user', content, images: attached }],
      question_id: props.questionId,
      ...override(),
    });
  } finally {
    sending.value = false;
    nextTick(() => inputEl.value?.focus());
  }
}

async function runTurn(path, body) {
  const turn = {
    id: ++seq, role: 'assistant', content: '', view: '', reasoning: '',
    model: pick.model || '', provider: pick.provider || '',
    startedAt: Date.now(), latency: null, fallback: false, streaming: true,
  };
  turns.value.push(turn);
  streaming.value = true;
  controller = new AbortController();
  const startedAt = Date.now();
  try {
    await streamAI(path, body, {
      signal: controller.signal,
      onStart: (p) => {
        turn.model = p.model || turn.model;
        turn.provider = p.provider || turn.provider;
        turn.think = p.think === true;
      },
      onReasoning: (piece) => { turn.reasoning += piece; },
      onContent: (piece) => {
        turn.content += piece;
        scheduleFlush(turn);
      },
      onFallback: (text, hint) => {
        turn.fallback = true;
        if (!turn.content) turn.content = text;
        if (hint) toast(hint, 'err');
      },
      onNotice: (msg) => toast(msg),
      onAbort: () => {
        if (!turn.content) turn.content = '（已停止生成）';
        else turn.content += '\n\n（已停止生成）';
      },
      onError: (msg) => {
        turn.fallback = true;
        if (!turn.content) turn.content = `调用失败：${msg}`;
        toast(`AI 不可用：${msg}`, 'err');
      },
      onDone: (p) => {
        turn.latency = p?.latency_ms ?? Date.now() - startedAt;
        if (p?.model) turn.model = p.model;
        if (p?.provider) turn.provider = p.provider;
        if (p?.fallback && !turn.content) turn.fallback = true;
      },
    });
  } finally {
    turn.streaming = false;
    turn.view = turn.content;
    streaming.value = false;
    controller = null;
    if (flushTimer) { clearTimeout(flushTimer); flushTimer = null; }
    scrollLog();
  }
  if (!turn.content) {
    turn.fallback = true;
    turn.content = '没有获取到内容，请重试或检查模型配置。';
  }
}

function stop() {
  controller?.abort();
}

/** 重新编辑已发送的追问：回滚到该条之前并回填输入框 */
function editTurn(turn) {
  if (streaming.value) return;
  const idx = turns.value.findIndex((t) => t.id === turn.id);
  if (idx < 0) return;
  turns.value = turns.value.slice(0, idx);
  followUp.value = turn.content;
  nextTick(() => {
    autosize();
    inputEl.value?.focus();
    const el = inputEl.value;
    if (el) el.setSelectionRange(el.value.length, el.value.length);
  });
  toast('已回填到输入框，可修改后重新发送');
}

async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    toast('已复制', 'ok');
  } catch (e) {
    toast('复制失败，请手动选择文本', 'err');
  }
}

/** 回车发送：中文输入法选词、Shift 换行、流式中都不发 */
function onKeydown(e) {
  // 组合输入（拼音选词）阶段一律不发送
  if (composing.value || e.isComposing || e.keyCode === 229) return;
  if (e.key === 'Enter' && !e.shiftKey) {
    e.preventDefault();
    e.stopPropagation();
    if (canSend.value) askFollow();
    return;
  }
  // 其余按键不要冒泡到全局快捷键（空格暂停、Enter 交卷等）
  e.stopPropagation();
}

function onInput(e) {
  followUp.value = e.target.value;
  autosize();
}

watch(() => props.questionId, () => {
  if (streaming.value) controller?.abort();
  turns.value = [];
  followUp.value = '';
  images.value = [];
  streaming.value = false;
  nextTick(autosize);
});

onBeforeUnmount(() => {
  if (streaming.value) controller?.abort();
});
</script>

<template>
  <div class="ai-box" @paste="onPasteImage">
    <div class="ai-head">
      <Icon name="spark" :size="13" /> AI 讲解
      <ModelPicker
        :model-value="pick" placement="down" class="ai-picker"
        @update:model-value="Object.assign(pick, $event)"
      />
      <button class="btn btn-sm btn-ghost" style="margin-left: auto" :disabled="streaming" @click="ask">
        <span v-if="streaming" class="spinner" />
        <Icon v-else name="wand" :size="13" />
        {{ streaming ? '生成中' : hasResult ? '重新讲解' : label }}
      </button>
    </div>

    <div v-if="!hasResult" class="ai-body">{{ initial }}</div>
    <p v-if="!hasResult && visionReady" class="small muted" style="margin-top: 6px">
      也可以直接粘贴题目截图（⌘/Ctrl+V）一起讲解。
    </p>

    <div v-else ref="logEl" class="ai-log">
      <div v-for="t in turns" :key="t.id" class="ai-turn" :class="t.role">
        <div v-if="t.reasoning" class="think-box">
          <button class="think-toggle" @click="showThink = !showThink">
            <Icon :name="showThink ? 'chevronDown' : 'arrowRight'" :size="12" />
            思考过程（{{ t.reasoning.length }} 字）
          </button>
          <pre v-if="showThink" class="think-body">{{ t.reasoning }}</pre>
        </div>
        <div v-if="t.role === 'user'" class="ai-user-bubble">
          <div v-if="t.images?.length" class="ai-user-imgs">
            <img v-for="(src, i) in t.images" :key="i" :src="src" alt="附图" />
          </div>
          <MarkdownView class="ai-body md" :text="t.content" />
        </div>
        <template v-else>
          <div v-if="t.streaming" class="ai-body md stream-plain">{{ t.view || t.content }}</div>
          <MarkdownView v-else-if="t.content" class="ai-body md" :text="t.content" />
          <div class="ai-turn-meta">
            <span class="tag" :class="t.fallback ? 'tag-orange' : 'tag-purple'">{{ modelOf(t) }}</span>
            <span v-if="t.think" class="tag tag-purple">思考</span>
            <span class="meta-item">{{ fmtTime(t.startedAt) }}</span>
            <span v-if="t.latency !== null" class="meta-item">耗时 {{ fmtLatency(t.latency) }}</span>
            <button v-if="!t.streaming && t.content" class="meta-btn" @click="copyText(t.content)">复制</button>
          </div>
        </template>
        <div v-if="t.role === 'user'" class="ai-turn-meta" style="justify-content: flex-end">
          <span class="meta-item">{{ fmtTime(t.startedAt) }}</span>
          <button v-if="!streaming" class="meta-btn" @click="editTurn(t)">重新编辑</button>
          <button class="meta-btn" @click="copyText(t.content)">复制</button>
        </div>
      </div>
    </div>

    <div v-if="hasResult || images.length" class="ai-attach">
      <ImageAttach
        v-model="images" :max="4" compact :disabled="!canAttach"
        :hint="canAttach ? '可直接粘贴截图（⌘/Ctrl+V），或点按钮选图' : (visionHint || '当前模型不支持图片')"
      />
    </div>

    <div v-if="hasResult" class="ai-ask">
      <textarea
        ref="inputEl" class="textarea ai-ask-input" rows="1"
        :value="followUp" :disabled="streaming"
        placeholder="继续追问，例如：为什么 D 是错的？（Enter 发送，Shift+Enter 换行）"
        @input="onInput"
        @keydown="onKeydown"
        @compositionstart="composing = true"
        @compositionend="composing = false"
      />
      <button v-if="streaming" class="btn btn-sm" @click="stop">
        <Icon name="x" :size="12" /> 停止
      </button>
      <button class="btn btn-sm btn-ai" :disabled="!canSend" @click="askFollow">
        <Icon name="send" :size="12" /> 追问
      </button>
    </div>
  </div>
</template>
