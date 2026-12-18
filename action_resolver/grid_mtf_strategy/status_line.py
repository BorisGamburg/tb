from rich.text import Text

from action_resolver.grid_mtf_strategy.entry_checker import EntryCheckResult
from action_resolver.grid_mtf_strategy.rearm_manager import (
    RearmCheckResult,
    RearmRSIStatus,
)
from action_processor.action_guard import GuardResult
from action_resolver.grid_mtf_strategy.partial_exit_bbw import BBWCheckDetails


class StatusLine:
    def __init__(self, side: str):
        self.side = side    

    def build(
        self,
        bid: float,
        ask: float,
        entry_check_result: EntryCheckResult | None = None,
        rearm_check_result: RearmCheckResult | None = None,
        bbw_check_details: BBWCheckDetails | None = None,
        guard_result: GuardResult | None = None,
        rearm_rsi_status: RearmRSIStatus | None = None,
        template: tuple[int, int, int] | None = None,
    ) -> Text:

        text = Text()
        text.append(f"BID/ASK: {bid:.7f} — {ask:.7f}  ", style="cyan")
        text.append(self._build_template_status(template))
        text.append(self._build_entry_status(entry_check_result))
        text.append(self._build_rearm_status(rearm_rsi_status))
        text.append(self._build_exit_status(bbw_check_details=bbw_check_details))
        text.append(self._build_guard_status(guard_result))

        return text

    def _build_template_status(
        self,
        template: tuple[int, int, int] | None,
    ) -> Text:
        # template = (ключ темплейта, номер по порядку с 1, всего темплейтов)
        text = Text()
        text.append("| TEMPLATE: ", style="cyan")
        if template is None:
            text.append("MAX", style="bold yellow")
            return text
        key, nr, total = template
        text.append(f"{key} ({nr}/{total})", style="bold")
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

        self.append_pullback_part(entry_check_result, text)

        self.append_rsi_part(entry_check_result, text)

        return self.append_dist_part(entry_check_result, text)

    def append_dist_part(
        self,
        check_result,
        text,
    ):
        text.append(" | DIST: ", style="cyan")
        if check_result is None:
            text.append("N/A", style="dim")
            return text

        distance = check_result.distance_check_result.details
        if distance.threshold is None:
            text.append("N/A", style="dim")
            return text

        # пик за порогом дистанции, цена не ближе минимума к уровню
        text.append(f"peak>{distance.threshold:.7f}" if self.side == "Sell"
                    else f"trough<{distance.threshold:.7f}")
        self._append_status_circle(text, bool(distance.rise_ok))
        text.append(f"price>{distance.min_threshold:.7f}" if self.side == "Sell"
                    else f"price<{distance.min_threshold:.7f}")
        self._append_status_circle(text, bool(distance.min_ok))

        return text

    def append_rsi_part(
        self,
        check_result,
        text,
    ):
        text.append(" | RSI: ", style="cyan")
        if check_result is not None:
            rsi = check_result.rsi_check_result.details

            tf_th = (
                f"{rsi.threshold:.0f}"
                if rsi.threshold is not None
                else "N/A"
            )

            tf_v = (
                f"{rsi.value:.1f}"
                if rsi.value is not None
                else "N/A"
            )

            if rsi.value is not None and rsi.threshold is not None:
                operator = ">" if rsi.value > rsi.threshold else "<"
            else:
                operator = ""

            text.append(
                f"({rsi.tf}m) "
                f"cur:{tf_v} {operator} thres:{tf_th}"
            )

            self._append_status_circle(text, check_result.rsi_check_result.ok)
        else:
            text.append(
                "N/A",
                style="dim",
            )

    def append_pullback_part(
        self,
        entry_check_result,
        text,
    ):
        text.append(" | PULLBACK: ", style="cyan")
        if entry_check_result is None:
            text.append("N/A", style="dim")
            return

        res = entry_check_result.pullback_result
        tf = entry_check_result.pullback_tf
        if res.peak is None:
            text.append(f"({tf}m) {res.reason or 'N/A'}", style="dim")
            self._append_status_circle(text, False)
            return

        # Sell: пик - вершина, ворота - Low последней закрытой; Buy зеркально
        peak_name = "peak" if self.side == "Sell" else "trough"
        bound_name = "low" if self.side == "Sell" else "high"
        text.append(
            f"({tf}m) {peak_name}={res.peak:.7f}(-{res.peak_index}) "
            f"trail={res.trigger:.7f} {bound_name}={res.prev_low:.7f}"
        )
        if res.by:
            text.append(f" [{res.by}]")
        self._append_status_circle(text, res.ok)

    def _build_exit_status(
        self,
        bbw_check_details: BBWCheckDetails | None = None,
    ) -> Text:

        text = Text()

        text.append("\nEXIT  | BBW: ", style="cyan")        

        if bbw_check_details is not None:
            text.append(
                f"({bbw_check_details.tf}m) "
                f"[cross={bbw_check_details.bb_cross_tp:.7f} "
                f"width={bbw_check_details.bb_width_tp:.7f}]"
            )

            text.append(
                " | MIN_DIST: "
                f"cur={bbw_check_details.distance:.7f} "
                f"{'>' if bbw_check_details.distance >= bbw_check_details.min_distance else '<'} "
                f"min={bbw_check_details.min_distance:.7f}"
            )
            self._append_status_circle(
                text,
                bbw_check_details.distance >= bbw_check_details.min_distance,
            )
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

    def _build_rearm_status(
        self,
        rearm_rsi_status: RearmRSIStatus | None = None,
    ) -> Text:
        text = Text()

        text.append("\nREARM RSI: ", style="cyan")
        if rearm_rsi_status is not None:
            operator = "≥" if self.side == "Sell" else "≤"

            text.append(
                f"({rearm_rsi_status.rsi_tf}m) "
                f"cur:{rearm_rsi_status.rsi:.1f} "
                f"{operator} "
                f"thres:{rearm_rsi_status.rsi_threshold:.1f}"
            )
            self._append_status_circle(text, rearm_rsi_status.rsi_ok)
        else:
            text.append("N/A", style="dim")

        return text