import pytest

from hic_svnt_nexus.harness.context import ConversationNotFoundError, Turn
from hic_svnt_nexus.memory.conversations import ConversationLimitError, InMemoryConversationStore


def test_keeps_only_the_latest_turns() -> None:
    store = InMemoryConversationStore(max_turns=2)
    lease = store.claim(store.create())
    for number in range(3):
        lease.commit(Turn(str(number), "reply"))
    assert [turn.user for turn in lease.history] == ["1", "2"]


def test_discards_the_least_recently_used_conversation() -> None:
    store = InMemoryConversationStore(max_conversations=2)
    first, second = store.create(), store.create()
    store.claim(first).release()
    third = store.create()
    with pytest.raises(ConversationNotFoundError):
        store.claim(second)
    store.claim(first)
    store.claim(third)


def test_never_discards_a_conversation_in_use() -> None:
    store = InMemoryConversationStore(max_conversations=1)
    lease = store.claim(store.create())
    with pytest.raises(ConversationLimitError):
        store.create()
    lease.commit(Turn("still", "here"))
    lease.release()
    store.create()


def test_released_lease_cannot_commit() -> None:
    store = InMemoryConversationStore()
    conversation = store.create()
    lease = store.claim(conversation)
    lease.release()
    with pytest.raises(RuntimeError, match="no longer owned"):
        lease.commit(Turn("late", "reply"))
    assert store.claim(conversation).history == ()
