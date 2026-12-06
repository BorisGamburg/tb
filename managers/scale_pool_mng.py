from logging import Logger
import random
from common.market_service import MarketService
from proxy_server.proxy_driver import ProxyDriver


class ScalePoolMng:
    POOL_DIST_THRESHOLD_RATIO = 0.5
    # Попыток перемещения ордера из пула: ордер может забрать другой бот
    # между получением списка и amend (гонка за ордер пула)
    MOVE_FROM_POOL_ATTEMPTS = 3

    def __init__(
        self,
        proxy_driver: ProxyDriver,
        price_service: MarketService,
        logger: Logger,
    ) -> None:
        self.proxy_driver = proxy_driver
        self.price_service = price_service
        self.logger = logger

    def _get_pool_order(self, symbol, side, exclude_ids=()):
        """
        Получает подходящий ордер из пула для перемещения.
        Валидирует наличие открытых лимитных ордеров и ищет ордер в пуле.
        
        :param symbol: Символ торговой пары
        :param side: Сторона ордера (Buy/Sell)
        :param exclude_ids: orderId, которые не брать (уже опробованы)
        :return: Ордер для перемещения
        :raises Exception: Если нет открытых ордеров или нет ордеров в пуле
        """
        # Шаг 1: Получаем список открытых лим ордеров
        open_limit_orders = self.proxy_driver.execute("get_limit_orders", symbol=symbol, side=side)
        open_limit_orders = [
            o for o in (open_limit_orders or [])
            if o.get("orderId") not in exclude_ids
        ]
        if not open_limit_orders:
            raise Exception(f"Нет открытых лимитных ордеров {side} для {symbol}.")
        
        # Получаем текущую цену для расчета дистанции
        last_price = self.proxy_driver.get_last_price(symbol)

        # Ищем подходящий ордер в пуле
        order_to_move = self._find_order_to_move_from_pool(open_limit_orders, last_price)

        # Если ордер не найден, выбрасываем ошибку
        if order_to_move is None:
            raise Exception(f"Нет лимитных ордеров {side} для {symbol} в пуле.")
        
        return order_to_move

    def _find_order_to_move_from_pool(self, open_limit_orders, last_price):
        """
        Ищет первый подходящий ордер в пуле по трем признакам:
        - Это ордер на ОТКРЫТИЕ (reduceOnly: False)
        - Он ОЧЕНЬ далеко от текущей цены (дистанция > 100%)
        - Его ID не в списке исключений текущего процесса
        
        :param open_limit_orders: Список открытых лимитных ордеров
        :param last_price: Текущая цена
        :return: Ордер для перемещения или None
        """
        candidates = []
        
        for order in open_limit_orders:
            order_price = float(order.get("price", 0))
            # Проверка: на открытие
            is_open = order.get("reduceOnly") in [False, "0", "false"]
            # Проверка: дистанция (Пул на 500%)
            dist = abs(order_price - last_price) / last_price
            threshold = self.POOL_DIST_THRESHOLD_RATIO
            is_far = dist > threshold
            
            if is_open and is_far:
                candidates.append(order)
        
        # 2. Если кандидатов нет — возвращаем None
        if not candidates:
            return None
            
        # 3. ПРАГМАТИЧНЫЙ ХОД: Выбираем случайный ордер из списка.
        # Это гарантирует, что два бота с вероятностью 95%+ возьмут РАЗНЫЕ ордера.
        return random.choice(candidates)    
    
    def _try_to_move_order(self, symbol, side, order_id, new_price, new_qty, sl_ratio=None):
        res = self.proxy_driver.execute(
            "change_order_price",
            symbol=symbol,
            side=side,
            orderId=order_id,
            new_price=new_price,
            new_qty=new_qty,
            sl_ratio=sl_ratio,
        )

        if res is None:
            raise Exception(f"❌ Не удалось получить ответ при перемещении ордера {order_id}")

        status = res.get("status")

        # Биржа приняла изменение
        if status == "ORDER_CHANGED":
            return {
                "retCode": "OK",
                "orderId": order_id,
                "newPrice": new_price,
                "changed": True,
            }

        # Биржа отказала штатной ошибкой (ордер уже не активен, частично
        # исполнен и т.п.). Это не исключение: вызывающий код решает сам.
        if status == "ORDER_NOT_CHANGED":
            return {
                "retCode": res.get("retCode"),
                "retMsg": res.get("retMsg"),
                "orderId": order_id,
                "newPrice": new_price,
                "changed": False,
            }

        # Всё остальное (в том числе "failed" после таймаутов прокси) - сбой
        raise Exception(f"❌ Не удалось переместить ордер {order_id}: {res}")

    def move_order_from_pool(
        self,
        symbol,
        side,
        new_price,
        new_qty,
        sl_ratio=None,
    ):
        """Перемещает случайный ордер пула на new_price / new_qty.

        Отказ amend (ORDER_NOT_CHANGED: ордер исполнен, отменён или частично
        исполнен - обычно его только что забрал другой бот) - берётся другой
        ордер пула, до MOVE_FROM_POOL_ATTEMPTS попыток. Опробованные ордера
        повторно не выбираются. Все попытки неудачны - исключение.
        """
        tried_ids = []
        result = None

        for attempt in range(1, self.MOVE_FROM_POOL_ATTEMPTS + 1):
            order = self._get_pool_order(
                symbol=symbol,
                side=side,
                exclude_ids=tried_ids,
            )

            result = self._try_to_move_order(
                symbol=symbol,
                side=side,
                order_id=order["orderId"],
                new_price=new_price,
                new_qty=new_qty,
                sl_ratio=sl_ratio,
            )

            if result["changed"]:
                return result

            tried_ids.append(order["orderId"])
            self.logger.warning(
                f"[POOL] ордер пула не перемещён | orderId={result['orderId']} "
                f"| retCode={result['retCode']} | retMsg={result['retMsg']} "
                f"| попытка {attempt}/{self.MOVE_FROM_POOL_ATTEMPTS}"
            )

        # Ордер пула должен быть активным: все попытки неудачны - ошибка
        raise Exception(
            f"❌ Ордер пула не перемещён за {self.MOVE_FROM_POOL_ATTEMPTS} "
            f"попытки | symbol={symbol} | side={side} | orderIds={tried_ids} "
            f"| retCode={result['retCode']} | retMsg={result['retMsg']}"
        )

    def move_order_to_pool(
        self,
        symbol,
        side,
        order_id,
        new_qty,
        sl_ratio=None,
    ):
        # Получаем ордер из пула
        pool_order = self._get_pool_order(
            symbol=symbol,
            side=side,
        )

        # Получаем цену ордера из пула
        pool_price = float(pool_order["price"])

        # Возвращаем ордер в пул: цена из пула, минимальное количество
        return self._try_to_move_order(
            symbol=symbol,
            side=side,
            order_id=order_id,
            new_price=pool_price,
            new_qty=new_qty,
            sl_ratio=sl_ratio,
        )    

