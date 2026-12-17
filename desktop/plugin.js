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
 * Styling: theme variables var(--ui-*) only, no color literals, font floor
 * 0.75rem (text-xs), so the page renders natively in both desktop shells and
 * the browser webapp. Toasts go through host.notify.
 */

import {
  ROUTES_AREA,
  SIDEBAR_NAV_AREA,
  host,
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

/* ---------- theme-only inline styles (var(--ui-*) tokens, no literals) ---------- */

const S = {
  root: { width: '100%', maxWidth: '72rem', margin: '0 auto' },
  text: { color: 'var(--ui-text, var(--ui-text-secondary))' },
  muted: { color: 'var(--ui-text-secondary, var(--ui-text-tertiary))' },
  faint: { color: 'var(--ui-text-tertiary, var(--ui-text-quaternary))' },
  card: {
    border: '1px solid var(--ui-border, var(--ui-muted))',
    borderRadius: 'var(--ui-radius, 0.5rem)',
    background: 'var(--ui-card, var(--ui-muted))'
  },
  mutedBox: {
    border: '1px solid var(--ui-border, var(--ui-muted))',
    borderRadius: 'var(--ui-radius, 0.5rem)',
    background: 'var(--ui-muted)'
  },
  pill: {
    border: '1px solid var(--ui-border, var(--ui-muted))',
    borderRadius: '9999px',
    background: 'transparent',
    color: 'var(--ui-text-secondary, var(--ui-text-tertiary))'
  },
  pillOn: {
    border: '1px solid var(--ui-accent)',
    borderRadius: '9999px',
    background: 'var(--ui-muted)',
    color: 'var(--ui-text, var(--ui-text-secondary))'
  },
  ghostBtn: {
    background: 'transparent',
    border: '1px solid transparent',
    color: 'var(--ui-text-secondary, var(--ui-text-tertiary))'
  },
  code: {
    background: 'var(--ui-muted)',
    color: 'var(--ui-text, var(--ui-text-secondary))',
    borderRadius: '0.25rem',
    padding: '0.0625rem 0.375rem',
    fontFamily: 'var(--ui-font-mono, monospace)'
  },
  /* endpoint badge: pill-shaped code chip, foreground text on muted */
  endpoint: {
    display: 'inline-block',
    maxWidth: '100%',
    background: 'var(--ui-muted)',
    color: 'var(--ui-text, var(--ui-text-secondary))',
    borderRadius: '9999px',
    padding: '0.125rem 0.5rem',
    fontFamily: 'var(--ui-font-mono, monospace)',
    overflowWrap: 'anywhere'
  },
  /* enum / pattern / example chips under a parameter */
  chip: {
    background: 'var(--ui-muted)',
    color: 'var(--ui-text-secondary, var(--ui-text-tertiary))',
    borderRadius: '9999px',
    padding: '0.0625rem 0.375rem',
    fontFamily: 'var(--ui-font-mono, monospace)',
    overflowWrap: 'anywhere'
  },
  /* Returns / Example blocks: card-surface code blocks */
  codeBlock: {
    display: 'block',
    margin: 0,
    padding: '0.375rem 0.5rem',
    background: 'var(--ui-card, var(--ui-muted))',
    border: '1px solid var(--ui-border, var(--ui-muted))',
    borderRadius: 'var(--ui-radius, 0.5rem)',
    color: 'var(--ui-text, var(--ui-text-secondary))',
    fontFamily: 'var(--ui-font-mono, monospace)',
    whiteSpace: 'pre-wrap',
    overflowWrap: 'anywhere'
  },
  /* section label — micro-label style (uppercase via class, size via text-xs) */
  sectionLabel: {
    display: 'block',
    margin: '0 0 0.25rem',
    fontWeight: 600,
    textTransform: 'uppercase',
    letterSpacing: '0.04em',
    color: 'var(--ui-text-tertiary, var(--ui-text-quaternary))'
  },
  errors: {
    margin: 0,
    paddingLeft: '1.125rem',
    color: 'var(--ui-text-secondary, var(--ui-text-tertiary))'
  },
  /* micro-label for nav rows / column header (same style as the dashboard) */
  microLabel: {
    fontWeight: 600,
    textTransform: 'uppercase',
    letterSpacing: '0.04em',
    color: 'var(--ui-text-tertiary, var(--ui-text-quaternary))'
  },
  /* faceted count pill next to a group header */
  countPill: {
    padding: '0.0625rem 0.375rem',
    borderRadius: '9999px',
    background: 'var(--ui-muted)',
    color: 'var(--ui-text-secondary, var(--ui-text-tertiary))'
  },
  /* the nav panel: one bordered card with hairline-divided rows */
  navPanel: {
    border: '1px solid var(--ui-border, var(--ui-muted))',
    borderRadius: 'var(--ui-radius, 0.5rem)',
    background: 'var(--ui-card, var(--ui-muted))',
    overflow: 'hidden'
  },
  hairline: { borderTop: '1px solid var(--ui-border, var(--ui-muted))' },
  /* parameter card inside the doc panel (same surface as the dashboard .nc-param) */
  paramCard: {
    border: '1px solid var(--ui-border, var(--ui-muted))',
    borderRadius: 'var(--ui-radius, 0.5rem)',
    background: 'var(--ui-card, var(--ui-muted))',
    padding: '0.5rem 0.625rem'
  },
  mono: { fontFamily: 'var(--ui-font-mono, monospace)' },
  /* shared row grid — same fixed columns as the legacy dashboard .nc-row/.nc-cols,
   * so the column header labels align exactly with the cells below */
  rowGrid: '1.5rem minmax(0, 1fr) 6.5rem 7.5rem 9.5rem',
  banner: {
    border: '1px solid var(--ui-danger, var(--ui-accent))',
    borderRadius: 'var(--ui-radius, 0.5rem)',
    padding: '0.5rem 0.75rem',
    color: 'var(--ui-text, var(--ui-text-secondary))'
  }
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
        style: active ? S.pillOn : S.pill,
        className: 'text-xs px-2 py-0.5',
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
        jsx('span', { key: 'l', style: S.muted, className: 'text-xs', children: label })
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
        style: { ...S.banner, paddingLeft: '2.75rem' },
        className: 'flex flex-wrap items-center gap-2 px-3 py-2 text-xs mt-1',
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
              style: S.pill,
              className: 'text-xs px-2 py-0.5',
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
              style: S.ghostBtn,
              className: 'text-xs px-2 py-0.5',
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
        jsx('span', { key: 'l', style: S.sectionLabel, className: 'text-xs', children: label }),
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
      className: 'mt-1 py-2 pr-3 text-xs',
      // indented + tinted like the legacy dashboard doc panel: aligned under the tool
      // name (past the 1.5rem expand column + 0.5rem gap + 0.75rem row padding) on a
      // muted 45% wash — engines without color-mix keep it transparent, the
      // border-top still delineates the panel
      style: {
        borderTop: '1px solid var(--ui-border, var(--ui-muted))',
        paddingLeft: '2.75rem',
        background: 'color-mix(in srgb, var(--ui-muted) 45%, transparent)'
      },
      children: [
        t.endpoint
          ? jsx('div', {
              key: 'e',
              className: 'mb-2',
              children: jsx('code', {
                style: S.endpoint,
                className: 'text-xs',
                title: 'Server route this tool calls',
                children: t.endpoint
              })
            })
          : null,
        jsx('p', {
          key: 'd',
          style: { ...S.text, maxWidth: '60rem', lineHeight: 1.5 },
          className: 'm-0 mb-2',
          children: t.description || 'No description available.'
        }),
        jsxs(
          'div',
          {
            key: 's',
            className: 'flex flex-wrap items-center gap-2 mb-1',
            children: [
              jsx('code', { key: 'c', style: S.codeBlock, className: 'text-xs', children: signatureOf(t) }),
              jsx(
                Button,
                {
                  key: 'b',
                  type: 'button',
                  style: S.ghostBtn,
                  className: 'text-xs px-1.5 py-0.5',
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
            ? jsx('p', { style: S.faint, className: 'text-xs m-0', children: 'No parameters.' })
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
                        style: S.paramCard,
                        className: 'flex flex-col',
                        children: [
                          jsxs('div', {
                            key: 'h',
                            className: 'flex flex-wrap items-center gap-1.5',
                            children: [
                              jsx('code', { key: 'n', style: S.code, className: 'text-xs', children: p }),
                              jsx('code', { key: 't', style: S.code, className: 'text-xs', children: paramType(spec) }),
                              /* required is a text pill, never color-only */
                              isReq
                                ? jsx(Badge, { key: 'r', className: 'text-xs', children: 'required' })
                                : null,
                              Object.prototype.hasOwnProperty.call(spec, 'default')
                                ? jsx('code', {
                                    key: 'df',
                                    style: S.code,
                                    className: 'text-xs',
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
                                    jsx('code', { key: 'e' + i, style: S.chip, className: 'text-xs', children: JSON.stringify(v) })
                                  )
                                  .concat(
                                    spec.pattern
                                      ? [
                                          jsx('code', {
                                            key: 'pat',
                                            style: S.chip,
                                            className: 'text-xs',
                                            title: String(spec.pattern),
                                            children: 'pattern: ' + spec.pattern
                                          })
                                        ]
                                      : []
                                  )
                                  .concat(
                                    examples.map((ex, i) =>
                                      jsx('code', { key: 'x' + i, style: S.chip, className: 'text-xs', children: 'e.g. ' + JSON.stringify(ex) })
                                    )
                                  )
                              })
                            : null,
                          spec.description
                            ? jsx('p', { key: 'd', style: S.muted, className: 'm-0 mt-0.5 text-xs', children: spec.description })
                            : null
                        ]
                      }
                    )
                  })
                }
              )
        ),
        t.returns
          ? docSection('r', 'Returns', jsx('code', { style: S.codeBlock, className: 'text-xs', children: t.returns }))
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
                    style: { ...S.codeBlock, flex: '1 1 auto', minWidth: 0 },
                    className: 'text-xs',
                    children: t.example
                  }),
                  jsx(Button, {
                    key: 'b',
                    type: 'button',
                    style: S.ghostBtn,
                    className: 'text-xs px-1.5 py-0.5',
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
                  style: S.errors,
                  className: 'text-xs',
                  children: errors.map((e, i) => jsx('li', { key: i, children: e }))
                }
              )
            )
          : null
      ]
    })
  }

  function renderRow(t) {
    const isOpen = !!expanded[t.name]
    const saving = busyName === t.name
    const confirming = confirmUngate === t.name
    const gate = t.gate || 'mixed'
    return jsxs(
      'div',
      {
        key: t.name,
        children: [
          jsxs(
            'div',
            {
              key: 'r',
              className: 'grid items-center gap-2 px-3 py-2',
              style: {
                gridTemplateColumns: S.rowGrid,
                opacity: t.enabled ? 1 : 0.55,
                /* open rows get a subtle wash so the expanded state reads at a glance
                 * (inline styles can't do :hover, but the open state can be styled) */
                ...(isOpen ? { background: 'color-mix(in srgb, var(--ui-muted) 30%, transparent)' } : {})
              },
              children: [
                // every row expands — even with a missing/empty parameters payload, the
                // panel still shows the full description and the bare nc_name() signature
                jsx(
                  Button,
                  {
                    key: 'e',
                    type: 'button',
                    style: S.ghostBtn,
                    className: 'text-xs px-1 py-0.5',
                    'aria-expanded': isOpen ? 'true' : 'false',
                    'aria-label': (isOpen ? 'Hide' : 'Show') + ' details for ' + t.name,
                    onClick: () => toggleExpanded(t.name),
                    children: isOpen ? '▾' : '▸'
                  }
                ),
                jsxs('div', {
                  key: 'n',
                  className: 'flex flex-col min-w-0',
                  children: [
                    jsx('span', {
                      /* tool name in mono at body size, like the dashboard .nc-name */
                      style: { ...S.text, ...S.mono },
                      className: 'text-sm font-medium truncate',
                      title: t.name,
                      children: t.name
                    }),
                    jsx('span', {
                      style: S.muted,
                      className: 'text-xs truncate',
                      title: t.description || '',
                      children: t.description || ''
                    })
                  ]
                }),
                jsx(
                  Badge,
                  {
                    key: 'g',
                    className: 'text-xs',
                    /* destructive/mixed lead with "!" — the signal is never color-only */
                    children: (gate === 'destructive' || gate === 'mixed' ? '! ' : '') + gate
                  }
                ),
                jsxs('div', {
                  key: 'en',
                  className: 'flex items-center gap-1.5',
                  children: [
                    toggleWithLabel('Enabled', t.enabled, 'Enable ' + t.name, () => toggleEnabled(t)),
                    saving ? jsx('span', { key: 's', style: S.faint, className: 'text-xs', children: 'saving…' }) : null
                  ]
                }),
                toggleWithLabel('Approval gate', t.guarded, 'Approval gate ' + t.name, () => requestToggleGate(t))
              ]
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
      className: 'grid items-center gap-2 px-3 py-1.5',
      style: {
        gridTemplateColumns: S.rowGrid,
        borderBottom: '1px solid var(--ui-border, var(--ui-muted))'
      },
      children: ['', 'Tool', 'Gate', 'Enabled', 'Approval gate'].map((label, i) =>
        jsx('span', { key: i, style: S.microLabel, className: 'text-xs truncate', children: label })
      )
    })
  }

  function renderList() {
    let listBody
    if (memo.visible.length === 0) {
      listBody = jsx(
        'p',
        {
          style: S.muted,
          className: 'text-xs px-3 py-4 m-0',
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
                jsx('span', { key: 'l', style: S.microLabel, className: 'text-xs', children: g.label }),
                jsx('span', { key: 'c', style: S.countPill, className: 'text-xs', children: String(g.tools.length) })
              ]
            }),
            jsx('div', {
              key: 'l',
              className: 'flex flex-col divide-y',
              style: { ['--tw-divide-opacity']: '1', borderColor: 'var(--ui-border, var(--ui-muted))' },
              children: g.tools.map(renderRow)
            })
          ]
        })
      )
    } else {
      listBody = jsx('div', {
        className: 'flex flex-col divide-y',
        style: { ['--tw-divide-opacity']: '1', borderColor: 'var(--ui-border, var(--ui-muted))' },
        children: memo.visible.map(renderRow)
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
                    style: S.muted,
                    className: 'text-xs',
                    'aria-live': 'polite',
                    children: 'Showing ' + memo.visible.length + ' of ' + total + ' tools'
                  }),
                  jsxs('div', { key: 'a', className: 'flex items-center gap-1', children: [
                    jsx(Button, {
                      key: 'x',
                      type: 'button',
                      style: S.ghostBtn,
                      className: 'text-xs px-2 py-0.5',
                      'aria-label': 'Expand all visible tools',
                      onClick: () => setAllExpanded(true),
                      children: 'Expand all'
                    }),
                    jsx(Button, {
                      key: 'c',
                      type: 'button',
                      style: S.ghostBtn,
                      className: 'text-xs px-2 py-0.5',
                      'aria-label': 'Collapse all visible tools',
                      onClick: () => setAllExpanded(false),
                      children: 'Collapse all'
                    }),
                    jsx(Button, {
                      key: 'r',
                      type: 'button',
                      style: S.ghostBtn,
                      className: 'text-xs px-2 py-0.5',
                      disabled: loading,
                      'aria-label': 'Reload tool list',
                      onClick: () => toolsQuery.refetch(),
                      children: loading ? 'Loading…' : 'Reload'
                    })
                  ] })
                ]
              })
            : null,
          total > 0 ? renderColumnHeader() : null,
          jsx('div', { key: 'w', className: 'border-t', style: { borderColor: 'var(--ui-border, var(--ui-muted))' }, children: listBody })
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
      className: 'm-3 px-3 py-2 text-xs flex flex-wrap items-center gap-2',
      style: S.banner,
      children: [
        jsx('p', { key: 't', className: 'm-0', children: 'Could not load the tool list: ' + (loadError || 'unknown error') }),
        jsx(Button, {
          key: 'r',
          type: 'button',
          style: S.pill,
          className: 'text-xs px-2 py-0.5',
          onClick: () => toolsQuery.refetch(),
          children: 'Retry'
        })
      ]
    })
  }

  function renderStat(label, value, mod) {
    /* mod 'ok'/'warn' is carried by a foreground glyph next to the number AND a 3px
     * left border on the tile — never color-only (same signal as the dashboard) */
    const border =
      mod === 'ok'
        ? '3px solid var(--ui-success, var(--ui-accent))'
        : mod === 'warn'
          ? '3px solid var(--ui-warning, var(--ui-danger, var(--ui-accent)))'
          : null
    return jsxs('div', {
      style: border ? { ...S.mutedBox, borderLeft: border } : S.mutedBox,
      className: 'flex flex-col gap-0.5 px-3 py-2',
      children: [
        jsx('span', {
          style: S.text,
          className: 'text-lg font-semibold leading-tight',
          children: (mod === 'ok' ? '✓ ' : mod === 'warn' ? '⚠ ' : '') + String(value)
        }),
        jsx('span', { key: 'l', style: S.muted, className: 'text-xs', children: label })
      ]
    })
  }

  const gateLine = memo.gates
    .map((g) => memo.gateCounts[g] + ' ' + (GATE_LABEL[g] || g).toLowerCase())
    .join(' · ')

  return jsxs('div', {
    className: 'flex flex-col gap-4 p-4 h-full overflow-auto',
    style: S.root,
    children: [
      jsxs('div', {
        key: 'c',
        className: 'flex flex-col gap-3 p-4',
        style: S.card,
        children: [
          jsxs('div', {
            key: 'h',
            className: 'flex flex-wrap items-start justify-between gap-3',
            children: [
              jsxs('div', {
                key: 't',
                className: 'flex flex-col gap-1 min-w-0',
                children: [
                  jsx('h1', { key: 'tt', style: S.text, className: 'text-lg font-semibold m-0', children: 'Nextcloud tools' }),
                  jsx('p', {
                    key: 'l',
                    style: { ...S.muted, maxWidth: '42rem' },
                    className: 'text-xs m-0',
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
                className: 'grid gap-2',
                style: { gridTemplateColumns: 'repeat(4, minmax(6.5rem, 1fr))' },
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
            ? jsx('p', { key: 'gl', style: S.faint, className: 'text-xs m-0', children: gateLine })
            : null,
          jsxs('div', { key: 'b', className: 'flex flex-col gap-3', children: [
            memo.destructiveUngated > 0
              ? jsx('div', {
                  key: 'w',
                  role: 'alert',
                  style: S.banner,
                  className: 'px-3 py-2 text-xs',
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
              jsx('summary', { key: 's', style: S.muted, className: 'text-xs cursor-pointer', children: 'How do “Enabled” and “Approval gate” work?' }),
              jsx('p', {
                key: 't',
                style: S.muted,
                className: 'text-xs',
                children:
                  'Each row has two switches, applied to the active profile (' +
                  profileName +
                  '). “Enabled” registers the tool for the agent or leaves it out — this applies on the next agent start / plugin reload. “Approval gate” is on by default: while it is on, write and destructive calls to the tool ask for your approval before they run (applies immediately); turning it off lets the agent call the tool without an approval prompt. A tool stays gated unless it is listed in the ungated_tools setting. The ▸ button at the start of a row expands it to the tool’s API reference: endpoint, description, call signature, parameters, returns, example, and errors.'
              })
            ] }),
            jsxs('div', { key: 'nav', style: S.navPanel, children: [
              jsxs('div', { key: 'q', className: 'flex items-center gap-1 px-3 py-1.5', children: [
                jsx('div', {
                  key: 'f',
                  style: { flex: '1 1 auto', minWidth: 0 },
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
                      style: S.ghostBtn,
                      className: 'text-xs px-1.5 py-0.5',
                      'aria-label': 'Clear search',
                      onClick: () => setQuery(''),
                      children: '×'
                    })
                  : null
              ] }),
              jsxs('div', { key: 'cr', className: 'flex items-center gap-2 flex-wrap px-3 py-1.5', style: S.hairline, children: [
                jsx('span', { key: 'l', style: S.microLabel, className: 'text-xs', children: 'Category' }),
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
              jsxs('div', { key: 'gr', className: 'flex items-center gap-2 flex-wrap px-3 py-1.5', style: S.hairline, children: [
                jsx('span', { key: 'l', style: S.microLabel, className: 'text-xs', children: 'Gate' }),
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
              jsxs('div', { key: 'qr', className: 'flex items-center gap-2 flex-wrap px-3 py-1.5', style: S.hairline, children: [
                jsx('span', { key: 'l', style: S.microLabel, className: 'text-xs', children: 'State' }),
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
