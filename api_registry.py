"""Provider registry shared by CLI, UI and future automation clients."""
from knowledge_engine.providers import OpenAIProvider, ProcessingDenied


class APIRegistry:
    providers={'openai': OpenAIProvider}

    @classmethod
    def register(cls,name,provider):
        cls.providers[name]=provider

    @classmethod
    def llm(cls,settings,store,state):
        name=settings.get('LLM_PROVIDER','openai')
        if name not in cls.providers:
            raise ProcessingDenied(f'UNSUPPORTED provider: {name}')
        return cls.providers[name](settings,store,state)
