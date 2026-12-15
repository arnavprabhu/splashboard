/** Splash 1.8.1's settings: --gpu-share's percent range, as the form checks it
 * before saving (Splash 1.8.0's server/serve_options.py parse_gpu_share). */

import { describe, expect, it } from 'vitest';
import { fieldError, SPLASH_MESSAGES } from '../src/routes/settings/validate';

describe('GPU share', () => {
  const rule = { key: 'serve.gpu_share', control: 'number', min: 50, max: 100 };

  it('accepts whole percents from 50 to 100', () => {
    expect([50, 75, 100].map((v) => fieldError(rule, v))).toEqual([null, null, null]);
  });

  it('refuses outside 50 to 100, fractions and nonsense', () => {
    expect([49, 101, 75.5, 'abc', null].map((v) => fieldError(rule, v))).toEqual([
      SPLASH_MESSAGES.gpuShare,
      SPLASH_MESSAGES.gpuShare,
      SPLASH_MESSAGES.gpuShare,
      SPLASH_MESSAGES.gpuShare,
      SPLASH_MESSAGES.gpuShare,
    ]);
  });
});
