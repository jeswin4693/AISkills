/**
 * What the page says about a build, a suggestion run or a behaviour scan the person stopped (slice CK, docs/stop-a-job.md).
 *
 * The server writes these sentences into the item's `error` field and the page shows the server's own first; these are the same words for the moment they are missing. A stop is the
 * person's own act: the words never say failed, and say what was not kept.
 */
export const STOPPED_BUILD_SENTENCE = "You stopped this build before it finished. Nothing it made is kept.";
export const STOPPED_RUN_SENTENCE = "You stopped this run before it finished. No ideas were kept.";
export const STOPPED_SCAN_SENTENCE = "You stopped this scan before it finished. Nothing it found is shown, because part of a scan is not a scan.";
