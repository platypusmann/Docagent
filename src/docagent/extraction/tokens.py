"""Exact token counts for request text. The only module that imports tiktoken.

The encoding comes from tiktoken's model table: gpt-5 and gpt-5-mini both map
to o200k_base in tiktoken 0.14.0. If a deployment's model is unknown to
tiktoken, o200k_base is used.

tiktoken downloads the encoding file once (from OpenAI's public file host) and
caches it. Set TIKTOKEN_CACHE_DIR to pin where that cache lives, for example
for offline machines.
"""

from __future__ import annotations

from functools import lru_cache

import tiktoken

FALLBACK_ENCODING = "o200k_base"


@lru_cache(maxsize=8)
def encoding_for(model: str = "gpt-5") -> tiktoken.Encoding:
    try:
        return tiktoken.encoding_for_model(model)
    except KeyError:
        return tiktoken.get_encoding(FALLBACK_ENCODING)


def count_tokens(text: str, model: str = "gpt-5") -> int:
    # disallowed_special=() counts special-token lookalikes in invoice text as plain text
    return len(encoding_for(model).encode(text, disallowed_special=()))
