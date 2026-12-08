// 统一 API 客户端：错误归一化 + SSE 流式解析
const params = new URLSearchParams(location.search);
const override = params.get('api') || localStorage.getItem('qb.api_base') || '';
// 开发态走 vite 代理（同源）；单独部署时可用 ?api=http://host:8000 指定后端
export const API_BASE = override ? override.replace(/\/$/, '') : '';

export class ApiError extends Error {
  constructor(message, status) {
    super(message);
    this.status = status;
  }
}

async function request(path, { method = 'GET', body, raw, headers = {} } = {}) {
  const opts = { method, headers: { ...headers } };
  if (raw !== undefined) opts.body = raw;
  else if (body !== undefined) {
    opts.headers['Content-Type'] = 'application/json';
    opts.body = JSON.stringify(body);
  }
  let res;
  try {
    res = await fetch(`${API_BASE}${path}`, opts);
  } catch (e) {
    throw new ApiError('无法连接后端服务，请确认后端已启动（默认 8000 端口）', 0);
  }
  if (!res.ok) {
    let detail = `请求失败（${res.status}）`;
    try {
      const data = await res.json();
      detail = Array.isArray(data.detail) ? data.detail.map((d) => d.msg || d).join('；') : (data.detail || detail);
    } catch (e) { /* 保持默认提示 */ }
    throw new ApiError(detail, res.status);
  }
  if (res.status === 204) return null;
  return res.json();
}

export const api = {
  meta: (exam = '') => request(`/api/meta${exam ? `?exam=${encodeURIComponent(exam)}` : ''}`),
  health: () => request('/api/health'),
  aiCapabilities: () => request('/api/ai/capabilities'),
  overview: (exam = '') => request(`/api/stats/overview${exam ? `?exam=${encodeURIComponent(exam)}` : ''}`),
  knowledge: (exam = '') => request(`/api/stats/knowledge${exam ? `?exam=${encodeURIComponent(exam)}` : ''}`),
  partialQuestions: (limit = 200) => request(`/api/stats/partial?limit=${limit}`),
  wrong: (limit = 200, kp = '', exam = '') => request(
    `/api/stats/wrong?limit=${limit}${kp ? `&kp=${encodeURIComponent(kp)}` : ''}`
    + `${exam ? `&exam=${encodeURIComponent(exam)}` : ''}`,
  ),
  questions: (query) => request(`/api/questions?${new URLSearchParams(query)}`),
  question: (id, reveal = 1) => request(`/api/questions/${id}?reveal=${reveal}`),
  searchQuestions: (q, limit = 20, type = '') => request(
    `/api/questions/search?q=${encodeURIComponent(q)}&limit=${limit}${type ? `&type=${encodeURIComponent(type)}` : ''}`,
  ),
  questionsBatch: (ids, reveal = 1) => request(
    `/api/questions/batch?ids=${encodeURIComponent(ids.join(','))}&reveal=${reveal}`,
  ),
  bookmark: (id, on) => request(`/api/questions/${id}/bookmark`, { method: on ? 'POST' : 'DELETE' }),
  createSession: (payload) => request('/api/sessions', { method: 'POST', body: payload }),
  session: (id) => request(`/api/sessions/${id}`),
  sessions: (limit = 20, allExams = 0) => request(`/api/sessions?limit=${limit}&all_exams=${allExams}`),
  finishSession: (id, durationMs = 0) => request(`/api/sessions/${id}/finish`, {
    method: 'POST', body: { duration_ms: Math.max(0, Math.round(durationMs || 0)) },
  }),
  sessionReport: (id) => request(`/api/sessions/${id}/report`),
  retrySession: (id) => request(`/api/sessions/${id}/retry`, { method: 'POST' }),
  attempt: (payload) => request('/api/attempts', { method: 'POST', body: payload }),
  batchAttempt: (payload) => request('/api/attempts/batch', { method: 'POST', body: payload }),
  exams: () => request('/api/exams'),
  createExam: (body) => request('/api/exams', { method: 'POST', body }),
  updateExam: (id, body) => request(`/api/exams/${id}`, { method: 'PUT', body }),
  deleteExam: (id) => request(`/api/exams/${id}`, { method: 'DELETE' }),
  activateExam: (id) => request(`/api/exams/${id}/activate`, { method: 'POST' }),
  generateQuestions: (id, body) => request(`/api/exams/${id}/generate`, { method: 'POST', body }),
  tags: () => request('/api/questions/tags'),
  saveNote: (id, content) => request(`/api/questions/${id}/note`, { method: 'PUT', body: { content } }),
  saveTags: (id, content) => request(`/api/questions/${id}/tags`, { method: 'PUT', body: { content } }),
  aiConfig: () => request('/api/ai/config'),
  saveAiConfig: (payload) => request('/api/ai/config', { method: 'PUT', body: payload }),
  testAi: (payload) => request('/api/ai/test', { method: 'POST', body: payload || {} }),
  models: () => request('/api/ai/models'),
  profiles: () => request('/api/ai/profiles'),
  createProfile: (body) => request('/api/ai/profiles', { method: 'POST', body }),
  updateProfile: (id, body) => request(`/api/ai/profiles/${id}`, { method: 'PUT', body }),
  deleteProfile: (id) => request(`/api/ai/profiles/${id}`, { method: 'DELETE' }),
  activateProfile: (id) => request(`/api/ai/profiles/${id}/activate`, { method: 'POST' }),
  testProfile: (id) => request(`/api/ai/profiles/${id}/test`, { method: 'POST' }),
  feedback: (status = '') => request(`/api/feedback${status ? `?status=${status}` : ''}`),
  sendFeedback: (body) => request('/api/feedback', { method: 'POST', body }),
  updateFeedback: (id, status) => request(`/api/feedback/${id}`, { method: 'PATCH', body: { status } }),
  deleteFeedback: (id) => request(`/api/feedback/${id}`, { method: 'DELETE' }),
  editQuestion: (id, body) => request(`/api/questions/${id}`, { method: 'PUT', body }),
  deleteQuestion: (id) => request(`/api/questions/${id}`, { method: 'DELETE' }),
  extractFile: (file) => request(`/api/extract?filename=${encodeURIComponent(file.name)}`, {
    method: 'POST', raw: file, headers: { 'Content-Type': 'application/octet-stream' },
  }),
  importBank: (file, exam = '') => request(
    `/api/import?filename=${encodeURIComponent(file.name)}${exam ? `&exam=${encodeURIComponent(exam)}` : ''}`,
    { method: 'POST', raw: file, headers: { 'Content-Type': 'application/octet-stream' } },
  ),
  imports: () => request('/api/imports'),
};

/**
 * 调用后端 AI 流式接口。
 * handlers: onStart / onReasoning / onContent / onFallback / onNotice / onError / onDone / signal
 * signal 为 AbortController.signal，中途取消会触发 onAbort。
 */
export async function streamAI(path, body, handlers = {}) {
  const { signal } = handlers;
  let res;
  try {
    res = await fetch(`${API_BASE}${path}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      signal,
    });
  } catch (e) {
    if (e?.name === 'AbortError') handlers.onAbort?.();
    else handlers.onError?.('无法连接后端服务');
    return;
  }
  if (!res.ok || !res.body) {
    handlers.onError?.(res.ok ? '当前浏览器不支持流式响应' : `AI 接口异常（${res.status}）`);
    return;
  }
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const chunks = buffer.split('\n\n');
      buffer = chunks.pop() || '';
      for (const chunk of chunks) {
        const line = chunk.trim();
        if (!line.startsWith('data:')) continue;
        let payload;
        try { payload = JSON.parse(line.slice(5).trim()); } catch (e) { continue; }
        switch (payload.type) {
          case 'start': handlers.onStart?.(payload); break;
          case 'reasoning': handlers.onReasoning?.(payload.text || ''); break;
          case 'content': handlers.onContent?.(payload.text || ''); break;
          case 'fallback': handlers.onFallback?.(payload.text || '', payload.hint || ''); break;
          case 'notice': handlers.onNotice?.(payload.text || ''); break;
          case 'error': handlers.onError?.(payload.message || 'AI 调用失败', payload.detail || ''); break;
          case 'done': handlers.onDone?.(payload); break;
          default: break;
        }
      }
    }
  } catch (e) {
    if (e?.name === 'AbortError') handlers.onAbort?.();
    else handlers.onError?.('流式读取中断');
  }
}
