<script setup>
import { computed, onMounted, reactive, ref, watch } from 'vue';
import Icon from '../components/Icon.vue';
import { api } from '../api.js';
import {
  store, loadMeta, loadProfiles, refreshStats, checkHealth, toast, toggleTheme,
  activeExam, activeExamName, switchExam,
} from '../store.js';

const form = reactive({
  provider: 'local',
  temperature: '0.3',
  max_tokens: '900',
  timeout: '180',
});
const loading = ref(true);
const saving = ref(false);
const testing = ref(false);
const testResult = ref(null);
const importing = ref(false);
const dragging = ref(false);
const importResult = ref(null);
const imports = ref([]);
const fileInput = ref(null);

const profiles = ref([]);
const activeId = ref('');
const feedback = ref([]);
const fbCounts = ref({});
const fbLoading = ref(false);
const fbStatus = ref('open');

const currentProfile = computed(() => profiles.value.find((p) => p.id === activeId.value) || null);
const aiOff = computed(() => form.provider === 'off');

const exams = ref([]);
const newExam = reactive({ name: '', description: '' });
const creating = ref(false);
const importExam = ref('');

async function load() {
  loading.value = true;
  try {
    const cfg = await api.aiConfig();
    Object.keys(form).forEach((k) => {
      if (cfg[k] !== undefined && cfg[k] !== null) form[k] = String(cfg[k]);
    });
    imports.value = (await api.imports()).items;
    const data = await loadProfiles(true);
    profiles.value = data.items;
    activeId.value = data.active_id;
  } catch (e) {
    toast(e.message, 'err');
  } finally {
    loading.value = false;
  }
}

async function loadFeedback() {
  fbLoading.value = true;
  try {
    const data = await api.feedback(fbStatus.value);
    feedback.value = data.items;
    fbCounts.value = data.counts || {};
  } catch (e) {
    toast(e.message, 'err');
  } finally {
    fbLoading.value = false;
  }
}

async function save() {
  saving.value = true;
  try {
    await api.saveAiConfig({ ...form });
    await checkHealth();
    toast('已保存设置', 'ok');
  } catch (e) {
    toast(e.message, 'err');
  } finally {
    saving.value = false;
  }
}

function toggleAi() {
  form.provider = aiOff.value ? (currentProfile.value?.provider || 'local') : 'off';
}

async function test() {
  testing.value = true;
  testResult.value = null;
  try {
    const res = activeId.value ? await api.testProfile(activeId.value) : await api.testAi({});
    testResult.value = res;
    toast(res.ok ? '模型服务可用' : '模型服务不可用', res.ok ? 'ok' : 'err');
    await checkHealth();
  } catch (e) {
    testResult.value = { ok: false, message: e.message };
    toast(e.message, 'err');
  } finally {
    testing.value = false;
  }
}

async function loadExams() {
  try {
    const res = await api.exams();
    exams.value = res.items;
    if (!importExam.value) importExam.value = res.active || activeExam.value;
  } catch (e) {
    toast(e.message, 'err');
  }
}

async function createExam() {
  if (!newExam.name.trim()) { toast('请填写考试名称', 'err'); return; }
  creating.value = true;
  try {
    const created = await api.createExam({ name: newExam.name.trim(), description: newExam.description.trim() });
    newExam.name = '';
    newExam.description = '';
    await loadExams();
    importExam.value = created.id;
    toast('考试已创建，可导入题库', 'ok');
  } catch (e) {
    toast(e.message, 'err');
  } finally {
    creating.value = false;
  }
}

async function useExam(item) {
  try {
    await switchExam(item.id);
    await loadExams();
    toast(`当前考试：${item.name}`, 'ok');
  } catch (e) {
    toast(e.message, 'err');
  }
}

async function renameExam(item) {
  const name = window.prompt('修改考试名称', item.name);
  if (!name || !name.trim() || name.trim() === item.name) return;
  try {
    await api.updateExam(item.id, { name: name.trim() });
    await Promise.all([loadExams(), loadMeta(true)]);
    toast('已更新考试名称', 'ok');
  } catch (e) {
    toast(e.message, 'err');
  }
}

async function removeExam(item) {
  if (!window.confirm(`删除考试「${item.name}」及其 ${item.question_count} 道题目与作答记录？`)) return;
  try {
    await api.deleteExam(item.id);
    await Promise.all([loadExams(), loadMeta(true), refreshStats()]);
    toast('考试已删除', 'ok');
  } catch (e) {
    toast(e.message, 'err');
  }
}

async function onFile(file) {
  if (!file) return;
  const ok = /\.(xlsx|xls|csv)$/i.test(file.name);
  if (!ok) { toast('请选择 xlsx / xls / csv 文件', 'err'); return; }
  if (!importExam.value) { toast('请先选择导入到哪场考试', 'err'); return; }
  importing.value = true;
  importResult.value = null;
  try {
    const res = await api.importBank(file, importExam.value);
    importResult.value = res;
    toast(`导入完成：新增 ${res.inserted} 题`, 'ok');
    await Promise.all([loadMeta(true), refreshStats()]);
    imports.value = (await api.imports()).items;
  } catch (e) {
    toast(e.message, 'err');
  } finally {
    importing.value = false;
  }
}

function onDrop(e) {
  dragging.value = false;
  onFile(e.dataTransfer?.files?.[0]);
}

async function resolveFeedback(item) {
  try {
    await api.updateFeedback(item.id, item.status === 'open' ? 'resolved' : 'open');
    await loadFeedback();
  } catch (e) {
    toast(e.message, 'err');
  }
}

async function removeFeedback(item) {
  if (!window.confirm('删除这条反馈记录？')) return;
  try {
    await api.deleteFeedback(item.id);
    await loadFeedback();
    toast('已删除', 'ok');
  } catch (e) {
    toast(e.message, 'err');
  }
}

async function switchFbStatus(status) {
  fbStatus.value = status;
  await loadFeedback();
}

onMounted(async () => {
  await Promise.all([load(), loadFeedback(), loadExams()]);
});

watch(activeExam, (val) => {
  if (val && !importExam.value) importExam.value = val;
});
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h1 class="page-title">设置</h1>
        <p class="page-desc">默认模型与开关、生成参数、题库导入与题目反馈</p>
      </div>
      <div class="head-actions">
        <button class="btn" @click="toggleTheme">
          <Icon :name="store.theme === 'dark' ? 'sun' : 'moon'" :size="14" />
          {{ store.theme === 'dark' ? '切换浅色' : '切换深色' }}
        </button>
        <button class="btn btn-primary" :disabled="saving" @click="save">
          <span v-if="saving" class="spinner" /> 保存设置
        </button>
      </div>
    </div>

    <div class="settings-grid">
      <div class="grid">
        <div class="card card-pad">
          <div class="card-head">
            <div class="card-title"><Icon name="layers" :size="15" /> 默认模型</div>
            <router-link to="/models" class="btn btn-sm">模型与密钥</router-link>
          </div>

          <div class="default-model">
            <div class="dm-main">
              <div class="dm-name">{{ currentProfile?.name || '尚未配置模型' }}</div>
              <div class="small muted">
                <template v-if="currentProfile">
                  {{ currentProfile.provider === 'local' ? '本地部署' : 'API 通道' }} ·
                  <span class="mono">{{ currentProfile.model }}</span>
                  <template v-if="currentProfile.has_key"> · 已配置密钥</template>
                </template>
                <template v-else>去「模型与密钥」新增一条配置</template>
              </div>
            </div>
            <div class="switch" role="switch" :aria-checked="!aiOff" @click="toggleAi">
              <input type="checkbox" :checked="!aiOff" readonly />
              <span class="switch-track" />
              <span class="switch-label">{{ aiOff ? 'AI 已关闭' : 'AI 已启用' }}</span>
            </div>
          </div>

          <p class="field-hint" style="margin-top: 10px">
            关闭后，题目解析只用题库内置文案；开关与模型选择都不影响练习与统计。
          </p>

          <div class="divider" />
          <div class="row wrap">
            <button class="btn" :disabled="testing" @click="test">
              <span v-if="testing" class="spinner" /><Icon v-else name="refresh" :size="14" /> 测试连接
            </button>
            <span class="small muted">{{ store.health?.ai?.message || '' }}</span>
          </div>
          <div v-if="testResult" class="test-result" :class="testResult.ok ? 'ok' : 'bad'">
            <div><b>{{ testResult.ok ? '可用' : '不可用' }}</b> · {{ testResult.message }}</div>
            <div v-if="testResult.latency_ms">探测耗时 {{ testResult.latency_ms }} ms</div>
          </div>
        </div>

        <div class="card card-pad">
          <div class="card-head"><div class="card-title"><Icon name="gear" :size="15" /> 生成参数</div></div>
          <div class="form-grid">
            <div class="field">
              <label class="field-label">温度（temperature） · {{ form.temperature }}</label>
              <input
                v-model="form.temperature" type="range" min="0" max="1" step="0.1"
                style="width: 100%; accent-color: var(--blue)"
              />
              <span class="field-hint">越低越稳定，解析类任务建议 0.2–0.4</span>
            </div>
            <div class="field">
              <label class="field-label">最大输出长度（tokens）</label>
              <input v-model="form.max_tokens" class="input" type="number" min="200" max="8192" step="100" />
              <span class="field-hint">
                本地模型另有独立上限（正文 ≤1200，思考 ≤1024 token），避免单次回答跑太久；
                正文为空会自动切快速模式流式补答
              </span>
            </div>
            <div class="field">
              <label class="field-label">超时（秒）</label>
              <input v-model="form.timeout" class="input" type="number" min="10" max="600" step="10" />
            </div>
          </div>
        </div>

        <div class="card card-pad">
          <div class="card-head">
            <div class="card-title"><Icon name="alert" :size="15" /> 题目反馈</div>
            <div class="segmented">
              <button :class="{ on: fbStatus === 'open' }" @click="switchFbStatus('open')">
                待处理 {{ fbCounts.open || 0 }}
              </button>
              <button :class="{ on: fbStatus === 'resolved' }" @click="switchFbStatus('resolved')">
                已处理 {{ fbCounts.resolved || 0 }}
              </button>
            </div>
          </div>
          <p class="field-hint" style="margin-bottom: 10px">
            练习页每题解析下方都能提交反馈（题干 / 选项 / 答案 / 解析）。这里汇总，修正后点「标记已处理」。
          </p>
          <div v-if="fbLoading" class="skeleton" style="height: 64px" />
          <div v-else-if="!feedback.length" class="empty" style="padding: 24px 10px">
            <div class="empty-title">暂无反馈</div>
            在练习页答题后，可以对题目或解析提出修改意见。
          </div>
          <div v-for="f in feedback" :key="f.id" class="fb-item">
            <div class="row wrap" style="gap: 6px; margin-bottom: 4px">
              <span class="tag tag-orange">{{ f.kind_label }}</span>
              <span class="tag tag-line mono">{{ f.question_id }}</span>
              <span class="small muted">{{ f.created_at }}</span>
              <span class="grow" />
              <button class="btn btn-sm btn-ghost" @click="resolveFeedback(f)">
                {{ f.status === 'open' ? '标记已处理' : '重新打开' }}
              </button>
              <button class="btn btn-sm btn-ghost" style="color: var(--red)" @click="removeFeedback(f)">删除</button>
            </div>
            <div class="small" style="color: var(--text-2)">{{ f.content }}</div>
            <div v-if="f.stem" class="small muted" style="margin-top: 3px">题目：{{ f.stem }}</div>
            <div v-if="f.user_answer" class="small muted">当时的作答：{{ f.user_answer }}</div>
          </div>
        </div>
      </div>

      <div class="grid">
        <div class="card card-pad">
          <div class="card-head">
            <div class="card-title"><Icon name="layers" :size="15" /> 考试管理</div>
            <span class="small muted">当前：{{ activeExamName }}</span>
          </div>
          <div class="exam-list">
            <div v-for="e in exams" :key="e.id" class="exam-item" :class="{ on: e.id === activeExam }">
              <div class="exam-main">
                <div class="exam-name">
                  {{ e.name }}
                  <span v-if="e.id === activeExam" class="tag tag-blue">当前</span>
                </div>
                <div class="small muted">
                  {{ e.question_count }} 题 · {{ e.kp_count }} 个知识点 · 已答 {{ e.answered_count }} 题
                </div>
              </div>
              <div class="row" style="gap: 4px">
                <button class="btn btn-sm" :disabled="e.id === activeExam" @click="useExam(e)">切换</button>
                <button class="btn btn-sm" @click="renameExam(e)">改名</button>
                <button class="btn btn-sm btn-ghost" style="color: var(--red)" @click="removeExam(e)">删除</button>
              </div>
            </div>
            <div v-if="!exams.length" class="small muted">还没有考试，先在下方新建一场</div>
          </div>
          <div class="divider" />
          <div class="form-grid two-col">
            <div class="field">
              <label class="field-label">新建考试</label>
              <input v-model="newExam.name" class="input" placeholder="例如：算力业务部考试" @keydown.stop />
            </div>
            <div class="field">
              <label class="field-label">说明（可选）</label>
              <input v-model="newExam.description" class="input" placeholder="题库来源、适用岗位等" @keydown.stop />
            </div>
          </div>
          <div class="row" style="margin-top: 10px">
            <span class="grow" />
            <button class="btn btn-sm btn-primary" :disabled="creating" @click="createExam">
              <span v-if="creating" class="spinner" /> 新建考试
            </button>
          </div>
        </div>

        <div class="card card-pad">
          <div class="card-head"><div class="card-title"><Icon name="upload" :size="15" /> 导入题库</div></div>
          <div class="field" style="margin-bottom: 10px">
            <label class="field-label">导入到</label>
            <select v-model="importExam" class="select">
              <option v-for="e in exams" :key="e.id" :value="e.id">{{ e.name }}</option>
            </select>
          </div>
          <div
            class="dropzone" :class="{ over: dragging }"
            @click="fileInput?.click()"
            @dragover.prevent="dragging = true"
            @dragleave.prevent="dragging = false"
            @drop.prevent="onDrop"
          >
            <div v-if="importing" class="row" style="justify-content: center"><span class="spinner" /> 正在解析…</div>
            <template v-else>
              <Icon name="upload" :size="20" style="opacity: .55" />
              <div style="margin-top: 6px">拖入或点击选择 xlsx / csv 文件</div>
            </template>
          </div>
          <input ref="fileInput" type="file" accept=".xlsx,.xls,.csv" style="display: none" @change="onFile($event.target.files[0]); $event.target.value = ''" />
          <p class="small muted" style="margin-top: 8px; line-height: 1.7">
            需包含列：题干、题型（单选/多选/判断/填空/简答）、答案；选项支持「选项A~选项F」独立列或用 | 分隔；
            解析、知识点、难度、标签可选，缺知识点时按题干关键词自动归类。
          </p>
          <div v-if="importResult" class="test-result ok">
            新增 <b>{{ importResult.inserted }}</b> 题，覆盖 {{ importResult.updated }} 题，跳过 {{ importResult.skipped }} 行。
            <div v-if="importResult.errors?.length" class="small" style="margin-top: 4px">
              {{ importResult.errors.join('；') }}
            </div>
          </div>
          <div v-if="imports.length" class="divider" />
          <div v-if="imports.length" class="small muted">
            最近导入：{{ imports[0].created_at }} · 共 {{ imports[0].total }} 行
          </div>
        </div>

        <div class="card card-pad">
          <div class="card-head"><div class="card-title"><Icon name="info" :size="15" /> 数据与追溯</div></div>
          <div class="small" style="line-height: 1.9; color: var(--text-2)">
            <div>题库总量：<b>{{ store.overview?.total_questions || 0 }}</b> 题 · 知识点 {{ store.meta?.knowledge_points?.length || 0 }} 个</div>
            <div>考试资料来源 {{ store.meta?.origins?.docs || 0 }} 题（含 AI 扩写）</div>
            <div>风格参考库 {{ store.meta?.origins?.sample || 0 }} 题（题库/学习资料.xlsx）</div>
            <div v-if="store.meta?.origins?.custom">自定义 {{ store.meta.origins.custom }} 题</div>
            <div v-if="store.meta?.verify_counts?.ai">
              <span class="tag tag-teal" style="margin-right: 4px">AI 扩写</span>
              待人工核对 {{ store.meta.verify_counts.ai }} 题，可在题库页按「AI 扩写·待核对」标签筛选
            </div>
          </div>
          <div class="divider" />
          <div class="small muted" style="line-height: 1.85">
            每道题保存：来源文件、页码/行号、原文引文、核对状态与说明。
            「原文可查」＝答案能被资料原文直接验证；「题库口径」＝沿用原题库答案，资料未直接覆盖；
            「AI 扩写·待核对」＝由模型依据原文生成，已做结构与引文校验，尚待人工复核；
            「已校正」＝按题意改正答案并保留原始答案；「存在瑕疵」＝题干或选项有录入问题，已注明。
          </div>
          <div class="divider" />
          <div class="row-between small">
            <span class="muted">接口文档</span>
            <a :href="'/docs'" target="_blank" rel="noreferrer">打开 /docs</a>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>
