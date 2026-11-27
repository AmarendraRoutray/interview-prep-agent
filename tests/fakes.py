"""Test doubles (fake objects). Tests use these so they never call a real model: no internet,
no cost, and the reply is exactly what the test decides."""

from agent.llm import LLMResponse


class FakeProvider:
    """Stands in for a real model: returns queued replies and records what it was asked.

    Usage:  FakeProvider(['not json', '{"name": "Amar"}'])
    The 1st call returns 'not json', the 2nd call returns the JSON, and so on. This lets a test
    script a whole conversation, including failures. It follows the same "shape" as
    GeminiProvider (name, model, generate), so generate_structured() accepts it.
    """

    name = "fake"
    model = "fake-model"

    def __init__(self, replies):
        self.replies = list(replies)  # replies to hand out, in order
        self.calls = []  # every request received, so tests can inspect them

    def generate(self, *, system, prompt, schema):
        # Record what the code under test sent us.
        self.calls.append({"system": system, "prompt": prompt, "schema": schema})
        reply = self.replies.pop(0)  # take the next scripted reply
        if isinstance(reply, Exception):
            raise reply  # simulate a provider failure (quota, network...)
        if isinstance(reply, LLMResponse):
            return reply  # a fully custom response (e.g. to test token counts)
        # A plain string is wrapped in a response with fixed token counts (10 in, 5 out).
        return LLMResponse(text=reply, model=self.model, input_tokens=10, output_tokens=5)
