# Inventory schema

For new projects use the [project library](media-library.md). Its refresh also lists photo identities in `analysis/library-photos.jsonl`. The separate `analysis/photo-inventory.jsonl` tracks prepared photo previews. Only reviewed evidence in `analysis/library/catalog.sqlite3` contributes to content coverage.

For JPEG files, `motion_scan_version` records the scanner version. Check `motion_scan_error` before interpreting a null `motion`. A non-null `motion` describes the appended MP4, with `parent_relative_path`, `parent_fingerprint`, a virtual `relative_path`, and a `fingerprint` derived from parent identity and the half-open byte range `[byte_start, byte_end)`. Check `probe_status` before using `duration`, `fps`, `resolution`, `rotation`, `display_width`, `display_height`, `codec` and `audio_codec`. This child is not a second physical file.

Each line in `analysis/inventory.jsonl` is one source video. The stable identity is `relative_path`; the NAS mount path is not copied into output.

Core fields: `relative_path`, `filename`, `extension`, `file_size`, `mtime_ns`, `duration`, `creation_time`, `resolution`, `fps`, `codec`, `audio_codec`, `rotation`, `orientation`, `dynamic_range`, `camera_device`, `probe_status`, `probe_error`, and `fingerprint`.

`dynamic_range` is `hdr_pq`, `hdr_hlg`, `dolby_vision`, `sdr`, or `unknown`. HDR is only asserted from transfer characteristics or Dolby Vision stream metadata; filenames such as `_DOLBY` are not treated as proof.

`camera_device` contains only metadata actually exposed by the container, such as make, model, software, encoder, and location. Missing metadata stays missing rather than being guessed.
