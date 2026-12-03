<script setup>
import { ref } from 'vue';
import Icon from './Icon.vue';
import { api } from '../api.js';
import { toast } from '../store.js';

const props = defineProps({
  questionId: { type: String, required: true },
  userAnswer: { type: Array, default: () => [] },
});

const KINDS = [
  { value: 'stem', label: '题干有问题' },
  { value: 'option', label: '选项有问题' },
  { value: 'answer', label: '答案不对' },
  { value: 'explain', label: '解析不清楚' },
  { value: 'other', label: '其他' },
];

const open = ref(false);
const kind = ref('explain');
const content = ref('');
const submitting = ref(false);
const done = ref(false);

function toggle() {
  open.value = !open.value;
  if (!open.value) return;
  if (!content.value) {
    content.value = '';
  }
}

async function submit() {
  if (submitting.value) return;
  const text = content.value.trim();
  if (!text) { toast('请描述一下问题，方便我们定位', 'err'); return; }
  submitting.value = true;
  try {
    await api.sendFeedback({
      question_id: props.questionId,
      kind: kind.value,
      content: text,
      user_answer: props.userAnswer || [],
    });
    done.value = true;
    open.value = false;
    content.value = '';
    toast('已提交反馈，会据此修正题目与解析', 'ok');
  } catch (e) {
    toast(e.message, 'err');
  } finally {
    submitting.value = false;
  }
}
</script>

<template>
  <div class="fb">
    <button class="fb-trigger" :class="{ on: open }" @click="toggle">
      <Icon name="alert" :size="12" />
      {{ done ? '已反馈 · 再提一条' : '这题有问题？反馈给系统' }}
      <Icon name="chevronDown" :size="11" class="fb-caret" :class="{ rot: open }" />
    </button>

    <div v-if="open" class="fb-panel">
      <div class="chip-row" style="margin-bottom: 8px">
        <button
          v-for="k in KINDS" :key="k.value" class="chip" :class="{ on: kind === k.value }"
          @click="kind = k.value"
        >{{ k.label }}</button>
      </div>
      <textarea
        v-model="content" class="textarea" rows="3"
        placeholder="例如：B 与 C 选项文字重复；或：解析里的第二层说法与原文不一致，建议核对"
        @keydown.stop
      />
      <div class="fb-actions">
        <span class="small muted">提交后会记录到题目反馈，便于批量修正题库与解析</span>
        <span class="grow" />
        <button class="btn btn-sm" @click="open = false">取消</button>
        <button class="btn btn-sm btn-primary" :disabled="submitting" @click="submit">
          <span v-if="submitting" class="spinner" /><Icon v-else name="send" :size="12" /> 提交反馈
        </button>
      </div>
    </div>
  </div>
</template>
