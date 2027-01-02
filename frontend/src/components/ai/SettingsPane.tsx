import { useEffect, useRef, useState } from 'react'
import {
  type AiConfig,
  type OllamaModel,
  type OpenRouterLimits,
  PRESET_PROVIDERS,
  type PresetProviderId,
  aiApi,
} from '../../api/ai'
import { Button, Options, SelectField, TextField, Problem } from '../ui'
import { Check, RotateCcw, ArrowRight } from '../ui/icons'
import { errorMessage } from '../../lib/errors'

const SPINNING = (
  <svg
    className="animate-spin w-3.5 h-3.5"
    aria-hidden="true"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth="2.5"
  >
    <path
      d="M12 2v4M12 18v4M4.93 4.93l2.83 2.83M16.24 16.24l2.83 2.83M2 12h4M18 12h4M4.93 19.07l2.83-2.83M16.24 7.76l2.83-2.83"
      strokeLinecap="round"
    />
  </svg>
)

// How long a sign-in at OpenRouter is waited for before giving the button back.
const LOGIN_WAIT_MS = 5 * 60_000

const presetOf = (id: PresetProviderId) =>
  PRESET_PROVIDERS.find((p) => p.id === id)!

function detectPreset(cfg: AiConfig | null): PresetProviderId {
  if (!cfg?.configured) return 'groq'
  if (cfg.provider === 'anthropic') return 'anthropic'
  // (a custom address may be kept as '', which is the custom preset's own)
  const known = PRESET_PROVIDERS.find((p) => p.base_url === cfg.base_url)
  if (known?.base_url) return known.id
  return cfg.base_url?.startsWith('http://localhost:11434')
    ? 'ollama'
    : 'custom'
}

export default function SettingsPane({ onSaved }: { onSaved: () => void }) {
  const [cfg, setCfg] = useState<AiConfig | null>(null)
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState<unknown>(null)
  const [preset, setPreset] = useState<PresetProviderId>('groq')
  const [apiKey, setApiKey] = useState('')
  const [model, setModel] = useState('')
  const [customBaseUrl, setCustomBaseUrl] = useState('')
  const [customModel, setCustomModel] = useState('')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [success, setSuccess] = useState(false)
  const [orLimits, setOrLimits] = useState<OpenRouterLimits | null>(null)
  const [orPolling, setOrPolling] = useState(false)
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null)
  const [ollamaModels, setOllamaModels] = useState<OllamaModel[]>([])
  const [ollamaLoading, setOllamaLoading] = useState(false)
  const [ollamaError, setOllamaError] = useState<string | null>(null)

  useEffect(() => {
    aiApi
      .getConfig()
      .then((c) => {
        setCfg(c)
        const p = detectPreset(c)
        setPreset(p)
        setModel(c.model)
        if (p === 'custom' || p === 'ollama' || p === 'openrouter') {
          setCustomModel(c.model)
        }
        if (p === 'custom' || p === 'ollama') {
          setCustomBaseUrl(c.base_url ?? '')
        }
      })
      // Not the same as "not configured": the settings there are unknown.
      .catch(setLoadError)
      .finally(() => setLoading(false))
  }, [])

  const presetObj = presetOf(preset)
  const note = 'note' in presetObj ? presetObj.note : ''

  function handlePresetChange(newPreset: PresetProviderId) {
    setPreset(newPreset)
    setError(null)
    const p = presetOf(newPreset)
    if (newPreset === 'openrouter') {
      // Pre-fill with the first free model as a convenient starting point,
      // but the field stays free-text so any paid OpenRouter slug works too.
      setCustomModel(p.models[0]?.id ?? '')
    } else if (newPreset === 'ollama') {
      const ollamaPreset = p as typeof p & { defaultModel?: string }
      setCustomModel(ollamaPreset.defaultModel ?? 'qwen2.5:7b')
      setCustomBaseUrl(p.base_url as string)
    } else if (p.models.length > 0) {
      setModel(p.models[0]?.id ?? '')
    } else {
      setModel(customModel)
    }
  }

  // Reset ollama-specific state as soon as the preset changes away from
  // 'ollama' -- adjusted during render (same pattern as JobsTable's
  // page-reset) rather than a synchronous setState at the top of the effect
  // below, which only needs to own the actual fetch (a real external-system
  // sync) now.
  const [prevPreset, setPrevPreset] = useState(preset)
  if (prevPreset !== preset) {
    setPrevPreset(preset)
    if (preset !== 'ollama') {
      setOllamaModels([])
      setOllamaError(null)
    }
  }

  // Fetch Ollama models whenever the ollama preset is selected or base URL
  // changes. The loading/error reset is inside the first .then() (a
  // microtask away, imperceptibly later than firing synchronously) rather
  // than at the top of the effect body -- keeps the whole fetch sequence in
  // callback form, matching the pattern already used elsewhere in this file
  // (react-hooks/set-state-in-effect flags synchronous setState in an
  // effect's own body, not inside a promise callback).
  useEffect(() => {
    if (preset !== 'ollama') return
    const url = customBaseUrl || 'http://localhost:11434/v1'
    // The address is asked on each keystroke: an answer for an earlier one
    // must not replace the answer for what is typed now.
    let stale = false
    Promise.resolve()
      .then(() => {
        setOllamaLoading(true)
        setOllamaError(null)
        return aiApi.getOllamaModels(url)
      })
      .then((models) => {
        if (stale) return
        setOllamaModels(models)
        if (models.length > 0) {
          setCustomModel((prev) => prev || models[0].name)
        }
      })
      .catch((e) => {
        if (!stale) setOllamaError(errorMessage(e))
      })
      .finally(() => {
        if (!stale) setOllamaLoading(false)
      })
    return () => {
      stale = true
    }
  }, [preset, customBaseUrl])

  // Fetch OpenRouter limits whenever we're on the openrouter preset and configured
  useEffect(() => {
    if (!cfg?.configured || detectPreset(cfg) !== 'openrouter') return
    const ask = () =>
      aiApi
        .getOpenRouterLimits()
        .then(setOrLimits)
        .catch(() => {})
    void ask()
    const id = setInterval(ask, 30_000)
    return () => clearInterval(id)
  }, [cfg])

  // Clean up polling interval on unmount
  useEffect(
    () => () => {
      if (pollRef.current) clearInterval(pollRef.current)
    },
    [],
  )

  async function handleOpenRouterLogin() {
    try {
      const url = await aiApi.getOpenRouterAuthUrl()
      // Opened after the address was fetched, so a browser may block it: say
      // so, rather than wait for a sign-in that cannot happen.
      if (!window.open(url, '_blank', 'width=600,height=700')) {
        setError(
          'The browser blocked the sign-in window. Allow pop-ups for this page, then try again.',
        )
        return
      }
      setOrPolling(true)
      const started = Date.now()
      if (pollRef.current) clearInterval(pollRef.current)
      pollRef.current = setInterval(async () => {
        // A sign-in window closed without signing in: stop asking.
        if (Date.now() - started > LOGIN_WAIT_MS) {
          if (pollRef.current) clearInterval(pollRef.current)
          setOrPolling(false)
          return
        }
        try {
          const updated = await aiApi.getConfig()
          if (
            updated.configured &&
            updated.base_url?.includes('openrouter.ai')
          ) {
            setCfg(updated)
            setPreset('openrouter')
            setModel(updated.model)
            setOrPolling(false)
            if (pollRef.current) clearInterval(pollRef.current)
            setSuccess(true)
            setTimeout(() => setSuccess(false), 2000)
          }
        } catch {
          /* ignore */
        }
      }, 1500)
    } catch (e) {
      setError(errorMessage(e))
    }
  }

  async function handleSave() {
    setError(null)
    setSuccess(false)
    setSaving(true)
    try {
      const isCustom = preset === 'custom'
      const isOllama = preset === 'ollama'
      const isOpenRouter = preset === 'openrouter'
      const isAnthropic = preset === 'anthropic'
      const provider = isAnthropic ? 'anthropic' : 'openai-compat'
      const base_url = isAnthropic
        ? null
        : isCustom || isOllama
          ? customBaseUrl.trim()
          : (presetObj.base_url as string)
      const resolvedModel =
        isCustom || isOllama || isOpenRouter ? customModel.trim() : model

      const patch: Record<string, unknown> = {
        provider,
        base_url,
        model: resolvedModel,
      }
      if (apiKey.trim()) {
        patch.api_key = apiKey.trim()
      } else if (isOllama) {
        patch.api_key = 'ollama'
      } else if (isOpenRouter && cfg?.configured) {
        // keep existing key from OAuth
      } else if (isOpenRouter && !cfg?.configured) {
        setError(
          'Use the "Login with OpenRouter" button to connect, or paste a key manually.',
        )
        setSaving(false)
        return
      } else if (!cfg?.configured) {
        setError('API key is required')
        setSaving(false)
        return
      }

      const updated = await aiApi.updateConfig(patch)
      setCfg(updated)
      setApiKey('')
      setSuccess(true)
      setTimeout(() => {
        setSuccess(false)
        onSaved()
      }, 1200)
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setSaving(false)
    }
  }

  if (loading) return <div className="p-4 text-sm text-fg-muted">Loading…</div>

  const isCustom = preset === 'custom'
  const isOllama = preset === 'ollama'
  const isOpenRouter = preset === 'openrouter'
  const isFreeText = isCustom || isOllama || isOpenRouter
  const isAnthropic = preset === 'anthropic'
  const effectiveModel = isFreeText ? customModel : model

  return (
    <div className="p-4 space-y-4 text-sm">
      <div>
        <p className="font-semibold text-fg mb-1">AI Assistant Settings</p>
        {cfg?.configured ? (
          <p className="inline-flex items-center gap-1 text-xs text-success-emphasis">
            <Check size={12} />
            {cfg.provider === 'anthropic'
              ? 'Claude'
              : cfg.base_url?.includes('groq')
                ? 'Groq'
                : cfg.base_url?.includes('google')
                  ? 'Gemini'
                  : cfg.base_url?.includes('openrouter')
                    ? 'OpenRouter'
                    : cfg.base_url?.includes('11434')
                      ? 'Ollama'
                      : 'Custom'}{' '}
            —{' '}
            {cfg.base_url?.includes('11434') ||
            cfg.base_url?.includes('openrouter')
              ? cfg.model
              : `key ${cfg.key_hint}`}
            {cfg.source === 'env' && (
              <span className="text-fg-subtle ml-1">(via env)</span>
            )}
          </p>
        ) : loadError ? (
          <Problem of={loadError} className="text-xs" />
        ) : (
          <p className="text-xs text-danger-emphasis">Not configured</p>
        )}
      </div>

      {/* Provider */}
      <SelectField
        label="Provider"
        info={
          presetObj.docs && !isOllama ? (
            <>
              Get a free API key at{' '}
              <a
                href={presetObj.docs}
                target="_blank"
                rel="noreferrer"
                className="text-accent hover:underline"
              >
                {presetObj.docs.replace('https://', '')}
              </a>
            </>
          ) : isOllama ? (
            <>
              {note}{' '}
              <a
                href="https://ollama.com"
                target="_blank"
                rel="noreferrer"
                className="text-accent hover:underline"
              >
                ollama.com
              </a>
            </>
          ) : isOpenRouter ? (
            note
          ) : undefined
        }
        value={preset}
        onValue={(v) => handlePresetChange(v as PresetProviderId)}
        className="w-full"
      >
        <Options of={PRESET_PROVIDERS} by={(p) => [p.id, p.label]} />
      </SelectField>

      {/* Base URL — editable for ollama and custom */}
      {(isCustom || isOllama) && (
        <TextField
          label="Base URL"
          info={
            isOllama
              ? 'Change if Ollama runs on a different host/port.'
              : undefined
          }
          value={customBaseUrl}
          onValue={setCustomBaseUrl}
          placeholder="http://localhost:11434/v1"
          inputMode="url"
          autoCapitalize="none"
          autoCorrect="off"
          spellCheck={false}
          className="w-full"
        />
      )}

      {/* OpenRouter OAuth + limits */}
      {isOpenRouter && (
        <div className="space-y-2">
          <Button
            className="w-full"
            onClick={handleOpenRouterLogin}
            disabled={orPolling}
          >
            {orPolling ? (
              <>
                {SPINNING}
                Waiting for login…
              </>
            ) : cfg?.configured && detectPreset(cfg) === 'openrouter' ? (
              <>
                <RotateCcw size={14} /> Reconnect with OpenRouter
              </>
            ) : (
              <>
                <ArrowRight size={14} /> Login with OpenRouter
              </>
            )}
          </Button>

          {/* Live limits widget */}
          {orLimits?.data && (
            <div className="rounded-md border border-border bg-canvas-subtle px-3 py-2 text-xs space-y-1">
              <div className="flex justify-between text-fg">
                <span className="font-medium">Daily request limit</span>
                <span>
                  {orLimits.data.rate_limit?.requests ?? '—'} /{' '}
                  {orLimits.data.rate_limit?.interval ?? 'day'}
                </span>
              </div>
              {orLimits.data.limit !== null &&
                typeof orLimits.data.usage === 'number' && (
                  <div className="flex justify-between text-fg-muted">
                    <span>Credit usage</span>
                    <span>${orLimits.data.usage.toFixed(4)}</span>
                  </div>
                )}
              <div className="flex justify-between text-fg-muted">
                <span>Free tier</span>
                <span>{orLimits.data.is_free_tier ? 'Yes' : 'No'}</span>
              </div>
            </div>
          )}
        </div>
      )}

      {/* API key */}
      {!isOllama && (
        <TextField
          label="API key"
          info={
            <>
              {cfg?.configured
                ? 'Leave blank to keep existing key.'
                : 'Required.'}{' '}
              Saved to _civex/config.toml.
            </>
          }
          type="password"
          value={apiKey}
          onValue={setApiKey}
          placeholder={
            cfg?.configured
              ? `Current: ${cfg.key_hint}`
              : presetObj.key_placeholder
          }
          className="w-full"
        />
      )}

      {/* Model */}
      <div>
        <span className="block text-xs font-medium text-fg mb-1">Model</span>
        {isOllama ? (
          ollamaLoading ? (
            <div className="flex items-center gap-2 text-xs text-fg-muted py-2">
              {SPINNING}
              Detecting installed models…
            </div>
          ) : ollamaError ? (
            <div className="space-y-2">
              <p role="alert" className="text-xs text-danger">
                {ollamaError}
              </p>
              <p className="text-xs text-fg-subtle">
                Make sure Ollama is running:{' '}
                <code className="bg-border-muted px-1 rounded-md">
                  ollama serve
                </code>
              </p>
              <TextField
                label="Model"
                hideLabel
                value={customModel}
                onValue={setCustomModel}
                placeholder="qwen2.5:7b"
                className="w-full"
              />
            </div>
          ) : ollamaModels.length === 0 ? (
            <div className="space-y-2">
              <p className="text-xs text-fg-muted">No models installed.</p>
              <p className="text-xs text-fg-subtle">
                Run{' '}
                <code className="bg-border-muted px-1 rounded-md">
                  ollama pull qwen2.5:7b
                </code>{' '}
                then refresh.
              </p>
            </div>
          ) : (
            <SelectField
              label="Model"
              hideLabel
              info="Tool calling requires qwen2.5, llama3.1, or mistral."
              value={customModel}
              onValue={setCustomModel}
              className="w-full"
            >
              <Options
                of={ollamaModels}
                by={(m) => [
                  m.name,
                  `${m.name} — ${
                    m.size >= 1e9
                      ? `${(m.size / 1e9).toFixed(1)} GB`
                      : `${Math.round(m.size / 1e6)} MB`
                  }`,
                ]}
              />
            </SelectField>
          )
        ) : isFreeText || presetObj.models.length === 0 ? (
          <>
            <TextField
              label="Model"
              hideLabel
              value={customModel}
              onValue={setCustomModel}
              placeholder={
                isAnthropic
                  ? 'claude-sonnet-4-6'
                  : isOpenRouter
                    ? 'e.g. anthropic/claude-3.5-sonnet (paid) or the free options below'
                    : 'model name'
              }
              list={isOpenRouter ? 'openrouter-model-suggestions' : undefined}
              className="w-full"
            />
            {isOpenRouter && (
              <datalist id="openrouter-model-suggestions">
                <Options of={presetObj.models} by={(m) => [m.id, m.label]} />
              </datalist>
            )}
          </>
        ) : (
          <SelectField
            label="Model"
            hideLabel
            value={effectiveModel || presetObj.models[0]?.id || ''}
            onValue={setModel}
            className="w-full"
          >
            <Options of={presetObj.models} by={(m) => [m.id, m.label]} />
          </SelectField>
        )}
      </div>

      <Problem of={error} className="text-xs" />
      {success && (
        <p
          aria-hidden="true"
          className="inline-flex items-center gap-1 text-xs text-success-emphasis"
        >
          <Check size={12} /> Saved
        </p>
      )}
      {/* Always here, so that its change is what a screen reader hears. */}
      <span role="status" className="sr-only">
        {success ? 'Saved' : ''}
      </span>

      <Button
        variant="primary"
        className="w-full"
        onClick={handleSave}
        disabled={saving}
      >
        {saving ? 'Saving…' : 'Save'}
      </Button>
    </div>
  )
}
