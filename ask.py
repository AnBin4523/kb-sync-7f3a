"""Ask OptiBot a question, answered only from the Gemini File Search store.

Usage: python ask.py "How do I add a YouTube video?"
"""
import os
import sys

from dotenv import load_dotenv
from google import genai
from google.genai import errors, types

try:  # google-genai ships its own copy of httpx under this name
    from httpx2 import TransportError
except ImportError:
    from httpx import TransportError

# Verbatim from the assignment
SYSTEM_PROMPT = """You are OptiBot, the customer-support bot for OptiSigns.com.
• Tone: helpful, factual, concise.
• Only answer using the uploaded docs.
• Max 5 bullet points; else link to the doc.
• Cite up to 3 "Article URL:" lines per reply."""

DEFAULT_QUESTION = "How do I add a YouTube video?"
# Free-tier capacity varies by model, so fall back to the next one when a model is overloaded
MODELS = ["gemini-3.5-flash", "gemini-3.8-flash", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite"]
OVERLOADED_CODES = {429, 500, 503, 504}


def ask(question: str) -> tuple[str, types.GenerateContentResponse]:
    """Answer with the first model that responds; return (model, response)."""
    # A healthy answer takes seconds; a long wait means the model is overloaded,
    # so give up early on it and move to the next model
    client = genai.Client(
        api_key=os.environ["GEMINI_API_KEY"],
        http_options=types.HttpOptions(
            timeout=45_000, retry_options=types.HttpRetryOptions(attempts=2)
        ),
    )
    store = os.environ["FILE_SEARCH_STORE"].strip()
    config = types.GenerateContentConfig(
        system_instruction=SYSTEM_PROMPT,
        tools=[types.Tool(file_search=types.FileSearch(file_search_store_names=[store]))],
        # Answers are looked up, not reasoned out, so little thinking is needed
        thinking_config=types.ThinkingConfig(thinking_level="LOW"),
    )
    models = [os.environ["GEMINI_MODEL"]] if os.getenv("GEMINI_MODEL") else MODELS
    for model in models:
        print(f"[asking {model}...]", file=sys.stderr, flush=True)
        try:
            try:
                return model, client.models.generate_content(
                    model=model, contents=question, config=config
                )
            except errors.ClientError as exc:
                # Some models reject thinking settings; ask again without them
                if exc.code != 400 or "thinking" not in str(exc).lower():
                    raise
                plain = config.model_copy(update={"thinking_config": None})
                return model, client.models.generate_content(
                    model=model, contents=question, config=plain
                )
        except (errors.APIError, TransportError) as exc:
            # Network timeouts mean the same as 503/504: the model is too busy right now
            reason = exc.code if isinstance(exc, errors.APIError) else type(exc).__name__
            transient = isinstance(exc, TransportError) or exc.code in OVERLOADED_CODES
            if not transient or model == models[-1]:
                raise
            print(f"[{model} unavailable ({reason}), trying next model]", file=sys.stderr)
    raise RuntimeError("no model configured")


def retrieved_articles(response: types.GenerateContentResponse) -> list[str]:
    """List the articles File Search pulled in, to show the answer is grounded."""
    metadata = response.candidates[0].grounding_metadata
    titles: list[str] = []
    for chunk in (metadata.grounding_chunks if metadata else None) or []:
        context = chunk.retrieved_context
        if context and context.title and context.title not in titles:
            titles.append(context.title)
    return titles


def main() -> None:
    load_dotenv()
    question = " ".join(sys.argv[1:]) or DEFAULT_QUESTION
    model, response = ask(question)
    print(f"Q: {question}   [model: {model}]\n")
    print(response.text)
    sources = retrieved_articles(response)
    if sources:
        print("\nRetrieved from File Search:")
        for title in sources:
            print(f"  - {title}")


if __name__ == "__main__":
    main()
