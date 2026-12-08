<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue';
import Icon from '../components/Icon.vue';
import MarkdownView from '../components/MarkdownView.vue';
import ModelPicker from '../components/ModelPicker.vue';
import ImageAttach from '../components/ImageAttach.vue';
import { streamAI } from '../api.js';
import {
  store, kpList, aiReady, toast, loadCatalog, defaultPick, visionReady, visionHint,
} from '../store.js';
import { imageToDataURL } from '../utils.js';

const GREETING = '你好，我是你的备考辅导老师。\n\n'
  + '可以直接告诉我 **想考哪个知识点**，或者 **发一道题让我解析**；也可以点下面的快捷指令。\n\n'
  + '我会严格按题库答案讲解「为什么对」「其他选项错在哪」，语言简洁，不编造细节。';

const messages = ref([]);
const input = ref('');
const streaming = ref(false);
const elapsed = ref(0);
const selectedKp = ref('');
const images = ref([]);
const scroller = ref(null);
const textareaEl = ref(null);
const stick = ref(true);
let timer = null;
let controller = null;
let seq = 0;

/* ------------------------------------------------------------ 模型选择 */
const sel = reactive({ profileId: '', provider: 'local', model: '', label: '', think: false });
// 只有用户在当前页面手动切过模型，才停止跟随服务端默认模型
const pickedByUser = ref(false);

const currentLabel = computed(() => sel.label || sel.model || '未选择模型');
const providerLabel = computed(() => (sel.provider === 'api' ? 'API 通道' : '本地模型'));

function applyDefaultPick() {
  const pick = defaultPick();
  if (!pick.model) return;
  Object.assign(sel, pick);
}

function onPickModel(value) {
  pickedByUser.value = true;
  Object.assign(sel, value);
}

// 服务端默认模型变化（例如在「模型与密钥」里切换）时自动跟随
watch(() => store.catalog?.current, (cur) => {
  if (cur && !pickedByUser.value) applyDefaultPick();
});

/* ------------------------------------------------------------ 消息渲染 */
function scrollToBottom(force = false) {
  if (!force && !stick.value) return;
  nextTick(() => {
    const el = scroller.value;
    if (el) el.scrollTop = el.scrollHeight;
  });
}

function onScroll() {
  const el = scroller.value;
  if (!el) return;
  stick.value = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
}

// 流式渲染节流：每 90ms 刷一次界面，流式中先用纯文本渲染，结束后再交给 Markdown
let viewTimer = null;
function scheduleView(reply) {
  if (viewTimer) return;
  viewTimer = setTimeout(() => {
    viewTimer = null;
    reply.view = reply.content;
    scrollToBottom();
  }, 90);
}

function greet() {
  messages.value = [{
    id: ++seq,
    role: 'assistant',
    content: GREETING,
    startedAt: Date.now(),
    model: sel.model,
    provider: sel.provider,
  }];
}

function fmtTime(ms) {
  if (!ms) return '';
  const d = new Date(ms);
  const p = (n) => String(n).padStart(2, '0');
  return `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
}

function fmtLatency(ms) {
  if (!ms && ms !== 0) return '';
  if (ms < 1000) return `${ms} ms`;
  return `${(ms / 1000).toFixed(1)} s`;
}

function modelNameOf(m) {
  if (m.error && m.fallback) return '调用失败';
  if (m.fallback) return '题库内置解析';
  return m.model || '未知模型';
}

function hasUserBefore(m) {
  const idx = messages.value.findIndex((x) => x.id === m.id);
  for (let i = idx - 1; i >= 0; i -= 1) {
    if (messages.value[i].role === 'user') return true;
  }
  return false;
}

const quickActions = [
  { key: 'plan', label: '安排今天复习计划', icon: 'target' },
  { key: 'explain', label: '讲解这个知识点', icon: 'bulb' },
  { key: 'generate', label: '仿写 3 道同风格题', icon: 'wand' },
  { key: 'weak', label: '我总在哪些点丢分？', icon: 'chart' },
];

/* ------------------------------------------------------------ 流式请求 */
function stop() {
  if (controller) {
    try { controller.abort(); } catch (e) { /* 已结束 */ }
  }
}

function finish() {
  streaming.value = false;
  if (timer) { clearInterval(timer); timer = null; }
  controller = null;
}

async function runStream(path, body, userText, userImages = []) {
  if (streaming.value) return;
  if (userText) {
    messages.value.push({
      id: ++seq, role: 'user', content: userText,
      images: [...userImages], startedAt: Date.now(),
    });
  }
  // 未显式给出上下文时，用当前会话历史（已含刚落下的这条用户消息）
  const messages_ = body.messages
    || messages.value
      .filter((m) => m.content && !m.streaming && !m.error)
      .slice(-8)
      .map((m) => ({ role: m.role, content: m.content, images: m.images || [] }));

  const reply = reactive({
    id: ++seq,
    role: 'assistant',
    content: '',
    view: '',
    reasoning: '',
    thinkingOpen: false,
    model: sel.model,
    provider: sel.provider,
    think: sel.think,
    startedAt: Date.now(),
    latency: null,
    fallback: false,
    error: '',
    streaming: true,
  });
  messages.value.push(reply);
  stick.value = true;
  scrollToBottom(true);

  streaming.value = true;
  elapsed.value = 0;
  timer = setInterval(() => { elapsed.value = Date.now() - reply.startedAt; }, 200);
  controller = new AbortController();

  await streamAI(path, {
    ...body,
    messages: messages_,
    profile_id: sel.profileId || undefined,
    provider: sel.profileId ? undefined : sel.provider,
    model: sel.profileId ? undefined : sel.model,
    think: sel.think,
  }, {
    signal: controller.signal,
    onStart: (p) => {
      reply.model = p.model || reply.model;
      reply.provider = p.provider || reply.provider;
      reply.think = p.think === true;
    },
    onReasoning: (piece) => {
      reply.reasoning += piece;
      if (reply.thinkingOpen) scrollToBottom();
    },
    onContent: (piece) => {
      reply.content += piece;
      scheduleView(reply);
    },
    onFallback: (text, hint) => {
      reply.fallback = true;
      if (!reply.content) reply.content = text;
      if (hint) toast(hint, 'err');
    },
    onNotice: (text) => toast(text),
    onError: (msg, detail) => {
      reply.error = msg;
      if (!reply.content) reply.fallback = true;
      if (!reply.content) reply.content = `调用失败：${msg}${detail ? `\n\n> ${detail}` : ''}`;
      toast(`AI 不可用：${msg}`, 'err');
    },
    onAbort: () => {
      reply.content += reply.content ? '\n\n*（已停止生成）*' : '*（已停止生成）*';
      toast('已停止生成');
    },
    onDone: (p) => {
      reply.latency = p.latency_ms ?? Date.now() - reply.startedAt;
      if (p.model) reply.model = p.model;
      if (p.provider) reply.provider = p.provider;
      if (p.think !== undefined) reply.think = p.think === true;
      if (p.fallback !== undefined && !reply.content) reply.fallback = p.fallback;
      reply.streaming = false;
    },
  });

  reply.streaming = false;
  if (!reply.content) {
    reply.fallback = true;
    reply.content = '没有获取到内容，请重试或检查模型配置。';
  }
  reply.view = reply.content;
  if (viewTimer) { clearTimeout(viewTimer); viewTimer = null; }
  finish();
  scrollToBottom();
}

async function send() {
  const text = input.value.trim();
  const attached = [...images.value];
  if ((!text && !attached.length) || streaming.value) return;
  const content = text || '请看这张图片。';
  input.value = '';
  images.value = [];
  autoGrow();
  await runStream('/api/ai/chat', { scope: selectedKp.value || undefined }, content, attached);
}

async function quick(action) {
  if (streaming.value) return;
  const kp = selectedKp.value || kps.value[0]?.id || '';
  const kpLabel = kps.value.find((k) => k.id === kp)?.name || '全部知识点';
  if (action === 'plan') {
    await runStream('/api/ai/recommend', { limit: 10 }, '帮我安排今天的复习计划');
  } else if (action === 'explain') {
    await runStream('/api/ai/chat', {
      messages: [{ role: 'user', content: `请用 5 条以内、每条一句话的形式，帮我梳理「${kpLabel}」的核心考点和易混点。` }],
      scope: kp,
    }, `梳理「${kpLabel}」的核心考点`);
  } else if (action === 'generate') {
    if (!kp) { toast('请先选择知识点', 'err'); return; }
    await runStream(`/api/ai/generate?kp=${encodeURIComponent(kp)}&count=3`, {}, `仿写 3 道「${kpLabel}」同风格题`);
  } else if (action === 'weak') {
    const weak = (store.knowledge?.weak || []).filter((k) => k.attempts > 0).slice(0, 3);
    const text = weak.length
      ? `我在这些知识点上正确率偏低：${weak.map((w) => `${w.name}（${w.accuracy}%）`).join('、')}，请分析可能的原因并给出针对性建议。`
      : '我还没有作答记录，请告诉我第一次练习应该怎么开始。';
    await runStream('/api/ai/chat', { messages: [{ role: 'user', content: text }] }, text);
  }
}

async function regenerate(msg) {
  if (streaming.value) return;
  const idx = messages.value.findIndex((m) => m.id === msg.id);
  if (idx < 1) return;
  // 截断到这条回答之前（此时末尾即原始提问），重发同一问题
  messages.value = messages.value.slice(0, idx);
  await runStream('/api/ai/chat', { scope: selectedKp.value || undefined }, '');
}

function editMessage(msg) {
  if (streaming.value) return;
  const idx = messages.value.findIndex((m) => m.id === msg.id);
  if (idx < 0) return;
  // 回滚到这条提问之前，把它（含图片）放回输入框，改完可直接重新发送
  messages.value = messages.value.slice(0, idx);
  input.value = msg.content;
  images.value = [...(msg.images || [])];
  nextTick(() => {
    autoGrow();
    textareaEl.value?.focus();
    const el = textareaEl.value;
    if (el) el.setSelectionRange(el.value.length, el.value.length);
  });
  toast('已回填到输入框，可修改后重新发送');
}

async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    toast('已复制到剪贴板', 'ok');
  } catch (e) {
    toast('复制失败，请手动选择文本', 'err');
  }
}

function newChat() {
  if (streaming.value) stop();
  greet();
  input.value = '';
}

/* ------------------------------------------------------------ 输入框 */
function autoGrow() {
  const el = textareaEl.value;
  if (!el) return;
  el.style.height = 'auto';
  el.style.height = `${Math.min(el.scrollHeight, 168)}px`;
}

const composing = ref(false);

/** 直接粘贴截图进输入框 */
async function onPasteImage(e) {
  if (!visionReady.value || streaming.value) return;
  const files = [...(e.clipboardData?.items || [])]
    .filter((it) => it.type.startsWith('image/'))
    .map((it) => it.getAsFile())
    .filter(Boolean);
  if (!files.length) return;
  e.preventDefault();
  const room = Math.max(0, 4 - images.value.length);
  for (const file of files.slice(0, room)) {
    try {
      images.value.push(await imageToDataURL(file));
    } catch (err) {
      toast(err.message || '图片处理失败', 'err');
    }
  }
}

function openImage(src) {
  window.open(src, '_blank');
}

function onKeydown(e) {
  // 中文输入法选词时的回车不能直接发送
  if (composing.value || e.isComposing || e.keyCode === 229) return;
  if (e.key === 'Enter' && !e.shiftKey) {
    e.preventDefault();
    send();
  }
}

const kps = computed(() => kpList.value);

async function refreshModels() {
  try {
    await loadCatalog(true);
    toast('模型清单已刷新', 'ok');
  } catch (e) {
    toast(`模型列表获取失败：${e.message}`, 'err');
  }
}

onMounted(async () => {
  try {
    await loadCatalog(true);
  } catch (e) {
    toast(`模型列表获取失败：${e.message}`, 'err');
  }
  applyDefaultPick();
  greet();
  autoGrow();
  scrollToBottom(true);
});

onBeforeUnmount(() => {
  if (timer) clearInterval(timer);
  if (controller) { try { controller.abort(); } catch (e) { /* 忽略 */ } }
});
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h1 class="page-title">智能助手</h1>
        <p class="page-desc">
          当前模型：<b>{{ currentLabel }}</b>
          <span class="tag tag-line" style="margin-left: 6px">{{ providerLabel }}</span>
          <span v-if="sel.think" class="tag tag-purple" style="margin-left: 6px">深度思考</span>
          <span v-else class="tag tag-line" style="margin-left: 6px">快速模式</span>
        </p>
      </div>
      <div class="head-actions">
        <button class="btn btn-sm" @click="refreshModels">
          <Icon name="refresh" :size="13" /> 刷新模型
        </button>
        <button class="btn btn-sm" @click="newChat">
          <Icon name="plus" :size="13" /> 新对话
        </button>
      </div>
    </div>

    <div class="chat-shell">
      <div ref="scroller" class="chat-scroll" @scroll.passive="onScroll">
        <div
          v-for="m in messages" :key="m.id"
          class="msg" :class="m.role === 'user' ? 'me' : 'ai'"
        >
          <div class="avatar" :class="m.role === 'user' ? 'me' : 'ai'">{{ m.role === 'user' ? '我' : 'AI' }}</div>
          <div class="msg-main">
            <div class="bubble">
              <div v-if="m.reasoning" class="think-box">
                <button class="think-toggle" @click="m.thinkingOpen = !m.thinkingOpen">
                  <Icon :name="m.thinkingOpen ? 'chevronDown' : 'arrowRight'" :size="12" />
                  思考过程（{{ m.reasoning.length }} 字）
                </button>
                <pre v-if="m.thinkingOpen" class="think-body">{{ m.reasoning }}</pre>
              </div>

              <div v-if="m.role === 'user' && m.images?.length" class="msg-imgs">
                <img v-for="(src, i) in m.images" :key="i" :src="src" alt="附图" @click="openImage(src)" />
              </div>
              <div v-if="m.role === 'assistant' && m.streaming" class="md stream-plain">
                {{ m.view || m.content }}<span v-if="!m.content" class="stream-caret">▍</span>
              </div>
              <MarkdownView
                v-else-if="m.role === 'assistant'"
                :text="m.content"
              />
              <template v-else>{{ m.content }}</template>

              <div v-if="m.streaming && !m.content" class="typing">
                <span /><span /><span />
              </div>
            </div>

            <div class="msg-meta">
              <template v-if="m.role === 'assistant'">
                <span
                  class="tag"
                  :class="m.error && m.fallback ? 'tag-red' : (m.fallback ? 'tag-orange' : 'tag-purple')"
                >
                  <Icon name="spark" :size="10" /> {{ modelNameOf(m) }}
                </span>
                <span v-if="m.think && !m.fallback" class="tag tag-line">思考</span>
                <span class="meta-item"><Icon name="clock" :size="10" /> {{ fmtTime(m.startedAt) }}</span>
                <span v-if="m.streaming" class="meta-item">生成中 {{ fmtLatency(elapsed) }}</span>
                <span v-else-if="m.latency !== null && m.latency !== undefined" class="meta-item">耗时 {{ fmtLatency(m.latency) }}</span>
                <button v-if="m.content && !m.streaming" class="meta-btn" @click="copyText(m.content)">复制</button>
                <button
                  v-if="!m.streaming && messages[messages.length - 1] === m && hasUserBefore(m)"
                  class="meta-btn" @click="regenerate(m)"
                >重新生成</button>
              </template>
              <template v-else>
                <span class="meta-item">{{ fmtTime(m.startedAt) }}</span>
                <button v-if="!streaming && m.content" class="meta-btn" @click="editMessage(m)">重新编辑发送</button>
                <button class="meta-btn" @click="copyText(m.content)">复制</button>
              </template>
            </div>
          </div>
        </div>

        <div v-if="!aiReady" class="card card-pad" style="margin-top: 6px">
          <div class="row" style="gap: 8px">
            <Icon name="info" :size="15" style="color: var(--orange)" />
            <span class="small">模型未连接。可在「模型与密钥」里启用本地部署或 API 通道。</span>
            <router-link to="/models" class="btn btn-sm btn-primary" style="margin-left: auto">去配置</router-link>
          </div>
        </div>
      </div>

      <div class="quick-chips row wrap" style="gap: 6px; margin: 10px 0">
        <button v-for="q in quickActions" :key="q.key" class="chip" :disabled="streaming" @click="quick(q.key)">
          <Icon :name="q.icon" :size="13" /> {{ q.label }}
        </button>
      </div>

      <!-- 输入区 -->
      <div class="composer">
        <textarea
          ref="textareaEl" v-model="input" class="composer-input" rows="1"
          placeholder="问点什么，例如：判断推理题的答题技巧有哪些？（Enter 发送，Shift+Enter 换行）"
          @input="autoGrow" @keydown="onKeydown"
          @compositionstart="composing = true" @compositionend="composing = false"
          @paste="onPasteImage"
        />

        <div v-if="images.length || visionReady" class="composer-attach">
          <ImageAttach
            v-model="images" :max="4" compact :disabled="!visionReady"
            :hint="visionReady ? (images.length ? '将随本条消息发送' : '可传题目截图、试卷照片') : (visionHint || '当前模型不支持图片')"
          />
        </div>

        <div class="composer-bar">
          <ModelPicker :model-value="sel" @update:model-value="onPickModel" />

          <select v-model="selectedKp" class="select composer-kp" title="限定回答范围">
            <option value="">全部知识点</option>
            <option v-for="k in kps" :key="k.id" :value="k.id">{{ k.name }}</option>
          </select>

          <span class="grow" />
          <span v-if="input.length" class="small muted composer-count">{{ input.length }}</span>
          <button v-if="streaming" class="btn btn-sm" @click="stop">
            <Icon name="x" :size="13" /> 停止
          </button>
          <button v-else class="btn btn-primary btn-sm" :disabled="!input.trim() && !images.length" @click="send">
            <Icon name="send" :size="13" /> 发送
          </button>
        </div>
      </div>

      <p class="small muted" style="margin-top: 8px">
        Enter 发送 · Shift+Enter 换行。回答基于题库与培训资料生成，每条回答都会标注所用模型与生成时间，重要结论请以原文依据为准。
      </p>
    </div>
  </div>
</template>
