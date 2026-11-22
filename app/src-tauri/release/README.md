Release-only Tauri settings, passed by `.github/workflows/release.yml` with
`tauri build --config src-tauri/release/<platform>.conf.json`. They ship uv next to the
app (`externalBin`), which development builds do not have, so they are kept out of the
automatically merged `tauri.<platform>.conf.json` files.
