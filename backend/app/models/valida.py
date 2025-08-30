
from typing import Optional
from pydantic import BaseModel, Field, PositiveInt
# Модель для валидации входных данных
class SpinPlay(BaseModel):
    telegram_id: PositiveInt
    cost: PositiveInt

class BalanceUpdate(BaseModel):
    balance_stars: Optional[float] = None
    balance_tickets: Optional[float] = None

class BalanceDelta(BaseModel):
    delta_stars: Optional[int] = None
    delta_tickets: Optional[int] = None

class PromoRequest(BaseModel):
    code: str
    telegram_id: int

class WithdrawRequest(BaseModel):
    telegram_id: int
    delta_stars: PositiveInt  # > 0 автоматически

class SellGiftRequest(BaseModel):
    telegram_id: int
    item_id: int
    item_name: Optional[str] = None
    stars_value: int

class OutGiftRequest(BaseModel):
    telegram_id: int
    item_id: int