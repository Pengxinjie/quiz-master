<script setup>
import { computed, ref } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import Icon from './Icon.vue';
import {
  store, aiReady, aiLabel, toggleTheme, totalQuestions,
  examList, activeExam, activeExamName, switchExam, toast,
} from '../store.js';

const route = useRoute();
const router = useRouter();
const switching = ref(false);

const navs = computed(() => [
  { path: '/dashboard', label: '概览', icon: 'home' },
  { path: '/practice', label: '练习', icon: 'play' },
  { path: '/bank', label: '题库', icon: 'book', count: totalQuestions.value },
  { path: '/wrong', label: '错题本', icon: 'alert', count: store.overview?.wrong_questions || 0 },
  { path: '/history', label: '练习记录', icon: 'clock' },
  { path: '/assistant', label: '智能助手', icon: 'spark' },
]);

const aiState = computed(() => {
  const ai = store.health?.ai;
  if (!ai) return { cls: 'idle', text: '检测中' };
  if (!ai.ok) return { cls: 'bad', text: ai.provider === 'off' ? 'AI 已关闭' : '未连接' };
  return { cls: 'ok', text: '已连接' };
});

const providerLabel = computed(() => {
  const ai = store.health?.ai;
  if (!ai) return '模型';
  return ai.provider === 'local' ? '本地部署' : ai.provider === 'api' ? 'API 通道' : '未启用';
});

async function onExamChange(event) {
  const id = event.target.value;
  if (!id || id === activeExam.value) return;
  switching.value = true;
  try {
    await switchExam(id);
    toast(`已切换到「${activeExamName.value}」`, 'ok');
  } catch (e) {
    toast(e.message, 'err');
  } finally {
    switching.value = false;
  }
}

function go(path) {
  router.push(path);
  store.sidebarOpen = false;
}
</script>

<template>
  <aside class="sidebar">
    <div class="brand">
      <div class="brand-mark">题</div>
      <div class="brand-text">
        <div class="brand-name">智能刷题</div>
        <div class="brand-sub">{{ activeExamName }}</div>
      </div>
      <button class="side-close" title="收起菜单" @click="store.sidebarOpen = false">
        <Icon name="x" :size="16" />
      </button>
    </div>

    <div class="side-exam">
      <div class="side-label">考试科目</div>
      <select class="select side-exam-select" :value="activeExam" :disabled="switching" @change="onExamChange">
        <option v-for="e in examList" :key="e.id" :value="e.id">
          {{ e.name }}（{{ e.question_count }} 题）
        </option>
        <option v-if="!examList.length" value="">暂无考试</option>
      </select>
    </div>

    <div class="side-section">
      <div class="side-label">学习</div>
      <nav class="nav">
        <button
          v-for="item in navs" :key="item.path"
          class="nav-item" :class="{ 'router-link-active': route.path === item.path }"
          @click="go(item.path)"
        >
          <Icon :name="item.icon" :size="16" class="nav-ico" />
          <span>{{ item.label }}</span>
          <span v-if="item.count" class="nav-count">{{ item.count }}</span>
        </button>
      </nav>
    </div>

    <div class="side-section" style="margin-top: 6px">
      <div class="side-label">系统</div>
      <nav class="nav">
        <button
          class="nav-item" :class="{ 'router-link-active': route.path === '/exams' }"
          @click="go('/exams')"
        >
          <Icon name="clock" :size="16" class="nav-ico" />
          <span>考试管理</span>
        </button>
        <button
          class="nav-item" :class="{ 'router-link-active': route.path === '/models' }"
          @click="go('/models')"
        >
          <Icon name="layers" :size="16" class="nav-ico" />
          <span>模型与密钥</span>
        </button>
        <button
          class="nav-item" :class="{ 'router-link-active': route.path === '/settings' }"
          @click="go('/settings')"
        >
          <Icon name="gear" :size="16" class="nav-ico" />
          <span>设置</span>
        </button>
      </nav>
    </div>

    <div class="side-foot">
      <div class="ai-status" @click="go('/models')">
        <div class="ai-status-top">
          <i class="dot" :class="aiState.cls" />
          <span>{{ providerLabel }} · {{ aiState.text }}</span>
        </div>
        <div class="ai-status-name">{{ aiLabel || '未配置模型' }}</div>
        <div class="ai-status-sub">{{ aiReady ? 'AI 解析可用' : '未连接，去模型与密钥配置' }}</div>
      </div>
      <button class="nav-item" @click="toggleTheme">
        <Icon :name="store.theme === 'dark' ? 'sun' : 'moon'" :size="16" class="nav-ico" />
        <span>{{ store.theme === 'dark' ? '浅色外观' : '深色外观' }}</span>
      </button>
    </div>
  </aside>
</template>
