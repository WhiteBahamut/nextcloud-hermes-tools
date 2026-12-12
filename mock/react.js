/* Mini-React ESM core for the Desktop-SDK mock harness (mock/desktop.html).
 *
 * Same approach as mock_sdk.js (tiny full-rebuild renderer, hook state keyed by
 * component path) but as a real ES module so it can back the import-map entries
 * "react" and "react/jsx-runtime" that desktop/plugin.js uses. Element shape is
 * the jsx-runtime one: { type, props } with children inside props.children.
 *
 * Exports the hooks desktop/plugin.js imports from "react" (useState/useEffect/
 * useMemo) plus jsx/jsxs/Fragment from "react/jsx-runtime", and the mock-only
 * mount() the harness shell uses as its root.
 */

export const Fragment = Symbol.for("mock.fragment")

export function jsx(type, props, key) {
  return { type, props: props || {}, key: key ?? null }
}
export const jsxs = jsx
export function createElement(type, props) {
  const children = Array.prototype.slice.call(arguments, 2)
  const p = Object.assign({}, props)
  if (children.length === 1) p.children = children[0]
  else if (children.length > 1) p.children = children
  return { type, props: p, key: props && props.key != null ? props.key : null }
}

/* ---------------- tiny react-ish core ---------------- */

let rootContainer = null
let rootComponent = null
let prevInstances = {}
let curInstances = {}
let currentInstance = null
let pendingEffects = []
let renderScheduled = false

export function scheduleRender() {
  if (renderScheduled) return
  renderScheduled = true
  Promise.resolve().then(() => {
    renderScheduled = false
    rerender()
  })
}

function depsChanged(prev, next) {
  if (!prev || !next) return true
  if (prev.length !== next.length) return true
  for (let i = 0; i < next.length; i++) if (prev[i] !== next[i]) return true
  return false
}

export function useState(initial) {
  const inst = currentInstance
  const i = inst.hookIndex++
  if (!(i in inst.hooks)) {
    inst.hooks[i] = typeof initial === "function" ? initial() : initial
  }
  function setState(v) {
    inst.hooks[i] = typeof v === "function" ? v(inst.hooks[i]) : v
    scheduleRender()
  }
  return [inst.hooks[i], setState]
}

export function useEffect(cb, deps) {
  const inst = currentInstance
  const i = inst.hookIndex++
  const slot = inst.hooks[i] || (inst.hooks[i] = { deps: undefined, cleanup: undefined })
  if (depsChanged(slot.deps, deps)) pendingEffects.push({ slot, cb, deps })
}

export function useMemo(cb, deps) {
  const inst = currentInstance
  const i = inst.hookIndex++
  let slot = inst.hooks[i]
  if (!slot || depsChanged(slot.deps, deps)) {
    slot = inst.hooks[i] = { deps, value: cb() }
  }
  return slot.value
}

function flushEffects() {
  const list = pendingEffects
  pendingEffects = []
  for (const e of list) {
    if (e.slot.cleanup) {
      try {
        e.slot.cleanup()
      } catch (err) {
        /* ignore cleanup errors in the mock */
      }
    }
    e.slot.deps = e.deps
    const cleanup = e.cb()
    e.slot.cleanup = typeof cleanup === "function" ? cleanup : undefined
  }
}

/* ---------------- dom rendering ---------------- */

function setProp(el, tag, key, value) {
  if (key === "className") {
    el.setAttribute("class", value)
    return
  }
  if (key === "style" && value && typeof value === "object") {
    Object.assign(el.style, value)
    return
  }
  if (key === "htmlFor") {
    el.setAttribute("for", value)
    return
  }
  if (key.slice(0, 2) === "on" && typeof value === "function") {
    let ev = key.slice(2).toLowerCase()
    // React's onChange on a text input fires per keystroke (the input event)
    if (tag === "input" && ev === "change" && el.type !== "checkbox") ev = "input"
    el["on" + ev] = value
    return
  }
  if (key === "value") {
    el.value = value == null ? "" : value
    return
  }
  if (key === "checked") {
    el.checked = !!value
    return
  }
  if (key === "disabled") {
    el.disabled = !!value
    return
  }
  if (value === true) {
    el.setAttribute(key, "")
    return
  }
  if (value === false || value === null || value === undefined) return
  el.setAttribute(key, String(value))
}

function append(parent, rendered) {
  if (!rendered && rendered !== 0) return
  if (Array.isArray(rendered)) {
    for (const r of rendered) append(parent, r)
    return
  }
  if (Array.isArray(parent)) {
    parent.push(rendered)
    return
  }
  if (rendered.nodeType) parent.appendChild(rendered)
}

function renderNode(node, path) {
  if (node === null || node === undefined || node === false || node === true) return null
  if (typeof node === "string" || typeof node === "number") return document.createTextNode(String(node))
  if (Array.isArray(node)) {
    const out = []
    for (let i = 0; i < node.length; i++) {
      const r = renderNode(node[i], path + "/" + i)
      if (r) append(out, r)
    }
    return out
  }
  const type = node.type
  const props = node.props || {}
  if (type === Fragment) return renderNode(props.children, path + "/f")
  if (typeof type === "function") {
    const inst = prevInstances[path] || { hooks: [], hookIndex: 0 }
    inst.hookIndex = 0
    curInstances[path] = inst
    const prev = currentInstance
    currentInstance = inst
    let out
    try {
      out = type(props)
    } finally {
      currentInstance = prev
    }
    return renderNode(out, path + "/c")
  }
  const el = document.createElement(type)
  for (const key in props) {
    if (key === "children" || key === "key") continue
    setProp(el, type, key, props[key])
  }
  append(el, renderNode(props.children, path + "/k"))
  if (type === "select" && props.value != null) el.value = props.value // after options exist
  return el
}

function rerender() {
  if (!rootContainer || !rootComponent) return
  curInstances = {}
  pendingEffects = []
  // preserve focus across the full rebuild so controlled inputs stay usable
  const active = document.activeElement
  let focus = null
  if (
    active &&
    rootContainer.contains(active) &&
    (active.tagName === "INPUT" || active.tagName === "SELECT" || active.tagName === "TEXTAREA")
  ) {
    focus = {
      tag: active.tagName,
      aria: active.getAttribute("aria-label"),
      cls: active.className,
      start: active.selectionStart,
      end: active.selectionEnd
    }
  }
  const rendered = renderNode(createElement(rootComponent, {}), "")
  const frag = document.createDocumentFragment()
  append(frag, rendered)
  rootContainer.replaceChildren(frag)
  if (focus) {
    const sel = focus.aria
      ? focus.tag.toLowerCase() + '[aria-label="' + focus.aria + '"]'
      : focus.tag.toLowerCase() + "." + String(focus.cls).split(" ")[0]
    const el = rootContainer.querySelector(sel)
    if (el) {
      el.focus()
      try {
        if (focus.start != null && el.setSelectionRange) el.setSelectionRange(focus.start, focus.end)
      } catch (e) {
        /* not a text input — nothing to restore */
      }
    }
  }
  prevInstances = curInstances
  curInstances = {}
  flushEffects()
}

/** Mount a component as the harness root (mock-only extension, not React API). */
export function mount(container, component) {
  rootContainer = container
  rootComponent = component
  rerender()
}
