from dataclasses import dataclass

from action_processor.state.state import State
from action_resolver.grid_he_strategy.ha_reversal import HAReversalSignal, HAReversResult
from action_resolver.grid_he_strategy.grid_he_map_mng import GridHEMapMng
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
    threshold: float | None
    bb_upper: float | None = None
    bb_lower: float | None = None    

@dataclass
class DistanceCheckResult:
    ok: bool
    details: DistanceCheckDetails

@dataclass
class BBCheckDetails:
    tf: str
    price: float | None
    zone: float               # entry_bb_zone (1 - фильтр выключен)
    limit_price: float | None # граница зоны входа (None - фильтр выключен)
    bb_upper: float | None = None
    bb_lower: float | None = None

@dataclass
class BBCheckResult:
    ok: bool
    details: BBCheckDetails

@dataclass
class EntryCheckResult:
    entry_allowed: bool
    ha_revers_result: HAReversResult
    bb_check_result: BBCheckResult
    distance_check_result: DistanceCheckResult

class EntryChecker:
    def __init__(
        self,
        state_store: State,
        map_mng: GridHEMapMng,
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

        self.ha_signal = HAReversalSignal(
            proxy_driver=self.proxy_driver,
            symbol=self.symbol,
        )

        self.bb_service = BBService(
            proxy_driver=self.proxy_driver,
            symbol=self.symbol,
        )        

    def _check_distance(self) -> DistanceCheckResult:
        # Получаем уровни
        entries = self.state_store.stack_mng.data.entries

        # Проверяем дистанцию
        return self._is_distance_ok(entries)

    def _check_ha_revers(self):
        # Получаем уровни
        entries = self.state_store.stack_mng.data.entries

        # Получаем тф для входа
        level = len(entries)
        tf = self.map_mng.get_tf_for_level(level)

        # Получаем цену, по которой будет выставлен входной ордер
        # (Sell -> bid, Buy -> ask)
        price = self.price_service.get_active_price(
            self.symbol,
            self.side,
        )

        # Проверяем пробой границы последней закрытой ha свечи
        return self.ha_signal.is_entry(tf, self.side, price)

    def _is_distance_ok(
        self,
        entries,
    ) -> DistanceCheckResult:
        # Если уровней нет -> выходим
        if not entries:
            distance_details = DistanceCheckDetails(
                tf=None,
                price=None,
                last_entry_price=None,
                bbw=None,
                bbw_multiplier=None,
                min_distance_ratio=0.0035,
                required_move=None,
                threshold=None,
            )

            return DistanceCheckResult(
                ok=True,
                details=distance_details,
            )

        # Получаем текущую цену
        price = self.proxy_driver.get_last_price(
            self.symbol
        )

        # Берем наименее убыточный уровень
        last_entry = entries[-1]

        # Получаем тф из текущего map
        # Получаем параметры из текущего template
        level = len(entries)
        tpl = self.map_mng.get_template_by_level(level)

        distance_bbw_tf = tpl.entry_dist_tf_bbw
        distance_bbw_multiplier = tpl.entry_dist_multiplier_bbw

        bb = self.bb_service.get_live(distance_bbw_tf)
        bbw = bb["width_abs"]
        #print(f"BBW DEBUG tf={distance_bbw_tf} up={bb['upper']:.6f} lo={bb['lower']:.6f} mid={bb['mid']:.6f} width={bbw:.6f}")


        min_distance_ratio = 0.0035

        required_move = max(
            distance_bbw_multiplier * bbw,
            min_distance_ratio * price
        )

        if self.side == "Sell":
            distance_threshold = last_entry.price + required_move
            dist_ok = price > distance_threshold
        else:
            distance_threshold = last_entry.price - required_move
            dist_ok = price < distance_threshold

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
        )

        return DistanceCheckResult(
            ok=dist_ok,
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

    def _check_bb(self) -> BBCheckResult:
        """
        Фильтр положения цены в канале Боллинджера (live свеча)
        на TF входа текущего уровня.
        Sell: цена >= upper - zone * (upper - lower)
        Buy:  цена <= lower + zone * (upper - lower)
        zone = 1 -> фильтр выключен (канал не запрашивается).
        """
        entries = self.state_store.stack_mng.data.entries
        level = len(entries)
        tpl = self.map_mng.get_template_by_level(level)

        tf = tpl.entry_tf_ha
        zone = float(tpl.entry_bb_zone)

        # Цена, по которой будет выставлен входной ордер (как для пробоя HA)
        price = self.price_service.get_active_price(
            self.symbol,
            self.side,
        )

        if zone >= 1:
            return BBCheckResult(
                ok=True,
                details=BBCheckDetails(
                    tf=tf,
                    price=price,
                    zone=zone,
                    limit_price=None,
                ),
            )

        bb = self.bb_service.get_live(tf)
        lower, upper = float(bb["lower"]), float(bb["upper"])
        width = upper - lower

        if self.side == "Sell":
            limit_price = upper - zone * width
            ok = price >= limit_price
        else:
            limit_price = lower + zone * width
            ok = price <= limit_price

        return BBCheckResult(
            ok=ok,
            details=BBCheckDetails(
                tf=tf,
                price=price,
                zone=zone,
                limit_price=limit_price,
                bb_upper=upper,
                bb_lower=lower,
            ),
        )

    def check(self) -> EntryCheckResult:
        ha_revers_result = self._check_ha_revers()
        bb_check_result = self._check_bb()
        distance_check_result = self._check_distance()

        entry_allowed = (
            ha_revers_result.ok
            and bb_check_result.ok
            and distance_check_result.ok
        )

        entry_check_result = EntryCheckResult(
            entry_allowed=entry_allowed,
            ha_revers_result=ha_revers_result,
            bb_check_result=bb_check_result,
            distance_check_result=distance_check_result,
        )

        return entry_check_result