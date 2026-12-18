"use client";

import { useEffect, useState } from "react";
import { Alert, Button } from "./ui";

/**
 * The Stop button of a job that works in the background: a build, a suggestion run, a behaviour scan (slice CK, docs/stop-a-job.md).
 *
 * A press asks the server once. The server answers at once with the job as it is now, still `working`, because the model call in flight cannot be taken back: the job ends as `stopped` a moment
 * later and the page's polling shows it. Until then the button says "Stopping…" and cannot be pressed again. When the server refuses (the job ended first, or it is not yours) the words are shown
 * and the button works again. It draws nothing at all when the job is not working, so no page can offer a Stop for a job that has already ended.
 */
export function StopButton({ label, working, onStop }: { label: string; working: boolean; onStop: () => Promise<unknown> }) {
  const [stopping, setStopping] = useState(false); // pressed, and the job has not ended yet
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!working) {
      setStopping(false); // the press has had its effect (or the job ended on its own first): a later job starts clean
      setError(null);
    }
  }, [working]);

  async function press() {
    if (stopping) return;
    setStopping(true);
    setError(null);
    try {
      await onStop();
    } catch (err) {
      setStopping(false); // refused: say why, and let the person press again if the job is still going
      setError(err instanceof Error ? err.message : String(err));
    }
  }

  if (!working) return null;
  return (
    <div className="space-y-2">
      <Button disabled={stopping} onClick={() => void press()}>
        {stopping ? "Stopping…" : label}
      </Button>
      {error && (
        <Alert tone="bad" title="It could not be stopped" onDismiss={() => setError(null)}>
          {error}
        </Alert>
      )}
    </div>
  );
}
