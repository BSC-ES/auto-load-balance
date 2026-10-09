"""Study defaults and mode policies; no machine, component or scientific defaults."""

ENV_MODULES = ""
SCALABILITY_MEMBERS = 5
BALANCING_MEMBERS = 3
BALANCING_ITERATIONS = 2
CASE_DEFAULTS = {
    "ece4-scriptengine": {
        "scriptengine.output_local": ".out",
        "scriptengine.output_remote": ".out",
    },
}


def case_default(case: str | None, name: str, fallback):
    return CASE_DEFAULTS.get(case, {}).get(name, fallback)
