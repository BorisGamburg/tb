from common.recovery.ha_breakout_opener import PyrHaBreakoutOpener


class MaxBaseOpener(PyrHaBreakoutOpener):
    """PyrHaBreakoutOpener, который после открытия Base записывает в
    состояние stack_tf (ТФ, на котором открыта Base) и tp_anchor (дно
    разворота по трём HA-свечам сигнала).

    Используется и при пустом стеке, и модулем RecoveryMode для новой
    нижней Base: сам модуль не меняется. Лесенку RecoveryMode/EmptyMode
    сдвигают уже после open(), поэтому здесь tf_set.tf - ещё ТФ Base.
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
        signal = self.ha_signal.last_result

        data.stack_tf = self.tf_set.tf

        if signal is not None and signal.tf == self.tf_set.tf:
            data.tp_anchor = signal.anchor
        else:
            data.tp_anchor = None
            self.app_ctx.logger.warning(
                "[BASE] нет данных сигнала для якоря TP: TP отключён "
                "до следующей Base"
            )

        self.state_store.save()

        self.app_ctx.logger.info(
            f"[BASE] stack_tf={data.stack_tf} | tp_anchor={data.tp_anchor}"
        )
