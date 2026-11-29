def advance_entry_tf(state_store, app_ctx, tf_set) -> None:
    """Переходит на следующую ступень лесенки tf_set и сохраняет состояние.

    Вызывается после успешного открытия уровня. Сдвигается только та
    лесенка, по сигналу которой открыт уровень: каждая лесенка двигается
    от своих открытий. На последней ступени ничего не меняется.
    """
    if not tf_set.advance():
        return

    state_store.save()

    app_ctx.logger.info(f"Timeframe step advanced | tf={tf_set.tf}")
