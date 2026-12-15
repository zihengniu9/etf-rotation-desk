"""Network prerequisites for local collection and the private Actions collector."""
import os


def require_market_access() -> None:
    if os.getenv("HTTPS_PROXY"):
        return
    if (os.getenv("GITHUB_ACTIONS") == "true"
            and os.getenv("GITHUB_REPOSITORY") == "zihengniu9/etf-rotation-desk-collector"
            and os.getenv("GITHUB_REF") == "refs/heads/main"
            and os.getenv("GITHUB_EVENT_NAME") in {"workflow_dispatch", "schedule"}
            and os.getenv("RUNNER_ENVIRONMENT") == "github-hosted"
            and os.getenv("IWENCAI_API_KEY")):
        return
    raise RuntimeError("Authenticated local tunnel or private GitHub collector required")
