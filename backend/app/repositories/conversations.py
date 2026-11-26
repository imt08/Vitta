import uuid
from typing import cast

from sqlalchemy import func, select

from app.db.models import Conversation, Message
from app.domain.enums import MessageRole
from app.repositories.base import UserScopedRepository


class ConversationRepository(UserScopedRepository):
    async def create(self) -> Conversation:
        conversation = Conversation(user_id=self.user_id)
        self.session.add(conversation)
        await self.session.flush()
        return conversation

    async def get(self, conversation_id: uuid.UUID) -> Conversation | None:
        statement = select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.user_id == self.user_id,
        )
        return cast(Conversation | None, await self.session.scalar(statement))

    async def list_summaries(self) -> list[tuple[Conversation, int]]:
        statement = (
            select(Conversation, func.count(Message.id))
            .outerjoin(Message, Message.conversation_id == Conversation.id)
            .where(Conversation.user_id == self.user_id)
            .group_by(Conversation.id)
            .order_by(Conversation.last_message_at.desc())
        )
        return [
            (conversation, int(count))
            for conversation, count in await self.session.execute(statement)
        ]

    async def messages(self, conversation_id: uuid.UUID, limit: int = 50) -> list[Message]:
        statement = (
            select(Message)
            .where(
                Message.conversation_id == conversation_id,
                Message.user_id == self.user_id,
            )
            .order_by(Message.created_at.desc())
            .limit(limit)
        )
        return list(reversed((await self.session.scalars(statement)).all()))

    async def add_message(
        self,
        conversation: Conversation,
        role: MessageRole,
        content: str,
        metadata: dict[str, object] | None = None,
    ) -> Message:
        message = Message(
            conversation_id=conversation.id,
            user_id=self.user_id,
            role=role,
            content=content,
            message_metadata=metadata or {},
        )
        self.session.add(message)
        await self.session.flush()
        conversation.last_message_at = message.created_at
        return message
