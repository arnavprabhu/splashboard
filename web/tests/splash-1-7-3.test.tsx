/**
 * What Splash 1.7.3 adds on screen: the SSD cache's split reads and hourly/daily write
 * totals, why the cache is off, the cached states sitting idle, and the Neural Engine
 * calibration a dense model can run again.
 */
import { render } from '@testing-library/preact';
import { describe, expect, it } from 'vitest';
import { CacheBand } from '../src/routes/status/Bands';
import { canRecalibrateAnE } from '../src/routes/status/engine-actions';

const GiB = 1024 ** 3;
const disk = (extra: Record<string, unknown> = {}) => ({
  capacity_bytes: 32 * GiB,
  limit_bytes: 32 * GiB,
  used_bytes: GiB,
  file_bytes: GiB,
  persistent: true,
  read_bytes: 70,
  written_bytes: 0,
  spilled_kv_read_bytes: 70,
  weights_read_bytes: 30,
  written_last_hour_bytes: 64,
  written_last_day_bytes: 128,
  ...extra,
});

describe('the SSD cache’s reads and write totals', () => {
  it('keeps spilled K/V apart from streamed weights, and adds the recent totals', () => {
    const { container } = render(<CacheBand raw={{ disk: disk() }} stopped={false} />);
    const text = container.textContent ?? '';
    expect(text).toContain('read 70 B · written 0 B this session');
    expect(text).toContain('70 B of it spilled K/V');
    expect(text).toContain('30 B streamed weights');
    expect(text).toContain('written 64 B in the last hour · 128 B in the last day');
  });

  it('says nothing of a split or a total it has none of', () => {
    const bare = disk({ spilled_kv_read_bytes: 0, weights_read_bytes: 0, written_last_hour_bytes: 0, written_last_day_bytes: 0 });
    const { container } = render(<CacheBand raw={{ disk: bare }} stopped={false} />);
    const text = container.textContent ?? '';
    expect(text).not.toContain('spilled K/V');
    expect(text).not.toContain('streamed weights');
    expect(text).not.toContain('in the last hour');
  });

  it('takes the engine’s own reason when the cache is off', () => {
    const off = disk({ capacity_bytes: 0, limit_bytes: 0, off_reason: '1.3 GiB available on / is too little' });
    const { container } = render(<CacheBand raw={{ disk: off }} stopped={false} />);
    expect(container.textContent).toContain('1.3 GiB available on / is too little');
  });

  it('counts the cached states sitting idle beside the ones in use', () => {
    const raw = { disk: disk(), state: { entries: 6, in_use: 2, idle_cached_cells: 3, bytes: GiB } };
    const { container } = render(<CacheBand raw={raw} stopped={false} />);
    expect(container.textContent).toContain('states 6 (2 in use, 3 idle, 1 GB)');
  });
});

describe('recalibrating the Neural Engine', () => {
  const ane = (state: string) => ({ ane_ffn: { state, reason: '', share: 0.2, minimum_rows: 64 } });

  it('is offered only when no split runs, and never with the Neural Engine off', () => {
    expect(canRecalibrateAnE(ane('split'))).toBe(false);
    expect(canRecalibrateAnE(ane('off'))).toBe(true);
    expect(canRecalibrateAnE(ane('stopped'))).toBe(true);
    expect(canRecalibrateAnE({})).toBe(false);
    expect(canRecalibrateAnE(null)).toBe(false);
  });
});
