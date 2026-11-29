# Kronos, vendored

`model/` of https://github.com/shiyu-coder/Kronos at commit `67b630e` (MIT, `LICENSE` kept), because Kronos is not on
PyPI (the PyPI package `kronos` is another project). Vendored for Phase 2 step 5b (user, 2026-11-29); outside the
coverage gate and ruff (`pyproject.toml`). One change: `kronos.py` imports `.module` relatively instead of appending
`../` to `sys.path`. Update by copying the three files of a newer commit and repeating that change.
