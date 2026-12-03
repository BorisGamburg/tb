from common.recovery.ha_breakout_opener import PyrHaBreakoutOpener


class MaxBaseOpener(PyrHaBreakoutOpener):
    """PyrHaBreakoutOpener, который после открытия Base начинает новую
    пирамиду: stack_tf = ТФ, на котором открыта Base, фронт пирамиды =
    цена Base.

    Используется и при пустом стеке, и общим BaseOpen для новой Base в
    RECOVERY. Лесенку BaseOpen/EmptyMode сдвигают уже после open(),
    поэтому здесь tf_set.tf - ещё ТФ Base.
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
        data.stack_tf = self.tf_set.tf
        data.pyramid_front_price = data.stack.entries[-1].price
        self.state_store.save()

        self.app_ctx.logger.info(
            f"[BASE] stack_tf={data.stack_tf} "
            f"| front={data.pyramid_front_price}"
        )
