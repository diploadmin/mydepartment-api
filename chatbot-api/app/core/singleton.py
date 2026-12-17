from app.ai.ai_services.chatbot import (
    initialize_diplomacy_bot_graph,
    initialize_resource_filter,
    get_weaviate_client,
)
from app.core.websocket_manager import WebSocketManager

from app.core.config import DEBUG

# Shared process-lifetime state for the API (bots, retriever, conversation history, …).
# One instance for all requests until the process restarts.
# this could be fixed because it unloads the RAM on restart.
class Singleton:
    _instance = None
# description: the __new__ method is called to create a new instance of the class.
# it is called before the __init__ method. - it remembers __init__ arguments. and uses them to create a new instance of the class.
    def __new__(cls, *args, **kwargs):
        # if the instance is not None, return it
        if cls._instance is None:
            # create a new instance of the class
            cls._instance = super().__new__(cls)
            # Unpack tuple: (agent, retriever) - diplomacy_bot is the agent, label_retriever is the retriever logic
            diplomacy_bot, label_retriever = initialize_diplomacy_bot_graph()
            cls._instance.diplomacy_bot = diplomacy_bot # LLM agent
            cls._instance.label_retriever = label_retriever  # For setting user_type per request
            # A/B graph: sentence + h1 title hybrid (20 titles / 50 sentences) — /api/chat-sh
            diplomacy_bot_sh, label_retriever_sh = initialize_diplomacy_bot_graph(
                retrieval_mode="sentence_header"
            )
            cls._instance.diplomacy_bot_sh = diplomacy_bot_sh
            cls._instance.label_retriever_sh = label_retriever_sh
            cls._instance.conversation_history = {} # conversation history for the bot
            cls._instance.resource_filter = initialize_resource_filter() # resource filter for the bot
            cls._instance.websocket_manager = WebSocketManager() # websocket manager for the bot
            cls._instance.weaviate_client = get_weaviate_client() # weaviate client for the bot

            if(DEBUG):
                cls._instance.conversation_history["admin"] = [] # conversation history for the admin
                
        return cls._instance