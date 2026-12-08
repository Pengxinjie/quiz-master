<script setup>
import { computed, onMounted, ref } from 'vue';
import { useRoute } from 'vue-router';
import SideBar from './components/SideBar.vue';
import Icon from './components/Icon.vue';
import QuickSearch from './components/QuickSearch.vue';
import { store, bootstrap, checkHealth, toast } from './store.js';

const route = useRoute();
const booting = ref(!store.booted);
const bootError = ref('');

const title = computed(() => route.meta.title || '智能刷题');
const subtitle = computed(() => route.meta.subtitle || '');

onMounted(async () => {
  try {
    await bootstrap();
  } catch (e) {
    bootError.value = e.message || '后端未启动';
    toast('无法加载题库数据，请确认后端服务已启动', 'err');
  } finally {
    booting.value = false;
  }
  // 模型状态每 60 秒静默刷新一次
  setInterval(() => { checkHealth().catch(() => {}); }, 60000);
});

const probing = ref(false);

function openSearch() {
  window.dispatchEvent(new CustomEvent('qb:quick-search'));
}

async function probeModel() {
  if (probing.value) return;
  probing.value = true;
  try {
    const health = await checkHealth();
    const ai = health?.ai || {};
    toast(ai.ok ? `模型可用：${ai.model || '默认模型'}` : `不可用：${ai.message || '未知原因'}`, ai.ok ? 'ok' : 'err');
  } catch (e) {
    toast(e.message, 'err');
  } finally {
    probing.value = false;
  }
}
</script>

<template>
  <div class="shell" :class="{ 'nav-open': store.sidebarOpen }">
    <SideBar />
    <div class="nav-mask" @click="store.sidebarOpen = false" />

    <div class="content-wrap">
      <header class="topbar">
        <button class="nav-toggle" title="菜单" @click="store.sidebarOpen = !store.sidebarOpen">
          <Icon name="list" :size="17" />
        </button>
        <div>
          <div class="topbar-title">{{ title }}</div>
          <div v-if="subtitle" class="topbar-sub">{{ subtitle }}</div>
        </div>
        <div class="topbar-actions">
          <button class="btn btn-sm btn-ghost qs-trigger" title="快速搜题（⌘/Ctrl + K）" @click="openSearch">
            <Icon name="search" :size="14" /> <span>搜题</span><kbd>⌘K</kbd>
          </button>
          <button class="btn btn-sm btn-ghost" title="探测当前默认模型的连通性" @click="probeModel">
            <Icon name="refresh" :size="14" /> 检测连接
          </button>
          <router-link to="/practice" class="btn btn-sm btn-primary">
            <Icon name="play" :size="13" /> 开始练习
          </router-link>
        </div>
      </header>

      <main class="content">
        <div v-if="booting" class="page">
          <div class="skeleton" style="height: 120px; margin-bottom: 14px" />
          <div class="skeleton" style="height: 220px" />
        </div>
        <div v-else-if="bootError" class="page">
          <div class="card card-pad empty">
            <div class="empty-title">无法连接后端</div>
            <p>{{ bootError }}</p>
            <p class="small" style="margin-top: 10px">
              请在 <span class="mono">code/backend</span> 目录执行
              <span class="mono">python3 -m uvicorn app.main:app --port 8000</span> 后刷新页面。
            </p>
            <button class="btn" style="margin-top: 14px" @click="location.reload()">重新加载</button>
          </div>
        </div>
        <router-view v-else v-slot="{ Component }">
          <transition name="page" mode="out-in">
            <component :is="Component" />
          </transition>
        </router-view>
      </main>
    </div>

    <QuickSearch />

    <div class="toast-root">
      <div v-for="t in store.toasts" :key="t.id" class="toast" :class="t.type">
        <Icon :name="t.type === 'err' ? 'alert' : 'check'" :size="14" />
        {{ t.message }}
      </div>
    </div>
  </div>
</template>
