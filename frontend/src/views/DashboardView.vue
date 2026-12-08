<script setup>
import { computed, onMounted, ref } from 'vue';
import { useRouter } from 'vue-router';
import Icon from '../components/Icon.vue';
import MarkdownView from '../components/MarkdownView.vue';
import { api, streamAI } from '../api.js';
import { store, kpList, refreshStats, aiReady, activeExamName, qTypes } from '../store.js';
import { pct, VERIFY_LABEL } from '../utils.js';

const router = useRouter();
const loading = ref(true);
const plan = ref('');
const planStreaming = ref(false);
const planBody = ref(null);
const planHint = ref('');

const overview = computed(() => store.overview || {});
const kps = computed(() => store.knowledge?.items || kpList.value);
const kpCount = computed(() => kpList.value.length);
const typeSummary = computed(() => qTypes.value
  .filter((t) => t.count)
  .map((t) => `${t.label.replace('题', '')} ${t.count}`)
  .join(' · '));

// 「数据说明」全部由后端元数据推导，避免题库扩充后文案与实际不一致
const dataNote = computed(() => {
  const meta = store.meta || {};
  const origins = meta.origins || {};
  const verify = meta.verify_counts || {};
  const total = overview.value.total_questions || 0;
  const statuses = Object.keys(verify).map((k) => VERIFY_LABEL[k]).filter(Boolean);
  return { total, origins, verify, statuses };
});

const greeting = computed(() => {
  const h = new Date().getHours();
  if (h < 6) return '夜深了';
  if (h < 11) return '早上好';
  if (h < 14) return '中午好';
  if (h < 18) return '下午好';
  return '晚上好';
});

const trend = computed(() => {
  const list = overview.value.trend || [];
  const days = [];
  for (let i = 6; i >= 0; i -= 1) {
    const d = new Date(Date.now() - i * 86400000);
    const key = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
    const hit = list.find((x) => x.date === key);
    days.push({ key, label: `${d.getMonth() + 1}/${d.getDate()}`, attempts: hit?.attempts || 0, correct: hit?.correct || 0 });
  }
  return days;
});
const trendMax = computed(() => Math.max(1, ...trend.value.map((d) => d.attempts)));

const weakList = computed(() => (store.knowledge?.weak || []).filter((k) => k.attempts > 0).slice(0, 3));

const ringStyle = computed(() => {
  const v = Math.max(0, Math.min(100, overview.value.mastery || 0));
  const size = 112; const stroke = 9;
  const r = (size - stroke) / 2;
  const c = 2 * Math.PI * r;
  return {
    size, r, c,
    offset: c * (1 - v / 100),
    value: Math.round(v),
  };
});

async function load() {
  loading.value = true;
  try {
    await refreshStats();
  } finally {
    loading.value = false;
  }
}

function goPractice(query = {}) {
  router.push({ path: '/practice', query });
}

async function makePlan() {
  if (planStreaming.value) return;
  planStreaming.value = true;
  plan.value = '';
  planHint.value = '';
  await streamAI('/api/ai/recommend', { limit: 10 }, {
    onContent: (t) => {
      plan.value += t;
      const el = planBody.value;
      if (el) el.scrollTop = el.scrollHeight;
    },
    onFallback: (text, hint) => {
      if (!plan.value) plan.value = text;
      planHint.value = hint || '';
    },
    onError: (msg) => { planHint.value = msg; },
    onDone: () => {
      planStreaming.value = false;
      refreshStats().catch(() => {});
    },
  });
  planStreaming.value = false;
}

onMounted(load);
</script>

<template>
  <div class="page">
    <section class="hero">
      <div>
        <h2>{{ greeting }}，今天练几道？</h2>
        <p>
          当前考试：<b>{{ activeExamName }}</b> · {{ overview.total_questions || 0 }} 题、{{ kpCount }} 个知识点。
          练习后可让模型生成解析、讲解错题或安排复习计划。
        </p>
        <div class="hero-actions">
          <button class="btn btn-primary" @click="goPractice({ mode: 'sequence', limit: 20, auto: 1 })">
            <Icon name="play" :size="14" /> 顺序练习 20 题
          </button>
          <button class="btn" @click="goPractice({ mode: 'random', limit: 10, auto: 1 })">
            <Icon name="refresh" :size="14" /> 随机 10 题
          </button>
          <button class="btn" @click="goPractice({ mode: 'exam', limit: 50, duration: 60, auto: 1 })">
            <Icon name="clock" :size="14" /> 模拟考试
          </button>
          <button class="btn" @click="goPractice({ mode: 'weak', auto: 1 })">
            <Icon name="target" :size="14" /> 攻克薄弱项
          </button>
        </div>
      </div>
      <div class="hero-ring">
        <svg :width="ringStyle.size" :height="ringStyle.size" :viewBox="`0 0 ${ringStyle.size} ${ringStyle.size}`">
          <circle :cx="ringStyle.size / 2" :cy="ringStyle.size / 2" :r="ringStyle.r" fill="none"
                  stroke="rgba(255,255,255,.24)" :stroke-width="9" />
          <circle :cx="ringStyle.size / 2" :cy="ringStyle.size / 2" :r="ringStyle.r" fill="none"
                  stroke="#fff" :stroke-width="9" stroke-linecap="round"
                  :stroke-dasharray="ringStyle.c" :stroke-dashoffset="ringStyle.offset"
                  :transform="`rotate(-90 ${ringStyle.size / 2} ${ringStyle.size / 2})`"
                  style="transition: stroke-dashoffset .8s cubic-bezier(.16,1,.3,1)" />
          <text x="50%" y="48%" text-anchor="middle" fill="#fff" font-size="22" font-weight="700">
            {{ ringStyle.value }}
          </text>
          <text x="50%" y="64%" text-anchor="middle" fill="rgba(255,255,255,.82)" font-size="10">掌握度</text>
        </svg>
      </div>
    </section>

    <div class="stat-grid stagger">
      <div class="card stat">
        <div class="stat-label"><Icon name="book" :size="13" /> 题库总量</div>
        <div class="stat-value">{{ overview.total_questions || 0 }}<small>题</small></div>
        <div class="stat-foot">{{ typeSummary || '暂无题目' }}</div>
      </div>
      <div class="card stat">
        <div class="stat-label"><Icon name="target" :size="13" /> 已练覆盖</div>
        <div class="stat-value">{{ overview.answered_questions || 0 }}<small>/ {{ overview.total_questions || 0 }}</small></div>
        <div class="stat-foot">覆盖率 {{ pct(overview.coverage) }}</div>
      </div>
      <div class="card stat">
        <div class="stat-label"><Icon name="chart" :size="13" /> 总体正确率</div>
        <div class="stat-value">{{ pct(overview.accuracy) }}</div>
        <div class="stat-foot">累计作答 {{ overview.total_attempts || 0 }} 次 · 今日 {{ overview.today_attempts || 0 }} 次</div>
      </div>
      <div class="card stat">
        <div class="stat-label"><Icon name="alert" :size="13" /> 待掌握错题</div>
        <div class="stat-value" :style="overview.wrong_questions ? 'color:var(--red)' : ''">
          {{ overview.wrong_questions || 0 }}<small>题</small>
        </div>
        <div class="stat-foot">收藏 {{ overview.bookmarks || 0 }} 题 · 掌握度 {{ pct(overview.mastery) }}</div>
      </div>
    </div>

    <div class="grid" style="grid-template-columns: 1.55fr 1fr; align-items: start; margin-bottom: 14px">
      <div class="card card-pad">
        <div class="card-head" style="margin-bottom: 10px">
          <div class="card-title"><Icon name="layers" :size="15" /> 知识点掌握度</div>
          <span class="card-sub">点击卡片直接练该知识点</span>
        </div>
        <div v-if="loading" class="skeleton" style="height: 180px" />
        <div v-else class="kp-grid stagger">
          <div
            v-for="k in kps" :key="k.id" class="card kp-card card-hover"
            @click="goPractice({ kp: k.id, mode: k.attempts ? 'wrong' : 'sequence', limit: 10, auto: 1 })"
          >
            <div class="kp-top">
              <span class="kp-name">{{ k.name }}</span>
              <span class="tag" :class="k.accuracy >= 80 ? 'tag-green' : k.accuracy >= 50 ? 'tag-orange' : k.attempts ? 'tag-red' : 'tag-line'">
                {{ k.attempts ? pct(k.accuracy) : '未练' }}
              </span>
            </div>
            <div class="progress" :class="k.mastery >= 70 ? 'green' : k.mastery >= 40 ? 'orange' : ''">
              <i :style="{ width: `${Math.min(100, k.mastery)}%` }" />
            </div>
            <div class="kp-meta">
              <span>{{ k.mastered }}/{{ k.total }} 题掌握</span>
              <span>已答 {{ k.attempts }} 次</span>
            </div>
          </div>
        </div>
      </div>

      <div class="grid">
        <div class="card card-pad">
          <div class="card-head" style="margin-bottom: 6px">
            <div class="card-title"><Icon name="chart" :size="15" /> 近 7 天练习</div>
            <span class="card-sub">{{ overview.total_attempts || 0 }} 次累计</span>
          </div>
          <div class="trend">
            <div v-for="d in trend" :key="d.key" class="trend-col">
              <div class="trend-fill" :class="{ zero: !d.attempts }"
                   :style="{ height: `${d.attempts ? Math.max(6, (d.attempts / trendMax) * 100) : 4}%` }" />
              <div class="trend-day">{{ d.label }}</div>
            </div>
          </div>
        </div>

        <div class="card card-pad plan-card">
          <div class="card-head" style="margin-bottom: 8px">
            <div class="card-title"><Icon name="spark" :size="15" /> AI 复习计划</div>
            <button class="btn btn-sm btn-ai" :disabled="planStreaming" @click="makePlan">
              <span v-if="planStreaming" class="spinner" />
              <Icon v-else name="wand" :size="13" />
              {{ plan ? '重新生成' : '生成计划' }}
            </button>
          </div>
          <div v-if="weakList.length" class="row wrap" style="gap: 6px; margin-bottom: 8px">
            <span v-for="w in weakList" :key="w.id" class="tag tag-orange">{{ w.name }} {{ pct(w.accuracy) }}</span>
          </div>
          <div ref="planBody" class="plan-body">
            <MarkdownView
              v-if="plan"
              class="ai-body md" :text="plan" :streaming="planStreaming"
            />
            <div v-else class="ai-body" style="min-height: 68px; color: var(--text-3)">
              <template v-if="aiReady">让模型根据你的掌握度安排今天的复习重点。</template>
              <template v-else>
                模型未连接，可到
                <router-link to="/models">「模型与密钥」</router-link>
                配置本地部署或 API 通道。
              </template>
            </div>
            <p v-if="planHint" class="small" style="color: var(--orange); margin-top: 6px">{{ planHint }}</p>
          </div>
        </div>
      </div>
    </div>

    <div class="card card-pad">
      <div class="card-head" style="margin-bottom: 8px">
        <div class="card-title"><Icon name="info" :size="15" /> 数据说明</div>
        <span class="card-sub">{{ store.meta?.app?.version ? `v${store.meta.app.version}` : '' }}</span>
      </div>
      <div class="small muted" style="line-height: 1.9">
        {{ activeExamName }}：共 <b>{{ dataNote.total }}</b> 题、{{ kpCount }} 个知识点，题型构成 {{ typeSummary || '—' }}。
        其中原文依据 {{ dataNote.origins.docs || 0 }} 题、导入 {{ dataNote.origins.import || 0 }} 题、手动录入 {{ dataNote.origins.custom || 0 }} 题。
      </div>
      <div class="small muted" style="line-height: 1.9; margin-top: 6px">
        导入题会记录来源行号，原文题记录文件与引文，核对状态：{{ dataNote.statuses.join(' / ') || '—' }}。
        统计口径为每题最近一次作答结果；多场考试的数据相互独立，可在左侧「考试科目」切换。
      </div>
    </div>
  </div>
</template>
