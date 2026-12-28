"""Plan definitions and limits."""

PLAN_LIMITS = {
    "free": {
        "max_projects": 1,
        "pages_per_month": 500,
        "api_calls_per_day": 50,
    },
    "pro": {
        "max_projects": 5,
        "pages_per_month": 10_000,
        "api_calls_per_day": 500,
    },
    "enterprise": {
        "max_projects": None,
        "pages_per_month": None,
        "api_calls_per_day": None,
    },
}


def get_limits(plan: str) -> dict:
    return PLAN_LIMITS.get(plan, PLAN_LIMITS["free"])
