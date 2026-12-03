/**
 * 轻量 Markdown 渲染器（零依赖，防 XSS，支持流式增量文本）。
 *
 * 支持：标题、加粗/斜体/删除线、行内代码、围栏代码块、无序/有序列表（可嵌套一层以上）、
 * 引用、表格、分割线、链接、换行。
 *
 * 实现要点：先整体做 HTML 转义，再由本模块生成的标签参与结构，因此模型输出里的
 * `<script>` / `onclick=` 等内容不会被执行；链接仅放行 http(s)/mailto/锚点/站内相对路径。
 */

const ESCAPE_MAP = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };

export function escapeHtml(input) {
  return String(input ?? '').replace(/[&<>"']/g, (c) => ESCAPE_MAP[c]);
}

function safeUrl(raw) {
  const url = String(raw || '').trim();
  if (/^(https?:\/\/|mailto:|#|\/)/i.test(url)) return url.replace(/"/g, '%22');
  return '#';
}

/* ------------------------------------------------------------------ 行内 */

function renderInline(text) {
  let s = escapeHtml(text);

  // 行内代码优先占位，避免其中的 * _ 被当作强调
  const codes = [];
  s = s.replace(/`([^`\n]+)`/g, (_m, code) => {
    codes.push(`<code>${code}</code>`);
    return `\u0000C${codes.length - 1}\u0000`;
  });

  // 链接 [text](url)
  s = s.replace(/\[([^\]\n]+)\]\(([^)\s]+)\)/g,
    (_m, label, url) => `<a href="${safeUrl(url)}" target="_blank" rel="noreferrer noopener">${label}</a>`);

  // 强调
  s = s.replace(/\*\*\*([^*\n]+)\*\*\*/g, '<strong><em>$1</em></strong>');
  s = s.replace(/\*\*([^*\n]+)\*\*/g, '<strong>$1</strong>');
  s = s.replace(/__([^_\n]+)__/g, '<strong>$1</strong>');
  s = s.replace(/(^|[^*\w])\*([^*\n]+)\*(?!\*)/g, '$1<em>$2</em>');
  s = s.replace(/~~([^~\n]+)~~/g, '<del>$1</del>');

  // 还原行内代码
  s = s.replace(/\u0000C(\d+)\u0000/g, (_m, i) => codes[Number(i)] ?? '');
  return s;
}

/* ------------------------------------------------------------------ 块级 */

const RE_FENCE = /^\s{0,3}(```+|~~~+)\s*([\w#+.-]*)\s*$/;
const RE_HEADING = /^\s{0,3}(#{1,6})\s+(.*)$/;
const RE_HR = /^\s{0,3}([-*_])(?:\s*\1){2,}\s*$/;
const RE_QUOTE = /^\s{0,3}>\s?/;
const RE_LIST = /^(\s*)([-*+]|\d{1,3}[.)])\s+(.*)$/;
const RE_TABLE_SEP = /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/;

function splitRow(line) {
  return line.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map((c) => c.trim());
}

function alignOf(sep) {
  return splitRow(sep).map((cell) => {
    const left = cell.startsWith(':');
    const right = cell.endsWith(':');
    if (left && right) return 'center';
    if (right) return 'right';
    if (left) return 'left';
    return '';
  });
}

function renderTable(lines, start) {
  const header = splitRow(lines[start]);
  const align = alignOf(lines[start + 1]);
  const rows = [];
  let i = start + 2;
  while (i < lines.length && lines[i].includes('|') && lines[i].trim()) {
    rows.push(splitRow(lines[i]));
    i += 1;
  }
  const cell = (tag, text, idx) => {
    const a = align[idx] ? ` style="text-align:${align[idx]}"` : '';
    return `<${tag}${a}>${renderInline(text)}</${tag}>`;
  };
  let html = '<div class="md-table-wrap"><table><thead><tr>';
  html += header.map((c, k) => cell('th', c, k)).join('');
  html += '</tr></thead><tbody>';
  html += rows.map((r) => `<tr>${header.map((_c, k) => cell('td', r[k] ?? '', k)).join('')}</tr>`).join('');
  html += '</tbody></table></div>';
  return [html, i];
}

function renderList(lines, start) {
  const first = lines[start].match(RE_LIST);
  const baseIndent = first[1].replace(/\t/g, '  ').length;
  const ordered = /\d/.test(first[2]);
  let html = ordered ? '<ol>' : '<ul>';
  let i = start;

  while (i < lines.length) {
    const m = lines[i].match(RE_LIST);
    if (!m) {
      // 宽松列表：允许列表项之间夹空行（模型输出常见），仍算同一个列表
      let j = i;
      while (j < lines.length && !lines[j].trim()) j += 1;
      const nm = j < lines.length ? lines[j].match(RE_LIST) : null;
      if (j > i && nm
        && nm[1].replace(/\t/g, '  ').length >= baseIndent
        && /\d/.test(nm[2]) === ordered) {
        i = j;
        continue;
      }
      break;
    }
    const indent = m[1].replace(/\t/g, '  ').length;
    if (indent < baseIndent) break;
    if (indent > baseIndent) {
      const [sub, next] = renderList(lines, i);
      html = html.replace(/<\/li>$/, `${sub}</li>`);
      i = next;
      continue;
    }
    if (/\d/.test(m[2]) !== ordered) break;

    let content = m[3];
    i += 1;
    // 续行：缩进的后续文本并入同一条
    while (i < lines.length && lines[i].trim() && !RE_LIST.test(lines[i])) {
      if (!/^\s{2,}/.test(lines[i])) break;
      content += `\n${lines[i].trim()}`;
      i += 1;
    }
    const body = renderInline(content).replace(/\n/g, '<br>');
    html += `<li>${body}</li>`;
  }
  html += ordered ? '</ol>' : '</ul>';
  return [html, i];
}

function renderBlocks(lines, depth = 0) {
  const out = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];

    if (!line.trim()) { i += 1; continue; }

    // 已渲染的代码块占位
    const ph = line.trim().match(/^\u0000B(\d+)\u0000$/);
    if (ph) { out.push(codeBlocks[Number(ph[1])] ?? ''); i += 1; continue; }

    if (RE_HR.test(line)) { out.push('<hr>'); i += 1; continue; }

    const h = line.match(RE_HEADING);
    if (h) {
      const level = Math.min(h[1].length, 6);
      out.push(`<h${level}>${renderInline(h[2].trim())}</h${level}>`);
      i += 1;
      continue;
    }

    if (RE_QUOTE.test(line) && depth < 4) {
      const buf = [];
      while (i < lines.length && RE_QUOTE.test(lines[i])) {
        buf.push(lines[i].replace(RE_QUOTE, ''));
        i += 1;
      }
      out.push(`<blockquote>${renderBlocks(buf, depth + 1)}</blockquote>`);
      continue;
    }

    if (line.includes('|') && i + 1 < lines.length && RE_TABLE_SEP.test(lines[i + 1]) && lines[i + 1].includes('-')) {
      const [html, next] = renderTable(lines, i);
      out.push(html);
      i = next;
      continue;
    }

    if (RE_LIST.test(line)) {
      const [html, next] = renderList(lines, i);
      out.push(html);
      i = next;
      continue;
    }

    // 段落：连续非空且非块级起始
    const buf = [];
    while (i < lines.length && lines[i].trim()) {
      const cur = lines[i];
      if (RE_HEADING.test(cur) || RE_HR.test(cur) || RE_QUOTE.test(cur) || RE_LIST.test(cur)) break;
      if (cur.trim().match(/^\u0000B\d+\u0000$/)) break;
      if (cur.includes('|') && i + 1 < lines.length && RE_TABLE_SEP.test(lines[i + 1]) && lines[i + 1].includes('-')) break;
      buf.push(cur);
      i += 1;
    }
    if (buf.length) out.push(`<p>${renderInline(buf.join('\n')).replace(/\n/g, '<br>')}</p>`);
  }

  return out.join('');
}

let codeBlocks = [];

/** 把 Markdown 源码渲染为安全 HTML 字符串。 */
export function renderMarkdown(source) {
  if (!source) return '';
  codeBlocks = [];
  let text = String(source).replace(/\r\n?/g, '\n');

  // 抽出围栏代码块（未闭合的也照常渲染，保证流式过程不吞内容）
  text = text.replace(/(^|\n)[ \t]{0,3}(```+|~~~+)[ \t]*([\w#+.-]*)[ \t]*\n([\s\S]*?)(?:\n[ \t]{0,3}\2[ \t]*(?=\n|$)|$)/g,
    (_m, lead, _fence, lang, code) => {
      const cls = lang ? ` class="language-${escapeHtml(lang)}"` : '';
      codeBlocks.push(`<pre class="md-pre"><code${cls}>${escapeHtml(code.replace(/\n$/, ''))}</code></pre>`);
      return `${lead}\u0000B${codeBlocks.length - 1}\u0000`;
    });

  // 单独处理残留的行首围栏行（例如流式中途只有 ``` 还没内容）
  text = text.replace(/^\s{0,3}(```+|~~~+)[\w#+.-]*\s*$/gm, '');

  const html = renderBlocks(text.split('\n'));
  codeBlocks = [];
  return html;
}

export default renderMarkdown;
