<script setup>
import { computed, reactive, ref } from 'vue';
import Icon from './Icon.vue';
import MarkdownView from './MarkdownView.vue';
import ModelPicker from './ModelPicker.vue';
import { streamAI } from '../api.js';
import { toast } from '../store.js';

const props = defineProps({
  questionId: { type: String, required: true },
  mode: { type: String, default: 'explain' },
  userAnswer: { type: Array, default: () => [] },
  label: { type: String, default: '让 AI 讲一讲' },
  initial: { type: String, default: '结合你的作答，让模型讲清错因与记忆点。' },
});

const turns = ref([]);          // { id, role, content, reasoning, model, provider, startedAt, latency, fallback, streaming }
const streaming = ref(false);
const showThink = ref(false);
const followUp = ref('');
const pick = reactive({ profileId: '', provider: '', model: '', label: '', think: false });

let seq = 0;

const hasResult = computed(() => turns.value.some((t) => t.role === 'assistant'));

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

async function ask() {
  if (streaming.value) return;
  turns.value = [];
  await runTurn('/api/ai/explain', {
    question_id: props.questionId,
    mode: props.mode,
    user_answer: props.userAnswer,
    ...override(),
  }, null);
}

async function askFollow() {
  const text = followUp.value.trim();
  if (!text || streaming.value) return;
  followUp.value = '';
  const history = turns.value
    .filter((t) => t.content && !t.streaming)
    .map((t) => ({ role: t.role === 'assistant' ? 'assistant' : 'user', content: t.content }));
  turns.value.push({ id: ++seq, role: 'user', content: text, model: '', startedAt: Date.now() });
  await runTurn('/api/ai/chat', {
    messages: [...history, { role: 'user', content: text }],
    question_id: props.questionId,
    ...override(),
  }, text);
}

async function runTurn(path, body, userText) {
  const turn = {
    id: ++seq, role: 'assistant', content: '', reasoning: '',
    model: pick.model || '', provider: pick.provider || '',
    startedAt: Date.now(), latency: null, fallback: false, streaming: true,
  };
  turns.value.push(turn);
  streaming.value = true;
  const startedAt = Date.now();
  await streamAI(path, body, {
    onStart: (p) => {
      turn.model = p.model || turn.model;
      turn.provider = p.provider || turn.provider;
      turn.think = p.think === true;
    },
    onReasoning: (piece) => { turn.reasoning += piece; },
    onContent: (piece) => { turn.content += piece; },
    onFallback: (text, hint) => {
      turn.fallback = true;
      if (!turn.content) turn.content = text;
      if (hint) toast(hint, 'err');
    },
    onNotice: (msg) => toast(msg),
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
      turn.streaming = false;
    },
  });
  turn.streaming = false;
  if (!turn.content) {
    turn.fallback = true;
    turn.content = '没有获取到内容，请重试或检查模型配置。';
  }
  streaming.value = false;
  if (userText) followUp.value = '';
}
</script>

<template>
  <div class="ai-box">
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

    <div v-else class="ai-log">
      <div v-for="t in turns" :key="t.id" class="ai-turn" :class="t.role">
        <div v-if="t.reasoning" class="think-box">
          <button class="think-toggle" @click="showThink = !showThink">
            <Icon :name="showThink ? 'chevronDown' : 'arrowRight'" :size="12" />
            思考过程（{{ t.reasoning.length }} 字）
          </button>
          <pre v-if="showThink" class="think-body">{{ t.reasoning }}</pre>
        </div>
        <MarkdownView v-if="t.content" class="ai-body md" :text="t.content" :streaming="t.streaming" />
        <div v-if="t.role === 'assistant'" class="ai-turn-meta">
          <span class="tag" :class="t.fallback ? 'tag-orange' : 'tag-purple'">{{ modelOf(t) }}</span>
          <span v-if="t.think" class="tag tag-purple">思考</span>
          <span class="meta-item">{{ fmtTime(t.startedAt) }}</span>
          <span v-if="t.latency !== null" class="meta-item">耗时 {{ fmtLatency(t.latency) }}</span>
        </div>
      </div>
    </div>

    <div v-if="hasResult" class="ai-ask">
      <input
        v-model="followUp" class="input" placeholder="继续追问，例如：为什么 D 是错的？"
        :disabled="streaming" @keydown.enter.stop.prevent="askFollow" @keydown.stop
      />
      <button class="btn btn-sm btn-ai" :disabled="streaming || !followUp.trim()" @click="askFollow">
        <Icon name="send" :size="12" /> 追问
      </button>
    </div>
  </div>
</template>
