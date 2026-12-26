"""Bounded, in-memory conversations; lost when the process ends."""

from collections import deque
from uuid import uuid4

from hic_svnt_nexus.harness.context import (
    ConversationBusyError,
    ConversationId,
    ConversationNotFoundError,
    Turn,
)


class ConversationLimitError(Exception):
    """Every retained conversation is in use, so none can make room."""


class _Conversation:
    def __init__(self, max_turns: int) -> None:
        self.turns: deque[Turn] = deque(maxlen=max_turns)
        self.owner: _Lease | None = None


class _Lease:
    def __init__(self, conversation: _Conversation) -> None:
        self._conversation = conversation
        conversation.owner = self

    @property
    def history(self) -> tuple[Turn, ...]:
        return tuple(self._conversation.turns)

    def commit(self, turn: Turn) -> None:
        if self._conversation.owner is not self:
            raise RuntimeError("the conversation is no longer owned by this run")
        self._conversation.turns.append(turn)

    def release(self) -> None:
        # A late second release must not end the ownership of a newer run.
        if self._conversation.owner is self:
            self._conversation.owner = None


class InMemoryConversationStore:
    """Keeps the most recently used conversations and their latest turns."""

    def __init__(self, *, max_conversations: int = 100, max_turns: int = 50) -> None:
        if max_conversations < 1 or max_turns < 1:
            raise ValueError("limits must be positive")
        self._max_conversations = max_conversations
        self._max_turns = max_turns
        # Ordered from least to most recently used.
        self._conversations: dict[ConversationId, _Conversation] = {}

    def create(self) -> ConversationId:
        """Start a conversation, discarding the least recently used idle one if full."""
        if len(self._conversations) >= self._max_conversations:
            self._discard_oldest_idle()
        conversation_id = ConversationId(uuid4().hex)
        self._conversations[conversation_id] = _Conversation(self._max_turns)
        return conversation_id

    def claim(self, conversation_id: ConversationId) -> _Lease:
        """Take ownership of a conversation without waiting."""
        conversation = self._conversations.get(conversation_id)
        if conversation is None:
            raise ConversationNotFoundError(f"unknown conversation: {conversation_id}")
        if conversation.owner is not None:
            raise ConversationBusyError(f"conversation is busy: {conversation_id}")
        self._conversations[conversation_id] = self._conversations.pop(conversation_id)
        return _Lease(conversation)

    def _discard_oldest_idle(self) -> None:
        for conversation_id, conversation in self._conversations.items():
            if conversation.owner is None:
                del self._conversations[conversation_id]
                return
        raise ConversationLimitError("all conversations are in use")
