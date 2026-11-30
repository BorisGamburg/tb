class Candidate:
    def __init__(self, name, price):
        self.name = name
        self.price = price

    def __repr__(self):
        return f"{self.name}: {self.price}"

# Исходные данные (кандидаты с разными ценами)
candidates = [
    Candidate("Заявка A", 100),
    Candidate("Заявка B", 250),
    Candidate("Заявка C", 50),
    Candidate("Заявка D", 175)
]

N = 2  # Сколько уровней мы хотим взять

def test_sort(side):
    print(f"--- Сортировка для стороны: {side} ---")
    
    # Тот самый блок кода из вашего вопроса
    if side == "Sell":
        # Сортировка от большего к меньшему
        sorted_list = sorted(candidates, key=lambda e: e.price, reverse=True)
    else:
        # Сортировка от меньшего к большему
        sorted_list = sorted(candidates, key=lambda e: e.price)

    levels = sorted_list[:N]
    
    print("Результат (первые N):", levels)
    print("Весь отсортированный список:", sorted_list)
    print("\n")

# Проверяем оба варианта
test_sort("Sell")
test_sort("Buy")