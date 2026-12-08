<script setup>
import { computed, onMounted, reactive, ref } from 'vue';
import { useRouter } from 'vue-router';
import Icon from '../components/Icon.vue';
import ImageAttach from '../components/ImageAttach.vue';
import { api } from '../api.js';
import {
  store, loadMeta, refreshStats, toast, switchExam, activeExam, visionReady, visionHint,
} from '../store.js';
import { TYPE_LABEL } from '../utils.js';

const router = useRouter();
const items = ref([]);
const loading = ref(true);
const editor = reactive({ open: false, id: '', name: '', exam_at: '', description: '' });
const saving = ref(false);
const gen = reactive({
  open: false, examId: '', examName: '', material: '', images: [],
  count: 5, types: ['single', 'judge'], kp: '',
});
const generating = ref(false);
const genResult = ref(null);
const importing = ref('');

const STATUS = {
  done: { text: '已结束', cls: 'tag-line' },
  today: { text: '今天', cls: 'tag-orange' },
  upcoming: { text: '待考试', cls: 'tag-blue' },
  undated: { text: '未排期', cls: 'tag-line' },
};

const groups = computed(() => {
  const buckets = new Map();
  items.value.forEach((e) => {
    const key = (e.exam_at || e.created_at || '').slice(0, 7) || '未排期';
    if (!buckets.has(key)) buckets.set(key, []);
    buckets.get(key).push(e);
  });
  return [...buckets.entries()].map(([key, list]) => ({ key, list }));
});

const progressOf = (e) => (e.question_count ? Math.round((e.answered_count / e.question_count) * 100) : 0);

async function load() {
  loading.value = true;
  try {
    const res = await api.exams();
    items.value = res.items;
  } catch (e) {
    toast(e.message, 'err');
  } finally {
    loading.value = false;
  }
}

function openCreate() {
  Object.assign(editor, { open: true, id: '', name: '', exam_at: '', description: '' });
}

function openEdit(exam) {
  Object.assign(editor, {
    open: true, id: exam.id, name: exam.name, exam_at: exam.exam_at || '', description: exam.description || '',
  });
}

async function save() {
  if (!editor.name.trim()) { toast('请填写考试名称', 'err'); return; }
  saving.value = true;
  try {
    if (editor.id) {
      await api.updateExam(editor.id, {
        name: editor.name.trim(), description: editor.description.trim(), exam_at: editor.exam_at,
      });
      toast('已保存', 'ok');
    } else {
      await api.createExam({
        name: editor.name.trim(), description: editor.description.trim(), exam_at: editor.exam_at,
      });
      toast('考试已创建，可导入题库或生成题目', 'ok');
    }
    editor.open = false;
    await Promise.all([load(), loadMeta(true)]);
  } catch (e) {
    toast(e.message, 'err');
  } finally {
    saving.value = false;
  }
}

async function useExam(exam) {
  try {
    await switchExam(exam.id);
    await load();
    toast(`当前考试：${exam.name}`, 'ok');
  } catch (e) {
    toast(e.message, 'err');
  }
}

async function remove(exam) {
  if (!window.confirm(`删除「${exam.name}」及其 ${exam.question_count} 道题、全部作答记录？此操作不可恢复`)) return;
  try {
    await api.deleteExam(exam.id);
    await Promise.all([load(), loadMeta(true), refreshStats()]);
    toast('已删除', 'ok');
  } catch (e) {
    toast(e.message, 'err');
  }
}

async function onImport(file, exam) {
  if (!file) return;
  importing.value = exam.id;
  try {
    const res = await api.importBank(file, exam.id);
    toast(`导入完成：新增 ${res.inserted} 题，覆盖 ${res.updated} 题，跳过 ${res.skipped} 行`, 'ok');
    await Promise.all([load(), loadMeta(true)]);
  } catch (e) {
    toast(e.message, 'err');
  } finally {
    importing.value = '';
  }
}

function pickFile(exam) {
  const input = document.createElement('input');
  input.type = 'file';
  input.accept = '.xlsx,.xls,.csv';
  input.onchange = () => onImport(input.files?.[0], exam);
  input.click();
}

function openGen(exam) {
  genResult.value = null;
  Object.assign(gen, {
    open: true, examId: exam.id, examName: exam.name, material: '', images: [],
    count: 5, types: ['single', 'judge'], kp: '',
  });
}

async function readMaterial(file) {
  if (!file) return;
  const ok = /\.(txt|md|markdown|csv|docx|pdf|xlsx|xls)$/i.test(file.name);
  if (!ok) { toast('支持 txt / md / csv / docx / pdf / xlsx', 'err'); return; }
  try {
    const res = await api.extractFile(file);
    gen.material = res.text || '';
    toast(`已从 ${file.name} 提取 ${res.chars} 字材料`, 'ok');
  } catch (e) {
    toast(e.message, 'err');
  }
}

async function runGenerate() {
  if (!gen.material.trim() && !gen.images.length) {
    toast('请粘贴材料文字，或上传材料照片', 'err');
    return;
  }
  generating.value = true;
  genResult.value = null;
  try {
    const res = await api.generateQuestions(gen.examId, {
      material: gen.material, images: gen.images,
      count: gen.count, types: gen.types, kp: gen.kp,
    });
    genResult.value = res;
    toast(`生成 ${res.generated} 题`, res.generated ? 'ok' : 'err');
    await Promise.all([load(), loadMeta(true)]);
  } catch (e) {
    toast(e.message, 'err');
  } finally {
    generating.value = false;
  }
}

onMounted(load);
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h1 class="page-title">考试管理</h1>
        <p class="page-desc">按时间轴管理多场考试：新建考试、导入题库、用材料自动出题，不同考试的题库与记录完全隔离</p>
      </div>
      <div class="head-actions">
        <button class="btn" @click="load"><Icon name="refresh" :size="13" /> 刷新</button>
        <button class="btn btn-primary" @click="openCreate"><Icon name="plus" :size="14" /> 新建考试</button>
      </div>
    </div>

    <!-- 新建 / 编辑 -->
    <div v-if="editor.open" class="card card-pad" style="margin-bottom: 14px">
      <div class="card-head">
        <div class="card-title"><Icon name="layers" :size="15" /> {{ editor.id ? '编辑考试' : '新建考试' }}</div>
        <button class="btn btn-sm btn-ghost" @click="editor.open = false"><Icon name="x" :size="13" /></button>
      </div>
      <div class="form-grid three-col">
        <div class="field">
          <label class="field-label">考试名称</label>
          <input v-model="editor.name" class="input" placeholder="例如：算力业务部考试" @keydown.stop />
        </div>
        <div class="field">
          <label class="field-label">考试日期</label>
          <input v-model="editor.exam_at" class="input" type="date" @keydown.stop />
        </div>
        <div class="field">
          <label class="field-label">说明</label>
          <input v-model="editor.description" class="input" placeholder="题库来源 / 适用岗位" @keydown.stop />
        </div>
      </div>
      <div class="row" style="margin-top: 12px; justify-content: flex-end">
        <button class="btn btn-sm btn-ghost" @click="editor.open = false">取消</button>
        <button class="btn btn-sm btn-primary" :disabled="saving" @click="save">
          <span v-if="saving" class="spinner" /> {{ editor.id ? '保存' : '创建' }}
        </button>
      </div>
    </div>

    <!-- AI 生成题目 -->
    <div v-if="gen.open" class="card card-pad" style="margin-bottom: 14px">
      <div class="card-head">
        <div class="card-title"><Icon name="wand" :size="15" /> 用材料生成题目 · {{ gen.examName }}</div>
        <button class="btn btn-sm btn-ghost" @click="gen.open = false"><Icon name="x" :size="13" /></button>
      </div>
      <textarea
        v-model="gen.material" class="textarea" rows="7"
        placeholder="粘贴考试材料原文（讲义、规范、公告等），模型会依据材料原文出题，不会编造材料之外的内容…"
        @keydown.stop
      />
      <div style="margin-top: 10px">
        <ImageAttach
          v-model="gen.images" :max="4" :disabled="!visionReady"
          :hint="visionReady
            ? '可直接传试卷/讲义照片，模型看图出题'
            : (visionHint || '当前模型不支持图片，请用文字材料')"
        />
      </div>
      <div class="row wrap" style="margin-top: 10px; gap: 10px">
        <label class="btn btn-sm">
          <Icon name="upload" :size="13" /> 上传资料（txt/md/docx/pdf/xlsx）
          <input
            type="file" hidden accept=".txt,.md,.markdown,.csv,.docx,.pdf,.xlsx,.xls"
            @change="readMaterial($event.target.files?.[0])"
          />
        </label>
        <span class="small muted">已载入 {{ gen.material.length }} 字</span>
        <span class="grow" />
        <span class="small muted">题量</span>
        <select v-model.number="gen.count" class="select" style="width: 78px">
          <option v-for="n in [3, 5, 8, 10, 15, 20]" :key="n" :value="n">{{ n }}</option>
        </select>
        <span class="small muted">知识点</span>
        <input v-model="gen.kp" class="input" style="width: 150px" placeholder="留空自动归类" @keydown.stop />
      </div>
      <div class="row wrap" style="margin-top: 10px; gap: 6px">
        <button
          v-for="t in ['single', 'multiple', 'judge', 'blank', 'short']" :key="t"
          class="chip" :class="{ on: gen.types.includes(t) }"
          @click="gen.types.includes(t) ? gen.types = gen.types.filter((x) => x !== t) : gen.types.push(t)"
        >{{ TYPE_LABEL[t] }}</button>
        <span class="grow" />
        <button class="btn btn-sm btn-ai" :disabled="generating" @click="runGenerate">
          <span v-if="generating" class="spinner" /><Icon v-else name="spark" :size="13" />
          {{ generating ? '生成中…' : '开始生成' }}
        </button>
      </div>
      <div v-if="genResult" class="test-result" :class="genResult.generated ? 'ok' : ''">
        生成 {{ genResult.generated }} 题 · 跳过 {{ genResult.skipped }} 题
        <template v-if="genResult.model"> · 模型 {{ genResult.model }}</template>
        <div v-for="err in genResult.errors" :key="err" class="small" style="color: var(--orange)">· {{ err }}</div>
      </div>
      <p class="small muted" style="margin-top: 8px; line-height: 1.7">
        资料不必是现成试题：讲义、规范、公告、产品文档都可以，模型会先提炼知识点再出题。
        生成题目标记为「AI 生成·待核对」，入库后可在题库页筛选并逐题复核；模型不可用时会直接报错，不会静默失败。
      </p>
    </div>

    <div v-if="loading" class="card card-pad">
      <div v-for="i in 3" :key="i" class="skeleton" style="height: 60px; margin-bottom: 10px" />
    </div>

    <div v-else-if="!items.length" class="card card-pad empty">
      <div class="empty-title">还没有考试</div>
      点击右上角「新建考试」，填好名称与考试日期，再导入题库或让模型出题。
    </div>

    <div v-else class="timeline">
      <div v-for="group in groups" :key="group.key" class="tl-group">
        <div class="tl-month">{{ group.key === '未排期' ? '未排期' : group.key.replace('-', ' 年 ') + ' 月' }}</div>
        <div v-for="e in group.list" :key="e.id" class="tl-item">
          <div class="tl-dot" :class="{ on: e.id === activeExam }" />
          <div class="card card-pad tl-card" :class="{ on: e.id === activeExam }">
            <div class="row-between" style="align-items: flex-start; gap: 10px">
              <div style="min-width: 0">
                <div class="row wrap" style="gap: 7px">
                  <span class="tl-name">{{ e.name }}</span>
                  <span class="tag" :class="STATUS[e.status].cls">{{ STATUS[e.status].text }}</span>
                  <span v-if="e.id === activeExam" class="tag tag-blue">当前考试</span>
                </div>
                <div class="small muted" style="margin-top: 5px">
                  {{ e.exam_at || '未设置考试日期' }} · {{ e.question_count }} 题 · {{ e.kp_count }} 个知识点
                  <template v-if="e.attempt_count"> · 累计作答 {{ e.attempt_count }} 次</template>
                  <template v-if="e.last_activity"> · 最近 {{ e.last_activity.slice(0, 10) }}</template>
                </div>
                <div v-if="e.description" class="small" style="margin-top: 4px; color: var(--text-2)">{{ e.description }}</div>
              </div>
              <div class="row wrap" style="gap: 5px">
                <button v-if="e.id !== activeExam" class="btn btn-sm btn-primary" @click="useExam(e)">设为当前</button>
                <button class="btn btn-sm" :disabled="importing === e.id" @click="pickFile(e)">
                  <span v-if="importing === e.id" class="spinner" /><Icon v-else name="upload" :size="13" /> 导入
                </button>
                <button class="btn btn-sm" @click="openGen(e)"><Icon name="wand" :size="13" /> 生成题目</button>
                <button class="btn btn-sm" @click="openEdit(e)"><Icon name="gear" :size="13" /> 编辑</button>
                <button class="btn btn-sm btn-ghost" style="color: var(--red)" @click="remove(e)"><Icon name="x" :size="13" /></button>
              </div>
            </div>
            <div class="progress" style="margin-top: 10px" :class="progressOf(e) >= 70 ? 'green' : ''">
              <i :style="{ width: `${progressOf(e)}%` }" />
            </div>
            <div class="row-between small muted" style="margin-top: 5px">
              <span>已练 {{ e.answered_count }} / {{ e.question_count }} 题</span>
              <span>覆盖 {{ progressOf(e) }}%</span>
            </div>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>
