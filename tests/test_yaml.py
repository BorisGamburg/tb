import yaml
from pathlib import Path
from typing import Dict, Any

class YamlHandler:
    def __init__(self, file_path: Path):
        self.file_path = file_path

    def load(self) -> Dict[str, Any]:
        """Читает YAML и возвращает обычный словарь Python."""
        if not self.file_path.exists():
            print(f"Файл {self.file_path} не найден!")
            return {}
            
        with open(self.file_path, 'r', encoding='utf-8') as f:
            return yaml.load(f, Loader=yaml.SafeLoader) or {}

    def save(self, data: Dict[str, Any]):
        """Записывает словарь в YAML красиво."""
        with open(self.file_path, 'w', encoding='utf-8') as f:
            yaml.dump(
                data, 
                f, 
                allow_unicode=True, 
                sort_keys=False, 
                default_flow_style=False, 
                indent=4
            )

# --- РАБОТА С ВАШИМ ФАЙЛОМ ---

# 1. Указываем имя вашего конвертированного файла
target_file = Path("data/config/ath_sell_m1.yaml")
handler = YamlHandler(target_file)

# 2. Читаем данные
data = handler.load()

if data:
    print(f"--- Данные из файла {target_file} ---")
    print(f"Символ: {data.get('symbol')}")
    print(f"Сторона: {data.get('side')}")
    
    # Считаем количество ордеров в стеке для проверки
    stack_count = len(data.get('stack', {}).get('entries', []))
    print(f"Количество ордеров в стеке: {stack_count}")
    
    # 3. Выводим один из шаблонов для примера
    if 'templates' in data and 'ultra_fast' in data['templates']:
        print(f"Настройки ultra_fast: {data['templates']['ultra_fast']}")

    # 4. Перезаписываем файл (чтобы подтвердить, что структура сохраняется)
    handler.save(data)
    print(f"\n✅ Файл {target_file} успешно прочитан и перезаписан.")