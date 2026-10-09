#!/usr/bin/env bash
# Source with a profile path; use the caller's prepared Python environment.
_AUTOLB_ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
_AUTOLB_MODULES=$(PYTHONPATH="${_AUTOLB_ROOT}:${PYTHONPATH:-}" python - "$1" <<'PY'
import sys
import yaml
from src.config.defaults import ENV_MODULES
with open(sys.argv[1]) as stream:
    modules = (yaml.safe_load(stream).get("env") or {}).get("modules") or ENV_MODULES
print(modules if isinstance(modules, str) else " ".join(modules))
PY
) || return 1
if [[ -n "${_AUTOLB_MODULES}" ]]; then
    if ! type module >/dev/null 2>&1; then
        echo "env.modules requires a site module system; activate Python dependencies first." >&2
        return 1
    fi
    read -r -a _AUTOLB_MODULE_ARGS <<< "${_AUTOLB_MODULES//$'\n'/ }"
    module load "${_AUTOLB_MODULE_ARGS[@]}" || return 1
fi
unset _AUTOLB_ROOT _AUTOLB_MODULES _AUTOLB_MODULE_ARGS
