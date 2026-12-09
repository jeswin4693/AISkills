# Slice BI: a fourth test that depended on the clock (2026-12-09)

No product code changed. Found by the full backend run of slice BH (`python -m pytest -n 6`: 6,483 passed, **1 failed**, 26 skipped in 8 min 33 s), after slices BE and BG had made two other timing tests of the same file deterministic.

## What failed

`tests/test_github_link.py::test_a_damaged_record_in_a_folder_of_the_very_same_name_is_replaced_not_kept`. It downloads a repository twice with a frozen clock, damages the first copy's record and expects the second download to come back in a folder of **the same name**:

```
assert again.path == first.path ...
  .../0mywpiww0-23d9ed/acme__shop-api   (first)
  .../0mywpiww0-72a119/acme__shop-api   (again)
```

The first half of the name is the same (the clock is frozen), so only the **hash** differs. Run alone it passed 8 of 8.

## Root cause (found before any change)

A snapshot folder is named `base36(time in ms) + "-" + sha256(the downloaded bytes)[:6]` (`builder/github.py`). The test's fake download makes its zip with `zip_of`, which called `z.writestr(f"{top}/{name}", body)` with **only a name**. Python's `zipfile` then stamps the entry with the **wall clock** (`time.localtime(time.time())`, 2-second resolution). Two downloads made either side of a 2-second tick therefore differ in bytes, in hash and in folder name, although the test says "the same bytes in the same instant". On a computer that was busy (the whole run took 8 min 33 s against the usual 7 min 40 s) the two downloads were far enough apart to fall on different sides of a tick.

## Shown, then fixed

- A scratch pytest plugin makes every `time.localtime()` answer 2 seconds later than the last call, which puts a tick between the two downloads every time. **The old helper failed 3 of 3** with the same assertion at the same line; unforced it passes 8 of 8, which is why it was never seen alone.
- `zip_of` now builds each entry from a `ZipInfo` with a fixed date and the same file mode `writestr` gives (`0o600 << 16`), and still deflates. The same files always make the same bytes.
- **The fixed helper passes 3 of 3 under the same forced clock**, and the whole file passes **193 of 193 both normally and under the forced clock**, so no other test in the file shares the weakness. With the old helper put back in place, the forced run fails again (exit code 1).

## Limits

- Only `zip_of` was changed; the other zip helper in the file (`raw_zip`) already used a fixed stamp. Eight other test files build zips with `writestr` (uploads to the library and the like): they were not changed, because the product code hashes the **bytes of a downloaded zip** in one place only (`builder/github.py`, the snapshot's folder name), so no other test can fail because two zips differ by their stamp.
- The forced-clock plugin lives outside the repository (it is a way to show the cause, not a test).
