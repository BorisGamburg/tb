from pybit.unified_trading import HTTP
import uuid

# secrets.py
from ks.keys import API_KEY, DB_PASSWORD

session = HTTP(
    testnet=False,

    api_key=API_KEY,
    api_secret=DB_PASSWORD
)

# Закрываем лимитным ордером
try:
    result = session.place_order(
        category="linear",
        symbol="BTRUSDT",
        side="Buy",  # Закрываем Long
        orderType="Limit",
        qty="2",  # БЕЗ .0
        price="0.10",
        positionIdx=2,
        # reduceOnly=True,  # КРИТИЧНО!
        timeInForce="GTC",
        orderLinkId=f"close_{uuid.uuid4().hex[:8]}"
    )
    
    print("✅ Ордер создан:", result)
    
except Exception as e:
    print(f"❌ Ошибка: {e}")
    print(f"Тип ошибки: {type(e)}")