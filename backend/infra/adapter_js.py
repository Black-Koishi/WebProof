"""浏览器注入脚本与元素枚举常量（从 browser_adapter 抽出）。

独立成模块：这些是纯 JS 常量，与 BrowserAdapter 的执行逻辑解耦，
单独维护更清晰（枚举与执行共用，保证 index 语义一致）。
"""

# 枚举/执行共用的交互元素选择器（白名单基础；完整判定见 _INIT_JS 的 __agentCollect）
_SEL = 'button, a, input, select, textarea, label, img, [role]'

# 页面加载前注入：①监听器追踪（任何被 JS 绑定事件的元素都可操作，
# 不限 tag）②通用可交互元素收集（白名单 + 事件属性/tabindex/contenteditable/
# draggable/监听器标记）——执行与枚举共用同一收集逻辑，保证 index 一致
_INIT_JS = """
window.__agentListeners = new WeakSet();
const __origAdd = EventTarget.prototype.addEventListener;
EventTarget.prototype.addEventListener = function(type, ...rest) {
  try {
    if (typeof type === 'string' &&
        ['click','mousedown','mouseup','dblclick','input','change','submit',
         'keydown','keyup','focus','dragstart','drop','pointerdown',
         'touchstart','contextmenu','mouseover','mouseenter'].includes(type) &&
        this instanceof Element) {
      window.__agentListeners.add(this);
    }
  } catch (e) {}
  return __origAdd.call(this, type, ...rest);
};
window.__agentCollect = function(sel) {
  const els = [];
  const seen = new Set();
  document.querySelectorAll(sel).forEach((el) => { seen.add(el); els.push(el); });
  const skip = new Set(['script','style','meta','link','br','hr','noscript',
                        'template','title','head','html','body']);
  document.querySelectorAll('body *').forEach((el) => {
    if (seen.has(el) || skip.has(el.tagName.toLowerCase())) return;
    // 任意内联事件属性（onclick/oncontextmenu/onkeydown…）→ 可交互
    let hasInlineHandler = false;
    for (const a of el.attributes) {
      if (a.name.startsWith('on')) { hasInlineHandler = true; break; }
    }
    if (hasInlineHandler || el.hasAttribute('tabindex') ||
        el.hasAttribute('contenteditable') ||
        el.getAttribute('draggable') === 'true' ||
        (window.__agentListeners && window.__agentListeners.has(el))) {
      els.push(el);
    }
  });
  return els;
};
"""

# 枚举当前页面所有可交互元素（click/input/hover 使用同一份枚举逻辑，保证 index 语义一致）
_ENUM_JS = """
() => {
  const sel = '__SEL__';
  const out = [];
  // 图标按钮识别：元素无文字时，取 CSS content/background-image 的图片文件名
  // 作为标识（如 left-arrow.png -> "left-arrow"，send.png -> "send"）。
  // 纯图标按钮（返回/发送/搜索等）在 DOM 里是空 span，没有这个 fallback
  // Agent 看到的是一堆无法区分的空元素。
  const iconName = (el) => {
    try {
      const cs = getComputedStyle(el);
      for (const v of [cs.content, cs.backgroundImage]) {
        const m = /url\\(["']?([^"')]+)["']?\\)/.exec(v || '');
        if (m && m[1] && m[1] !== 'none') {
          return m[1].split('/').pop().replace(/\\.(png|jpe?g|gif|svg|webp|ico)$/i, '');
        }
      }
    } catch (e) {}
    return '';
  };
  // 冻结本次观察对应的元素对象。动作执行必须使用这份数组，不能重新
  // 枚举 DOM 后继续沿用旧 index，否则页面重排时可能操作到另一个元素。
  const currentElements = window.__agentCollect(sel);
  window.__agentCurrentElements = currentElements;
  currentElements.forEach((el, i) => {
    const r = el.getBoundingClientRect();
    const parent = el.closest('li, tr') || el.parentElement;
    const cs = getComputedStyle(el);
    const visible = !!(r.width || r.height || el.getClientRects().length) &&
      cs.display !== 'none' && cs.visibility !== 'hidden' &&
      cs.visibility !== 'collapse' && Number.parseFloat(cs.opacity || '1') > 0;
    const labelText = el.labels ? [...el.labels].map(x => (x.innerText || '').trim()).join(' ') : '';
    const accessibleName = (el.getAttribute('aria-label') || labelText ||
      el.getAttribute('alt') || el.getAttribute('title') || (el.innerText || '').trim() ||
      el.value || el.getAttribute('placeholder') || '').slice(0, 120);
    out.push({
      index: i,
      tag: el.tagName.toLowerCase(),
      type: el.getAttribute('type') || '',
      role: el.getAttribute('role') || el.tagName.toLowerCase(),
      text: (el.getAttribute('aria-label') || el.getAttribute('alt') || el.value ||
             el.getAttribute('placeholder') ||
             (el.innerText || '').trim() || (el.textContent || '').trim() ||
             iconName(el)).slice(0, 80),
      placeholder: el.getAttribute('placeholder') || '',
      accessible_name: accessibleName,
      bbox: {
        x: +r.x.toFixed(1), y: +r.y.toFixed(1),
        width: +r.width.toFixed(1), height: +r.height.toFixed(1)
      },
      styles: {
        color: cs.color,
        background_color: cs.backgroundColor,
        border_color: cs.borderColor,
        display: cs.display,
        position: cs.position
      },
      visible: visible,
      enabled: !el.disabled,
      checked: (el.type === 'checkbox' || el.type === 'radio') ? !!el.checked : null,
      parent_text: parent ? ((parent.innerText || '').trim()).slice(0, 60) : '',
      options: el.tagName.toLowerCase() === 'select'
        ? [...el.options].map(o => ({ value: o.value, text: o.text, selected: o.selected }))
        : [],
      viewport: (() => {
        const vh = window.innerHeight;
        const cy = r.top + r.height / 2;
        if (cy < -vh || cy > vh * 2) return 'far';
        if (cy < 0 || cy > vh) return 'near';
        return 'in';
      })()
    });
  });
  return out;
}
"""
