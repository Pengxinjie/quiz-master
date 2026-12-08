import { createApp } from 'vue';
import { createRouter, createWebHashHistory } from 'vue-router';
import App from './App.vue';
import './style.css';
import { store, setTheme } from './store.js';

import DashboardView from './views/DashboardView.vue';
import PracticeView from './views/PracticeView.vue';
import BankView from './views/BankView.vue';
import WrongView from './views/WrongView.vue';
import AssistantView from './views/AssistantView.vue';
import ModelsView from './views/ModelsView.vue';
import SettingsView from './views/SettingsView.vue';
import ExamsView from './views/ExamsView.vue';
import HistoryView from './views/HistoryView.vue';

const routes = [
  { path: '/', redirect: '/dashboard' },
  {
    path: '/dashboard',
    component: DashboardView,
    meta: { title: '概览', subtitle: '掌握度、薄弱知识点与今日计划' },
  },
  {
    path: '/practice',
    component: PracticeView,
    meta: { title: '练习', subtitle: '自选题量、题型与知识点' },
  },
  { path: '/bank', component: BankView, meta: { title: '题库', subtitle: '按知识点浏览、检索与收藏' } },
  { path: '/wrong', component: WrongView, meta: { title: '错题本', subtitle: '最近一次做错的题目与讲解' } },
  { path: '/history', component: HistoryView, meta: { title: '练习记录', subtitle: '每次练习的正确率、用时与逐题解析' } },
  { path: '/assistant', component: AssistantView, meta: { title: '智能助手', subtitle: '解析生成 · 错题讲解 · 复习规划' } },
  { path: '/exams', component: ExamsView, meta: { title: '考试管理', subtitle: '时间轴管理多场考试与题库生成' } },
  { path: '/models', component: ModelsView, meta: { title: '模型与密钥', subtitle: '已配置模型的 API Key 与默认模型' } },
  { path: '/settings', component: SettingsView, meta: { title: '设置', subtitle: '默认模型、生成参数、题库导入与题目反馈' } },
  { path: '/:pathMatch(.*)*', redirect: '/dashboard' },
];

const router = createRouter({
  history: createWebHashHistory(),
  routes,
  scrollBehavior: () => ({ top: 0 }),
});

setTheme(store.theme);

createApp(App).use(router).mount('#app');
