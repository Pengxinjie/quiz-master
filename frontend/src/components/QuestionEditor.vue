<script setup>
import { computed, reactive, ref } from 'vue';
import Icon from './Icon.vue';
import { api } from '../api.js';
import { kpList, toast } from '../store.js';
import { TYPE_LABEL, DIFF_LABEL } from '../utils.js';

const props = defineProps({
  question: { type: Object, required: true },
});
const emit = defineEmits(['close', 'saved', 'deleted']);

const saving = ref(false);
const deleting = ref(false);
const q = props.question;

const form = reactive({
  type: q.type || 'single',
  stem: q.stem || '',
  options: (q.options || []).map((o) => ({ key: o.key, text: o.text })),
  explanation: q.explanation || '',
  kp: q.kp || '',
  difficulty: q.difficulty || 'easy',
  score: q.score || 2,
  tags: (q.tags || []).join(','),
});

const choiceAnswer = ref([...(q.answer || [])]);
const judgeAnswer = ref((q.answer || [])[0] === 'F' ? 'F' : 'T');
const blankAnswer = ref((q.type === 'blank' ? q.answer || [] : []).join('\n'));
const shortAnswer = ref(q.type === 'short' ? (q.answer || []).join('，') : '');

const isChoice = computed(() => form.type === 'single' || form.type === 'multiple');

function normalizeOptions() {
  form.options.forEach((o, i) => { o.key = String.fromCharCode(65 + i); });
}

function addOption() {
  if (form.options.length >= 8) return;
  form.options.push({ key: String.fromCharCode(65 + form.options.length), text: '' });
}

function removeOption(index) {
  form.options.splice(index, 1);
  normalizeOptions();
  choiceAnswer.value = choiceAnswer.value.filter((k) => form.options.some((o) => o.key === k));
}

function pickAnswer(key) {
  if (form.type === 'single') {
    choiceAnswer.value = [key];
    return;
  }
  const idx = choiceAnswer.value.indexOf(key);
  if (idx >= 0) choiceAnswer.value.splice(idx, 1);
  else choiceAnswer.value.push(key);
}

function changeType() {
  choiceAnswer.value = [];
  if (isChoice.value && !form.options.length) {
    form.options = [{ key: 'A', text: '' }, { key: 'B', text: '' }];
  }
}

function buildAnswer() {
  if (isChoice.value) return choiceAnswer.value;
  if (form.type === 'judge') return [judgeAnswer.value];
  if (form.type === 'blank') return blankAnswer.value.split('\n').map((s) => s.trim()).filter(Boolean);
  return shortAnswer.value.split(/[,，、]/).map((s) => s.trim()).filter(Boolean);
}

async function save() {
  if (!form.stem.trim()) { toast('题干不能为空', 'err'); return; }
  saving.value = true;
  try {
    await api.editQuestion(q.id, {
      type: form.type,
      stem: form.stem.trim(),
      options: isChoice.value ? form.options.filter((o) => o.text.trim()) : [],
      answer: buildAnswer(),
      explanation: form.explanation.trim(),
      kp: form.kp,
      difficulty: form.difficulty,
      score: Number(form.score) || 2,
      tags: form.tags.split(/[,，]/).map((s) => s.trim()).filter(Boolean),
    });
    toast('已保存。该题已锁定，题库同步不会再覆盖', 'ok');
    emit('saved');
  } catch (e) {
    toast(e.message, 'err');
  } finally {
    saving.value = false;
  }
}

async function remove() {
  if (!window.confirm(`删除题目 ${q.id}？该题的作答、收藏、笔记与反馈会一并清除`)) return;
  deleting.value = true;
  try {
    await api.deleteQuestion(q.id);
    toast('题目已删除', 'ok');
    emit('deleted');
  } catch (e) {
    toast(e.message, 'err');
  } finally {
    deleting.value = false;
  }
}
</script>

<template>
  <div class="modal-mask" @click.self="emit('close')">
    <div class="modal-card">
      <div class="modal-head">
        <div class="card-title"><Icon name="gear" :size="15" /> 编辑题目 · {{ q.id }}</div>
        <button class="btn btn-sm btn-ghost" @click="emit('close')"><Icon name="x" :size="13" /></button>
      </div>

      <div class="modal-body">
        <div class="form-grid two-col">
          <div class="field">
            <label class="field-label">题型</label>
            <select v-model="form.type" class="select" @change="changeType">
              <option v-for="(label, key) in TYPE_LABEL" :key="key" :value="key">{{ label }}</option>
            </select>
          </div>
          <div class="field">
            <label class="field-label">知识点</label>
            <select v-model="form.kp" class="select">
              <option value="">按题干自动归类</option>
              <option v-for="k in kpList" :key="k.id" :value="k.id">{{ k.name }}</option>
            </select>
          </div>
        </div>

        <div class="field" style="margin-top: 10px">
          <label class="field-label">题干</label>
          <textarea v-model="form.stem" class="textarea" rows="3" @keydown.stop />
        </div>

        <div v-if="isChoice" class="field" style="margin-top: 10px">
          <label class="field-label">选项（点击左侧字母设为正确答案）</label>
          <div class="opt-edit-list">
            <div v-for="(o, i) in form.options" :key="i" class="opt-edit">
              <button
                class="opt-key-btn" :class="{ on: choiceAnswer.includes(o.key) }"
                :title="form.type === 'multiple' ? '多选可点多个' : '单选只能点一个'"
                @click="pickAnswer(o.key)"
              >{{ o.key }}</button>
              <input v-model="o.text" class="input" :placeholder="`选项 ${o.key}`" @keydown.stop />
              <button class="btn btn-sm btn-ghost" title="删除该选项" @click="removeOption(i)">
                <Icon name="x" :size="12" />
              </button>
            </div>
            <button class="btn btn-sm" :disabled="form.options.length >= 8" @click="addOption">
              <Icon name="plus" :size="12" /> 增加选项
            </button>
          </div>
        </div>

        <div v-else-if="form.type === 'judge'" class="field" style="margin-top: 10px">
          <label class="field-label">正确答案</label>
          <select v-model="judgeAnswer" class="select">
            <option value="T">正确</option>
            <option value="F">错误</option>
          </select>
        </div>

        <div v-else-if="form.type === 'blank'" class="field" style="margin-top: 10px">
          <label class="field-label">答案（每行一个空）</label>
          <textarea v-model="blankAnswer" class="textarea" rows="3" placeholder="第一空答案&#10;第二空答案" @keydown.stop />
        </div>

        <div v-else class="field" style="margin-top: 10px">
          <label class="field-label">关键词（逗号分隔，命中 60% 判对）</label>
          <input v-model="shortAnswer" class="input" placeholder="算力，网络，调度" @keydown.stop />
        </div>

        <div class="field" style="margin-top: 10px">
          <label class="field-label">解析</label>
          <textarea v-model="form.explanation" class="textarea" rows="4" @keydown.stop />
        </div>

        <div class="form-grid three-col" style="margin-top: 10px">
          <div class="field">
            <label class="field-label">难度</label>
            <select v-model="form.difficulty" class="select">
              <option v-for="(label, key) in DIFF_LABEL" :key="key" :value="key">{{ label }}</option>
            </select>
          </div>
          <div class="field">
            <label class="field-label">分值</label>
            <input v-model.number="form.score" class="input" type="number" min="1" max="10" @keydown.stop />
          </div>
          <div class="field">
            <label class="field-label">标签</label>
            <input v-model="form.tags" class="input" placeholder="用逗号分隔" @keydown.stop />
          </div>
        </div>
      </div>

      <div class="modal-foot">
        <button class="btn btn-sm" style="color: var(--red)" :disabled="deleting" @click="remove">
          <span v-if="deleting" class="spinner" /> 删除题目
        </button>
        <span class="grow" />
        <button class="btn btn-sm btn-ghost" @click="emit('close')">取消</button>
        <button class="btn btn-sm btn-primary" :disabled="saving" @click="save">
          <span v-if="saving" class="spinner" /> 保存修改
        </button>
      </div>
    </div>
  </div>
</template>
