/** Engine actions offered both in their Status band and in the header's More menu, so they stay
 * one click away while the band is folded. Kept out of Bands.tsx, which loads as its own chunk. */
import { ApiError } from '../../api/client';
import { toast, toastError } from '../../components/Toast';
import { settings } from '../../store';
import { t } from '../../strings/status';
import { recalibrateAnE, releaseMemory } from './api';
import { isRecord, rawGet } from './logic';

/** Whether "Release memory" applies: a model is loaded and its weights are in memory. */
export function canReleaseMemory(state: string | null | undefined, raw: unknown): boolean {
  if (state !== 'ready' && state !== 'busy') return false;
  return rawGet(raw, 'weights.released') !== true;
}

/** Release memory now (POST /engine/release-memory). The manager's 409s (busy, no model) are
 * plain advice, so they show as a toast of their own; anything else is an error. */
export async function runReleaseMemory(): Promise<void> {
  try {
    await releaseMemory();
    toast(t('status.engine.released_toast'));
  } catch (err) {
    if (err instanceof ApiError && err.status === 409) toast(err.message);
    else toastError(t('status.engine.release_failed'), err);
  }
}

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
export async function runRecalibrateAnE(): Promise<void> {
  try {
    await recalibrateAnE();
    toast(t('status.engine.recalibrate_toast'));
  } catch (err) {
    if (err instanceof ApiError && err.status === 409) toast(err.message);
    else toastError(t('status.engine.recalibrate_failed'), err);
  }
}
