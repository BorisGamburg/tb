import sys
import yaml

from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from chart import create_chart, get_max_zoom
from chart_view import ChartView
from market_data import get_candles
from PySide6.QtWidgets import QGraphicsView



def load_config(config_path):
    with open(config_path) as f:
        return yaml.safe_load(f)


def get_levels(config):
    return [
        (
            entry["price"],
            entry["qty"],
        )
        for entry in config["stack"]["entries"]
    ]


def confirm_merge(scene, window, config_path, config):
    selected_items = scene.selectedItems()
    
    if not selected_items:
        return

    entries = config["stack"]["entries"]

    # Индексы записей стека, выделенных на графике
    selected_indexes = sorted({item.index for item in selected_items})

    if len(selected_indexes) < 2:
        return

    # Проверка, что график не устарел: на месте индекса та же запись
    for item in selected_items:
        entry = entries[item.index] if item.index < len(entries) else None

        if (
            entry is None
            or entry["price"] != item.price
            or entry["qty"] != item.qty
        ):
            QMessageBox.warning(
                window,
                "Объединение уровней",
                "График не совпадает с конфигом. "
                "Перерисуйте график (Zoom) и выделите уровни заново.",
            )
            return

    selected_entries = [entries[i] for i in selected_indexes]

    message = (
        f"Вы действительно хотите объединить "
        f"эти {len(selected_entries)} уровня?"
    )

    result = QMessageBox.question(
        window,
        "Объединение уровней",
        message,
        QMessageBox.StandardButton.Ok
        | QMessageBox.StandardButton.Cancel,
    )

    if result == QMessageBox.StandardButton.Ok:
        merged = merge_entries(selected_entries)

        # Оставляем только те уровни, которые НЕ были выделены
        indexes_to_remove = set(selected_indexes)
        new_entries = [
            entry for i, entry in enumerate(entries)
            if i not in indexes_to_remove
        ]

        # Добавляем объединенный уровень
        new_entries.append(merged)

        # Сортируем уровни по убыванию цены (опционально, для порядка в конфиге)
        new_entries.sort(key=lambda x: x["price"], reverse=True)

        # Обновляем структуру и сохраняем файл
        config["stack"]["entries"] = new_entries
        save_config(config_path, config)

        print(
            f"Обновлено! Объединенный уровень: {merged['price']}, "
            f"qty: {merged['qty']}, fee: {merged['fee']}, "
            f"initial_qty: {merged['initial_qty']}"
        )
        print(f"Конфиг {config_path} успешно сохранен.")

        return True

    return False


def merge_entries(entries):
    # Та же формула, что в StackMng.build_merged_level бота
    total_qty = sum(entry["qty"] for entry in entries)

    if total_qty <= 0:
        raise ValueError("Merged level has zero quantity")

    average_price = (
        sum(entry["price"] * entry["qty"] for entry in entries)
        / total_qty
    )

    return {
        "price": average_price,
        "qty": total_qty,
        "fee": sum(entry["fee"] for entry in entries),
        "initial_qty": sum(entry["initial_qty"] for entry in entries),
    }


def set_chart_params():
    candle_count = 100
    candle_spacing = 12
    price_axis_width = 80

    center_y = 300
    chart_height = 500
    time_axis_y = center_y + (chart_height / 2) + 20  # Рассчитываем положение снизу

    return (
        candle_count,
        candle_spacing,
        price_axis_width,
        center_y,
        chart_height,
        time_axis_y,
    )

def get_configdata():
    config = load_config(sys.argv[1])

    symbol = config["symbol"]
    levels = get_levels(config)

    return symbol, levels

def save_config(config_path, config):
    with open(config_path, "w") as f:
        yaml.safe_dump(config, f, sort_keys=False)



def main():
    app = QApplication(sys.argv)

    config_path = sys.argv[1]
    config = load_config(config_path)

    symbol = config["symbol"]
    levels = get_levels(config)

    (
        candle_count,
        candle_spacing,
        price_axis_width,
        center_y,
        chart_height,
        time_axis_y,
    ) = set_chart_params()

    candles = get_candles(
        symbol=symbol,
        interval="60",
        limit=candle_count,
    )

    def build_scene(levels, zoom):
        return create_chart(
            candles,
            levels,
            candle_count,
            candle_spacing,
            chart_height,
            price_axis_width,
            center_y,
            time_axis_y,
            zoom,
        )

    first_scene = build_scene(levels, 1.0)
    view = ChartView(first_scene)
    first_scene.setParent(view)
    zoom = 1.0

    def change_zoom(factor):
        nonlocal zoom

        levels = get_levels(config)
        max_zoom = get_max_zoom(candles, levels, chart_height)
        new_zoom = min(max(zoom * factor, 1.0), max_zoom)

        if abs(new_zoom - zoom) < 1e-9:
            return

        zoom = new_zoom

        # Сохраняем выделение уровней при перерисовке
        selected_prices = {
            item.price for item in view.scene().selectedItems()
        }

        show_scene(levels, selected_prices)

    def show_scene(levels, selected_prices):
        old_scene = view.scene()

        scene = build_scene(levels, zoom)

        for item in scene.items():
            if getattr(item, "price", None) in selected_prices:
                item.setSelected(True)

        scene.setParent(view)
        view.setScene(scene)
        old_scene.deleteLater()

    def redraw_after_merge():
        nonlocal zoom

        # Уровни из обновлённого конфига, масштаб - прежний,
        # но не больше, чем позволяет новый набор уровней
        levels = get_levels(config)
        max_zoom = get_max_zoom(candles, levels, chart_height)
        zoom = min(zoom, max_zoom)

        show_scene(levels, set())

    def on_merge():
        if confirm_merge(
            view.scene(),
            window,
            config_path,
            config,
        ):
            redraw_after_merge()

    window = QWidget()
    window.setWindowTitle(f"Stack Grid — {symbol}")

    button = QPushButton("Merge")
    button.clicked.connect(on_merge)

    layout = QVBoxLayout(window)
    layout.addWidget(button)

    zoom_layout = QHBoxLayout()

    for text, factor in (("Zoom In", 1.5), ("Zoom Out", 1 / 1.5)):
        zoom_button = QPushButton(text)
        zoom_button.clicked.connect(
            lambda checked=False, f=factor: change_zoom(f)
        )
        zoom_layout.addWidget(zoom_button)

    layout.addLayout(zoom_layout)
    layout.addWidget(view)

    window.resize(1300, 750)
    window.show()

    sys.exit(app.exec())

    
if __name__ == "__main__":
    main()