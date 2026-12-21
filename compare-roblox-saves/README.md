# Compare two Roblox saves

[Try the browser version](https://a2-ozoll.github.io/tools/compare-roblox-saves/) to compare two XML saves directly on your device. Click **Try example** to see why a gate can turn invisible and still block players.

Open the folder containing two XML saves in your coding assistant. Give it [START.md](../START.md) and a trusted local copy of [place_changes.py](place_changes.py). Python 3.10+ with the standard library is enough.

> Compare the two Roblox saves here. Show changed scripts, line ranges and settings. Keep the source private.

## Run it yourself

With the reviewed helper beside the saves, run this in their folder. If the helper lives elsewhere, use its full local path instead.

```sh
python -I -B place_changes.py
```

The helper reads only direct entries in the selected folder. Exactly two `.rbxlx` or `.rbxmx` files are required for automatic pairing. Left and right follow modification time, then filename. Copying a file can change that order. To select a pair or control the order, give two filenames in the current folder.

```sh
python -I -B place_changes.py --json -- "Before.rbxlx" "After.rbxlx"
```

## Read the result

- Script lines count from 1 inside each script. XML lines locate the containing items. A dash marks an empty side. Large changes can have omitted ranges (`null` in JSON).
- Settings cover class, enabled state and RunContext. Reordering items or changing XML IDs alone has no effect. A changed duplicate path is reported as a group. A move can appear as a removal and an addition.
- A clean script comparison leaves geometry, UI properties and runtime behavior untested. Only file basenames, object paths, line numbers, counts and settings appear in the report. Names can be sensitive. Keep the report local.

Use stable, regular UTF-8 Roblox XML version 4 files. Binary saves require an XML export. The helper rejects linked inputs, DTDs and declared entities. It reads no external resources and never runs scripts. It returns status 2 on invalid or unsupported input.

Limits per save include 32 MiB of XML, 8 MiB of captured text, 2 MiB per script, 5,000 scripts and 1 MiB of combined path text. Discovery stops after 4,096 directory entries. Use explicit filenames in a busy folder.

Run `python -I -B test_place_changes.py -v` from this helper's folder to exercise fictional saves in disposable directories.
