"""InboxSteward — an unattended inbox & calendar agent that knows when to stop.

Design principles:
  * Drafts only. Sending email is disabled by design (there is no send path).
  * Every consequential action is gated by the stop layer: kill switch,
    action budget, confidence gate and a safety classifier.
  * Runs fully offline with a deterministic rule-based engine; an
    OpenAI-compatible LLM is used only when a key is configured.
"""

__version__ = "0.1.0"
