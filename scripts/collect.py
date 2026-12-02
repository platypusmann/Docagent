"""Collection run: record DI, Tier 1 and Tier 2 on every document for offline replay.

    python scripts/collect.py --data-dir data/synthetic --split all --dry-run
    python scripts/collect.py --data-dir data/synthetic --split all --out data/cache/collections/main

Makes real Document Intelligence (cached results reused) and model calls,
except with --dry-run. Re-running the same command resumes. See
src/docagent/collect.py and docs/evaluation.md.
"""

from __future__ import annotations

import sys


def make_clients():
    """DocIntel (cache and throttle) and LLMClient, both on DefaultAzureCredential. No SDK retry loops."""
    from azure.ai.documentintelligence import DocumentIntelligenceClient
    from azure.identity import DefaultAzureCredential, get_bearer_token_provider
    from openai import OpenAI

    from docagent.extraction import config
    from docagent.extraction.config import Settings
    from docagent.extraction.docintel import DocIntel
    from docagent.extraction.llm import LLMClient

    settings = Settings.from_env()
    credential = DefaultAzureCredential(exclude_interactive_browser_credential=True)
    di_client = DocumentIntelligenceClient(settings.docintel_endpoint, credential, retry_total=0)
    token_provider = get_bearer_token_provider(credential, "https://cognitiveservices.azure.com/.default")
    oa = OpenAI(base_url=settings.openai_endpoint.rstrip("/") + "/", api_key=token_provider, max_retries=0)
    return DocIntel(di_client, config.CACHE_DIR / "docintel"), LLMClient(oa)


if __name__ == "__main__":
    from docagent.collect import main

    sys.exit(main(make_clients=make_clients))
