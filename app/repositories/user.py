from sqlalchemy import literal, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User


class UserRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def exists(self, user_id: int) -> bool:
        stmt = select(literal(True)).where(User.id == user_id)
        return (await self._session.execute(stmt)).scalar_one_or_none() is not None
