// 全局状态（reactive）+ 通用动作
import { reactive, computed } from 'vue';
import { api } from './api.js';

const savedTheme = localStorage.getItem('qb.theme')
  || (window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light');

export const store = reactive({
  theme: savedTheme,
  meta: null,
  overview: null,
  knowledge: null,
  aiConfig: null,
  health: null,
  catalog: null,      // 可选模型清单（/api/ai/models）
  profiles: null,     // 模型配置（/api/ai/profiles）
  toasts: [],
  booted: false,
  practice: null,     // 当前练习会话
  sidebarOpen: false, // 移动端侧边栏抽屉
  vision: null,       // 当前模型能力（是否支持图片）
});

export const visionReady = computed(() => !!store.vision?.vision);
export const visionHint = computed(() => store.vision?.message || '');
export const examList = computed(() => store.meta?.exam?.items || []);
export const activeExam = computed(() => store.meta?.exam?.active || '');
export const activeExamName = computed(() => store.meta?.exam?.name || '全部考试');
export const qTypes = computed(() => store.meta?.types || []);
export const kpList = computed(() => store.meta?.knowledge_points || []);
export const kpMap = computed(() => Object.fromEntries(kpList.value.map((k) => [k.id, k])));
export const kpName = (id) => kpMap.value[id]?.name || id;
export const totalQuestions = computed(() => kpList.value.reduce((sum, k) => sum + (k.question_count || 0), 0));
export const aiReady = computed(() => !!store.health?.ai?.ok);
export const aiLabel = computed(() => {
  const ai = store.health?.ai;
  if (!ai) return '未检测';
  if (ai.provider === 'off') return '已关闭';
  return ai.model || '';
});

export function toast(message, type = '') {
  const id = Math.random().toString(36).slice(2);
  store.toasts.push({ id, message, type });
  setTimeout(() => {
    const idx = store.toasts.findIndex((t) => t.id === id);
    if (idx >= 0) store.toasts.splice(idx, 1);
  }, type === 'err' ? 4200 : 2600);
}

export function setTheme(theme) {
  store.theme = theme;
  document.documentElement.dataset.theme = theme;
  localStorage.setItem('qb.theme', theme);
}

export function toggleTheme() {
  setTheme(store.theme === 'dark' ? 'light' : 'dark');
}

export async function loadMeta(force = false) {
  if (store.meta && !force) return store.meta;
  store.meta = await api.meta(activeExam.value);
  return store.meta;
}

export async function refreshStats() {
  const exam = activeExam.value;
  const [overview, knowledge] = await Promise.all([api.overview(exam), api.knowledge(exam)]);
  store.overview = overview;
  store.knowledge = knowledge;
  return { overview, knowledge };
}

// 切换考试：知识点、统计、题型分布全部按新考试重新拉取
export async function switchExam(examId) {
  if (!examId || examId === activeExam.value) return store.meta;
  await api.activateExam(examId);
  savePractice(null);
  store.meta = await api.meta(examId);
  await refreshStats();
  return store.meta;
}

export async function checkHealth() {
  try {
    store.health = await api.health();
  } catch (e) {
    store.health = { status: 'down', ai: { ok: false, message: e.message, provider: 'off' } };
  }
  return store.health;
}

export async function bootstrap() {
  await Promise.all([loadMeta(true), refreshStats(), checkHealth(), loadVision()]);
  store.booted = true;
}

// 当前模型能力（是否支持看图），用于决定要不要显示传图入口
export async function loadVision(force = false) {
  if (store.vision && !force) return store.vision;
  try {
    store.vision = await api.aiCapabilities();
  } catch (e) {
    store.vision = { vision: false, message: e.message };
  }
  return store.vision;
}

// 可选模型清单：多处复用，做一次缓存；配置变更后传 force 刷新
export async function loadCatalog(force = false) {
  // 10 秒内复用，避免一个页面里多个选择器重复请求
  if (store.catalog && (!force || Date.now() - (store.catalogAt || 0) < 10_000)) return store.catalog;
  store.catalog = await api.models();
  store.catalogAt = Date.now();
  return store.catalog;
}

export async function loadProfiles(force = false) {
  if (store.profiles && !force) return store.profiles;
  store.profiles = await api.profiles();
  return store.profiles;
}

// 默认模型：把当前默认的那条配置取出来，作为选择器的初始值
export function defaultPick() {
  const cur = store.catalog?.current;
  if (!cur) return { profileId: '', provider: 'local', model: '', label: '', think: false };
  return {
    profileId: cur.profile_id || '',
    provider: cur.provider || 'local',
    model: cur.model || '',
    label: cur.label || cur.model || '',
    think: !!cur.think,
  };
}

// 练习会话本地暂存，刷新页面可恢复
export function savePractice(session) {
  store.practice = session;
  try {
    if (session) localStorage.setItem('qb.practice', JSON.stringify(session));
    else localStorage.removeItem('qb.practice');
  } catch (e) { /* 容量不足时忽略 */ }
}

export function restorePractice() {
  try {
    const raw = localStorage.getItem('qb.practice');
    if (!raw) return null;
    const data = JSON.parse(raw);
    if (data?.questionIds?.length) {
      store.practice = data;
      return data;
    }
  } catch (e) { /* 忽略损坏数据 */ }
  return null;
}
