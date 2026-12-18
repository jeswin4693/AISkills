"use client";

import { useState } from "react";
import { api } from "@/lib/api";
import { STOPPED_BUILD_SENTENCE } from "@/lib/stopJob";
import type { BuildSession } from "@/lib/types";
import { Alert, Button, ButtonLink } from "../ui";

/**
 * A build the person stopped (slice CK, docs/stop-a-job.md). It is their own act, so it is the warning tone and never the red one, and it never says "failed": the server's sentence says what was not
 * kept (the approved requirement is; what was made is not). The page header already carries the "Stopped" badge. Try again runs it again from where it was; Start over begins a new description.
 * Discard stays open at the foot of the page.
 */
export function StoppedCard({ session, onSession }: { session: BuildSession; onSession: (s: BuildSession) => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function retry() {
    setBusy(true);
    setError(null);
    try {
      onSession(await api.retry(session.id));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setBusy(false);
    }
  }

  return (
    <div className="space-y-3">
      <Alert tone="warn" title="Stopped">
        <p className="break-words">{session.error || STOPPED_BUILD_SENTENCE}</p>
      </Alert>
      {error && (
        <Alert tone="bad" title="It could not be run again">
          {error}
        </Alert>
      )}
      <div className="flex flex-wrap gap-2">
        <Button variant="primary" busy={busy} onClick={() => void retry()}>
          Try again
        </Button>
        <ButtonLink href="/builder">Start over</ButtonLink>
      </div>
    </div>
  );
}
