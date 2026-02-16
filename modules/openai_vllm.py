import os
import livekit.plugins.openai as openai_plugin

class CustomOpenAILLM(openai_plugin.LLM):
    def __init__(self, *args, base_url=None, **kwargs):
        # Store the custom endpoint URL
        self._custom_base_url = base_url or os.environ.get("CUSTOM_OPENAI_ENDPOINT")
        super().__init__(*args, **kwargs)
    
    @property
    def base_url(self):
        # Override the base_url property to return the custom endpoint if set
        if self._custom_base_url:
            return self._custom_base_url
        return super().base_url

# Usage example:
# llm = CustomOpenAILLM(model="gpt-4o-mini", api_key=os.getenv("OPENAI_API_KEY"),
#                      base_url="http://154.201.127.0:5000/v1/chat/completions")
