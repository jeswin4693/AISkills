"use client";

import { useEffect, useId, useRef } from "react";
import { Button } from "../ui";

/**
 * Slice CO (docs/superpowers/specs/2026-12-21-cleanup-after-cn-design.md, item F1): a person typed a change, the build was started in another tab,
 * so "Save change" answered 409 and the item was NOT changed. The page shows this above the cards and keeps the typed text here, so it is not lost
 * without a word. It only shows what it is given; the page owns it, and the Dismiss button removes it (so does leaving or reloading the page: it is not stored anywhere).
 *
 * The text is the person's own and may hold anything: it is shown as text, never read as markup.
 *
 * Reading it with the keyboard or a screen reader (review fixes): the notice is mounted just after the box that had the keyboard focus was removed, so the
 * focus would be on the page body. The notice takes the focus itself (the outer box is a named group with tabIndex -1), again when a second lost change
 * replaces the first. Only the title and the short sentence are a live region; the typed text (up to 5,000 characters) and the button are in the same box
 * but outside it, so the live region never reads the person's whole text out. The look is the `Alert` warn look (the same classes), built here because
 * `Alert` puts all its children inside its live region.
 */
export function LostChangeNotice({ lost, onDismiss }: { lost: { label: string; text: string }; onDismiss: () => void }) {
  const box = useRef<HTMLDivElement>(null);
  const titleId = useId();
  const sentenceId = useId();
  useEffect(() => {
    box.current?.focus();
  }, [lost]); // a new lost change is a new object: it moves the focus again, a re-render with the same one does not
  return (
    <div
      ref={box}
      role="group"
      tabIndex={-1}
      aria-labelledby={titleId}
      aria-describedby={sentenceId}
      className="rounded-lg border border-warn/30 bg-warn-bg p-3 text-sm text-warn"
    >
      <div role="status">
        <p id={titleId} className="font-semibold">
          Your change was not saved
        </p>
        <p id={sentenceId} className="mt-1 text-text">
          The build had already been started (the requirement was approved somewhere else), so this item was not changed. The text you typed for <strong>{lost.label}</strong> is kept
          here so you can copy it; it is gone when you leave or reload this page.
        </p>
      </div>
      <div
        role="region"
        aria-label="The text you typed"
        tabIndex={0}
        className="mt-2 max-h-48 overflow-auto rounded-md border border-border bg-bg px-3 py-2 break-words whitespace-pre-line text-text"
      >
        {lost.text}
      </div>
      <div className="mt-2">
        <Button onClick={onDismiss}>Dismiss</Button>
      </div>
    </div>
  );
}
