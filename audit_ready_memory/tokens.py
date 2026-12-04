"""Token counting, behind one function so it can be swapped.

The count is an estimate: one token for every four characters, rounded up. It
needs no model-specific tokenizer and gives the same number on every machine.
It is not what a model provider bills. To count with a real tokenizer, replace
:func:`estimate_tokens`; the rest of the library calls only this function.
"""

from __future__ import annotations

CHARACTERS_PER_TOKEN = 4


def estimate_tokens(text: str) -> int:
    """Estimate the tokens of ``text``: its length divided by four, rounded up."""
    return -(-len(text) // CHARACTERS_PER_TOKEN)
