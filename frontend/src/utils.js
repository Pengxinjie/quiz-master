export const TYPE_LABEL = {
  single: '单选题', multiple: '多选题', judge: '判断题', blank: '填空题', short: '简答题',
};
export const TYPE_TAG = {
  single: 'tag-blue', multiple: 'tag-teal', judge: 'tag-purple', blank: 'tag-orange', short: 'tag-pink',
};
export const DIFF_LABEL = { easy: '简单', medium: '中等', hard: '较难' };
export const DIFF_TAG = { easy: 'tag-green', medium: 'tag-orange', hard: 'tag-red' };
export const VERIFY_LABEL = {
  verified: '原文可查', keyed: '题库口径', flagged: '存在瑕疵', corrected: '已校正',
  ai: 'AI 扩写·待核对', custom: '手动录入', import: '批量导入',
};
export const VERIFY_TAG = {
  verified: 'tag-green', keyed: 'tag-line', flagged: 'tag-orange', corrected: 'tag-purple',
  ai: 'tag-teal', custom: 'tag-line', import: 'tag-line',
};
export const MODE_LABEL = {
  sequence: '顺序练习', random: '随机练习', wrong: '错题重练',
  unanswered: '未做新题', bookmark: '收藏练习', weak: '薄弱攻克',
  partial: '少选专项', exam: '模拟考试',
};
export const MODE_DESC = {
  sequence: '按题库顺序，适合系统过一遍',
  random: '随机抽题，检验真实掌握度',
  wrong: '只练最近一次做错的题',
  unanswered: '优先覆盖还没做过的题',
  bookmark: '练习你收藏的题目',
  weak: '按知识点正确率自动挑弱项',
  partial: '专练多选只选了部分正确项的题',
  exam: '限时套卷，交卷后统一判分',
};

export const pct = (v) => `${(Number(v) || 0).toFixed(Number(v) % 1 === 0 ? 0 : 1)}%`;

export function answerText(q) {
  if (!q) return '';
  if (q.answer_text) return q.answer_text;
  if (q.type === 'judge') return (q.answer || []).includes('T') ? '正确' : '错误';
  if (q.type === 'short') return (q.answer || []).join(' / ');
  if (q.type === 'blank') return (q.answer || []).join('；');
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

// 秒 -> mm:ss / h:mm:ss，用于计时与倒计时
export function clockText(sec) {
  const total = Math.max(0, Math.floor(Number(sec) || 0));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  const mm = String(m).padStart(2, '0');
  const ss = String(s).padStart(2, '0');
  return h ? `${h}:${mm}:${ss}` : `${mm}:${ss}`;
}

/** 把图片压缩成 dataURL：长边不超过 maxSize，便于本地模型快速编码。 */
export async function imageToDataURL(file, maxSize = 1280, quality = 0.82) {
  if (!file || !file.type.startsWith('image/')) throw new Error('请选择图片文件');
  if (file.size > 12 * 1024 * 1024) throw new Error('图片过大（>12MB），请先压缩');
  const raw = await new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result);
    reader.onerror = () => reject(new Error('读取图片失败'));
    reader.readAsDataURL(file);
  });
  const img = await new Promise((resolve, reject) => {
    const el = new Image();
    el.onload = () => resolve(el);
    el.onerror = () => reject(new Error('图片解码失败'));
    el.src = raw;
  });
  const scale = Math.min(1, maxSize / Math.max(img.width, img.height));
  if (scale === 1 && file.size <= 900 * 1024) return raw;   // 已经够小，直接用原图
  const canvas = document.createElement('canvas');
  canvas.width = Math.max(1, Math.round(img.width * scale));
  canvas.height = Math.max(1, Math.round(img.height * scale));
  const ctx = canvas.getContext('2d');
  ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
  return canvas.toDataURL('image/jpeg', quality);
}

/** 转义 HTML，避免高亮时注入 */
export function escapeHtml(text) {
  return String(text ?? '').replace(/[&<>"']/g, (c) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[c]));
}

/** 关键词高亮（先转义再包 <mark>），用于搜索结果 */
export function highlight(text, terms = []) {
  let out = escapeHtml(text);
  terms.filter(Boolean).forEach((term) => {
    const safe = term.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    out = out.replace(new RegExp(`(${safe})`, 'gi'), '<mark>$1</mark>');
  });
  return out;
}
