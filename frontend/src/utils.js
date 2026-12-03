export const TYPE_LABEL = { single: '单选题', multiple: '多选题', judge: '判断题' };
export const TYPE_TAG = { single: 'tag-blue', multiple: 'tag-teal', judge: 'tag-purple' };
export const DIFF_LABEL = { easy: '简单', medium: '中等', hard: '较难' };
export const DIFF_TAG = { easy: 'tag-green', medium: 'tag-orange', hard: 'tag-red' };
export const VERIFY_LABEL = {
  verified: '原文可查', keyed: '题库口径', flagged: '存在瑕疵', corrected: '已校正',
  ai: 'AI 扩写·待核对', custom: '手动录入',
};
export const VERIFY_TAG = {
  verified: 'tag-green', keyed: 'tag-line', flagged: 'tag-orange', corrected: 'tag-purple',
  ai: 'tag-teal', custom: 'tag-line',
};
export const MODE_LABEL = {
  sequence: '顺序练习', random: '随机练习', wrong: '错题重练',
  unanswered: '未做新题', bookmark: '收藏练习', weak: '薄弱攻克',
};
export const MODE_DESC = {
  sequence: '按题库顺序，适合系统过一遍',
  random: '随机抽题，检验真实掌握度',
  wrong: '只练最近一次做错的题',
  unanswered: '优先覆盖还没做过的题',
  bookmark: '练习你收藏的题目',
  weak: '按知识点正确率自动挑弱项',
};

export const pct = (v) => `${(Number(v) || 0).toFixed(Number(v) % 1 === 0 ? 0 : 1)}%`;

export function answerText(q) {
  if (!q) return '';
  if (q.answer_text) return q.answer_text;
  if (q.type === 'judge') return (q.answer || []).includes('T') ? '正确' : '错误';
  return (q.answer || []).join('');
}

export function formatStem(stem = '') {
  return stem.replace(/（\s*）|\(\s*\)/g, '（　　）');
}

export function relativeTime(str) {
  if (!str) return '';
  const t = new Date(str.replace(' ', 'T')).getTime();
  const diff = Date.now() - t;
  const min = Math.floor(diff / 60000);
  if (min < 1) return '刚刚';
  if (min < 60) return `${min} 分钟前`;
  const hour = Math.floor(min / 60);
  if (hour < 24) return `${hour} 小时前`;
  const day = Math.floor(hour / 24);
  if (day < 30) return `${day} 天前`;
  return str.slice(0, 10);
}

export function debounce(fn, wait = 300) {
  let timer;
  return (...args) => {
    clearTimeout(timer);
    timer = setTimeout(() => fn(...args), wait);
  };
}
