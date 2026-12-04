/** Splash 1.7.4–1.7.6's settings: weight loading, the stop timeout and the
 * SSD cache's history spacing, as the form checks them before saving. */

import { describe, expect, it } from 'vitest';
import { fieldError, SPLASH_MESSAGES } from '../src/routes/settings/validate';
import { settingsStrings } from '../src/strings/settings';
import { choiceLabel } from '../src/routes/settings/labels';

describe('weights', () => {
  it('labels both modes', () => {
    expect(choiceLabel('serve.weights', 'original')).toBe(settingsStrings['settings.choice.serve.weights.original']);
    expect(choiceLabel('serve.weights', 'auto')).toBe(settingsStrings['settings.choice.serve.weights.auto']);
  });
});

describe('stop timeout', () => {
  const rule = { key: 'serve.shutdown_timeout', control: 'text' };

  it('accepts off, 0 and up to 15 seconds', () => {
    expect(['off', '0', '5', '10s', '15'].map((v) => fieldError(rule, v))).toEqual([
      null,
      null,
      null,
      null,
      null,
    ]);
  });

  it('refuses more than 15 seconds and nonsense', () => {
    expect([fieldError(rule, '16'), fieldError(rule, '1m'), fieldError(rule, '')]).toEqual([
      SPLASH_MESSAGES.shutdownTimeout,
      SPLASH_MESSAGES.shutdownTimeout,
      SPLASH_MESSAGES.shutdownTimeout,
    ]);
  });
});

describe('history spacing', () => {
  const rule = { key: 'serve.cache_history_spacing', control: 'text' };

  it('accepts token counts from 4K up to 1,048,576', () => {
    expect(['4K', '4096', '8K', '16384', '1M', '1048576'].map((v) => fieldError(rule, v))).toEqual([
      null,
      null,
      null,
      null,
      null,
      null,
    ]);
  });

  it('refuses below 4K, above 1M and nonsense', () => {
    expect(['4095', '1048577', '2M', 'abc', ''].map((v) => fieldError(rule, v))).toEqual([
      SPLASH_MESSAGES.cacheHistorySpacing,
      SPLASH_MESSAGES.cacheHistorySpacing,
      SPLASH_MESSAGES.cacheHistorySpacing,
      SPLASH_MESSAGES.cacheHistorySpacing,
      SPLASH_MESSAGES.cacheHistorySpacing,
    ]);
  });
});
