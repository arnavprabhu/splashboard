import type { ComponentChildren } from 'preact';
import { useId, useState } from 'preact/hooks';
import { Tag } from './Tag';

export type SettingSource = 'default' | 'global' | 'model';

const SOURCE_LABEL: Record<SettingSource, string> = {
  default: 'Default',
  global: 'Global',
  model: 'This model',
};

export interface FieldProps {
  label: string;
  /** One-line plain-English explanation. */
  help?: ComponentChildren;
  /** The `splash serve` flag this maps to, shown verbatim (flags are case-sensitive). */
  flag?: string;
  source?: SettingSource;
  restart?: boolean;
  /** Deeper explanation behind the "?" disclosure. */
  more?: ComponentChildren;
  error?: string | null;
  /** Restart badge text when `restart` is set ("Restart", "Next load", "Rebind"). */
  restartLabel?: string;
  /** Extra Tags after the source and Restart badges (e.g. a disabled-with-reason Tag). */
  badges?: ComponentChildren;
  /** Advisory lines shown with a `!` prefix; they never block saving. */
  warnings?: readonly string[];
  /** Render prop receives the control id and describedby ids. */
  children: (ids: { id: string; describedBy: string }) => ComponentChildren;
}

/** Settings field row: label, help, source chip (when not the default), Restart badge, "?" disclosure with
 * the flag, inline error. */
export function Field({ label, help, flag, source, restart, more, error, restartLabel, badges, warnings, children }: FieldProps) {
  const id = useId();
  const [open, setOpen] = useState(false);
  const helpId = `${id}-help`;
  const errorId = `${id}-error`;
  const moreId = `${id}-more`;
  // A value at its default is the usual case and needs no badge; one set globally or for this model says so.
  const shownSource = source && source !== 'default' ? source : undefined;
  const describedBy = [help ? helpId : '', error ? errorId : ''].filter(Boolean).join(' ');
  return (
    <div class="field" data-invalid={error ? 'true' : undefined}>
      <div class="field-head">
        <div class="cluster" style={{ gap: '8px', alignItems: 'center' }}>
          <label class="label" for={id}>
            {label}
          </label>
          {more && (
            <button
              type="button"
              class="qbtn"
              aria-expanded={open}
              aria-controls={moreId}
              aria-label={`More about ${label}`}
              onClick={() => setOpen(!open)}
            >
              ?
            </button>
          )}
        </div>
        {/* The flag sits behind "?" with the rest of the detail; a field without one shows it here. */}
        {flag && !more && <code class="meta flag">{flag}</code>}
        {(shownSource || restart || badges) && (
          <div class="field-badges">
            {shownSource && <Tag tone="ink">{SOURCE_LABEL[shownSource]}</Tag>}
            {restart && <Tag title="Changing this restarts the engine">{restartLabel ?? 'Restart'}</Tag>}
            {badges}
          </div>
        )}
      </div>
      <div class="field-body">
        {children({ id, describedBy })}
        {help && (
          <p class="field-help mute" id={helpId}>
            {help}
          </p>
        )}
        {error && (
          <p class="field-error" id={errorId} role="alert">
            {error}
          </p>
        )}
        {warnings?.map((w) => (
          <p class="field-help field-warning" key={w}>
            {`! ${w}`}
          </p>
        ))}
        {more && (
          <div class="field-more" id={moreId} hidden={!open}>
            {flag && <code class="meta flag">{flag}</code>}
            {open && more}
          </div>
        )}
      </div>
    </div>
  );
}
