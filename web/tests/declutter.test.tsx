import { fireEvent, render, screen } from '@testing-library/preact';
import { beforeEach, describe, expect, it } from 'vitest';
import { NavBand } from '../src/components/NavBand';
import { isFoldOpen, Section } from '../src/components/Section';
import { STATUS_OPEN_KEYS, STATUS_SCHEMA } from '../src/routes/logs/diagnostics';

describe('folded bands', () => {
  beforeEach(() => localStorage.clear());

  const band = () =>
    render(
      <Section label="Memory" id="memory" fold={{ summary: '23 GB of 47 GB charged' }}>
        <p>Charged of limit</p>
      </Section>,
    );

  it('start closed with their summary line, and remember being opened', () => {
    const { unmount } = band();
    const details = document.querySelector('#memory details') as HTMLDetailsElement;
    expect(details.open).toBe(false);
    expect(screen.getByText('23 GB of 47 GB charged')).toBeTruthy();
    // The heading is the label alone, so the band is found and announced by its name.
    expect(screen.getByRole('heading', { name: 'Memory' })).toBeTruthy();
    details.open = true;
    fireEvent(details, new Event('toggle'));
    expect(isFoldOpen('memory')).toBe(true);
    expect(screen.queryByText('23 GB of 47 GB charged')).toBeNull();
    unmount();
    band();
    expect((document.querySelector('#memory details') as HTMLDetailsElement).open).toBe(true);
  });

  it('forget a band once it is closed again', () => {
    band();
    const details = document.querySelector('#memory details') as HTMLDetailsElement;
    details.open = true;
    fireEvent(details, new Event('toggle'));
    details.open = false;
    fireEvent(details, new Event('toggle'));
    expect(isFoldOpen('memory')).toBe(false);
    expect(localStorage.getItem('splash-gui-fold')).toBe('{}');
  });
});

describe('header', () => {
  it('puts state, model and version on one line with no separators, the model without its owner', () => {
    render(<NavBand engineVersion="1.9.0" model="unsloth/Qwen4-35B-A3B-GGUF:UD-Q4_K_M" state="ready" />);
    const meta = document.querySelector('.navband-meta') as HTMLElement;
    expect(meta.textContent).not.toContain('·');
    const model = screen.getByText('Qwen4-35B-A3B-GGUF:UD-Q4_K_M');
    expect(model.getAttribute('title')).toBe('unsloth/Qwen4-35B-A3B-GGUF:UD-Q4_K_M');
    expect(screen.getByText('Splash 1.9.0')).toBeTruthy();
  });
});

describe('diagnostics', () => {
  it('reads the /status schema Splash reports since 1.6.0, and opens only the transport group', () => {
    expect(STATUS_SCHEMA).toBe(8);
    expect([...STATUS_OPEN_KEYS]).toEqual(['transport']);
  });
});
