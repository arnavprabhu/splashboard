/**
 * The lower Status bands: Active requests, Memory, SSD streaming, Neural Engine, Cache, Scheduler &
 * admission, Latency and Claude Code. Field names are Splash's `/status` schema 8
 * (runtime/engine/Status.cpp, server/latency.py; `weights` since 1.2.1, `ane_ffn` since 1.3.0,
 * `active_requests` and the SSD cache's live limit and write gate since 1.3.2, the streamed
 * stores, `kv_spill` and `kv_mode` since 1.4.0). Loaded lazily: they sit below the fold.
 */
import type { ComponentChildren } from 'preact';
import { useEffect, useMemo, useState } from 'preact/hooks';
import { Link } from 'wouter-preact';
import { ApiError } from '../../api/client';
import { Banner } from '../../components/Banner';
import { CodeBlock } from '../../components/CodeBlock';
import { copyText } from '../../components/CopyButton';
import { toast, toastError } from '../../components/Toast';
import { Disclosure } from '../../components/Disclosure';
import { Select } from '../../components/inputs';
import { KeyValue, MeterBar, type KeyValueItem } from '../../components/KeyValue';
import { Section } from '../../components/Section';
import { Table } from '../../components/Table';
import { DASH, formatBytes, formatCount, formatMs, formatPercent, tildePath } from '../../lib/format';
import { useApi } from '../../lib/use-api';
import { engine, settings } from '../../store';
import { liveSample, loadSystem, systemInfo } from '../../store/live';
import { t } from '../../strings/bands';
import { fetchApiKey, modelProfiles, recalibrateAnE, releaseMemory } from './api';
import {
  FAILURE_FIELDS,
  STAGES,
  activeRequests,
  cacheOffReason,
  checkpointEntries,
  claudeEnv,
  diskEnabled,
  diskWrites,
  isRecord,
  kvModeOf,
  launchCommand,
  promptProgress,
  rawGet,
  rawNum,
  showsKvMode,
  spillTarget,
  stageBuckets,
  stageMeanMs,
  stagePercentileMs,
  streamingOf,
  viewOf,
  type Stage,
} from './logic';

const bytes = (v: number | null) => (v === null ? DASH : formatBytes(v));
const count = (v: number | null) => (v === null ? DASH : formatCount(v));

/** A folded band's one line: the parts it has, " · " apart. */
function joinSummary(parts: readonly (ComponentChildren | null | undefined)[]): string | null {
  const text = parts.filter((p) => typeof p === 'string' && p !== '') as string[];
  return text.length ? text.join(' · ') : null;
}

export interface BandsProps {
  raw: Record<string, unknown> | null;
  /** The engine is not running: bands collapse to their labels. */
  stopped: boolean;
}

function Stopped({ label }: { label: string }) {
  return (
    <Section label={label} tight>
      <p class="meta">{t('bands.bands.stopped')}</p>
    </Section>
  );
}

function groupMissing(raw: unknown, group: string): boolean {
  return raw !== null && rawGet(raw, group) === undefined;
}

/** `--idle-release` as written: 600 → "10 m", 7200 → "2 h", 90 → "90 s". */
export function idleText(seconds: number): string {
  if (seconds >= 3600 && seconds % 3600 === 0) return `${seconds / 3600} h`;
  if (seconds >= 60 && seconds % 60 === 0) return `${seconds / 60} m`;
  return `${formatCount(seconds)} s`;
}

/** The Weights row: Splash's `weights` block (1.2.1+), `—` without it. A restore under way
 * (`restoring`, 1.3.2+) keeps `released` true until the last image is back. */
export function weightsItem(raw: unknown): KeyValueItem {
  const released = rawGet(raw, 'weights.released');
  const restoring = rawGet(raw, 'weights.restoring') === true;
  const idle = rawGet(raw, 'weights.idle_release_seconds');
  const restores = rawNum(raw, 'weights.restores');
  const meta = [
    idle === null ? t('bands.memory.weights_keep') : typeof idle === 'number' ? t('bands.memory.weights_idle', { d: idleText(idle) }) : null,
    restores === null ? null : t('bands.memory.weights_restores', { n: restores }),
  ].filter(Boolean);
  return {
    key: 'weights',
    label: t('bands.memory.weights'),
    value: restoring
      ? t('bands.memory.weights_restoring')
      : typeof released === 'boolean'
        ? t(released ? 'bands.memory.weights_released' : 'bands.memory.weights_loaded')
        : null,
    // The accent means live: a restore a request is waiting on.
    accent: restoring,
    meta: meta.length ? meta.join(' · ') : undefined,
  };
}

// ---------- Active requests (Splash 1.3.2 `active_requests`) ----------

const PHASES = ['queued', 'waiting_resources', 'waiting_prefix', 'prefill', 'decode', 'waiting_mask', 'completed', 'cancelled', 'failed'] as const;
type Phase = (typeof PHASES)[number];

/** Each request the engine holds now, from the live sample (1 s). Hidden when there are none. */
export function ActiveRequestsBand({ raw, stopped }: BandsProps) {
  const rows = stopped ? [] : activeRequests(liveSample.value, raw);
  if (rows.length === 0) return null;
  return (
    <Section label={t('bands.active.label')} id="active-requests" meta={t('bands.active.meta', { n: rows.length })}>
      <Table
        caption={t('bands.active.label')}
        rowKey={(r) => String(r.id)}
        rows={rows}
        columns={[
          { key: 'id', label: t('bands.active.id'), render: (r) => <span class="mono">{r.id}</span> },
          {
            key: 'phase',
            label: t('bands.active.phase'),
            render: (r) => ((PHASES as readonly string[]).includes(r.phase) ? t(`bands.active.phase.${r.phase as Phase}`) : r.phase),
          },
          { key: 'priority', label: t('bands.active.priority'), render: (r) => r.priority ?? DASH },
          {
            key: 'prompt',
            label: t('bands.active.prompt'),
            align: 'right',
            render: (r) => {
              const p = promptProgress(r);
              return p === null
                ? DASH
                : t('bands.active.prompt_v', { d: formatCount(r.prompt_processed), n: formatCount(r.prompt_tokens), p: formatPercent(p, 0) });
            },
          },
          {
            key: 'output',
            label: t('bands.active.output'),
            align: 'right',
            render: (r) =>
              r.max_new_tokens ? t('bands.active.output_v', { g: formatCount(r.generated_tokens), m: formatCount(r.max_new_tokens) }) : formatCount(r.generated_tokens),
          },
          // Only a target whose KV can spill to the SSD cache says where each request's KV is.
          ...(showsKvMode(rows)
            ? [
                {
                  key: 'kv',
                  label: t('bands.active.kv'),
                  render: (r: (typeof rows)[number]) => {
                    const mode = kvModeOf(r);
                    return mode ? t(`bands.active.kv.${mode}`) : DASH;
                  },
                },
              ]
            : []),
          { key: 'age', label: t('bands.active.age'), align: 'right', render: (r) => (r.age_ms == null ? DASH : formatMs(r.age_ms)) },
        ]}
      />
    </Section>
  );
}

// ---------- Memory ----------

/** Whether "Release memory" applies: a model is loaded and its weights are in memory. */
export function canReleaseMemory(state: string | null | undefined, raw: unknown): boolean {
  if (state !== 'ready' && state !== 'busy') return false;
  return rawGet(raw, 'weights.released') !== true;
}

/** Release memory now (POST /engine/release-memory). The manager's 409s (busy, no model) are
 * plain advice, so they show as a toast of their own; anything else is an error. */
export function ReleaseMemoryButton({ raw }: { raw: unknown }) {
  const [busy, setBusy] = useState(false);
  if (!canReleaseMemory(engine.value?.state, raw)) return null;
  return (
    <span class="cluster">
      <button
        type="button"
        class="btn"
        data-variant="text"
        data-size="s"
        disabled={busy}
        onClick={async () => {
          setBusy(true);
          try {
            await releaseMemory();
            toast(t('bands.memory.released_toast'));
          } catch (err) {
            if (err instanceof ApiError && err.status === 409) toast(err.message);
            else toastError(t('bands.memory.release_failed'), err);
          } finally {
            setBusy(false);
          }
        }}
      >
        {busy ? t('bands.memory.releasing') : t('bands.memory.release')}
      </button>
      <span class="meta">{t('bands.memory.release_hint')}</span>
    </span>
  );
}

/** Requests waiting for memory on Splash's ledger (`memory_governor.claims`, Splash 1.6.0):
 * a request that must wait no longer holds up the ones behind it. No row before 1.6.0. */
export function claimsItem(raw: unknown): KeyValueItem[] {
  if (!isRecord(rawGet(raw, 'memory_governor.claims'))) return [];
  const waiting = rawNum(raw, 'memory_governor.claims.waiting') ?? 0;
  const oldest = rawNum(raw, 'memory_governor.claims.oldest_ms');
  return [
    {
      key: 'claims',
      label: t('bands.memory.claims'),
      value:
        waiting > 0
          ? t('bands.memory.claims_v', { n: waiting, b: bytes(rawNum(raw, 'memory_governor.claims.bytes')) })
          : t('bands.memory.claims_none'),
      meta: waiting > 0 && oldest !== null ? t('bands.memory.claims_oldest', { d: formatMs(oldest) }) : undefined,
    },
  ];
}

export function MemoryBand({ raw, stopped }: BandsProps) {
  useEffect(() => {
    void loadSystem();
  }, []);
  if (stopped) return <Stopped label={t('bands.memory.label')} />;
  const charged = rawNum(raw, 'memory_governor.charged_bytes');
  const limit = rawNum(raw, 'memory_governor.limit_bytes');
  const pressure = rawGet(raw, 'memory_governor.system_pressure');
  const growth = rawGet(raw, 'memory_governor.growth_allowed');
  const healthy = rawGet(raw, 'metal.healthy');
  const ram = systemInfo.value?.memory_bytes ?? null;
  const pressureText = typeof pressure === 'string' ? t(`bands.memory.pressure.${pressure as 'normal'}`) || pressure : null;
  const items: KeyValueItem[] = [
    {
      key: 'charged',
      label: t('bands.memory.charged'),
      value:
        charged !== null && limit !== null
          ? `${t('bands.memory.charged_v', { c: formatBytes(charged), l: formatBytes(limit) })} · ${formatPercent(limit > 0 ? charged / limit : null)}`
          : null,
    },
    {
      key: 'current',
      label: t('bands.memory.current'),
      value:
        rawNum(raw, 'memory_actual.current_bytes') === null
          ? null
          : `${bytes(rawNum(raw, 'memory_actual.current_bytes'))} · ${bytes(rawNum(raw, 'memory_actual.peak_bytes'))}`,
      meta: t('bands.memory.allocated', { v: bytes(rawNum(raw, 'memory_actual.allocated_bytes')) }),
    },
    { key: 'headroom', label: t('bands.memory.headroom'), value: rawNum(raw, 'memory_governor.headroom_bytes') === null ? null : bytes(rawNum(raw, 'memory_governor.headroom_bytes')) },
    {
      key: 'host',
      label: t('bands.memory.host'),
      value:
        rawNum(raw, 'memory_governor.host_available_bytes') === null
          ? null
          : `${bytes(rawNum(raw, 'memory_governor.host_available_bytes'))} · ${bytes(rawNum(raw, 'memory_governor.host_reserve_bytes'))}`,
      meta: t('bands.memory.host_of', { ram: ram === null ? DASH : formatBytes(ram) }),
    },
    {
      key: 'spare',
      label: t('bands.memory.spare'),
      value:
        rawNum(raw, 'memory_governor.host_spare_bytes') === null
          ? null
          : t('bands.memory.spare_v', {
              s: bytes(rawNum(raw, 'memory_governor.host_spare_bytes')),
              r: bytes(rawNum(raw, 'memory_governor.host_spare_reserve_bytes')),
            }),
      meta:
        rawNum(raw, 'memory_governor.host_headroom_bytes') === null
          ? undefined
          : t('bands.memory.spare_room', { v: bytes(rawNum(raw, 'memory_governor.host_headroom_bytes')) }),
    },
    {
      key: 'pressure',
      label: t('bands.memory.pressure'),
      value: pressureText,
      accent: pressure === 'critical',
      meta: typeof rawGet(raw, 'memory_pressure') === 'string' ? t('bands.memory.top_pressure', { v: String(rawGet(raw, 'memory_pressure')) }) : undefined,
    },
    {
      key: 'growth',
      label: t('bands.memory.growth'),
      value: typeof growth === 'boolean' ? t(growth ? 'bands.memory.growth.allowed' : 'bands.memory.growth.denied') : null,
      meta: rawNum(raw, 'memory_governor.denied_reservations') !== null ? t('bands.memory.denied', { n: rawNum(raw, 'memory_governor.denied_reservations') ?? 0 }) : undefined,
    },
    ...claimsItem(raw),
    {
      key: 'metal',
      label: t('bands.memory.metal'),
      value:
        typeof healthy === 'boolean'
          ? healthy
            ? t('bands.memory.metal_ok')
            : t('bands.memory.metal_failed', { reason: String(rawGet(raw, 'metal.failure_reason') ?? '') })
          : null,
      accent: healthy === false,
      meta:
        (rawNum(raw, 'metal.pipelines_created_while_serving') ?? 0) > 0
          ? t('bands.memory.metal_built', { n: count(rawNum(raw, 'metal.pipelines_created_while_serving')) })
          : undefined,
    },
    weightsItem(raw),
    { key: 'fits', label: t('bands.memory.fits'), value: typicalRequests(raw) },
  ];
  return (
    <Section
      label={t('bands.memory.label')}
      id="memory"
      fold={{
        summary: joinSummary([
          charged !== null && limit !== null ? t('bands.fold.memory', { c: formatBytes(charged), l: formatBytes(limit) }) : null,
          rawNum(raw, 'memory_governor.headroom_bytes') === null ? null : t('bands.fold.headroom', { v: bytes(rawNum(raw, 'memory_governor.headroom_bytes')) }),
          pressureText ? t('bands.fold.pressure', { v: pressureText }) : null,
        ]),
      }}
    >
      <div class="stack">
        {groupMissing(raw, 'memory_governor') ? (
          <p class="meta">{t('bands.bands.not_reported')}</p>
        ) : (
          <MeterBar
            label={t('bands.memory.meter')}
            segments={[
              { label: t('bands.memory.charged'), value: charged },
              { label: t('bands.memory.headroom'), value: limit !== null && charged !== null ? Math.max(0, limit - charged) : null },
            ]}
            total={limit}
            valueText={charged !== null && limit !== null ? t('bands.memory.charged_v', { c: formatBytes(charged), l: formatBytes(limit) }) : undefined}
          />
        )}
        <KeyValue items={items} label={t('bands.memory.label')} />
        <ReleaseMemoryButton raw={raw} />
        <p class="meta">{t('bands.memory.explainer')}</p>
      </div>
    </Section>
  );
}

// ---------- SSD streaming (Splash 1.4.0) ----------

const rate = (v: number | null) => (v === null ? DASH : formatPercent(v));

/** The expert store's size (Splash 1.6.0): under `--expert-memory auto` it grows in chunks
 * from its floor to its cap as memory allows and gives chunks back while requests or other
 * apps need the memory; a size fixes it (floor = cap). Null before 1.6.0. */
export function expertStore(experts: unknown): string | null {
  const cap = rawNum(experts, 'cap_bytes');
  const floor = rawNum(experts, 'floor_bytes');
  const chunks = rawNum(experts, 'chunks');
  const capChunks = rawNum(experts, 'cap_chunks');
  if (cap === null || floor === null) return null;
  if (floor >= cap || chunks === null || !capChunks) return t('bands.stream.store_fixed', { m: bytes(cap) });
  const store = t('bands.stream.store', { c: bytes((cap * chunks) / capChunks), m: bytes(cap), f: bytes(floor) });
  const shrinks = rawNum(experts, 'shrinks') ?? 0;
  const regrows = rawNum(experts, 'regrows') ?? 0;
  return shrinks + regrows > 0 ? `${store} · ${t('bands.stream.store_moves', { s: count(shrinks), r: count(regrows) })}` : store;
}

/** What streams from the SSD: routed experts, Flash-Next's PLE table and long requests' KV.
 * Hidden unless something streams; the accent marks only a failure. */
export function StreamingBand({ raw, stopped }: BandsProps) {
  const streaming = stopped ? null : streamingOf(raw);
  if (!streaming) return null;
  const { experts, table, spill } = streaming;
  const items: KeyValueItem[] = [];
  if (experts) {
    const failure = rawGet(experts, 'failure');
    items.push({
      key: 'experts',
      label: t('bands.stream.experts'),
      value:
        typeof failure === 'string' && failure
          ? t('bands.stream.failed', { reason: failure })
          : t('bands.stream.experts_v', {
              r: count(rawNum(experts, 'resident')),
              s: count(rawNum(experts, 'slots')),
              e: count(rawNum(experts, 'experts')),
            }),
      accent: typeof failure === 'string' && failure !== '',
      meta: [
        t('bands.stream.experts_meta', {
          h: rate(rawNum(experts, 'decode.hit_rate')),
          b: bytes((rawNum(experts, 'prefill.read_bytes') ?? 0) + (rawNum(experts, 'decode.read_bytes') ?? 0)),
          a: bytes(rawNum(experts, 'arena_bytes')),
        }),
        expertStore(experts),
      ]
        .filter(Boolean)
        .join(' · '),
    });
  }
  if (table) {
    const poisoned = rawGet(table, 'poisoned') === true;
    const errors = rawNum(table, 'read_errors');
    items.push({
      key: 'table',
      label: t('bands.stream.table'),
      value: poisoned
        ? t('bands.stream.failed', { reason: String(rawGet(table, 'failure') || t('bands.stream.table_poisoned')) })
        : t('bands.stream.table_v', { c: bytes(rawNum(table, 'cache_bytes')), t: bytes(rawNum(table, 'table_bytes')) }),
      accent: poisoned,
      meta: t('bands.stream.table_meta', { h: rate(rawNum(table, 'decode.hit_rate')), b: bytes(rawNum(table, 'read_bytes')), e: count(errors) }),
    });
  }
  if (spill) {
    const writeFailures = rawNum(spill, 'write_through.failures') ?? 0;
    const readFailures = rawNum(spill, 'block_cache.read_failures') ?? 0;
    const lines: ComponentChildren[] = [
      t('bands.stream.kv_requests', { s: count(rawNum(spill, 'requests.spill')), r: count(rawNum(spill, 'requests.resident')) }),
      t('bands.stream.kv_quota', {
        b: bytes(rawNum(spill, 'pages.spilled_bytes')),
        h: bytes(rawNum(spill, 'quota.held_bytes')),
        l: bytes(rawNum(spill, 'quota.active_limit_bytes')),
      }),
      rawGet(spill, 'block_cache') === null ? null : t('bands.stream.kv_hits', { h: rate(rawNum(spill, 'block_cache.hit_rate')), b: bytes(rawNum(spill, 'block_cache.bytes')) }),
      t('bands.stream.kv_refused', {
        q: count(rawNum(spill, 'requests.refused.quota')),
        w: count(rawNum(spill, 'requests.refused.write_budget')),
        c: count(rawNum(spill, 'requests.refused.closed')),
        b: count(rawNum(spill, 'requests.bounded')),
      }),
    ];
    items.push({
      key: 'kv',
      label: t('bands.stream.kv'),
      value: (
        <span class="band-lines">
          {lines.filter(Boolean).map((l, i) => (
            <span key={i}>{l}</span>
          ))}
          {writeFailures + readFailures > 0 && (
            <span class="acc" data-accent="true" data-testid="spill-failures">
              {t('bands.stream.kv_failures', { w: count(writeFailures), r: count(readFailures) })}
            </span>
          )}
        </span>
      ),
    });
  }
  return (
    <Section label={t('bands.stream.label')} id="ssd-streaming">
      <div class="stack">
        <KeyValue items={items} label={t('bands.stream.label')} />
        <p class="meta">{t('bands.stream.explainer')}</p>
      </div>
    </Section>
  );
}

// ---------- Neural Engine (Splash 1.3.0 `ane_ffn`) ----------

/** The reason Splash gives when `--disable-ane` turned the split off (AneFfnStartup.cpp). */
export const ANE_DISABLED_REASON = 'as given';
const ANE_STATES = ['split', 'off', 'stopped'] as const;

/** Whether "Recalibrate" applies: no split is running, so the calibration this Mac kept
 * (no gain, a failure) is what stopped it. With the Neural Engine off there is none. */
export function canRecalibrateAnE(raw: unknown): boolean {
  const ane = rawGet(raw, 'ane_ffn');
  if (!isRecord(ane) || ane.state === 'split') return false;
  const serve = (settings.value?.settings.global?.serve ?? {}) as { disable_ane?: boolean };
  return serve.disable_ane !== true;
}

/** Calibrate the Neural Engine's prefill split again (POST /engine/recalibrate-ane, Splash 1.7.1):
 * the option goes to the next start alone, so a dense model whose calibration fell back to the
 * GPU alone gets another chance. The manager's 409s are plain advice of its own. */
export function RecalibrateAnEButton({ raw }: { raw: unknown }) {
  const [busy, setBusy] = useState(false);
  if (!canRecalibrateAnE(raw)) return null;
  return (
    <span class="cluster">
      <button
        type="button"
        class="btn"
        data-variant="text"
        data-size="s"
        disabled={busy}
        onClick={async () => {
          setBusy(true);
          try {
            await recalibrateAnE();
            toast(t('bands.ane.recalibrate_toast'));
          } catch (err) {
            if (err instanceof ApiError && err.status === 409) toast(err.message);
            else toastError(t('bands.ane.recalibrate_failed'), err);
          } finally {
            setBusy(false);
          }
        }}
      >
        {busy ? t('bands.ane.recalibrating') : t('bands.ane.recalibrate')}
      </button>
      <span class="meta">{t('bands.ane.recalibrate_hint')}</span>
    </span>
  );
}

export function NeuralEngineBand({ raw, stopped }: BandsProps) {
  const label = t('bands.ane.label');
  if (stopped) return <Stopped label={label} />;
  if (groupMissing(raw, 'ane_ffn'))
    return (
      <Section label={label} id="neural-engine" tight>
        <p class="meta">{t('bands.bands.not_reported')}</p>
      </Section>
    );
  const state = rawGet(raw, 'ane_ffn.state');
  const known = (ANE_STATES as readonly unknown[]).includes(state) ? (state as (typeof ANE_STATES)[number]) : null;
  const reason = rawGet(raw, 'ane_ffn.reason');
  const reasonText =
    typeof reason === 'string' && reason ? (reason === ANE_DISABLED_REASON ? t('bands.ane.reason_disabled') : reason) : undefined;
  const share = rawNum(raw, 'ane_ffn.share');
  const rows = rawNum(raw, 'ane_ffn.minimum_rows');
  const commands = rawNum(raw, 'ane_ffn.split_commands');
  const items: KeyValueItem[] = [
    {
      key: 'state',
      label: t('bands.ane.state'),
      value: known ? t(`bands.ane.state.${known}`) : typeof state === 'string' ? state : null,
      // The accent means live: only a split that is serving.
      accent: known === 'split',
      meta: known === 'split' ? undefined : reasonText,
    },
  ];
  // Off: nothing ran, and share and minimum_rows are 0 (DEVELOPMENT.md, /status fields).
  if (known !== 'off')
    items.push(
      { key: 'share', label: t('bands.ane.share'), value: share === null ? null : t('bands.ane.share_v', { p: formatPercent(share) }) },
      { key: 'chunk', label: t('bands.ane.chunk'), value: rows === null ? null : t('bands.ane.chunk_v', { n: rows }) },
      {
        key: 'evaluations',
        label: t('bands.ane.evaluations'),
        value: count(rawNum(raw, 'ane_ffn.evaluations')),
        meta: commands === null ? undefined : t('bands.ane.commands', { n: commands }),
      },
      { key: 'time', label: t('bands.ane.time'), value: rawNum(raw, 'ane_ffn.ane_ms') === null ? null : formatMs(rawNum(raw, 'ane_ffn.ane_ms')) },
      { key: 'reruns', label: t('bands.ane.reruns'), value: count(rawNum(raw, 'ane_ffn.reruns')), meta: t('bands.ane.reruns_meta') },
    );
  return (
    <Section
      label={label}
      id="neural-engine"
      fold={{
        summary: joinSummary([
          items[0]?.value ?? null,
          known === 'split' && share !== null ? t('bands.ane.share_v', { p: formatPercent(share) }) : null,
        ]),
      }}
    >
      <div class="stack">
        <KeyValue items={items} label={label} />
        <RecalibrateAnEButton raw={raw} />
        <p class="meta">{t('bands.ane.explainer')}</p>
      </div>
    </Section>
  );
}

// ---------- Cache ----------

/** Why prompt reuse stopped since the engine started (`cache.reuse_ends`, Splash 1.8.0):
 * the reasons that happened, or nothing before any did. */
function reuseEnds(raw: unknown): string | null {
  const ends = (['nothing_matched', 'prefix_end', 'kv_without_state', 'disk_read_failed'] as const)
    .map((k) => [k, rawNum(raw, `cache.reuse_ends.${k}`) ?? 0] as const)
    .filter(([, n]) => n > 0);
  if (!ends.length) return null;
  const list = ends.map(([k, n]) => t(`bands.cache.reuse_end.${k}`, { n: count(n) })).join(' · ');
  return t('bands.cache.reuse_ends', { list });
}

/** What a full SSD cache gave up to stay within its quota (`disk.quota_given_up`,
 * Splash 1.8.0); nothing while it gave nothing up. */
function givenUp(raw: unknown): ComponentChildren {
  const n = (k: string) => rawNum(raw, `disk.quota_given_up.${k}`) ?? 0;
  const states = n('states') + n('state_copies');
  const kv = n('kv_copies') + n('window_parts');
  if (states + kv === 0) return null;
  return <span data-testid="ssd-given-up">{t('bands.cache.given_up', { s: count(states), k: count(kv) })}</span>;
}

export function CacheBand({ raw, stopped }: BandsProps) {
  if (stopped) return <Stopped label={t('bands.cache.label')} />;
  const serve = (settings.value?.settings.global?.serve ?? {}) as { max_cache_disk?: string | number; persistent_cache?: boolean };
  const capacity = rawNum(raw, 'disk.capacity_bytes');
  // What the cache may hold now: the quota, or less when the volume's free space leaves less.
  const limit = rawNum(raw, 'disk.limit_bytes') ?? capacity;
  const limited = limit !== null && capacity !== null && limit < capacity;
  const diskOn = diskEnabled(raw, serve.max_cache_disk);
  const writes = diskWrites(raw);
  const persistent = rawGet(raw, 'disk.persistent') === true;
  // Why Splash turned the SSD cache, or only its persistence, off this start.
  const notices = viewOf(engine.value?.view).notices;
  // Splash names the reason in /status from 1.7.0; before that it came from a notice.
  const offReasonRaw = rawGet(raw, 'disk.off_reason');
  const offReason = typeof offReasonRaw === 'string' && offReasonRaw !== '' ? offReasonRaw : null;
  const diskOff = diskOn ? null : (offReason ?? cacheOffReason(notices, 'disk_cache_off'));
  const persistentOff = persistent ? null : cacheOffReason(notices, 'persistent_cache_off');
  const checkpoints = checkpointEntries(rawGet(raw, 'state'))
    .map(([k, v]) => `${k.replace(/_/g, ' ')} ${k.endsWith('bytes') ? formatBytes(v) : formatCount(v)}`)
    .join(' · ');
  const failures = FAILURE_FIELDS.map(([name, path]) => ({ name, value: rawNum(raw, path) }));
  const anyFailure = failures.some((f) => (f.value ?? 0) > 0);
  const settingsLink = (
    <Link href="/settings/cache" class="mono-link">
      {t('bands.cache.settings')} ↗
    </Link>
  );
  const ramLines: ComponentChildren[] = [
    t('bands.cache.pages', {
      a: count(rawNum(raw, 'kv.pages_active')),
      c: count(rawNum(raw, 'kv.pages_cache')),
      f: count(rawNum(raw, 'kv.pages_free')),
      t: count(rawNum(raw, 'kv.pages_allocated')),
    }),
    t('bands.cache.kv_bytes', { b: bytes(rawNum(raw, 'kv.allocated_bytes')), r: bytes(rawNum(raw, 'kv.reclaimable_bytes')) }),
    // A sliding-window target (Flint, Inkling 2): the pages a window reads, the blocks that
    // hold their window unit, and those cached states' tails pin (Splash 1.8.0's shape).
    rawGet(raw, 'kv.window') && typeof rawGet(raw, 'kv.window') === 'object'
      ? t('bands.cache.window', {
          w: count(rawNum(raw, 'kv.window.window_pages')),
          u: count(rawNum(raw, 'kv.window.window_units')),
          p: count(rawNum(raw, 'kv.window.pinned_blocks')),
        })
      : null,
    t('bands.cache.states', {
      n: count(rawNum(raw, 'state.entries')),
      u: count(rawNum(raw, 'state.in_use')),
      i: count(rawNum(raw, 'state.idle_cached_cells')),
      b: bytes(rawNum(raw, 'state.bytes')),
    }),
    (rawNum(raw, 'cache.lost_state_misses') ?? 0) > 0
      ? t('bands.cache.lost', { n: count(rawNum(raw, 'cache.lost_state_misses')) })
      : null,
    // Splash 1.8.0: the share of prompt tokens the cache served, and why reuse stopped.
    (rawNum(raw, 'cache.prompt_tokens') ?? 0) > 0
      ? t('bands.cache.reused', {
          p: formatPercent(rawNum(raw, 'cache.token_hit_rate'), 0),
          r: count(rawNum(raw, 'cache.reused_tokens')),
          n: count(rawNum(raw, 'cache.prompt_tokens')),
          d: count(rawNum(raw, 'cache.reused_disk_tokens')),
        })
      : null,
    reuseEnds(raw),
    checkpoints ? t('bands.cache.checkpoints', { list: checkpoints }) : null,
    t('bands.cache.evictions', { n: count(rawNum(raw, 'state.in_use_evictions')) }),
  ];
  const used = rawNum(raw, 'disk.used_bytes');
  return (
    <Section
      label={t('bands.cache.label')}
      id="cache"
      fold={{
        summary: joinSummary([
          t('bands.fold.kv', { a: count(rawNum(raw, 'kv.pages_active')), t: count(rawNum(raw, 'kv.pages_allocated')) }),
          diskOn ? t('bands.fold.ssd', { u: bytes(used), l: bytes(limit) }) : t('bands.fold.ssd_off'),
          anyFailure ? t('bands.fold.failures') : null,
        ]),
      }}
    >
      <KeyValue
        label={t('bands.cache.label')}
        items={[
          {
            key: 'ram',
            label: t('bands.cache.ram'),
            value: (
              <span class="band-lines">
                {ramLines.filter(Boolean).map((l, i) => (
                  <span key={i}>{l}</span>
                ))}
              </span>
            ),
          },
          {
            key: 'ssd',
            label: t('bands.cache.ssd'),
            value: diskOn ? (
              <span class="band-lines">
                <MeterBar
                  label={t('bands.cache.ssd_meter')}
                  segments={[{ label: t('bands.cache.ssd'), value: used }]}
                  total={limit}
                  valueText={t('bands.cache.ssd_used', { u: bytes(used), c: bytes(limit) })}
                />
                <span>
                  {t('bands.cache.ssd_used', { u: bytes(used), c: bytes(limit) })} · {t('bands.cache.on_disk', { v: bytes(rawNum(raw, 'disk.file_bytes')) })}
                </span>
                {limited && (
                  <span data-testid="ssd-limited">
                    {t('bands.cache.limited', { c: bytes(capacity), f: bytes(rawNum(raw, 'disk.volume_available_bytes')) })}
                  </span>
                )}
                {writes && (
                  <span data-testid="ssd-writes">
                    {writes === 'closed' ? (
                      <span class="acc" data-accent="true">
                        {t('bands.cache.writes.closed')}
                      </span>
                    ) : (
                      t(`bands.cache.writes.${writes}`, { b: bytes(rawNum(raw, 'disk.write_budget_bytes')) })
                    )}
                    {writes === 'budget_spent' && spillTarget(raw) && ` · ${t('bands.cache.writes.long_refused')}`}
                  </span>
                )}
                <span>{t('bands.cache.kv_blocks', { n: count(rawNum(raw, 'disk.kv_blocks')), b: bytes(rawNum(raw, 'disk.kv_bytes')) })}</span>
                <span>
                  {t('bands.cache.demotions', {
                    n: count(rawNum(raw, 'disk.kv_demotions')),
                    r: count(rawNum(raw, 'disk.kv_demotions_refused')),
                    p: count(rawNum(raw, 'disk.kv_pending_pages')),
                  })}{' '}
                  · {t('bands.cache.restores', { n: count(rawNum(raw, 'disk.kv_restores')) })}
                </span>
                <span>
                  {t('bands.cache.disk_hits', {
                    h: count(rawNum(raw, 'state.disk_hits')),
                    p: count(rawNum(raw, 'state.disk_promotions')),
                    o: count(rawNum(raw, 'state.offloads')),
                  })}
                </span>
                <span>
                  {t('bands.cache.wear', { r: bytes(rawNum(raw, 'disk.read_bytes')), w: bytes(rawNum(raw, 'disk.written_bytes')) })}
                  {(rawNum(raw, 'disk.spilled_kv_read_bytes') ?? 0) > 0 &&
                    ` · ${t('bands.cache.wear_kv', { v: bytes(rawNum(raw, 'disk.spilled_kv_read_bytes')) })}`}
                  {(rawNum(raw, 'disk.weights_read_bytes') ?? 0) > 0 &&
                    ` · ${t('bands.cache.wear_weights', { v: bytes(rawNum(raw, 'disk.weights_read_bytes')) })}`}
                  {(rawNum(raw, 'disk.writes_deferred_ms') ?? 0) > 0 && ` · ${t('bands.cache.deferred', { v: formatMs(rawNum(raw, 'disk.writes_deferred_ms')) })}`}
                </span>
                {rawGet(raw, 'disk.written_by') !== undefined && (
                  <span>
                    {t('bands.cache.written_by', {
                      s: bytes(rawNum(raw, 'disk.written_by.states')),
                      d: bytes(rawNum(raw, 'disk.written_by.kv_demotions')),
                      c: bytes(rawNum(raw, 'disk.written_by.kv_copies')),
                    })}
                    {(rawNum(raw, 'disk.kv_rewrites') ?? 0) > 0 &&
                      ` · ${t('bands.cache.rewrites', { n: count(rawNum(raw, 'disk.kv_rewrites')), b: bytes(rawNum(raw, 'disk.kv_rewritten_bytes')) })}`}
                  </span>
                )}
                {givenUp(raw)}
                {(rawNum(raw, 'disk.damage.checksum_failures') ?? 0) + (rawNum(raw, 'disk.damage.cut_copies') ?? 0) > 0 && (
                  <span class="acc" data-accent="true" data-testid="ssd-damage">
                    {t('bands.cache.damage', {
                      c: count(rawNum(raw, 'disk.damage.checksum_failures')),
                      t: count(rawNum(raw, 'disk.damage.cut_copies')),
                    })}
                  </span>
                )}
                {(rawNum(raw, 'disk.written_last_hour_bytes') ?? 0) > 0 && (
                  <span>
                    {t('bands.cache.written_recent', {
                      h: bytes(rawNum(raw, 'disk.written_last_hour_bytes')),
                      d: bytes(rawNum(raw, 'disk.written_last_day_bytes')),
                    })}
                  </span>
                )}
              </span>
            ) : (
              <span class="band-lines">
                <span>
                  {t('bands.cache.off')} · {settingsLink}
                </span>
                {diskOff && <span data-testid="ssd-off-reason">{t('bands.cache.off_reason', { reason: diskOff })}</span>}
              </span>
            ),
          },
          {
            key: 'persistent',
            label: t('bands.cache.persistent'),
            value: persistent ? (
              <span class="band-lines">
                <span class="mono">{t('bands.cache.persistent_on', { dir: tildePath(settings.value?.resolved?.cache_dir ?? '~/.splash/cache', settings.value?.resolved?.home) })}</span>
                <span>
                  {t('bands.cache.taken_back', {
                    s: count(rawNum(raw, 'disk.taken_back.states')),
                    k: count(rawNum(raw, 'disk.taken_back.kv_blocks')),
                    b: bytes(rawNum(raw, 'disk.taken_back.bytes')),
                    l: count(rawNum(raw, 'disk.taken_back.left_behind')),
                  })}
                </span>
                <span>
                  {t('bands.cache.write_behind', {
                    w: count(rawNum(raw, 'disk.write_behind.waiting')),
                    d: count(rawNum(raw, 'disk.write_behind.durable')),
                    u: count(rawNum(raw, 'disk.write_behind.unneeded')),
                    r: count(rawNum(raw, 'disk.write_behind.refused')),
                  })}
                </span>
              </span>
            ) : (
              <span class="band-lines">
                <span>
                  {t('bands.cache.persistent_off')} · {settingsLink}
                </span>
                {persistentOff && <span data-testid="persistent-off-reason">{t('bands.cache.persistent_off_reason', { reason: persistentOff })}</span>}
              </span>
            ),
          },
          {
            key: 'failures',
            label: t('bands.cache.failures'),
            value: (
              <span class={anyFailure ? undefined : 'mute'} data-testid="cache-failures">
                {failures.map((f, i) => (
                  <span key={f.name}>
                    {i > 0 && ' · '}
                    {t(`bands.cache.f.${f.name as 'copies'}`)}{' '}
                    <span class={(f.value ?? 0) > 0 ? 'acc' : undefined} data-accent={(f.value ?? 0) > 0 ? 'true' : undefined}>
                      {count(f.value)}
                    </span>
                  </span>
                ))}
              </span>
            ),
          },
        ]}
      />
    </Section>
  );
}

// ---------- Scheduler and admission ----------

/** The share of GPU time the engine keeps (`gpu_share`, Splash 1.8.1): its percent and the
 * pauses it has owed, accented below 100 so a slowed engine is easy to tell. */
export function gpuShareItem(raw: unknown): KeyValueItem {
  const percent = rawNum(raw, 'gpu_share.percent');
  const paused = rawNum(raw, 'gpu_share.paused_ms');
  return {
    key: 'gpu_share',
    label: t('bands.sched.gpu_share'),
    value: percent === null ? null : `${percent}%`,
    accent: percent !== null && percent < 100,
    meta: paused === null || percent === 100 ? undefined : t('bands.sched.gpu_share_paused', { v: formatMs(paused) }),
  };
}

/** How many requests the memory plan holds at once at 4K, 16K and 32K tokens of context
 * (`memory_plan.budget.typical_requests`, Splash 1.9.0). Null before. */
export function typicalRequests(raw: unknown): string | null {
  const rows = rawGet(raw, 'memory_plan.budget.typical_requests');
  if (!Array.isArray(rows) || !rows.length) return null;
  return rows
    .filter((r): r is { context_tokens: number; requests: number } => typeof r?.context_tokens === 'number' && typeof r?.requests === 'number')
    .map((r) => t('bands.memory.fits_v', { k: Math.round(r.context_tokens / 1024), n: r.requests }))
    .join(' · ');
}

export function SchedulerBand({ raw, stopped }: BandsProps) {
  if (stopped) return <Stopped label={t('bands.sched.label')} />;
  const n = (p: string) => count(rawNum(raw, p));
  const oldest = rawNum(raw, 'admission.oldest_wait_ms');
  // Up to 64 requests decode at once from 1.9.0 (`--max-concurrent-requests`): Splash
  // reports a count for every width it can use, and b1 to b4 always.
  const widths = Array.from({ length: 64 }, (_, i) => `b${i + 1}` as const)
    .map((w) => [w, rawNum(raw, `scheduler.decode_batches_by_width.${w}`)] as const)
    .filter(([, v], i) => v !== null || i < 4);
  const maxWidth = Math.max(1, ...widths.map(([, v]) => v ?? 0));
  const list = widths.map(([w, v]) => `${w} ${count(v)}`).join(' · ');
  return (
    <Section
      label={t('bands.sched.label')}
      id="scheduler"
      fold={{
        summary: joinSummary([
          t('bands.fold.sched', { d: n('scheduler.decoding'), p: n('scheduler.prefilling'), w: n('admission.waiting') }),
          gpuShareItem(raw).value ? t('bands.fold.gpu_share', { v: String(gpuShareItem(raw).value) }) : null,
        ]),
      }}
    >
      <KeyValue
        label={t('bands.sched.label')}
        items={[
          {
            key: 'waiting',
            label: t('bands.sched.waiting'),
            value: t('bands.sched.waiting_v', {
              t: n('admission.waiting'),
              m: n('admission.waiting_memory'),
              c: n('admission.waiting_concurrency'),
              p: n('scheduler.waiting_prefix'),
              g: n('scheduler.waiting_mask'),
            }),
          },
          {
            key: 'held',
            label: t('bands.sched.held'),
            value: t('bands.sched.held_v', {
              h: n('admission.held_behind_refusal'),
              r: n('admission.restoring'),
              s: n('admission.suspended'),
              d: rawGet(raw, 'admission.draining') === true ? t('common.yes') : rawGet(raw, 'admission.draining') === false ? t('common.no') : DASH,
            }),
          },
          { key: 'oldest', label: t('bands.sched.oldest'), value: oldest === null ? null : formatMs(oldest), accent: oldest !== null && oldest > 10_000 },
          {
            key: 'suspensions',
            label: t('bands.sched.suspensions'),
            value: t('bands.sched.suspensions_v', {
              r: n('cache.resource_suspensions'),
              p: n('cache.priority_suspensions'),
              m: n('cache.resource_resumptions'),
            }),
          },
          {
            key: 'lanes',
            label: t('bands.sched.lanes'),
            value: t('bands.sched.lanes_v', {
              p: n('scheduler.prefilling'),
              d: n('scheduler.decoding'),
              q: n('scheduler.queued'),
              w: n('scheduler.waiting_resources'),
            }),
          },
          {
            key: 'batches',
            label: t('bands.sched.batches'),
            value: (
              <span class="cluster batches">
                <span class="tnum">{list}</span>
                <span class="histogram" role="img" aria-label={t('bands.sched.batches_aria', { list })}>
                  {widths.map(([w, v]) => (
                    <span key={w} class="histogram-bar" style={{ height: `${Math.round(((v ?? 0) / maxWidth) * 100)}%` }} />
                  ))}
                </span>
              </span>
            ),
          },
          { key: 'loop', label: t('bands.sched.loop'), value: rawNum(raw, 'loop.max_tick_ms') === null ? null : t('bands.sched.loop_v', { v: formatMs(rawNum(raw, 'loop.max_tick_ms')) }) },
          gpuShareItem(raw),
        ]}
      />
    </Section>
  );
}

// ---------- Latency ----------

interface StageRow {
  stage: Stage;
  p50: number | null;
  p95: number | null;
  mean: number | null;
  count: number;
}

const TTFT_PARTS = ['own_prefill', 'claim_wait', 'other_prefill', 'decode', 'rest'] as const;

/** Where the engine's time to a first token goes (`metrics.ttft_parts_ms`, Splash 1.6.0): the
 * request's own prefill, waiting for memory, other requests' prefill, decode and the rest, each
 * at its median. Null before 1.6.0 and until a request has reached its first token. */
export function ttftParts(raw: unknown): Record<(typeof TTFT_PARTS)[number], string> | null {
  const parts = rawGet(raw, 'metrics.ttft_parts_ms');
  if (!isRecord(parts) || !TTFT_PARTS.some((p) => (rawNum(parts, `${p}.samples`) ?? 0) > 0)) return null;
  const out = {} as Record<(typeof TTFT_PARTS)[number], string>;
  for (const part of TTFT_PARTS) out[part] = (rawNum(parts, `${part}.samples`) ?? 0) > 0 ? formatMs(rawNum(parts, `${part}.p50`)) : DASH;
  return out;
}

export function LatencyBand({ raw, stopped }: BandsProps) {
  const [rawStage, setRawStage] = useState<Stage>('http_ttft');
  if (stopped) return <Stopped label={t('bands.latency.label')} />;
  const latency = rawGet(raw, 'latency');
  if (raw !== null && (latency === undefined || latency === null))
    return (
      <Section label={t('bands.latency.label')} id="latency">
        <p class="body">{t('bands.latency.missing')}</p>
      </Section>
    );
  const rows: StageRow[] = STAGES.map((stage) => {
    const h = rawGet(raw, `latency.${stage}`);
    const c = rawNum(raw, `latency.${stage}.count`) ?? 0;
    return { stage, p50: stagePercentileMs(h, 0.5), p95: stagePercentileMs(h, 0.95), mean: stageMeanMs(h), count: c };
  });
  const approx = (v: number | null, c: number) => (c === 0 || v === null ? DASH : t('bands.latency.approx', { v: formatMs(v) }));
  const ttft = ttftParts(raw);
  const ttftRow = rows.find((r) => r.stage === 'http_ttft');
  const outRow = rows.find((r) => r.stage === 'output_interval');
  const buckets = stageBuckets(rawGet(raw, `latency.${rawStage}`));
  return (
    <Section
      label={t('bands.latency.label')}
      id="latency"
      meta={t('bands.latency.note')}
      fold={{
        summary: joinSummary([
          ttftRow && ttftRow.count > 0 ? t('bands.fold.ttft', { v: approx(ttftRow.p50, ttftRow.count) }) : null,
          outRow && outRow.count > 0 ? t('bands.fold.interval', { v: approx(outRow.p50, outRow.count) }) : null,
        ]),
      }}
    >
      <div class="stack">
        <Table
          caption={t('bands.latency.caption')}
          rowKey={(r) => r.stage}
          rows={rows}
          columns={[
            {
              key: 'stage',
              label: t('bands.latency.stage'),
              render: (r) => <span class={r.stage === 'http_ttft' ? 'strong' : undefined}>{t(`bands.latency.s.${r.stage}`)}</span>,
            },
            { key: 'p50', label: t('bands.latency.p50'), align: 'right', render: (r) => approx(r.p50, r.count) },
            { key: 'p95', label: t('bands.latency.p95'), align: 'right', render: (r) => approx(r.p95, r.count) },
            { key: 'mean', label: t('bands.latency.mean'), align: 'right', render: (r) => (r.count === 0 ? DASH : formatMs(r.mean)) },
            { key: 'count', label: t('bands.latency.count'), align: 'right', render: (r) => (r.count === 0 ? DASH : formatCount(r.count)) },
          ]}
        />
        {ttft && (
          <p class="meta" data-testid="ttft-parts">
            {t('bands.latency.ttft_parts', { ...ttft })}
          </p>
        )}
        <Disclosure summary={t('bands.latency.raw')}>
          <div class="stack">
            <label class="cluster">
              <span class="label">{t('bands.latency.raw_stage')}</span>
              <Select value={rawStage} options={STAGES.map((s) => ({ value: s, label: t(`bands.latency.s.${s}`) }))} onChange={(v) => setRawStage(v as Stage)} />
            </label>
            <Table
              caption={t('bands.latency.raw')}
              rowKey={(r) => r[0]}
              rows={buckets}
              columns={[
                { key: 'bound', label: t('bands.latency.bound'), render: (r) => <span class="mono">{r[0]}</span> },
                { key: 'cum', label: t('bands.latency.cumulative'), align: 'right', render: (r) => formatCount(r[1]) },
              ]}
            />
          </div>
        </Disclosure>
      </div>
    </Section>
  );
}

// ---------- Claude Code ----------

/** A revealed key re-masks after 30 s, as in Settings → Security. */
export const CLAUDE_KEY_REMASK_MS = 30_000;

export function ClaudeBand({ models }: { models: readonly string[] }) {
  const e = engine.value;
  const active = e?.model ?? null;
  const g = settings.value?.settings.global;
  const keyRequired = (g?.security as { api_key_required?: boolean } | undefined)?.api_key_required === true;
  const aliases = ((settings.value?.settings.models?.[active ?? ''] as { serve?: { served_model_names?: string[] } } | undefined)?.serve?.served_model_names ?? []) as string[];
  const profiles = useApi((s) => modelProfiles(active!, s), [active], !!active);
  const [pick, setPick] = useState<string>('');
  const [key, setKey] = useState<string | null>(null);
  useEffect(() => {
    if (key === null) return;
    const id = setTimeout(() => setKey(null), CLAUDE_KEY_REMASK_MS);
    return () => clearTimeout(id);
  }, [key]);
  const options = useMemo(() => {
    const out: { value: string; label: string }[] = [];
    if (active) {
      out.push({ value: active, label: active });
      for (const a of aliases) out.push({ value: a, label: t('bands.claude.alias', { id: a }) });
      for (const p of profiles.data?.profiles ?? []) if (p.name !== 'default') out.push({ value: `${active}:${p.name}`, label: `${active}:${p.name}` });
    } else {
      for (const m of models) out.push({ value: m, label: m });
    }
    return out;
  }, [active, aliases.join('|'), profiles.data, models.join('|')]);
  const model = pick || active || options[0]?.value || '';
  const command = launchCommand(model || null, active);
  const env = claudeEnv({
    baseUrl: location.origin,
    model: model || '<model>',
    key: keyRequired ? (key ?? '••••') : null,
    context: e?.maximum_context_tokens ?? null,
  });
  return (
    <Section label={t('bands.claude.label')} id="claude" fold={{ summary: command ? <span class="mono">$ {command}</span> : null }}>
      <div class="stack">
        {!active && <Banner tone="info">{t('bands.claude.stopped')}</Banner>}
        {options.length > 0 ? (
          <label class="cluster">
            <span class="label">{t('bands.claude.model')}</span>
            <Select value={model} options={options} onChange={(v) => setPick(v === active ? '' : v)} />
          </label>
        ) : (
          <p class="meta">{t('bands.claude.no_model')}</p>
        )}
        <CodeBlock code={command} label={t('bands.claude.command')} what={t('bands.claude.command')} />
        <Disclosure summary={t('bands.claude.env')} open>
          <CodeBlock code={env} what={t('bands.claude.env')} copy={!keyRequired || key !== null} />
          {keyRequired && (
            <span class="cluster">
              <button
                type="button"
                class="btn"
                data-variant="text"
                data-size="s"
                onClick={async () => {
                  if (key !== null) return setKey(null);
                  try {
                    setKey(await fetchApiKey());
                  } catch (err) {
                    toastError(t('bands.claude.key_failed'), err);
                  }
                }}
              >
                {key === null ? t('bands.claude.reveal') : t('bands.claude.hide')}
              </button>
              {key === null && (
                <button
                  type="button"
                  class="btn"
                  data-variant="text"
                  data-size="s"
                  onClick={async () => {
                    try {
                      const real = await fetchApiKey();
                      const text = claudeEnv({ baseUrl: location.origin, model: model || '<model>', key: real, context: e?.maximum_context_tokens ?? null });
                      if (await copyText(text)) toast(t('bands.claude.copied'));
                    } catch (err) {
                      toastError(t('bands.claude.key_failed'), err);
                    }
                  }}
                >
                  {t('bands.claude.copy_env')}
                </button>
              )}
            </span>
          )}
        </Disclosure>
        <p class="meta">
          {t('bands.claude.footer')} <Link href="/integrations">{t('bands.claude.integrations')} ↗</Link> {t('bands.claude.integrations_more')}
        </p>
      </div>
    </Section>
  );
}

/** Everything below the charts, as one lazily loaded chunk. */
export default function LowerBands({ raw, stopped, models }: BandsProps & { models: readonly string[] }) {
  return (
    <>
      <ActiveRequestsBand raw={raw} stopped={stopped} />
      <MemoryBand raw={raw} stopped={stopped} />
      <StreamingBand raw={raw} stopped={stopped} />
      <NeuralEngineBand raw={raw} stopped={stopped} />
      <CacheBand raw={raw} stopped={stopped} />
      <SchedulerBand raw={raw} stopped={stopped} />
      <LatencyBand raw={raw} stopped={stopped} />
      <ClaudeBand models={models} />
    </>
  );
}
