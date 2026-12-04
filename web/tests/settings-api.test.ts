/** Settings envelope fallbacks (settings.json's current version). */
import { describe, expect, it } from 'vitest';
import { readEnvelope, SETTINGS_VERSION } from '../src/routes/settings/api';

describe('readEnvelope', () => {
  it('falls back to the current version, the one the manager accepts on PUT', () => {
    expect(SETTINGS_VERSION).toBe(5);
    expect(readEnvelope({}).settings).toEqual({ version: SETTINGS_VERSION, global: {}, models: {} });
    expect(readEnvelope({ settings: { global: { ui: {} } } }).settings.version).toBe(SETTINGS_VERSION);
  });

  it('keeps the version the manager sent', () => {
    expect(readEnvelope({ settings: { version: 4, global: {}, models: {} } }).settings.version).toBe(4);
  });
});
