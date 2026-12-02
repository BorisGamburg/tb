from rich.text import Text

from action_resolver.grid_he_strategy.entry_checker import EntryCheckResult
from action_processor.action_guard import GuardResult
from action_resolver.grid_he_strategy.ha_exit import HAExitDetails


class StatusLine:
    def __init__(self, side: str):
        self.side = side    

    def build(
        self,
        bid: float,
        ask: float,
        entry_check_result: EntryCheckResult | None = None,
        ha_exit_details: HAExitDetails | None = None,
        guard_result: GuardResult | None = None,
    ) -> Text:

        text = Text()
        text.append(f"BID/ASK: {bid:.7f} — {ask:.7f}  ", style="cyan")
        text.append(self._build_entry_status(entry_check_result))
        text.append(self._build_exit_status(ha_exit_details=ha_exit_details))
        text.append(self._build_guard_status(guard_result))

        return text

    def _append_status_circle(self, text: Text, ok: bool) -> None:
        text.append(
            " ⬤ ",
            style="bold green" if ok else "bold red",
        )

    def _build_entry_status(
        self,
        entry_check_result: EntryCheckResult | None = None,
    ) -> Text:

        text = Text()

        text.append("\nENTRY")

        self.append_ha_part(entry_check_result, text)

        self.append_bb_part(entry_check_result, text)

        return self.append_dist_part(entry_check_result, text)

    def append_dist_part(
        self,
        check_result,
        text,
    ):
        text.append(" | DIST: ", style="cyan")
        if check_result is not None:
            distance = check_result.distance_check_result.details

            if distance.threshold is not None:
                text.append(
                    f"{distance.threshold:.7f}"
                )

                self._append_status_circle(
                    text,
                    check_result.distance_check_result.ok,
                )
            else:
                text.append(
                    "N/A",
                    style="dim",
                )
        else:
            text.append(
                "N/A",
                style="dim",
            )

        return text

    def append_bb_part(
        self,
        check_result,
        text,
    ):
        text.append(" | BB: ", style="cyan")
        if check_result is not None:
            bb = check_result.bb_check_result.details

            if bb.limit_price is None:
                text.append(f"({bb.tf}m) off")
            else:
                sign = ">=" if self.side == "Sell" else "<="
                text.append(
                    f"({bb.tf}m) [{bb.price:.7f}{sign}{bb.limit_price:.7f}] "
                    f"zone={bb.zone:g}"
                )

            self._append_status_circle(text, check_result.bb_check_result.ok)
        else:
            text.append(
                "N/A",
                style="dim",
            )

    def append_ha_part(
        self,
        entry_check_result,
        text,
    ):
        text.append(" | HA: ", style="cyan")
        if entry_check_result is not None:
            ha = entry_check_result.ha_revers_result.details
            sign = "<" if ha.side == "Sell" else ">"
            text.append(
                f"({ha.tf}m) [{ha.price:.7f}{sign}{ha.level:.7f}]"
            )

            self._append_status_circle(
                text,
                entry_check_result.ha_revers_result.ok,
            )
        else:
            text.append(
                "N/A",
                style="dim",
            )

    def _build_exit_status(
        self,
        ha_exit_details: HAExitDetails | None = None,
    ) -> Text:

        text = Text()

        text.append("\nEXIT  | HA: ", style="cyan")

        if ha_exit_details is not None:
            sign = ">" if self.side == "Sell" else "<"
            text.append(
                f"({ha_exit_details.tf}m) "
                f"[{ha_exit_details.price:.7f}{sign}{ha_exit_details.ha_level:.7f}]"
            )
            self._append_status_circle(text, ha_exit_details.breakout_ok)

            text.append(" | MIN_PROFIT: ", style="cyan")
            text.append(
                f"cur={ha_exit_details.distance:.7f} "
                f"{'>' if ha_exit_details.profit_ok else '<'} "
                f"min={ha_exit_details.min_distance:.7f}"
            )
            self._append_status_circle(text, ha_exit_details.profit_ok)
        else:
            text.append(
                "N/A",
                style="dim",
            )

        return text

    def _build_guard_status(
        self,
        guard_result: GuardResult | None = None,
    ) -> Text:

        text = Text()

        if guard_result is not None:
            text.append("\nGUARD: ", style="cyan")
            self._append_status_circle(text, guard_result.allowed)

        return text
