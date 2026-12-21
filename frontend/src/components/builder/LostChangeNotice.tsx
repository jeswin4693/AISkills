"use client";

import { Alert, Button } from "../ui";

/**
 * Slice CO (docs/superpowers/specs/2026-12-21-cleanup-after-cn-design.md, item F1): a person typed a change, the build was started in another tab,
 * so "Save change" answered 409 and the item was NOT changed. The page shows this above the cards and keeps the typed text here, so it is not lost
 * without a word. It only shows what it is given; the page owns it, and only the Dismiss button removes it.
 *
 * The text is the person's own and may hold anything: it is shown as text, never read as markup.
 */
export function LostChangeNotice({ lost, onDismiss }: { lost: { label: string; text: string }; onDismiss: () => void }) {
  return (
    <Alert tone="warn" title="Your change was not saved">
      <p>
        The build had already been started (the requirement was approved somewhere else), so this item was not changed. The text you typed for <strong>{lost.label}</strong> is kept
        here so you can copy it.
      </p>
      <div
        role="region"
        aria-label="The text you typed"
        tabIndex={0}
        className="mt-2 max-h-48 overflow-auto rounded-md border border-border bg-bg px-3 py-2 break-words whitespace-pre-line"
      >
        {lost.text}
      </div>
      <div className="mt-2">
        <Button onClick={onDismiss}>Dismiss</Button>
      </div>
    </Alert>
  );
}
