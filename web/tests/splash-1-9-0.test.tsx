/** Splash 1.9.0 in the web admin: Muse-Glimmer-1.5-30B in the offline catalog, the decode
 * gap and the auto queue as the form checks them, the three-way choices' labels, and the
 * GPU share and the requests that fit on the Status page. */

import { render } from '@testing-library/preact';
import { describe, expect, it } from 'vitest';
import { modelRows } from '../src/routes/chat/logic';
import { catalogSeed } from '../src/routes/models/logic';
import { choiceLabel } from '../src/routes/settings/labels';
import { fieldError, SPLASH_MESSAGES } from '../src/routes/settings/validate';
import { gpuShareItem, MemoryBand, typicalRequests } from '../src/routes/status/Bands';

describe('offline catalog', () => {
  it('lists Muse Glimmer from its publisher and as MLX', () => {
    const muse = catalogSeed().families.find((f) => f.family === 'Muse-Glimmer-1.5-30B');
    expect(muse?.groups.flatMap((g) => g.entries.map((e) => e.id))).toEqual([
      'mlx-community/Muse-Glimmer-1.5-30B-MLX-4bit',
      'meta-models/Muse-Glimmer-1.5-30B-GGUF',
    ]);
  });
});

describe('settings', () => {
  it('takes a decode gap of whole milliseconds from 1 to 30000', () => {
    const rule = { key: 'serve.decode_gap', control: 'number', min: 1, max: 30000 };
    expect([1, 500, 30000].map((v) => fieldError(rule, v))).toEqual([null, null, null]);
    expect([0, 30001, 2.5, null].map((v) => fieldError(rule, v))).toEqual(Array(4).fill(SPLASH_MESSAGES.decodeGap));
  });

  it('leaves the queue size empty for auto', () => {
    const rule = { key: 'serve.queue_size', control: 'number', min: 1 };
    expect([null, undefined, 1, 128].map((v) => fieldError(rule, v))).toEqual([null, null, null, null]);
    expect(fieldError(rule, 0)).toBe(SPLASH_MESSAGES.queueSize);
  });

  it('names what auto does for the PLE file cache and Finish thinking', () => {
    expect(choiceLabel('serve.ple_file_cache', 'auto')).toContain('48 GB');
    expect(choiceLabel('serve.strict_thinking', 'auto')).toContain('tools');
  });
});

describe('Status', () => {
  it('shows a GPU share below 100 with its pauses', () => {
    expect(gpuShareItem({ gpu_share: { percent: 100, paused_ms: 0 } })).toMatchObject({ value: '100%', accent: false, meta: undefined });
    const slowed = gpuShareItem({ gpu_share: { percent: 75, paused_ms: 1500 } });
    expect(slowed).toMatchObject({ value: '75%', accent: true });
    expect(slowed.meta).toContain('paused');
    expect(gpuShareItem({}).value).toBeNull();
  });

  it('lists the requests that fit at each context', () => {
    const raw = {
      memory_plan: {
        budget: {
          typical_requests: [
            { context_tokens: 4096, requests: 12 },
            { context_tokens: 16384, requests: 5 },
            { context_tokens: 32768, requests: 2 },
          ],
        },
      },
    };
    expect(typicalRequests(raw)).toBe('12 at 4K · 5 at 16K · 2 at 32K');
    expect(typicalRequests({})).toBeNull();
    const { container } = render(<MemoryBand raw={raw} stopped={false} />);
    expect(container.textContent).toContain('Requests that fit');
  });
});

describe('Chat', () => {
  it('knows a model takes video from its modalities', () => {
    const rows = modelRows([
      { id: 'meta-models/Muse-Glimmer-1.5-30B-GGUF:INT4-Q4_K', input_modalities: ['text', 'image', 'pdf', 'video'] },
      { id: 'u/B-GGUF:Q4', input_modalities: ['text', 'image', 'pdf'] },
    ] as never);
    expect(rows.map((r) => r.video)).toEqual([true, false]);
  });
});
