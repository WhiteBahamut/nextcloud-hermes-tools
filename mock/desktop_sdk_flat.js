/* Mock of `@hermes/plugin-sdk` for LOCAL testing of desktop/plugin.js — not shipped.
 *
 * Served at /mock/desktop_sdk.js and wired in via the import map in
 * mock/desktop.html, so `import … from '@hermes/plugin-sdk'` in the REAL
 * desktop/plugin.js resolves here, unmodified.
 *
 * Implements, over the mini-React in mock/react.js:
 *   - area constants (ROUTES_AREA, SIDEBAR_NAV_AREA, …)
 *   - host.state.* as nanostores-style atoms + useValue subscription
 *   - host.notify → the harness toast area (host.state.toasts atom)
 *   - host.request → JSON-RPC stub returning canned data
 *   - minimal React Query: queryClient + useQuery/useMutation/useQueryClient
 *     over fetch, with invalidateQueries re-running matching queryFns
 *   - ui.* kit rendered as ds-* elements (styled in desktop.html)
 *   - makePluginCtx(): the scoped PluginContext register() receives —
 *     register/registerMany collect contributions, rest() wraps fetch against
 *     the SAME /api/plugins/<id>/ namespace mock_server.py already serves,
 *     socket() is a POLLING fallback (stdlib mock server cannot do WebSocket;
 *     ?nosocket=1 on the harness makes it a no-op to test the plugin's fallback),
 *     storage() is localStorage under hermes.plugin.<id>.*, the rest stubbed.
 *
 * Deliberately stubbed (the plugin must tolerate these being inert):
 * ctx.socket real WS, ctx.preview, ctx.pet, ctx.os, ctx.onRequest, runAction.
 */

import { useState, useEffect, jsx, scheduleRender } from "./react.js"

/* Base path injected by mock_server.py into the harness HTML (window.__MOCK_BASE__),
 * "" at the root; prepended to absolute API paths so --base-path works. */
const MOCK_BASE = (typeof window !== "undefined" && window.__MOCK_BASE__) || ""

/* ---------------- area constants ---------------- */

export const PANES_AREA = "panes"
export const ROUTES_AREA = "routes"
export const SIDEBAR_NAV_AREA = "sidebar.nav"
export const SIDEBAR_NAV_PREFS_AREA = "sidebarNav.prefs"
export const STATUSBAR_AREAS = { left: "statusBar.left", right: "statusBar.right" }
export const TITLEBAR_AREAS = { left: "titleBar.left", center: "titleBar.center", right: "titleBar.right" }
export const PALETTE_AREA = "palette"
export const KEYBINDS_AREA = "keybinds"
export const THEMES_AREA = "themes"
export const SETTINGS_PLUGINS_AREA = "settings.plugins"

/* ---------------- nanostores-style atoms ---------------- */

export function atom(value) {
  const listeners = new Set()
  return {
    get: () => value,
    set(v) {
      value = v
      for (const l of listeners) l()
    },
    listen(l) {
      listeners.add(l)
      return () => listeners.delete(l)
    }
  }
}

export function computed(fn, deps) {
  const a = atom(fn(...deps.map((d) => d.get())))
  for (const d of deps) d.listen(() => a.set(fn(...deps.map((x) => x.get()))))
  return a
}

export function useValue(a) {
  const [, force] = useState(0)
  useEffect(() => (a && typeof a.listen === "function" ? a.listen(() => force((x) => x + 1)) : undefined), [a])
  return a.get()
}

export function haptic() {}

function cn() {
  const out = []
  for (let i = 0; i < arguments.length; i++) if (arguments[i]) out.push(arguments[i])
  return out.join(" ")
}

/* ---------------- host ---------------- */

let toastSeq = 0

const profileAtom = atom("default")
const toastsAtom = atom([])
const routeAtom = atom(null) // set by the harness shell when the user navigates

export const host = {
  state: {
    profile: profileAtom,
    focusedSessionProfile: profileAtom,
    gateway: atom("connected"),
    model: atom("mock-model"),
    agent: atom("mock-agent"),
    viewport: { narrow: false },
    toasts: toastsAtom,
    route: routeAtom
  },
  notify(toast) {
    const t = typeof toast === "string" ? { kind: "info", message: toast } : toast
    const entry = Object.assign({ kind: "info", message: String((t && t.message) || t) }, t, { id: ++toastSeq })
    toastsAtom.set(toastsAtom.get().concat([entry]))
    setTimeout(() => {
      toastsAtom.set(toastsAtom.get().filter((x) => x.id !== entry.id))
    }, 3500)
  },
  notifyError(message) {
    host.notify({ kind: "error", message })
  },
  navigate(path) {
    routeAtom.set(path)
    scheduleRender()
  },
  /* JSON-RPC stub: the mock has no gateway; return canned envelopes. */
  async request(method, params) {
    return { ok: true, method, params: params || {}, result: null }
  },
  onEvent() {
    return () => {}
  }
}

/* ---------------- minimal React Query over fetch ---------------- */

const cache = new Map() // JSON key -> { status, data, error, listeners, queryFn, fetch, started }

function makeEntry(key, queryFn) {
  const e = {
    key,
    status: "pending",
    data: undefined,
    error: undefined,
    listeners: new Set(),
    queryFn,
    started: false
  }
  e.fetch = () => {
    e.status = "pending"
    for (const l of e.listeners) l()
    Promise.resolve()
      .then(() => e.queryFn())
      .then(
        (data) => {
          e.data = data
          e.error = undefined
          e.status = "success"
          for (const l of e.listeners) l()
        },
        (err) => {
          e.error = err
          e.status = "error"
          for (const l of e.listeners) l()
        }
      )
  }
  return e
}

export const queryClient = {
  invalidateQueries({ queryKey } = {}) {
    const prefix = JSON.stringify(queryKey || [])
    for (const e of cache.values()) {
      if (!queryKey || e.key === prefix || e.key.startsWith(prefix.slice(0, -1))) {
        e.started = true
        e.fetch()
      }
    }
  },
  getQueryData(queryKey) {
    const e = cache.get(JSON.stringify(queryKey))
    return e && e.data
  },
  clear() {
    cache.clear()
  }
}

export function useQuery({ queryKey, queryFn }) {
  const key = JSON.stringify(queryKey)
  const [, force] = useState(0)
  useEffect(() => {
    let e = cache.get(key)
    if (!e) {
      e = makeEntry(key, queryFn)
      cache.set(key, e)
    }
    e.queryFn = queryFn // latest closure (profile-scoped queryKey changes key anyway)
    e.listeners.add(force)
    if (!e.started) {
      e.started = true
      e.fetch()
    }
    return () => e.listeners.delete(force)
  }, [key])
  const e = cache.get(key)
  return {
    data: e && e.data,
    error: e && e.error,
    isLoading: !e || e.status === "pending",
    refetch: () => e && e.fetch()
  }
}

export function useMutation({ mutationFn, onSuccess, onError }) {
  const [state, setState] = useState({ isPending: false, variables: null })
  const mutate = (variables) => {
    setState({ isPending: true, variables })
    Promise.resolve()
      .then(() => mutationFn(variables))
      .then(
        (data) => {
          setState({ isPending: false, variables })
          if (onSuccess) onSuccess(data, variables)
        },
        (err) => {
          setState({ isPending: false, variables })
          if (onError) onError(err, variables)
        }
      )
  }
  return Object.assign({}, state, { mutate })
}

export function useQueryClient() {
  return queryClient
}

/* ---------------- ui kit (ds-* elements styled in desktop.html) ---------------- */

function passthrough(tag, baseClass) {
  return function (props) {
    const p = {}
    for (const k in props) if (k !== "children" && k !== "key") p[k] = props[k]
    p.className = (baseClass + (props.className ? " " + props.className : "")).trim()
    p.children = props.children
    return jsx(tag, p)
  }
}

function Button(props) {
  const p = {}
  for (const k in props) if (k !== "children" && k !== "key") p[k] = props[k]
  p.className = ("ds-btn" + (props.className ? " " + props.className : "")).trim()
  if (!p.type) p.type = "button"
  p.children = props.children
  return jsx("button", p)
}

function Badge(props) {
  const p = {}
  for (const k in props) if (k !== "children" && k !== "key") p[k] = props[k]
  p.className = ("ds-badge" + (props.className ? " " + props.className : "")).trim()
  p.children = props.children
  return jsx("span", p)
}

function Input(props) {
  const p = {}
  for (const k in props) if (k !== "children" && k !== "key") p[k] = props[k]
  p.className = ("ds-input" + (props.className ? " " + props.className : "")).trim()
  if (!p.type) p.type = "text"
  p.children = props.children
  return jsx("input", p)
}

const SearchField = Input

function toggleInput(props) {
  return jsx("input", {
    type: "checkbox",
    className: "ds-switch" + (props.className ? " " + props.className : ""),
    checked: !!props.checked,
    disabled: !!props.disabled,
    "aria-label": props["aria-label"],
    onChange: (e) => {
      if (props.onCheckedChange) props.onCheckedChange(e.target.checked)
    }
  })
}

const Switch = toggleInput
const Checkbox = toggleInput

const Skeleton = passthrough("div", "ds-skeleton")
const Card = passthrough("div", "ds-card")
const CardHeader = passthrough("div", "ds-card-header")
const CardTitle = passthrough("div", "ds-card-title")
const CardContent = passthrough("div", "ds-card-content")

export { Button }
export { Badge }
export { Input }
export { SearchField }
export { Switch }
export { Checkbox }
export { Skeleton }
export { Card }
export { CardHeader }
export { CardTitle }
export { CardContent }
export { cn }


/* ---------------- plugin ctx (what register(ctx) receives) ---------------- */

/** Build the scoped PluginContext mock for one plugin. Contributions land on ctx.contributions. */
export function makePluginCtx({ pluginId, nosocket = false } = {}) {
  const apiBase = MOCK_BASE + "/api/plugins/" + pluginId
  const contributions = []
  const disposers = []
  const storagePrefix = "hermes.plugin." + pluginId + "."

  const ctx = {
    source: "plugin:" + pluginId,
    contributions,
    register(c) {
      const namespaced = Object.assign({}, c, { id: pluginId + ":" + c.id, source: ctx.source })
      contributions.push(namespaced)
      return () => {
        const i = contributions.indexOf(namespaced)
        if (i !== -1) contributions.splice(i, 1)
      }
    },
    registerMany(cs) {
      const disposers = cs.map((c) => ctx.register(c))
      return () => disposers.forEach((d) => d())
    },
    /* REST to the plugin's own backend namespace — the SAME /api/plugins/<id>/
     * routes mock_server.py serves (real route logic, single source of truth). */
    rest(path, opts) {
      opts = opts || {}
      /* scope the request to the active profile (?profile=), like the host does */
      if (path.indexOf("?") === -1) {
        const profile = (host.state.profile && host.state.profile.get()) || "default"
        path = path + "?profile=" + encodeURIComponent(profile)
      }
      return fetch(apiBase + path, opts).then(async (r) => {
        const text = await r.text()
        let body
        try {
          body = JSON.parse(text)
        } catch (e) {
          body = text
        }
        if (!r.ok) {
          const detail = body && typeof body === "object" && body.detail ? body.detail : r.status + " " + r.statusText
          const err = new Error(r.status + ": " + detail)
          err.status = r.status
          throw err
        }
        return body
      })
    },
    /* No WebSocket in a stdlib mock server: polling fallback. ?nosocket=1 makes
     * this a no-op disposer so the plugin's no-socket path is exercisable. */
    socket(path, onMessage) {
      if (nosocket) return () => {}
      const timer = setInterval(() => {
        ctx.rest(path).then(
          (d) => onMessage(d),
          () => {}
        )
      }, 5000)
      return () => clearInterval(timer)
    },
    onEvent() {
      return () => {}
    },
    onRequest() {
      return () => {}
    },
    onDispose(fn) {
      disposers.push(fn)
    },
    setTimeout(fn, ms) {
      const t = setTimeout(fn, ms)
      return () => clearTimeout(t)
    },
    setInterval(fn, ms) {
      const t = setInterval(fn, ms)
      return () => clearInterval(t)
    },
    addEventListener(target, type, listener, options) {
      target.addEventListener(type, listener, options)
      return () => target.removeEventListener(type, listener, options)
    },
    runAction: async () => ({ ok: false, reason: "unavailable in mock" }),
    i18n: { register: () => () => {} },
    os: {},
    pet: {},
    preview: {},
    /* Plugin-scoped JSON persistence over localStorage (hermes.plugin.<id>.*). */
    storage: {
      getItem(key) {
        try {
          const raw = localStorage.getItem(storagePrefix + key)
          return raw == null ? null : JSON.parse(raw)
        } catch (e) {
          return null
        }
      },
      setItem(key, value) {
        try {
          localStorage.setItem(storagePrefix + key, JSON.stringify(value))
        } catch (e) {
          /* private mode — ignore */
        }
      },
      removeItem(key) {
        try {
          localStorage.removeItem(storagePrefix + key)
        } catch (e) {
          /* ignore */
        }
      }
    }
  }
  return ctx
}
