"""Which model really answered: read from a provider that keeps track (`AIService`), and from any other provider the model it was asked.

A file that says "made by gemini/x" must be right when gemini could not answer and a backup did. A provider that does not say
(a test double, a plain adapter) is named by what it is, as before.
"""

from __future__ import annotations


def _pair(value: object) -> tuple[str, str] | None:
    return (value[0], value[1]) if isinstance(value, tuple) and len(value) == 2 and all(isinstance(v, str) for v in value) else None


def answering_model(provider) -> tuple[str, str]:
    """(provider name, model) of the model that gave the most recent answer through `provider`, else the one it was asked."""
    return _pair(getattr(provider, "last_answered_by", None)) or (provider.name, provider.model)


def _every_answerer(provider) -> list[tuple[str, str]]:
    """Every model that answered through `provider`, in the order of its first answer: empty for a provider that does not say."""
    found = getattr(provider, "answered_by", ())
    return [p for p in map(_pair, found) if p] if isinstance(found, (tuple, list)) else []


def answering_label(provider) -> str:
    """`provider/model` of the model that answered. When several answered, the first and then `(also: ...)`."""
    pairs = _every_answerer(provider)
    if not pairs:
        return f"{provider.name}/{provider.model}"
    label = "/".join(pairs[0])
    if len(pairs) > 1:
        label += " (also: " + ", ".join("/".join(p) for p in pairs[1:]) + ")"
    return label


def answering_note(provider) -> str | None:
    """A sentence for a result's notes when MORE THAN ONE model answered during the run (a run that makes several calls, one of which a backup answered), else None.
    The result names one model, the one that answered last; this says the others, so the result is not taken for the work of one model alone."""
    if len(_every_answerer(provider)) < 2:
        return None
    return f"More than one model answered this run: {answering_label(provider)}. The model named in the result is the one that answered last."
