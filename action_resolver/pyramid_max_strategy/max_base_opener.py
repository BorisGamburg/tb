from common.recovery.ha_breakout_opener import PyrHaBreakoutOpener


class MaxBaseOpener(PyrHaBreakoutOpener):
    """PyrHaBreakoutOpener, который после открытия Base начинает новую
    пирамиду: фронт пирамиды = цена Base.

    Используется и при пустом стеке, и в RECOVERY. tf_set - лесенка
    tf_ladder: сигнал на ступени index. Сдвиг лесенки после открытия
    делает вызывающий код. Якорь при новой Base снимается: новая пирамида
    начинается без стеночки.
    """

    def open(
        self,
        qty: float,
        info: str,
        reason: str = "PYRAMID_MAX_BASE",
        status_prefix: str = "HA BREAKOUT",
    ):
        result = super().open(qty, info, reason, status_prefix)

        if result.executed:
            self._record_base()

        return result

    def _record_base(self) -> None:
        data = self.state_store.data

        # Учёт добавляет открытый уровень в конец стека: это и есть Base
        # с фактической ценой исполнения.
        data.pyramid_front_price = data.stack.entries[-1].price
        data.anchor_price = None
        self.state_store.save()

        self.app_ctx.logger.info(
            f"[BASE] tf={self.tf_set.tf} | front={data.pyramid_front_price}"
        )
