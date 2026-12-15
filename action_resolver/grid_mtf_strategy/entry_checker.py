from dataclasses import dataclass

from action_processor.state.state import State
from common.pullback_signal import PullbackResult, PullbackSignal
from action_resolver.grid_mtf_strategy.grid_mtf_map_mng import GridMTFMapMng
from services.bb_service import BBService


@dataclass
class DistanceCheckDetails:
    tf: str | None
    price: float | None
    last_entry_price: float | None
    bbw: float | None
    bbw_multiplier: float | None
    min_distance_ratio: float
    required_move: float | None
    threshold: float | None       # подъём был: пик за этим уровнем
    bb_upper: float | None = None
    bb_lower: float | None = None
    peak: float | None = None     # ближайшая вершина (Sell) / впадина (Buy)
    min_threshold: float | None = None  # цена не ближе min_distance к уровню
    rise_ok: bool | None = None   # пик за threshold
    min_ok: bool | None = None    # цена за min_threshold

@dataclass
class DistanceCheckResult:
    ok: bool
    details: DistanceCheckDetails

@dataclass
class RsiCheckDetails:
    tf: str
    value: float | None
    threshold: float | None

@dataclass
class RsiCheckResult:
    ok: bool
    details: RsiCheckDetails

@dataclass
class EntryCheckResult:
    entry_allowed: bool
    pullback_tf: str
    pullback_result: PullbackResult
    rsi_check_result: RsiCheckResult
    distance_check_result: DistanceCheckResult

class EntryChecker:
    def __init__(
        self,
        state_store: State,
        map_mng: GridMTFMapMng,
        proxy_driver,
        price_service,
        symbol: str,
        side: str,
    ):
        self.state_store = state_store
        self.map_mng = map_mng
        self.proxy_driver = proxy_driver
        self.price_service = price_service
        self.symbol = symbol
        self.side = side

        self.pullback_signal = PullbackSignal(proxy_driver=self.proxy_driver)

        self.bb_service = BBService(
            proxy_driver=self.proxy_driver,
            symbol=self.symbol,
        )        

    def _get_rsi_last_closed(self, tf):

        data = self.proxy_driver.get_rsi(
            symbol=self.symbol,
            tf=tf
        )

        return data.get("rsi_last_closed")

    def _is_rsi_entry_threshold_ok(
        self,
        rsi,
        threshold
    ) -> bool:

        if rsi is None or threshold is None:
            return False

        if self.side == "Sell":
            return rsi >= threshold

        return rsi <= threshold

    def _get_entry_price(self) -> float:
        # Цена, по которой будет выставлен входной ордер (Sell -> bid, Buy -> ask)
        return self.price_service.get_active_price(
            self.symbol,
            self.side,
        )

    def _check_pullback(self, tf: str, price: float) -> PullbackResult:
        # Шорт входит на откате после подъёма (вниз), лонг - зеркально
        return self.pullback_signal.check(
            symbol=self.symbol,
            tf=tf,
            direction="down" if self.side == "Sell" else "up",
            atr_mult=self.state_store.data.pullback_atr_mult,
            price=price,
        )

    def _check_distance(
        self,
        entries,
        price: float,
        peak: float | None,
    ) -> DistanceCheckResult:
        """
        Пустой стек -> дистанции нет.
        Иначе (Sell, Buy зеркально):
          подъём был:      peak  > последний уровень + required_move
          не слишком низко: price > последний уровень + min_distance_ratio * price
        Дистанция проверяется по пику, а не по текущей цене: откат почти
        всегда ниже вершины.
        """
        min_distance_ratio = 0.0035

        if not entries:
            distance_details = DistanceCheckDetails(
                tf=None,
                price=None,
                last_entry_price=None,
                bbw=None,
                bbw_multiplier=None,
                min_distance_ratio=min_distance_ratio,
                required_move=None,
                threshold=None,
            )

            return DistanceCheckResult(
                ok=True,
                details=distance_details,
            )

        # Берем наименее убыточный уровень
        last_entry = entries[-1]

        # Получаем параметры из текущего template
        level = len(entries)
        tpl = self.map_mng.get_template_by_level(level)

        distance_bbw_tf = tpl.entry_dist_tf_bbw
        distance_bbw_multiplier = tpl.entry_dist_multiplier_bbw

        bb = self.bb_service.get_live(distance_bbw_tf)
        bbw = bb["width_abs"]

        required_move = max(
            distance_bbw_multiplier * bbw,
            min_distance_ratio * price
        )
        min_move = min_distance_ratio * price

        if self.side == "Sell":
            distance_threshold = last_entry.price + required_move
            min_threshold = last_entry.price + min_move
            rise_ok = peak is not None and peak > distance_threshold
            min_ok = price > min_threshold
        else:
            distance_threshold = last_entry.price - required_move
            min_threshold = last_entry.price - min_move
            rise_ok = peak is not None and peak < distance_threshold
            min_ok = price < min_threshold

        distance_details = DistanceCheckDetails(
            tf=distance_bbw_tf,
            price=price,
            last_entry_price=last_entry.price,
            bbw=bbw,
            bbw_multiplier=distance_bbw_multiplier,
            min_distance_ratio=min_distance_ratio,
            required_move=required_move,
            threshold=distance_threshold,
            bb_upper=bb["upper"],
            bb_lower=bb["lower"],
            peak=peak,
            min_threshold=min_threshold,
            rise_ok=rise_ok,
            min_ok=min_ok,
        )

        return DistanceCheckResult(
            ok=rise_ok and min_ok,
            details=distance_details,
        )

    def _get_last_atr(
        self,
        tf: str,
        period: int = 14
    ) -> float:

        response = self.proxy_driver.get_atr_ohlc(
            symbol=self.symbol,
            tf=tf,
            length=period
        )

        if "error" in response:
            raise RuntimeError(response["error"])

        atr_values = response.get("atr")

        if not atr_values or len(atr_values) < 2:
            raise RuntimeError("ATR data invalid")

        atr = atr_values[-2]

        if atr is None or atr <= 0:
            raise RuntimeError(
                f"Invalid ATR: {atr}"
            )

        return atr

    def _check_rsi(self) -> RsiCheckResult:
        entries = self.state_store.stack_mng.data.entries
        level = len(entries)
        tpl = self.map_mng.get_template_by_level(level)

        rsi_tf = self._get_rsi_last_closed(
            tpl.entry_tf
        )
        tf_threshold = tpl.entry_tf_threshold_rsi
        rsi_tf_entry_ok = self._is_rsi_entry_threshold_ok(
            rsi_tf,
            tf_threshold
        )

        rsi_check_details = RsiCheckDetails(
            tf=tpl.entry_tf,
            value=rsi_tf,
            threshold=tf_threshold,
        )

        rsi_check_result = RsiCheckResult(
            ok=rsi_tf_entry_ok,
            details=rsi_check_details,
        )

        return rsi_check_result
        
    def check(self) -> EntryCheckResult:
        entries = self.state_store.stack_mng.data.entries
        tf = self.map_mng.get_tf_for_level(len(entries))
        price = self._get_entry_price()

        pullback_result = self._check_pullback(tf, price)
        rsi_check_result = self._check_rsi()
        distance_check_result = self._check_distance(
            entries, price, pullback_result.peak)

        entry_allowed = (
            pullback_result.ok
            and rsi_check_result.ok
            and distance_check_result.ok
        )

        entry_check_result = EntryCheckResult(
            entry_allowed=entry_allowed,
            pullback_tf=tf,
            pullback_result=pullback_result,
            rsi_check_result=rsi_check_result,
            distance_check_result=distance_check_result,
        )

        return entry_check_result
