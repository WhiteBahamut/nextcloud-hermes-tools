/**
 * nextcloud-tools — Hermes Desktop / gateway Webapp page (Desktop Plugin SDK).
 *
 * Unified-package mode: the Electron shell copies this file from
 * <plugin>/desktop/plugin.js to $HERMES_HOME/desktop-plugins/nextcloud-tools/
 * (beside a .hermes-package.json marker) and loads it through the same disk
 * pipeline — no build step, loaded uncompiled, hot-reloaded on save.
 * Opt-in: the desktop half ships disabled until toggled in
 * Capabilities → Plugins (the Python half stays gated per profile by
 * plugins.enabled in config.yaml).
 *
 * Docs (verified against the published guides):
 *  - https://hermes-agent.nousresearch.com/docs/developer-guide/desktop-plugin-sdk
 *      ("Two delivery modes", "One package, both SDKs", "The plugin contract",
 *       "Contribution areas — the cookbook": ROUTES_AREA data { path } + render,
 *       SIDEBAR_NAV_AREA data { path, label, codicon }; "No JSX, no build":
 *       jsx()/jsxs() from react/jsx-runtime; the only importable specifiers are
 *       '@hermes/plugin-sdk', 'react', 'react/jsx-runtime'.
 *  - https://hermes-agent.nousresearch.com/docs/user-guide/desktop (Webapp section)
 *  - https://github.com/NousResearch/hermes-example-plugins (reference plugins)
 *  - https://hermes-agent.nousresearch.com/docs/user-guide/features/extending-the-dashboard
 *      (legacy web-dashboard SDK this page replaces; only the backend
 *       /api/plugins/<id> namespace is shared between the two SDKs)
 *
 * Backend: dashboard/plugin_api.py is UNCHANGED — ctx.rest() reaches the same
 * /api/plugins/nextcloud-tools/ namespace. Wire contract (never rename one side):
 *   GET /tools                     -> {"tools": [{"name", "description", "parameters",
 *                                             "endpoint", "returns", "example", "errors",
 *                                             "gate", "enabled", "guarded"}]}
 *                                      (description/parameters live from schemas.py;
 *                                      endpoint/returns/example/errors from schemas.DOCS
 *                                      — the API-reference sections of the doc panel.
 *                                      Older backends may omit them; render defensively.)
 *   PUT /tools/{name}              body {"enabled": bool}
 *   PUT /tools/{name}/guardrails    body {"enabled": bool}   (enabled = gate ON)
 *
 * Profile scoping: this plugin is installed in multiple Hermes profiles. The
 * desktop half is app-level, but ctx.rest is profile-aware — it talks to the
 * connected (active) profile's backend, never another account. The page reads
 * the active profile from host.state and shows it on every screen; switching
 * profile changes the query key and refetches. Never pass ?profile= explicitly
 * (the webapp HTTP API does not scope that parameter safely).
 *
 * Styling: only GUARANTEED-COMPILED host utility classes as className tokens
 * (the host blob-imports this file and its Tailwind v4 build scans only the
 * host's own source — the allowlist lives in mock/host_classes.txt), plus
 * inline style= props for layout-critical values that reference only
 * var(--ui-*) / var(--dt-*) tokens, color-mix() of those tokens, or plain
 * lengths — never a color literal. host.state.viewport drives a narrow
 * stacked row layout below 640px. Font floor 0.75rem (text-xs), so the page
 * renders natively in both desktop shells and the browser webapp.
 * Toasts go through host.notify.
 */

import {
  ROUTES_AREA,
  SIDEBAR_NAV_AREA,
  host,
  cn,
  Badge as UiBadge,
  Button as UiButton,
  Checkbox as UiCheckbox,
  Input as UiInput,
  SearchField as UiSearchField,
  Skeleton as UiSkeleton,
  Switch as UiSwitch,
  useQuery,
  useMutation,
  useQueryClient,
  useValue
} from '@hermes/plugin-sdk'
import { useEffect, useMemo, useState } from 'react'
import { jsx, jsxs } from 'react/jsx-runtime'

/* ---------- ui kit with native-element fallbacks (older SDKs) ----------
 * NOTE: the SDK exports the components as FLAT named exports
 * (Button, Badge, …), not under a `ui.*` namespace — the runtime loader
 * builds its shim from the module's own export names, so importing a
 * non-existent `ui` binding fails the whole module at import time
 * ("doesn't provide an export named: 'ui'"). The `|| 'tag'` fallbacks
 * below still guard older hosts that lack a given component. */

const Button = UiButton || 'button'
const Badge = UiBadge || 'span'
const Input = UiInput || 'input'
const SearchField = UiSearchField || Input
const Skeleton = UiSkeleton || 'div'
const Toggle = UiSwitch || UiCheckbox || 'input'

const API_NOTE = '/api/plugins/nextcloud-tools (via ctx.rest)'

/* Ordered [id, name-prefix, label]; first prefix match wins, else "other". */
const CATEGORIES = [
  ['files', 'nc_file_', 'Files'],
  ['search', 'nc_search', 'Search'],
  ['shares', 'nc_share_', 'Shares'],
  ['talk', 'nc_talk_', 'Talk'],
  ['cal', 'nc_cal_', 'Calendar'],
  ['tasks', 'nc_task_', 'Tasks'],
  ['contacts', 'nc_contact_', 'Contacts'],
  ['notes', 'nc_note_', 'Notes'],
  ['activity', 'nc_activity', 'Activity'],
  ['notifications', 'nc_notifications', 'Notifications'],
  ['tags', 'nc_tag_', 'Tags'],
  ['trash', 'nc_trash_', 'Trashbin'],
  ['comments', 'nc_comment', 'Comments'],
  ['ocs', 'nc_ocs', 'OCS']
]

function categoryOf(name) {
  for (const [id, prefix] of CATEGORIES) {
    if (name.indexOf(prefix) === 0) return id
  }
  return 'other'
}

function categoryLabel(id) {
  for (const [cid, , label] of CATEGORIES) {
    if (cid === id) return label
  }
  return 'Other'
}

const GATE_LABEL = { read: 'Read', write: 'Write', destructive: 'Destructive', mixed: 'Mixed' }
const GATE_ORDER = ['read', 'write', 'destructive', 'mixed']

/* Quick-filter pills in the toolbar. "destructive" also matches "mixed"
 * (nc_ocs/nc_comments gate per args), same as the warning banner. */
const QUICK_FILTERS = [
  ['all', 'All', 'Show all tools'],
  ['disabled', 'Disabled', 'Show only disabled tools'],
  ['ungated', 'Ungated', 'Show only ungated tools (no approval prompt)'],
  ['destructive', 'Destructive', 'Show destructive or mixed tools']
]

/* Code-doc type label for one parameter spec: type, anyOf union, or "any". */
function paramType(spec) {
  if (!spec || typeof spec !== 'object') return 'any'
  if (spec.type) return String(spec.type)
  if (Array.isArray(spec.anyOf)) {
    return spec.anyOf
      .map((branch) => {
        if (branch && Array.isArray(branch.enum)) {
          return branch.enum.map((v) => JSON.stringify(v)).join(' | ')
        }
        return branch && branch.type ? String(branch.type) : 'any'
      })
      .join(' | ')
  }
  return 'any'
}

/* Enum values of one parameter spec, rendered as chips: spec.enum plus the
 * enum branches of an anyOf union (e.g. depth: 0 | 1 | "infinity"). */
function enumValues(spec) {
  const out = []
  if (!spec || typeof spec !== 'object') return out
  if (Array.isArray(spec.enum)) out.push(...spec.enum)
  if (Array.isArray(spec.anyOf)) {
    for (const branch of spec.anyOf) {
      if (branch && Array.isArray(branch.enum)) out.push(...branch.enum)
    }
  }
  return out
}

/* The exact call signature: required params bare, optional ones rendered as name=default. */
function signatureOf(t) {
  const params = (t.parameters && t.parameters.properties) || {}
  const required = (t.parameters && t.parameters.required) || []
  const names = Object.keys(params)
  if (names.length === 0) return t.name + '()'
  const parts = names.map((p) => {
    if (required.indexOf(p) !== -1) return p
    const spec = params[p] || {}
    if (Object.prototype.hasOwnProperty.call(spec, 'default')) {
      return p + '=' + JSON.stringify(spec.default)
    }
    return p
  })
  return t.name + '(' + parts.join(', ') + ')'
}

/* ---------- guaranteed host utility classes + inline layout styles ----------
 * A class exists at runtime ONLY if the host app's own source uses that exact
 * token (allowlist: mock/host_classes.txt) — so className strings below use
 * only those. Layout-critical values (row grid template, indents, width caps,
 * washes, semantic borders) are inline style= props referencing var(--ui-*) /
 * var(--dt-*) tokens or plain lengths; never a color literal. */

const ROOT = 'mx-auto flex h-full w-full flex-col gap-4 overflow-auto p-4'
const ROOT_STYLE = { maxWidth: '72rem', marginInline: 'auto' }
const CARD = 'rounded-md border border-(--ui-stroke-secondary) bg-(--ui-bg-card) p-4'
const TEXT = 'text-(--ui-text-primary)'
const MUTED = 'text-(--ui-text-secondary)'
const FAINT = 'text-(--ui-text-tertiary)'
const MUTED_BOX =
  'flex flex-col gap-0.5 rounded-md border border-(--ui-stroke-secondary) bg-(--ui-bg-tertiary) px-3 py-2'
const PILL =
  'rounded-full border border-(--ui-stroke-secondary) bg-transparent px-2 py-0.5 text-xs text-(--ui-text-secondary)'
const PILL_ON =
  'rounded-full border border-(--ui-accent) bg-(--ui-bg-tertiary) px-2 py-0.5 text-xs text-(--ui-text-primary)'
const GHOST_BTN =
  'rounded border border-transparent bg-transparent px-2 py-0.5 text-xs text-(--ui-text-secondary)'
const CODE = 'rounded bg-(--ui-bg-tertiary) px-1.5 py-px font-mono text-xs text-(--ui-text-primary)'
const ENDPOINT =
  'inline-block overflow-hidden rounded-full bg-(--ui-bg-tertiary) px-2 py-0.5 font-mono text-xs text-ellipsis text-(--ui-text-primary)'
const CHIP = 'rounded-full bg-(--ui-bg-tertiary) px-1.5 py-px font-mono text-xs text-(--ui-text-primary)'
const CODE_BLOCK =
  'block m-0 rounded-md border border-(--ui-stroke-secondary) bg-(--ui-bg-card) p-1.5 font-mono text-xs whitespace-pre-wrap text-(--ui-text-primary)'
const SECTION_LABEL = 'block text-xs font-semibold uppercase tracking-wider text-(--ui-text-tertiary)'
const ERRORS = 'm-0 list-disc text-(--ui-text-secondary)'
const COUNT_PILL = 'rounded-full bg-(--ui-bg-tertiary) px-1.5 py-px text-xs text-(--ui-text-secondary)'
const NAV_PANEL = 'overflow-hidden rounded-md border border-(--ui-stroke-secondary) bg-(--ui-bg-card)'
const HAIRLINE = 'border-t border-(--ui-stroke-secondary)'
const PARAM_CARD =
  'flex flex-col rounded-md border border-(--ui-stroke-secondary) bg-(--ui-bg-card) p-2 px-2.5'
const MONO = 'font-mono'
const BANNER = 'rounded-md p-3 text-xs text-(--ui-text-primary)'
const BANNER_STYLE = { border: '1px solid var(--dt-destructive)' }
/* the shared 5-column row grid — same fixed columns as the legacy dashboard
 * .nc-row/.nc-cols, so the column header labels align with the cells below */
const ROW_GRID_STYLE = {
  display: 'grid',
  alignItems: 'center',
  columnGap: '0.5rem',
  gridTemplateColumns: '1.5rem minmax(0,1fr) 6.5rem 7.5rem 9.5rem'
}

/* host.state.profile may be absent on older SDKs — a static fallback atom keeps
 * the hook unconditional. */
const FALLBACK_ATOM = { get: () => 'default', listen: () => () => {} }

function NextcloudToolsPage({ ctx }) {
  const queryClient = useQueryClient()
  const profile = useValue(
    (host.state && (host.state.profile || host.state.focusedSessionProfile)) || FALLBACK_ATOM
  )
  const profileName = String(profile || 'default')

  /* host.state.viewport is a readonly atom on current hosts (.width/.height/
   * .narrow, narrow = below 640px); older SDKs may expose a plain object or
   * nothing — wrap non-atoms so useValue always gets an atom-like. */
  const vpSource = host.state && host.state.viewport
  const vp = useValue(
    vpSource && typeof vpSource.get === 'function'
      ? vpSource
      : { get: () => vpSource || null, listen: () => () => {} }
  )
  const narrow = !!(vp && vp.narrow)

  const [query, setQuery] = useState('')
  const [category, setCategory] = useState('all')
  const [gateFilter, setGateFilter] = useState('all')
  const [quick, setQuick] = useState('all')
  const [expanded, setExpanded] = useState({}) // tool name -> bool; persisted via ctx.storage
  const [confirmUngate, setConfirmUngate] = useState(null) // tool pending "ungate destructive?" confirm
  const [copied, setCopied] = useState(null) // tool whose signature was just copied

  /* GET /tools — ctx.rest is scoped to the active profile's backend; the query
   * key carries the profile so switching profiles refetches. */
  const toolsQuery = useQuery({
    queryKey: ['nextcloud-tools', 'tools', profileName],
    queryFn: () => ctx.rest('/tools')
  })
  const tools = (toolsQuery.data && toolsQuery.data.tools) || []
  const loading = toolsQuery.isLoading
  const loadError = toolsQuery.error ? String((toolsQuery.error && toolsQuery.error.message) || toolsQuery.error) : null

  /* The two PUT routes. After every PUT the list query is invalidated — the
   * GET payload is authoritative. One PUT at a time: concurrent writes race
   * on the same config key. */
  const toggleMutation = useMutation({
    mutationFn: ({ name, suffix, body }) =>
      ctx.rest('/tools/' + encodeURIComponent(name) + suffix, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body)
      }),
    onSuccess: (_data, vars) => {
      queryClient.invalidateQueries({ queryKey: ['nextcloud-tools', 'tools'] })
      host.notify({ kind: 'success', message: vars.verb })
    },
    onError: (err) => {
      host.notify({ kind: 'error', message: 'Error: ' + String((err && err.message) || err) })
    }
  })
  const busyName = toggleMutation.isPending && toggleMutation.variables ? toggleMutation.variables.name : null

  /* Expanded-row map persists in the plugin's own storage namespace
   * (hermes.plugin.nextcloud-tools.*) — best effort, never blocks render. */
  useEffect(() => {
    let alive = true
    try {
      const raw = ctx.storage && typeof ctx.storage.getItem === 'function' && ctx.storage.getItem('expanded')
      Promise.resolve(raw)
        .then((saved) => {
          if (alive && saved && typeof saved === 'object') setExpanded(saved)
        })
        .catch(() => {})
    } catch (e) {
      /* storage unavailable — expansion just won't persist */
    }
    return () => {
      alive = false
    }
  }, [ctx])
  useEffect(() => {
    try {
      if (ctx.storage && typeof ctx.storage.setItem === 'function') ctx.storage.setItem('expanded', expanded)
    } catch (e) {
      /* ignore */
    }
  }, [ctx, expanded])

  function saveToggle(t, suffix, body, verb) {
    if (busyName) return
    toggleMutation.mutate({ name: t.name, suffix, body, verb })
  }

  function toggleEnabled(t) {
    const enable = !t.enabled
    saveToggle(t, '', { enabled: enable }, (enable ? 'Enabled ' : 'Disabled ') + t.name + ' (next agent start)')
  }

  /* Ungating a destructive/mixed tool needs an inline confirmation first.
   * A repeat click on the toggle itself CANCELS the confirm — only the
   * confirm-strip button may ungate (no double-click bypass). */
  function requestToggleGate(t) {
    if (t.guarded && (t.gate === 'destructive' || t.gate === 'mixed')) {
      setConfirmUngate(confirmUngate === t.name ? null : t.name)
      return
    }
    setConfirmUngate(null)
    const gate = !t.guarded
    saveToggle(t, '/guardrails', { enabled: gate }, (gate ? 'Gated ' : 'Ungated ') + t.name + ' (immediate)')
  }

  const memo = useMemo(() => {
    const counts = { other: 0 }
    let enabledCount = 0
    let guardedCount = 0
    let destructiveUngated = 0
    const gateCounts = {}
    for (const [id] of CATEGORIES) counts[id] = 0
    for (const t of tools) {
      const cat = categoryOf(t.name)
      counts[cat] = (counts[cat] || 0) + 1
      if (t.enabled) enabledCount++
      if (t.guarded) guardedCount++
      if ((t.gate === 'destructive' || t.gate === 'mixed') && !t.guarded) destructiveUngated++
      if (t.gate) gateCounts[t.gate] = (gateCounts[t.gate] || 0) + 1
    }
    const gates = GATE_ORDER.filter((g) => gateCounts[g])
    const disabledCount = tools.length - enabledCount
    const q = query.toLowerCase()
    /* One predicate for every filter dimension; `skip` leaves that dimension
     * out — used to compute faceted counts: each pill group's numbers reflect
     * the other groups' selections, never its own. */
    function pass(t, skip) {
      if (skip !== 'category' && category !== 'all' && categoryOf(t.name) !== category) return false
      if (skip !== 'gate' && gateFilter !== 'all' && t.gate !== gateFilter) return false
      if (skip !== 'quick') {
        if (quick === 'disabled' && t.enabled) return false
        if (quick === 'ungated' && t.guarded) return false
        if (quick === 'destructive' && t.gate !== 'destructive' && t.gate !== 'mixed') return false
      }
      if (skip !== 'query' && q) {
        const hay = (
          t.name +
          ' ' +
          (t.description || '') +
          ' ' +
          (t.endpoint || '') +
          ' ' +
          (t.example || '') +
          ' ' +
          categoryLabel(categoryOf(t.name)) +
          ' ' +
          (t.gate || '')
        ).toLowerCase()
        if (hay.indexOf(q) === -1) return false
      }
      return true
    }
    const visible = tools.filter((t) => pass(t, null))
    const catPillCounts = { other: 0 }
    let catPillTotal = 0
    const gatePillCounts = {}
    let gatePillTotal = 0
    const quickPillCounts = { all: 0, disabled: 0, ungated: 0, destructive: 0 }
    for (const [id] of CATEGORIES) catPillCounts[id] = 0
    for (const t of tools) {
      if (pass(t, 'category')) {
        catPillTotal++
        const cat = categoryOf(t.name)
        catPillCounts[cat] = (catPillCounts[cat] || 0) + 1
      }
      if (pass(t, 'gate')) {
        gatePillTotal++
        if (t.gate) gatePillCounts[t.gate] = (gatePillCounts[t.gate] || 0) + 1
      }
      if (pass(t, 'quick')) {
        quickPillCounts.all++
        if (!t.enabled) quickPillCounts.disabled++
        if (!t.guarded) quickPillCounts.ungated++
        if (t.gate === 'destructive' || t.gate === 'mixed') quickPillCounts.destructive++
      }
    }
    /* "All tools" groups the visible tools under per-category section headers. */
    const groups = []
    for (const [id, , label] of CATEGORIES) {
      const inCat = visible.filter((t) => categoryOf(t.name) === id)
      if (inCat.length) groups.push({ id, label, tools: inCat })
    }
    const rest = visible.filter((t) => categoryOf(t.name) === 'other')
    if (rest.length) groups.push({ id: 'other', label: 'Other', tools: rest })
    return {
      counts,
      enabledCount,
      guardedCount,
      ungatedCount: tools.length - guardedCount,
      disabledCount,
      destructiveUngated,
      gateCounts,
      gates,
      catPillCounts,
      catPillTotal,
      gatePillCounts,
      gatePillTotal,
      quickPillCounts,
      visible,
      groups
    }
  }, [tools, query, category, gateFilter, quick])

  const total = tools.length
  const busy = busyName !== null

  function filterPill(id, count, label, title, active, onPick) {
    const isAll = id === 'all'
    return jsx(
      Button,
      {
        key: id,
        type: 'button',
        className: active ? PILL_ON : PILL,
        title,
        disabled: !isAll && count === 0,
        'aria-pressed': active ? 'true' : 'false',
        onClick: () => onPick(id),
        children: label + ' (' + count + ')'
      }
    )
  }

  function toggleControl(checked, disabled, aria, onChange) {
    if (Toggle === 'input') {
      return jsx('input', {
        type: 'checkbox',
        checked,
        disabled,
        'aria-label': aria,
        onChange: (e) => onChange(e.target.checked)
      })
    }
    return jsx(Toggle, { checked, disabled, 'aria-label': aria, onCheckedChange: onChange })
  }

  function toggleWithLabel(label, checked, aria, onChange) {
    return jsxs('span', {
      className: 'inline-flex items-center gap-1.5',
      children: [
        toggleControl(checked, busy, aria, onChange),
        jsx('span', { key: 'l', className: cn(MUTED, 'text-xs'), children: label })
      ]
    })
  }

  function toggleExpanded(name) {
    // functional update: survives batched events, no stale-closure overwrite
    setExpanded((prev) => {
      const next = Object.assign({}, prev)
      next[name] = !prev[name]
      return next
    })
  }

  function setAllExpanded(value) {
    setExpanded((prev) => {
      const next = Object.assign({}, prev)
      memo.visible.forEach((t) => {
        next[t.name] = value
      })
      return next
    })
  }

  function copyText(text, id) {
    try {
      if (typeof navigator !== 'undefined' && navigator.clipboard && navigator.clipboard.writeText) {
        // "Copied" only shows when the write actually succeeded
        navigator.clipboard.writeText(text).then(
          () => setCopied(id),
          () => {}
        )
      }
    } catch (e) {
      /* clipboard unavailable — no copied feedback */
    }
  }

  function copySignature(t) {
    copyText(signatureOf(t), t.name)
  }

  /* Inline confirmation strip shown when ungating a destructive/mixed tool. */
  function renderConfirm(t) {
    return jsxs(
      'div',
      {
        role: 'alert',
        // indented like the doc panel below it (past the expand column)
        className: cn(BANNER, 'flex flex-wrap items-center gap-2 mt-1 pr-3 py-2'),
        style: { ...BANNER_STYLE, paddingLeft: narrow ? '0.75rem' : '2.75rem' },
        children: [
          jsx(
            'span',
            {
              key: 't',
              children:
                'Ungate ' +
                t.name +
                '? It is a ' +
                (GATE_LABEL[t.gate] || t.gate || '').toLowerCase() +
                ' tool — the agent could then call it without an approval prompt.'
            }
          ),
          jsx(
            Button,
            {
              key: 'ok',
              type: 'button',
              className: PILL,
              onClick: () => {
                setConfirmUngate(null)
                saveToggle(t, '/guardrails', { enabled: false }, 'Ungated ' + t.name + ' (immediate)')
              },
              children: '! Ungate without approval'
            }
          ),
          jsx(
            Button,
            {
              key: 'no',
              type: 'button',
              className: GHOST_BTN,
              onClick: () => setConfirmUngate(null),
              children: 'Cancel'
            }
          )
        ]
      }
    )
  }

  /* One labeled section of the API-doc panel (Parameters / Returns / Example / Errors). */
  function docSection(key, label, body) {
    return jsxs('div', {
      key,
      className: 'mt-2',
      children: [
        jsx('span', { key: 'l', className: SECTION_LABEL, children: label }),
        body
      ]
    })
  }

  /* Expanded doc panel, API-reference style: endpoint badge, summary, copyable
   * call signature, parameter cards with enum/pattern/example chips, then the
   * Returns / Example / Errors sections. The last four fields come from
   * schemas.DOCS — an older backend may omit them, so render defensively. */
  function renderDetail(t) {
    const params = (t.parameters && t.parameters.properties) || {}
    const required = (t.parameters && t.parameters.required) || []
    const names = Object.keys(params)
    const errors = Array.isArray(t.errors) ? t.errors : []
    return jsxs('div', {
      role: 'region',
      'aria-label': t.name + ' details',
      className: 'mt-1 py-2 pr-3 text-xs border-t border-(--ui-stroke-secondary)',
      // indented + tinted like the legacy dashboard doc panel: aligned under the tool
      // name (past the 1.5rem expand column + 0.5rem gap + 0.75rem row padding) on a
      // 45% tertiary wash; the hairline top border delineates the panel
      style: {
        paddingLeft: narrow ? '0.75rem' : '2.75rem',
        background: 'color-mix(in srgb, var(--ui-bg-tertiary) 45%, transparent)'
      },
      children: [
        t.endpoint
          ? jsx('div', {
              key: 'e',
              className: 'mb-2',
              children: jsx('code', {
                className: ENDPOINT,
                style: { maxWidth: '100%' },
                title: 'Server route this tool calls',
                children: t.endpoint
              })
            })
          : null,
        jsx('p', {
          key: 'd',
          className: cn(TEXT, 'm-0 mb-2 leading-[1.5]'),
          style: { maxWidth: '60rem' },
          children: t.description || 'No description available.'
        }),
        jsxs(
          'div',
          {
            key: 's',
            className: 'flex flex-wrap items-center gap-2 mb-1',
            children: [
              jsx('code', { key: 'c', className: CODE_BLOCK, children: signatureOf(t) }),
              jsx(
                Button,
                {
                  key: 'b',
                  type: 'button',
                  className: cn(GHOST_BTN, 'px-1.5 py-0.5'),
                  'aria-label': 'Copy signature for ' + t.name,
                  onClick: () => copySignature(t),
                  children: copied === t.name ? 'Copied ✓' : 'Copy'
                }
              )
            ]
          }
        ),
        docSection(
          'p',
          'Parameters',
          names.length === 0
            ? jsx('p', { className: cn(FAINT, 'text-xs m-0'), children: 'No parameters.' })
            : jsx(
                'div',
                {
                  className: 'flex flex-col gap-1.5',
                  children: names.map((p) => {
                    const spec = params[p] || {}
                    const isReq = required.indexOf(p) !== -1
                    const enums = enumValues(spec)
                    const examples = Array.isArray(spec.examples) ? spec.examples : []
                    return jsxs(
                      'div',
                      {
                        key: p,
                        className: PARAM_CARD,
                        children: [
                          jsxs('div', {
                            key: 'h',
                            className: 'flex flex-wrap items-center gap-1.5',
                            children: [
                              jsx('code', { key: 'n', className: CODE, children: p }),
                              jsx('code', { key: 't', className: CODE, children: paramType(spec) }),
                              /* required is a text pill, never color-only */
                              isReq
                                ? jsx(Badge, { key: 'r', className: 'text-xs', children: 'required' })
                                : null,
                              Object.prototype.hasOwnProperty.call(spec, 'default')
                                ? jsx('code', {
                                    key: 'df',
                                    className: CODE,
                                    children: 'default: ' + JSON.stringify(spec.default)
                                  })
                                : null
                            ]
                          }),
                          enums.length || spec.pattern || examples.length
                            ? jsxs('div', {
                                key: 'c',
                                className: 'flex flex-wrap items-center gap-1 mt-1',
                                children: enums
                                  .map((v, i) =>
                                    jsx('code', { key: 'e' + i, className: CHIP, children: JSON.stringify(v) })
                                  )
                                  .concat(
                                    spec.pattern
                                      ? [
                                          jsx('code', {
                                            key: 'pat',
                                            className: CHIP,
                                            title: String(spec.pattern),
                                            children: 'pattern: ' + spec.pattern
                                          })
                                        ]
                                      : []
                                  )
                                  .concat(
                                    examples.map((ex, i) =>
                                      jsx('code', { key: 'x' + i, className: CHIP, children: 'e.g. ' + JSON.stringify(ex) })
                                    )
                                  )
                              })
                            : null,
                          spec.description
                            ? jsx('p', { key: 'd', className: cn(MUTED, 'm-0 mt-0.5 text-xs'), children: spec.description })
                            : null
                        ]
                      }
                    )
                  })
                }
              )
        ),
        t.returns
          ? docSection('r', 'Returns', jsx('code', { className: CODE_BLOCK, children: t.returns }))
          : null,
        t.example
          ? docSection(
              'x',
              'Example',
              jsxs('div', {
                className: 'flex flex-wrap items-center gap-2',
                children: [
                  jsx('code', {
                    key: 'c',
                    className: cn(CODE_BLOCK, 'min-w-0'),
                    style: { flex: '1 1 auto' },
                    children: t.example
                  }),
                  jsx(Button, {
                    key: 'b',
                    type: 'button',
                    className: cn(GHOST_BTN, 'px-1.5 py-0.5'),
                    'aria-label': 'Copy example for ' + t.name,
                    onClick: () => copyText(t.example, t.name + ':ex'),
                    children: copied === t.name + ':ex' ? 'Copied ✓' : 'Copy'
                  })
                ]
              })
            )
          : null,
        errors.length
          ? docSection(
              'er',
              'Errors',
              jsx(
                'ul',
                {
                  className: cn(ERRORS, 'text-xs'),
                  style: { paddingLeft: '1.125rem' },
                  children: errors.map((e, i) => jsx('li', { key: i, children: e }))
                }
              )
            )
          : null
      ]
    })
  }

  function renderRow(t, showBorder) {
    const isOpen = !!expanded[t.name]
    const saving = busyName === t.name
    const confirming = confirmUngate === t.name
    const gate = t.gate || 'mixed'
    // every row expands — even with a missing/empty parameters payload, the
    // panel still shows the full description and the bare nc_name() signature
    const expandBtn = jsx(
      Button,
      {
        key: 'e',
        type: 'button',
        className: cn(GHOST_BTN, 'px-1 py-0.5'),
        'aria-expanded': isOpen ? 'true' : 'false',
        'aria-label': (isOpen ? 'Hide' : 'Show') + ' details for ' + t.name,
        onClick: () => toggleExpanded(t.name),
        children: isOpen ? '▾' : '▸'
      }
    )
    const nameBlock = jsxs('div', {
      key: 'n',
      className: 'flex flex-col min-w-0',
      children: [
        jsx('span', {
          /* tool name in mono at body size, like the dashboard .nc-name */
          className: cn(TEXT, MONO, 'text-sm font-medium truncate'),
          title: t.name,
          children: t.name
        }),
        jsx('span', {
          className: cn(MUTED, 'text-xs truncate'),
          title: t.description || '',
          children: t.description || ''
        })
      ]
    })
    const gateBadge = jsx(
      Badge,
      {
        key: 'g',
        className: 'text-xs',
        /* destructive/mixed lead with "!" — the signal is never color-only */
        children: (gate === 'destructive' || gate === 'mixed' ? '! ' : '') + gate
      }
    )
    const enabledCell = jsxs('div', {
      key: 'en',
      className: 'flex items-center gap-1.5',
      children: [
        toggleWithLabel('Enabled', t.enabled, 'Enable ' + t.name, () => toggleEnabled(t)),
        saving ? jsx('span', { key: 's', className: cn(FAINT, 'text-xs'), children: 'saving…' }) : null
      ]
    })
    const gateCell = toggleWithLabel('Approval gate', t.guarded, 'Approval gate ' + t.name, () => requestToggleGate(t))
    /* wide: the fixed 5-column grid; narrow: stacked — row 1 expand + name,
     * row 2 gate badge + both toggles */
    const cells = narrow
      ? [
          jsxs('div', { key: 'r1', className: 'flex items-center gap-2 min-w-0', children: [expandBtn, nameBlock] }),
          jsxs('div', {
            key: 'r2',
            className: 'flex flex-wrap items-center gap-2',
            children: [gateBadge, enabledCell, gateCell]
          })
        ]
      : [expandBtn, nameBlock, gateBadge, enabledCell, gateCell]
    return jsxs(
      'div',
      {
        key: t.name,
        className: showBorder ? 'border-t border-(--ui-stroke-secondary)' : undefined,
        children: [
          jsx(
            'div',
            {
              key: 'r',
              /* open rows get a subtle wash so the expanded state reads at a glance;
               * disabled rows dim */
              className: cn(
                narrow ? 'flex flex-col gap-1 px-3 py-2' : 'grid items-center gap-2 px-3 py-2',
                !t.enabled && 'opacity-55'
              ),
              style: narrow
                ? isOpen
                  ? { background: 'color-mix(in srgb, var(--ui-bg-tertiary) 30%, transparent)' }
                  : undefined
                : {
                    ...ROW_GRID_STYLE,
                    ...(isOpen
                      ? { background: 'color-mix(in srgb, var(--ui-bg-tertiary) 30%, transparent)' }
                      : {})
                  },
              children: cells
            }
          ),
          confirming ? renderConfirm(t) : null,
          isOpen ? renderDetail(t) : null
        ]
      }
    )
  }

  /* Uppercase column header above the list — same grid as the rows, like the
   * dashboard .nc-cols; the per-row toggle labels stay as the aria/fallback. */
  function renderColumnHeader() {
    return jsx('div', {
      'aria-hidden': 'true',
      className: 'grid items-center gap-2 px-3 py-1.5 border-b border-(--ui-stroke-secondary)',
      style: ROW_GRID_STYLE,
      children: ['', 'Tool', 'Gate', 'Enabled', 'Approval gate'].map((label, i) =>
        jsx('span', { key: i, className: cn(SECTION_LABEL, 'truncate'), children: label })
      )
    })
  }

  function renderList() {
    let listBody
    if (memo.visible.length === 0) {
      listBody = jsx(
        'p',
        {
          className: cn(MUTED, 'text-xs px-3 py-2 m-0'),
          children: total === 0 ? 'No tools registered.' : 'No tools match the current filters.'
        }
      )
    } else if (category === 'all') {
      listBody = memo.groups.map((g) =>
        jsxs('div', {
          key: g.id,
          children: [
            jsxs('div', {
              key: 'h',
              className: 'flex items-center gap-2 px-3 py-1.5',
              children: [
                jsx('span', { key: 'l', className: SECTION_LABEL, children: g.label }),
                jsx('span', { key: 'c', className: COUNT_PILL, children: String(g.tools.length) })
              ]
            }),
            jsx('div', {
              key: 'l',
              className: 'flex flex-col',
              children: g.tools.map((t, i) => renderRow(t, i > 0))
            })
          ]
        })
      )
    } else {
      listBody = jsx('div', {
        className: 'flex flex-col',
        children: memo.visible.map((t, i) => renderRow(t, i > 0))
      })
    }
    return jsxs(
      'div',
      {
        children: [
          // list bar over the list: result count left, actions top right
          total > 0
            ? jsxs('div', {
                key: 'b',
                className: 'flex flex-wrap items-center justify-between gap-2 px-3 py-2',
                children: [
                  jsx('span', {
                    key: 'c',
                    className: cn(MUTED, 'text-xs'),
                    'aria-live': 'polite',
                    children: 'Showing ' + memo.visible.length + ' of ' + total + ' tools'
                  }),
                  jsxs('div', { key: 'a', className: 'flex items-center gap-1', children: [
                    jsx(Button, {
                      key: 'x',
                      type: 'button',
                      className: GHOST_BTN,
                      'aria-label': 'Expand all visible tools',
                      onClick: () => setAllExpanded(true),
                      children: 'Expand all'
                    }),
                    jsx(Button, {
                      key: 'c',
                      type: 'button',
                      className: GHOST_BTN,
                      'aria-label': 'Collapse all visible tools',
                      onClick: () => setAllExpanded(false),
                      children: 'Collapse all'
                    }),
                    jsx(Button, {
                      key: 'r',
                      type: 'button',
                      className: GHOST_BTN,
                      disabled: loading,
                      'aria-label': 'Reload tool list',
                      onClick: () => toolsQuery.refetch(),
                      children: loading ? 'Loading…' : 'Reload'
                    })
                  ] })
                ]
              })
            : null,
          total > 0 && !narrow ? renderColumnHeader() : null,
          jsx('div', { key: 'w', className: 'border-t border-(--ui-stroke-secondary)', children: listBody })
        ]
      }
    )
  }

  function renderSkeleton() {
    const rows = []
    for (let i = 0; i < 6; i++) {
      rows.push(jsx(Skeleton, { key: i, className: 'h-9 w-full' }))
    }
    return jsx('div', { className: 'flex flex-col gap-1 px-3 py-2', children: rows })
  }

  function renderErrorPanel() {
    return jsxs('div', {
      role: 'alert',
      className: cn(BANNER, 'flex flex-wrap items-center gap-2 px-3 py-2'),
      style: BANNER_STYLE,
      children: [
        jsx('p', { key: 't', className: 'm-0', children: 'Could not load the tool list: ' + (loadError || 'unknown error') }),
        jsx(Button, {
          key: 'r',
          type: 'button',
          className: PILL,
          onClick: () => toolsQuery.refetch(),
          children: 'Retry'
        })
      ]
    })
  }

  function renderStat(label, value, mod) {
    /* mod 'ok'/'warn' is carried by a foreground glyph next to the number AND a 3px
     * left border on the tile — never color-only (same signal as the dashboard) */
    return jsxs('div', {
      className: cn(MUTED_BOX, mod && 'border-l-2'),
      style: mod
        ? { borderLeftColor: mod === 'ok' ? 'var(--ui-success)' : 'var(--ui-status-warning)' }
        : undefined,
      children: [
        jsx('span', {
          className: cn(TEXT, 'text-lg font-semibold leading-tight'),
          children: (mod === 'ok' ? '✓ ' : mod === 'warn' ? '⚠ ' : '') + String(value)
        }),
        jsx('span', { key: 'l', className: cn(MUTED, 'text-xs'), children: label })
      ]
    })
  }

  const gateLine = memo.gates
    .map((g) => memo.gateCounts[g] + ' ' + (GATE_LABEL[g] || g).toLowerCase())
    .join(' · ')

  return jsxs('div', {
    className: ROOT,
    style: ROOT_STYLE,
    children: [
      jsxs('div', {
        key: 'c',
        className: cn(CARD, 'flex flex-col gap-3'),
        children: [
          jsxs('div', {
            key: 'h',
            className: 'flex flex-wrap items-start justify-between gap-3',
            children: [
              jsxs('div', {
                key: 't',
                className: 'flex flex-col gap-1 min-w-0',
                children: [
                  jsx('h1', { key: 'tt', className: cn(TEXT, 'text-lg font-semibold m-0'), children: 'Nextcloud tools' }),
                  jsx('p', {
                    key: 'l',
                    className: cn(MUTED, 'text-xs m-0'),
                    style: { maxWidth: '42rem' },
                    children:
                      'Overview and per-tool settings for the ' + total + ' nc_* tools exposed to the agent.'
                  }),
                  jsx(Badge, {
                    key: 'p',
                    className: 'text-xs self-start',
                    title: 'ctx.rest calls are scoped to this profile\'s backend (' + API_NOTE + ')',
                    children: 'profile: ' + profileName
                  })
                ]
              }),
              jsxs('div', {
                key: 's',
                className: 'grid gap-2 grid-cols-2 sm:grid-cols-4',
                children: [
                  renderStat('Tools', total, null),
                  renderStat('Enabled', memo.enabledCount, memo.enabledCount === total ? 'ok' : null),
                  renderStat('Approval-gated', memo.guardedCount, null),
                  renderStat('Ungated', memo.ungatedCount, memo.ungatedCount > 0 ? 'warn' : 'ok')
                ]
              })
            ]
          }),
          total > 0 && gateLine
            ? jsx('p', { key: 'gl', className: cn(FAINT, 'text-xs m-0'), children: gateLine })
            : null,
          jsxs('div', { key: 'b', className: 'flex flex-col gap-3', children: [
            memo.destructiveUngated > 0
              ? jsx('div', {
                  key: 'w',
                  role: 'alert',
                  className: cn(BANNER, 'px-3 py-2'),
                  style: BANNER_STYLE,
                  children:
                    memo.destructiveUngated +
                    ' destructive or mixed tool' +
                    (memo.destructiveUngated > 1 ? 's are' : ' is') +
                    ' ungated — the agent can call ' +
                    (memo.destructiveUngated > 1 ? 'them' : 'it') +
                    ' without an approval prompt.'
                })
              : null,
            jsxs('details', { key: 'hp', children: [
              jsx('summary', { key: 's', className: cn(MUTED, 'text-xs cursor-pointer'), children: 'How do “Enabled” and “Approval gate” work?' }),
              jsx('p', {
                key: 't',
                className: cn(MUTED, 'text-xs'),
                children:
                  'Each row has two switches, applied to the active profile (' +
                  profileName +
                  '). “Enabled” registers the tool for the agent or leaves it out — this applies on the next agent start / plugin reload. “Approval gate” is on by default: while it is on, write and destructive calls to the tool ask for your approval before they run (applies immediately); turning it off lets the agent call the tool without an approval prompt. A tool stays gated unless it is listed in the ungated_tools setting. The ▸ button at the start of a row expands it to the tool’s API reference: endpoint, description, call signature, parameters, returns, example, and errors.'
              })
            ] }),
            jsxs('div', { key: 'nav', className: NAV_PANEL, children: [
              jsxs('div', { key: 'q', className: 'flex items-center gap-1 px-3 py-1.5', children: [
                jsx('div', {
                  key: 'f',
                  className: 'min-w-0',
                  style: { flex: '1 1 auto' },
                  children: jsx(SearchField, {
                    className: 'w-full text-xs',
                    placeholder: 'Search tools, categories, gates…',
                    value: query,
                    'aria-label': 'Search tools',
                    onChange: (e) => setQuery(e.target.value)
                  })
                }),
                query
                  ? jsx(Button, {
                      key: 'x',
                      type: 'button',
                      className: cn(GHOST_BTN, 'px-1.5 py-0.5'),
                      'aria-label': 'Clear search',
                      onClick: () => setQuery(''),
                      children: '×'
                    })
                  : null
              ] }),
              jsxs('div', { key: 'cr', className: cn('flex items-center gap-2 flex-wrap px-3 py-1.5', HAIRLINE), children: [
                jsx('span', { key: 'l', className: SECTION_LABEL, children: 'Category' }),
                jsx('div', {
                  key: 'c',
                  role: 'group',
                  'aria-label': 'Filter by category',
                  className: 'flex flex-wrap items-center gap-1',
                  children: [
                    filterPill('all', memo.catPillTotal, 'All tools', 'Show all tools', category === 'all', setCategory)
                  ]
                    .concat(
                      CATEGORIES.filter((c) => memo.counts[c[0]] > 0).map((c) =>
                        filterPill(c[0], memo.catPillCounts[c[0]] || 0, c[2], 'Show only ' + c[2].toLowerCase() + ' tools', category === c[0], setCategory)
                      )
                    )
                    .concat(
                      memo.counts.other > 0
                        ? [filterPill('other', memo.catPillCounts.other || 0, 'Other', 'Show only other tools', category === 'other', setCategory)]
                        : []
                    )
                })
              ] }),
              jsxs('div', { key: 'gr', className: cn('flex items-center gap-2 flex-wrap px-3 py-1.5', HAIRLINE), children: [
                jsx('span', { key: 'l', className: SECTION_LABEL, children: 'Gate' }),
                jsx('div', {
                  key: 'c',
                  role: 'group',
                  'aria-label': 'Filter by gate class',
                  className: 'flex flex-wrap items-center gap-1',
                  children: [filterPill('all', memo.gatePillTotal, 'All gates', 'Show all gate classes', gateFilter === 'all', setGateFilter)].concat(
                    memo.gates.map((g) =>
                      filterPill(g, memo.gatePillCounts[g] || 0, GATE_LABEL[g] || g, 'Show only ' + (GATE_LABEL[g] || g).toLowerCase() + ' tools', gateFilter === g, setGateFilter)
                    )
                  )
                })
              ] }),
              jsxs('div', { key: 'qr', className: cn('flex items-center gap-2 flex-wrap px-3 py-1.5', HAIRLINE), children: [
                jsx('span', { key: 'l', className: SECTION_LABEL, children: 'State' }),
                jsx('div', {
                  key: 'c',
                  role: 'group',
                  'aria-label': 'Quick filters',
                  className: 'flex flex-wrap items-center gap-1',
                  children: QUICK_FILTERS.map((f) =>
                    filterPill(f[0], memo.quickPillCounts[f[0]] || 0, f[1], f[2], quick === f[0], setQuick)
                  )
                })
              ] })
            ] }),
            loading && total === 0 ? renderSkeleton() : total === 0 && loadError ? renderErrorPanel() : renderList()
          ] })
        ]
      })
    ]
  })
}

export default {
  id: 'nextcloud-tools', // must match the folder name
  name: 'Nextcloud Tools',
  // Opt-in: the desktop half inventories in Capabilities → Plugins but stays
  // off until the user flips the switch (the Python half is gated per profile
  // by plugins.enabled).
  defaultEnabled: false,
  register(ctx) {
    ctx.registerMany([
      {
        id: 'page',
        area: ROUTES_AREA,
        data: { path: '/nextcloud-tools' },
        render: () => jsx(NextcloudToolsPage, { ctx })
      },
      {
        id: 'nav',
        area: SIDEBAR_NAV_AREA,
        data: { path: '/nextcloud-tools', label: 'Nextcloud', codicon: 'database' }
      }
    ])
    /* The legacy manifest's position: "end" has no direct equivalent: a
     * sidebarNav.prefs contribution can only name rows to place FIRST (unnamed
     * rows keep their default order after the named ones), so contributing a
     * prefs entry would move us to the top, not the end. Left at the default
     * rail placement alongside the other plugin pages. */
  }
}
