/** The Status header's More menu: the engine actions that live in folded bands (Release memory,
 * Recalibrate) and the loaded model's settings, each offered only when it applies. */
import { fireEvent, render, screen, waitFor } from '@testing-library/preact';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { Router } from 'wouter-preact';
import { memoryLocation } from 'wouter-preact/memory-location';

const toast = vi.fn();
vi.mock('../src/components/Toast', () => ({ toast: (...a: unknown[]) => toast(...a), toastError: vi.fn() }));
const releaseMemory = vi.fn();
const recalibrateAnE = vi.fn();
vi.mock('../src/routes/status/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../src/routes/status/api')>()),
  releaseMemory: () => releaseMemory(),
  recalibrateAnE: () => recalibrateAnE(),
}));

const { StatusHeader } = await import('../src/routes/status/Header');

const MODEL = 'unsloth/Muse-Glimmer-1.5-30B-GGUF:UD-Q4_K_XL';
const ready = { state: 'ready', model: MODEL, view: {} } as never;
const loaded = { weights: { released: false }, ane_ffn: { state: 'off' } };

function header(engine: unknown, raw: unknown) {
  const loc = memoryLocation({ path: '/status', record: true });
  render(
    <Router hook={loc.hook}>
      <StatusHeader engine={engine as never} models={[]} modelsFailed={false} persistentCache={false} raw={raw} />
    </Router>,
  );
  return loc;
}

const openMore = () => fireEvent.click(screen.getByTestId('status-more'));
const item = (name: string) => screen.getByRole('menuitem', { name: new RegExp(name) });

beforeEach(() => {
  toast.mockReset();
  releaseMemory.mockReset();
  recalibrateAnE.mockReset();
});

describe('Status More menu', () => {
  it('offers Release memory, Recalibrate and the model settings while a model is loaded', async () => {
    releaseMemory.mockResolvedValue({ released: true });
    header(ready, loaded);
    openMore();
    expect(item('Release memory')).toBeTruthy();
    expect(item('Recalibrate Neural Engine')).toBeTruthy();
    expect(item('Settings for this model')).toBeTruthy();
    fireEvent.click(item('Release memory'));
    await waitFor(() => expect(toast).toHaveBeenCalledWith('Memory released. The next request restores the weights.'));
    expect(releaseMemory).toHaveBeenCalledTimes(1);
  });

  it('recalibrates the Neural Engine from the menu', async () => {
    recalibrateAnE.mockResolvedValue({});
    header(ready, loaded);
    openMore();
    fireEvent.click(item('Recalibrate Neural Engine'));
    await waitFor(() => expect(toast).toHaveBeenCalledWith('The engine restarts and calibrates the Neural Engine again.'));
  });

  it('opens the loaded model’s settings', () => {
    const loc = header(ready, loaded);
    openMore();
    fireEvent.click(item('Settings for this model'));
    expect(loc.history?.at(-1)).toBe('/models/unsloth/Muse-Glimmer-1.5-30B-GGUF:UD-Q4_K_XL/settings');
  });

  it('leaves out what does not apply: released weights, a running split', () => {
    header(ready, { weights: { released: true }, ane_ffn: { state: 'split' } });
    openMore();
    expect(screen.queryByRole('menuitem', { name: /Release memory/ })).toBeNull();
    expect(screen.queryByRole('menuitem', { name: /Recalibrate/ })).toBeNull();
    expect(item('Settings for this model')).toBeTruthy();
  });

  it('is absent with no model and nothing to offer', () => {
    header({ state: 'stopped', model: null, view: {} }, null);
    expect(screen.queryByTestId('status-more')).toBeNull();
  });
});
