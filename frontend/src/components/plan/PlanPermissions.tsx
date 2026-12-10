"use client";

import { useState } from "react";
import {
  COPY_LABEL, PERMISSIONS_INTRO, PERMISSIONS_LIMITS, PERMISSIONS_TITLE, PERMISSIONS_WHERE, copyText, droppedText, permissionGroups, permissionsHeadline,
} from "@/lib/permissions";
import type { SuitePermissions } from "@/lib/types";
import { Button } from "../ui";

/**
 * The permission suggestion of a suite (slice BM, Task Conductor step C3, second part): settings rules Claude Code applies to its own file tools, made by CODE from the approved plan and checked
 * by the server against rules.md. This page changes nothing and never reads or writes a person's settings: it shows the three lists, the exact text of the file the suite holds, and a Copy button.
 * Every rule (what is said, in which order, what is never claimed) is a function in `lib/permissions.ts`; this file only draws. Everything the server sent is drawn as plain text.
 * What "Copied." says belongs to the text on screen, so the parent gives this component a new key when the suggestion changes.
 */
export function PlanPermissions({ permissions }: { permissions: SuitePermissions }) {
  const [state, setState] = useState<"idle" | "copied" | "failed">("idle");
  const left = droppedText(permissions);

  async function copy() {
    try {
      await navigator.clipboard.writeText(copyText(permissions));
      setState("copied");
    } catch {
      setState("failed"); // a browser that refuses the clipboard, or has none: the text below can still be selected
    }
  }

  return (
    <section aria-label={PERMISSIONS_TITLE} className="space-y-3 rounded-md border border-border p-3">
      <h4 className="font-medium">{PERMISSIONS_TITLE}</h4>
      <p className="text-muted">{PERMISSIONS_INTRO}</p>
      <p className="font-medium">{permissionsHeadline(permissions)}</p>

      {permissionGroups(permissions).map((group) => (
        <div key={group.key} className="space-y-1">
          <p className="font-medium">{group.title}</p>
          <p className="text-muted">{group.why}</p>
          {group.rules.length > 0 ? (
            <ul aria-label={group.title} className="max-h-60 divide-y divide-border overflow-auto rounded-md border border-border">
              {group.rules.map((rule, i) => (
                <li key={`${i}|${rule}`} className="px-3 py-1 font-mono text-xs break-all">
                  {rule}
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-muted">{group.empty}</p>
          )}
        </div>
      ))}
      {left && <p className="text-warn">{left}</p>}

      <div className="space-y-1.5">
        <p className="font-medium">The settings, as the suite holds them</p>
        <pre aria-label="Text of the suggested settings" className="max-h-72 overflow-auto rounded-md border border-border bg-surface-2 p-3 text-xs break-words whitespace-pre-wrap">
          {permissions.text}
        </pre>
        <div className="flex flex-wrap items-center gap-2">
          <Button onClick={() => void copy()}>{COPY_LABEL}</Button>
          <span role="status" className="text-xs text-muted">
            {state === "copied" ? "Copied." : state === "failed" ? "The browser did not allow copying: select the text and copy it yourself." : ""}
          </span>
        </div>
        <p className="text-muted">{PERMISSIONS_WHERE}</p>
      </div>

      <ul aria-label="What these rules do not do" className="list-disc space-y-1 pl-5 text-muted">
        {PERMISSIONS_LIMITS.map((line) => (
          <li key={line}>{line}</li>
        ))}
      </ul>
    </section>
  );
}
