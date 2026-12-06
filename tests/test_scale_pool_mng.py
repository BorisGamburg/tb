"""ScalePoolMng.move_order_from_pool: повтор при гонке за ордер пула."""
import logging

import pytest

from managers.scale_pool_mng import ScalePoolMng


class FakeProxy:
    """Пул: ордера далеко от цены (>50%). amend_results - ответы amend
    по orderId (по умолчанию ORDER_CHANGED)."""

    def __init__(self, order_ids, amend_results=None):
        self.orders = [
            {"orderId": oid, "price": "0.5", "reduceOnly": False}
            for oid in order_ids
        ]
        self.amend_results = amend_results or {}
        self.amended = []

    def get_last_price(self, symbol):
        return 0.2

    def execute(self, method, **kwargs):
        if method == "get_limit_orders":
            return list(self.orders)
        if method == "change_order_price":
            oid = kwargs["orderId"]
            self.amended.append(oid)
            status = self.amend_results.get(oid, "ORDER_CHANGED")
            if status == "ORDER_CHANGED":
                return {"status": "ORDER_CHANGED"}
            # Ордер исчез: другой бот забрал его и он исполнился
            self.orders = [o for o in self.orders if o["orderId"] != oid]
            return {"status": "ORDER_NOT_CHANGED", "retCode": 110001,
                    "retMsg": "order not exists or too late to replace"}
        raise AssertionError(method)


def make_mng(proxy):
    return ScalePoolMng(proxy_driver=proxy, price_service=None,
                        logger=logging.getLogger("test"))


def test_moves_on_first_attempt():
    proxy = FakeProxy(["a"])
    res = make_mng(proxy).move_order_from_pool("X", "Buy", 0.2, 1.0)

    assert res["changed"] and res["orderId"] == "a"
    assert proxy.amended == ["a"]


def test_retries_with_other_order_after_race(caplog):
    proxy = FakeProxy(["a", "b"], {"a": "ORDER_NOT_CHANGED"})
    proxy.orders.sort(key=lambda o: o["orderId"])

    # Первым выбран "a" (исчез), затем "b"
    mng = make_mng(proxy)
    mng._find_order_to_move_from_pool = lambda orders, price: orders[0]
    with caplog.at_level(logging.WARNING):
        res = mng.move_order_from_pool("X", "Buy", 0.2, 1.0)

    assert res["changed"] and res["orderId"] == "b"
    assert proxy.amended == ["a", "b"]
    assert "попытка 1/3" in caplog.text


def test_tried_order_is_not_chosen_again():
    """Опробованный ордер исключается, даже если биржа ещё его отдаёт."""
    proxy = FakeProxy(["a", "b"], {"a": "ORDER_NOT_CHANGED"})
    proxy_execute = proxy.execute

    def execute_keep_a(method, **kwargs):
        res = proxy_execute(method, **kwargs)
        if method == "change_order_price":   # "a" остаётся в списке
            proxy.orders = [{"orderId": "a", "price": "0.5",
                             "reduceOnly": False},
                            {"orderId": "b", "price": "0.5",
                             "reduceOnly": False}]
        return res

    proxy.execute = execute_keep_a
    mng = make_mng(proxy)
    mng._find_order_to_move_from_pool = lambda orders, price: orders[0]

    res = mng.move_order_from_pool("X", "Buy", 0.2, 1.0)

    assert res["orderId"] == "b"
    assert proxy.amended == ["a", "b"]


def test_all_attempts_fail_raises():
    ids = ["a", "b", "c", "d"]
    proxy = FakeProxy(ids, {oid: "ORDER_NOT_CHANGED" for oid in ids})

    with pytest.raises(Exception, match="за 3 попытки"):
        make_mng(proxy).move_order_from_pool("X", "Buy", 0.2, 1.0)
    assert len(proxy.amended) == 3


def test_pool_runs_out_raises():
    proxy = FakeProxy(["a"], {"a": "ORDER_NOT_CHANGED"})

    with pytest.raises(Exception, match="Нет открытых лимитных ордеров"):
        make_mng(proxy).move_order_from_pool("X", "Buy", 0.2, 1.0)
    assert proxy.amended == ["a"]
