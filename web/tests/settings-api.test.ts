/** Settings envelope fallbacks (settings.json's current version). */
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';
import { readEnvelope, SETTINGS_VERSION } from '../src/routes/settings/api';

describe('readEnvelope', () => {
  it('falls back to the current version, the one the manager accepts on PUT', () => {
    expect(SETTINGS_VERSION).toBe(6);
    expect(readEnvelope({}).settings).toEqual({ version: SETTINGS_VERSION, global: {}, models: {} });
    expect(readEnvelope({ settings: { global: { ui: {} } } }).settings.version).toBe(SETTINGS_VERSION);
  });

  it('matches the manager’s SETTINGS_VERSION', () => {
    const model = join(dirname(fileURLToPath(import.meta.url)), '..', '..', 'manager', 'splash_gui', 'settings', 'model.py');
    const manager = /^SETTINGS_VERSION = (\d+)$/m.exec(readFileSync(model, 'utf8'));
    expect(Number(manager?.[1])).toBe(SETTINGS_VERSION);
  });

  it('keeps the version the manager sent', () => {
    expect(readEnvelope({ settings: { version: 4, global: {}, models: {} } }).settings.version).toBe(4);
  });
});
