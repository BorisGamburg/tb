from action_processor.bootstrap import init_infrastruct
from managers.chase_mng import ChaseMng


CONFIG = "CHILLGUYUSDT/chill_sell_grid_mtf.yaml"
SYMBOL = "CHILLGUYUSDT"
SIDE = "Sell"
QTY = 19.0


def main():
    app_ctx = init_infrastruct(config_file_rel_path=CONFIG)

    chase_mng = ChaseMng(
        proxy_driver=app_ctx.proxy_driver,
        price_service=app_ctx.price_service,
        logger=app_ctx.logger,
    )

    app_ctx.logger.info(
        f"[TEST CHASE] START | symbol={SYMBOL} | side={SIDE} | qty={QTY}"
    )

    result = chase_mng.wait_chase_order(
        symbol=SYMBOL,
        side=SIDE,
        qty=QTY,
        sl_ratio=None,
        poll_interval=1,
    )

    app_ctx.logger.info(
        f"[TEST CHASE] RESULT: {result}"
    )


if __name__ == "__main__":
    main()