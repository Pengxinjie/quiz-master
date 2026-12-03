<script setup>
import { computed, onMounted, reactive, ref } from 'vue';
import Icon from '../components/Icon.vue';
import { api } from '../api.js';
import { store, loadProfiles, loadCatalog, checkHealth, toast } from '../store.js';

const items = ref([]);
const activeId = ref('');
const loading = ref(true);
const saving = ref(false);
const testingId = ref('');
const testResults = reactive({});

const editing = ref('');     // '' | 'new' | profileId
const form = reactive({
  name: '', provider: 'api', base_url: 'https://api.deepseek.com/v1',
  model: 'deepseek-chat', api_key: '', think: false, note: '',
});

const current = computed(() => items.value.find((p) => p.id === activeId.value) || null);
// 与后端 _THINK_BROKEN 保持一致：这些模型的 thinking 只会空转
const thinkBroken = computed(() => /qwen3\.5-4b/i.test(form.model || ''));

const PRESETS = {
  api: { base_url: 'https://api.deepseek.com/v1', model: 'deepseek-chat', hint: '填写到 /v1 为止，系统会自动拼接请求路径' },
  local: { base_url: 'http://127.0.0.1:11434', model: 'qwen3.5-4b', hint: '按实际部署填写服务地址，通常无需 API Key' },
};

async function load(force = true) {
  loading.value = true;
  try {
    const data = await loadProfiles(force);
    items.value = data.items;
    activeId.value = data.active_id;
  } catch (e) {
    toast(e.message, 'err');
  } finally {
    loading.value = false;
  }
}

function startCreate() {
  editing.value = 'new';
  Object.assign(form, {
    name: '', provider: 'api', base_url: PRESETS.api.base_url, model: '', api_key: '', think: false, note: '',
  });
}

function startEdit(p) {
  editing.value = p.id;
  Object.assign(form, {
    name: p.name, provider: p.provider, base_url: p.base_url, model: p.model,
    api_key: p.has_key ? '••••••••' : '', think: p.think, note: p.note,
  });
}

function switchProvider(provider) {
  const changed = form.provider !== provider;
  form.provider = provider;
  if (changed && (!form.base_url || Object.values(PRESETS).some((x) => x.base_url === form.base_url))) {
    form.base_url = PRESETS[provider].base_url;
  }
}

function cancel() {
  editing.value = '';
}

async function save() {
  if (!form.model.trim()) { toast('请填写模型名称', 'err'); return; }
  saving.value = true;
  try {
    const payload = {
      name: form.name.trim(), provider: form.provider, base_url: form.base_url.trim(),
      model: form.model.trim(), api_key: form.api_key,
      think: thinkBroken.value ? false : form.think, note: form.note.trim(),
    };
    if (editing.value === 'new') await api.createProfile(payload);
    else await api.updateProfile(editing.value, payload);
    editing.value = '';
    await load(true);
    await loadCatalog(true);
    await checkHealth();
    toast('已保存模型配置', 'ok');
  } catch (e) {
    toast(e.message, 'err');
  } finally {
    saving.value = false;
  }
}

async function activate(p) {
  try {
    await api.activateProfile(p.id);
    activeId.value = p.id;
    await Promise.all([load(true), loadCatalog(true), checkHealth()]);
    toast(`默认模型已切换为 ${p.name}`, 'ok');
  } catch (e) {
    toast(e.message, 'err');
  }
}

async function remove(p) {
  if (!window.confirm(`删除模型「${p.name}」？保存在其中的 API Key 也会一并移除。`)) return;
  try {
    await api.deleteProfile(p.id);
    await Promise.all([load(true), loadCatalog(true), checkHealth()]);
    toast('已删除', 'ok');
  } catch (e) {
    toast(e.message, 'err');
  }
}

async function test(p) {
  testingId.value = p.id;
  testResults[p.id] = null;
  try {
    const res = await api.testProfile(p.id);
    testResults[p.id] = res;
    toast(res.ok ? '连接可用' : '连接失败', res.ok ? 'ok' : 'err');
  } catch (e) {
    testResults[p.id] = { ok: false, message: e.message };
    toast(e.message, 'err');
  } finally {
    testingId.value = '';
  }
}

onMounted(() => load(true));
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h1 class="page-title">模型与密钥</h1>
        <p class="page-desc">每个模型一条配置：接口地址、模型名与 API Key 各自独立，下拉框里只会出现这里启用的模型</p>
      </div>
      <div class="head-actions">
        <button class="btn btn-primary" @click="startCreate"><Icon name="plus" :size="14" /> 新增模型</button>
      </div>
    </div>

    <div class="card card-pad" style="margin-bottom: 14px">
      <div class="row wrap" style="gap: 10px">
        <span class="tag tag-blue"><Icon name="check" :size="11" /> 当前默认</span>
        <b v-if="current">{{ current.name }}</b>
        <span v-else class="muted">尚未选择默认模型</span>
        <span v-if="current" class="small muted">
          {{ current.provider === 'local' ? '本地部署' : 'API 通道' }} · {{ current.model }}
          <template v-if="current.has_key"> · 已配置密钥</template>
          <template v-else-if="current.provider === 'api'"> · 未配置密钥</template>
        </span>
        <span class="grow" />
        <router-link to="/settings" class="btn btn-sm">生成参数与反馈</router-link>
      </div>
    </div>

    <!-- 编辑表单 -->
    <div v-if="editing" class="card card-pad" style="margin-bottom: 14px">
      <div class="card-head">
        <div class="card-title"><Icon name="gear" :size="15" /> {{ editing === 'new' ? '新增模型' : '编辑模型' }}</div>
        <button class="btn btn-sm btn-ghost" @click="cancel">关闭</button>
      </div>
      <div class="form-grid two-col">
        <div class="field">
          <label class="field-label">通道</label>
          <div class="chip-row">
            <button
              v-for="p in [{ v: 'api', t: 'API 通道' }, { v: 'local', t: '本地部署' }]"
              :key="p.v" class="chip" :class="{ on: form.provider === p.v }" @click="switchProvider(p.v)"
            >{{ p.t }}</button>
          </div>
          <span class="field-hint">{{ PRESETS[form.provider].hint }}</span>
        </div>
        <div class="field">
          <label class="field-label">显示名称</label>
          <input v-model="form.name" class="input" placeholder="例如：DeepSeek 主力" />
          <span class="field-hint">下拉框里显示这个名字，留空则用模型名</span>
        </div>
        <div class="field">
          <label class="field-label">接口地址</label>
          <input v-model="form.base_url" class="input" :placeholder="PRESETS[form.provider].base_url" />
        </div>
        <div class="field">
          <label class="field-label">模型名称</label>
          <input v-model="form.model" class="input" :placeholder="PRESETS[form.provider].model" />
        </div>
        <div v-if="form.provider === 'api'" class="field">
          <label class="field-label">
            API Key
            <span v-if="form.api_key === '••••••••'" class="tag tag-green">已保存</span>
          </label>
          <input v-model="form.api_key" class="input" type="password" placeholder="sk-..." autocomplete="off" />
          <span class="field-hint">仅保存在本地数据库；留空或保持掩码表示沿用已保存的密钥</span>
        </div>
        <div class="field">
          <label class="field-label">深度思考</label>
          <label class="switch">
            <input type="checkbox" v-model="form.think" :disabled="thinkBroken" />
            <span class="switch-track" />
            <span class="switch-label">{{ form.think ? '默认开启（先推理再作答）' : '默认关闭（直接作答）' }}</span>
          </label>
          <span v-if="thinkBroken" class="field-hint" style="color: var(--orange)">
            实测该模型的思考模式会把预算全用在推理上、正文为空，已强制关闭
          </span>
        </div>
        <div class="field" style="grid-column: 1 / -1">
          <label class="field-label">备注</label>
          <input v-model="form.note" class="input" placeholder="可选，例如：用于错题讲解" />
        </div>
      </div>
      <div class="row" style="margin-top: 14px">
        <span class="grow" />
        <button class="btn" @click="cancel">取消</button>
        <button class="btn btn-primary" :disabled="saving" @click="save">
          <span v-if="saving" class="spinner" /> 保存
        </button>
      </div>
    </div>

    <!-- 模型列表 -->
    <div v-if="loading" class="grid">
      <div class="skeleton" style="height: 96px" />
      <div class="skeleton" style="height: 96px" />
    </div>

    <div v-else class="model-grid">
      <div v-for="p in items" :key="p.id" class="card card-pad model-card">
        <div class="model-card-top">
          <div class="model-card-name">
            {{ p.name }}
            <span v-if="p.id === activeId" class="tag tag-blue">默认</span>
          </div>
          <span class="tag" :class="p.provider === 'local' ? 'tag-teal' : 'tag-purple'">
            {{ p.provider === 'local' ? '本地' : 'API' }}
          </span>
        </div>
        <div class="model-card-meta">
          <div><span class="muted">模型</span><b class="mono">{{ p.model }}</b></div>
          <div><span class="muted">地址</span><span class="mono">{{ p.base_url || '—' }}</span></div>
          <div v-if="p.provider === 'api'">
            <span class="muted">密钥</span>
            <span v-if="p.has_key" class="mono">{{ p.api_key }}</span>
            <span v-else class="muted">未配置</span>
          </div>
          <div v-if="p.note"><span class="muted">备注</span><span>{{ p.note }}</span></div>
        </div>
        <div v-if="testResults[p.id]" class="test-result" :class="testResults[p.id].ok ? 'ok' : 'bad'">
          <b>{{ testResults[p.id].ok ? '可用' : '不可用' }}</b> · {{ testResults[p.id].message }}
          <span v-if="testResults[p.id].latency_ms"> · {{ testResults[p.id].latency_ms }} ms</span>
        </div>
        <div class="row wrap" style="margin-top: 10px; gap: 6px">
          <button class="btn btn-sm" :disabled="p.id === activeId" @click="activate(p)">
            <Icon name="check" :size="12" /> 设为默认
          </button>
          <button class="btn btn-sm" :disabled="testingId === p.id" @click="test(p)">
            <span v-if="testingId === p.id" class="spinner" /><Icon v-else name="refresh" :size="12" /> 测试
          </button>
          <button class="btn btn-sm" @click="startEdit(p)"><Icon name="gear" :size="12" /> 编辑</button>
          <button class="btn btn-sm btn-ghost" style="color: var(--red)" @click="remove(p)">
            <Icon name="trash" :size="12" /> 删除
          </button>
        </div>
      </div>

      <button class="card model-add" @click="startCreate">
        <Icon name="plus" :size="18" />
        <span>新增模型配置</span>
        <span class="small muted">为另一个服务商或本地模型单独配置</span>
      </button>
    </div>

    <p class="small muted" style="margin-top: 14px; line-height: 1.8">
      提示：API 通道的下拉项只来自这里保存的配置，一个问题一套 Key，不会把服务商返回的模型列表全部列出来。
      本地部署会额外列出服务上已有的模型，选中即用，可不保存。
    </p>
  </div>
</template>
