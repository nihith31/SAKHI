import logging

from openai import AsyncOpenAI
from app.config import settings

log = logging.getLogger("sakhi.ai")

# Shown to the user instead of raw provider errors (which can name models/keys).
BUSY_MESSAGE = (
    "Sakhi is a little busy right now. Please try again in a few minutes. 🌸"
)


class AIService:
    """
    Chat completions through Google Gemini's OpenAI-compatible endpoint, with an
    automatic fallback to the NVIDIA API Catalog when Gemini errors or its free
    quota is exhausted (HTTP 429).
    """

    def __init__(self):
        self.client = AsyncOpenAI(
            base_url=settings.GEMINI_BASE_URL,
            api_key=settings.GEMINI_API_KEY or "unset",
            timeout=60,
            max_retries=1,
        )
        self.fallback_client = AsyncOpenAI(
            base_url=settings.NVIDIA_BASE_URL,
            api_key=settings.NVIDIA_API_KEY or "unset",
            timeout=60,
            max_retries=0,
        )
        self.default_model = settings.CHAT_MODEL

    @property
    def fallback_enabled(self) -> bool:
        return bool(settings.NVIDIA_API_KEY) and bool(settings.FALLBACK_MODEL)

    async def _complete(self, client, model: str, messages: list) -> str:
        completion = await client.chat.completions.create(
            model=model,
            messages=messages,
            temperature=0.2,
            top_p=0.7,
            max_tokens=1024,
        )
        return completion.choices[0].message.content or ""

    async def chat(self, messages: list, system_prompt: str = None, model: str = None) -> str:
        """
        Sends a conversation to the primary model; on any failure tries the
        fallback provider once. Never raises and never leaks provider details:
        on total failure it returns a short friendly message.
        """
        selected_model = model or self.default_model
        formatted_messages = []
        if system_prompt:
            formatted_messages.append({"role": "system", "content": system_prompt})
        formatted_messages.extend(messages)

        try:
            return await self._complete(self.client, selected_model, formatted_messages)
        except Exception as e:
            log.warning("Primary model %s failed (%s: %s)", selected_model, type(e).__name__, e)

        if self.fallback_enabled:
            try:
                return await self._complete(
                    self.fallback_client, settings.FALLBACK_MODEL, formatted_messages
                )
            except Exception as e:
                log.error("Fallback model %s failed (%s: %s)", settings.FALLBACK_MODEL, type(e).__name__, e)

        return BUSY_MESSAGE


# Keep the instance name same to prevent breaking imports in agent files
ai_service = AIService()
