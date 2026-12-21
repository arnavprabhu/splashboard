import type { ComponentChildren } from 'preact';
import { useState } from 'preact/hooks';

export interface SectionProps {
  /** Section label (label type) shown in the left column. */
  label?: ComponentChildren;
  /** Optional meta line under the label. */
  meta?: ComponentChildren;
  id?: string;
  tight?: boolean;
  /** Folds the band to its label and `summary` line, open or closed as this browser last left it
   * (closed the first time). Needs `id` and `label`. */
  fold?: { summary?: ComponentChildren | null };
  children: ComponentChildren;
}

const FOLD_KEY = 'splash-gui-fold';

function readFolds(): Record<string, boolean> {
  try {
    const parsed: unknown = JSON.parse(localStorage.getItem(FOLD_KEY) ?? '{}');
    return parsed && typeof parsed === 'object' ? (parsed as Record<string, boolean>) : {};
  } catch {
    return {};
  }
}

export function isFoldOpen(id: string): boolean {
  return readFolds()[id] === true;
}

function rememberFold(id: string, open: boolean) {
  try {
    const folds = readFolds();
    if (open) folds[id] = true;
    else delete folds[id];
    localStorage.setItem(FOLD_KEY, JSON.stringify(folds));
  } catch {
    /* per-browser convenience only */
  }
}

/** A band with a 2px top rule; with a label it uses the label + content row. */
export function Section({ label, meta, id, tight, fold, children }: SectionProps) {
  const cls = tight ? 'band tight' : 'band';
  if (fold && id && label !== undefined) {
    return (
      <FoldSection id={id} label={label} meta={meta} summary={fold.summary}>
        {children}
      </FoldSection>
    );
  }
  if (label === undefined) {
    return (
      <section class={cls} id={id}>
        {children}
      </section>
    );
  }
  return (
    <section class={cls} id={id} aria-labelledby={id ? `${id}-label` : undefined}>
      <LabelRow label={label} meta={meta} labelId={id ? `${id}-label` : undefined}>
        {children}
      </LabelRow>
    </section>
  );
}

function FoldSection({ id, label, meta, summary, children }: { id: string; label: ComponentChildren; meta?: ComponentChildren; summary?: ComponentChildren | null; children: ComponentChildren }) {
  const [open, setOpen] = useState(() => isFoldOpen(id));
  return (
    <section class="band band-fold" id={id} data-open={open ? 'true' : 'false'}>
      <details
        open={open}
        onToggle={(ev) => {
          const now = (ev.currentTarget as HTMLDetailsElement).open;
          setOpen(now);
          rememberFold(id, now);
        }}
      >
        <summary class="label-row fold-summary" data-testid={`fold-${id}`}>
          <span class="label-row-label fold-label">
            <span class="disclosure-glyph" aria-hidden="true">
              ▸
            </span>
            <h2 class="label" id={`${id}-label`}>
              {label}
            </h2>
          </span>
          {summary && !open && <span class="label-row-content meta tnum fold-line">{summary}</span>}
        </summary>
        {/* Rendered closed too: the browser hides it, and its numbers are current the moment it opens. */}
        <div class="label-row fold-body">
          <div class="label-row-label">{meta && <p class="meta">{meta}</p>}</div>
          <div class="label-row-content">{children}</div>
        </div>
      </details>
    </section>
  );
}

export interface LabelRowProps {
  label: ComponentChildren;
  meta?: ComponentChildren;
  labelId?: string | undefined;
  children: ComponentChildren;
}

/** Label at flex 1 1 200px, content at flex 3 1 560px; stacks on narrow screens. */
export function LabelRow({ label, meta, labelId, children }: LabelRowProps) {
  return (
    <div class="label-row">
      <div class="label-row-label">
        <h2 class="label" id={labelId}>
          {label}
        </h2>
        {meta && <p class="meta">{meta}</p>}
      </div>
      <div class="label-row-content">{children}</div>
    </div>
  );
}

export interface PageHeaderProps {
  title: string;
  meta?: ComponentChildren;
  actions?: ComponentChildren;
  size?: 'l' | 'm';
}

/** Page title in display type, ending in a period for the poster feel. */
export function PageHeader({ title, meta, actions, size = 'l' }: PageHeaderProps) {
  // The longest word sets a size cap, so "INTEGRATIONS." shrinks at phone width instead of breaking mid-word.
  const longest = Math.max(1, ...title.split(/\s+/).map((w) => w.length));
  return (
    <header class="page-head stack" style={{ '--title-ch': longest }}>
      <h1 class={`page-title display-${size}`}>{title}</h1>
      {(meta || actions) && (
        <div class="cluster" style={{ justifyContent: 'space-between' }}>
          {meta && <div class="meta">{meta}</div>}
          {actions && <div class="cluster">{actions}</div>}
        </div>
      )}
    </header>
  );
}
