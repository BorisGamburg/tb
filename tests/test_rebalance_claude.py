def calculate_loss_coverage(
    closing_profitable_positions,  # Список позиций которые закрываем [{price, quantity, entry_price}]
    current_price,                  # Текущая цена инструмента
    all_positions_stack            # Все позиции на стеке [{price, quantity, is_long}]
):
    """
    Рассчитывает как распорядиться прибылью от закрытия прибыльных позиций
    для покрытия убыточных позиций.
    
    Параметры:
    - closing_profitable_positions: список dict с ключами {entry_price, quantity}
    - current_price: текущая цена инструмента
    - all_positions_stack: список всех позиций dict с ключами {entry_price, quantity, is_long}
    
    Возвращает:
    {
        'total_profit': общая прибыль от закрытия,
        'positions_to_close': список позиций которые надо закрыть полностью,
        'positions_to_reduce': список позиций которые надо уменьшить [{position, new_quantity}],
        'profit_used': использованная прибыль,
        'profit_remaining': оставшаяся прибыль
    }
    """
    
    # 1. Рассчитываем общую прибыль от закрытия прибыльных позиций
    total_profit = 0
    for pos in closing_profitable_positions:
        profit = (current_price - pos['entry_price']) * pos['quantity']
        total_profit += profit
    
    print(f"💰 Получена прибыль от закрытия: ${total_profit:.2f}")
    
    # 2. Находим все убыточные позиции на стеке
    losing_positions = []
    for pos in all_positions_stack:
        if pos.get('is_long', True):  # Long позиция
            pnl = (current_price - pos['entry_price']) * pos['quantity']
        else:  # Short позиция
            pnl = (pos['entry_price'] - current_price) * pos['quantity']
        
        if pnl < 0:  # Убыточная позиция
            losing_positions.append({
                'position': pos,
                'loss': abs(pnl),
                'pnl': pnl
            })
    
    # 3. Сортируем убыточные позиции по величине убытка (самые большие первыми)
    losing_positions.sort(key=lambda x: x['loss'], reverse=True)
    
    # 4. Распределяем прибыль на покрытие убытков
    positions_to_close = []
    positions_to_reduce = []
    remaining_profit = total_profit
    profit_used = 0
    
    for losing_pos in losing_positions:
        if remaining_profit <= 0:
            break
        
        loss = losing_pos['loss']
        position = losing_pos['position']
        
        if remaining_profit >= loss:
            # Прибыли хватает чтобы полностью закрыть позицию
            positions_to_close.append(position)
            remaining_profit -= loss
            profit_used += loss
            print(f"✅ Закрываем позицию полностью: entry=${position['entry_price']}, qty={position['quantity']}, убыток=${loss:.2f}")
        
        else:
            # Прибыли хватает только на частичное закрытие
            # Рассчитываем сколько можем закрыть
            price_diff = abs(current_price - position['entry_price'])
            quantity_to_close = remaining_profit / price_diff
            new_quantity = position['quantity'] - quantity_to_close
            
            positions_to_reduce.append({
                'position': position,
                'old_quantity': position['quantity'],
                'new_quantity': new_quantity,
                'close_quantity': quantity_to_close,
                'loss_covered': remaining_profit
            })
            
            profit_used += remaining_profit
            remaining_profit = 0
            print(f"⚠️ Уменьшаем позицию частично: entry=${position['entry_price']}, {position['quantity']:.4f} -> {new_quantity:.4f}, покрыто убытка=${profit_used:.2f}")
            break
    
    return {
        'total_profit': total_profit,
        'positions_to_close': positions_to_close,
        'positions_to_reduce': positions_to_reduce,
        'profit_used': profit_used,
        'profit_remaining': remaining_profit,
        'summary': {
            'total_positions_affected': len(positions_to_close) + len(positions_to_reduce),
            'fully_closed': len(positions_to_close),
            'partially_closed': len(positions_to_reduce)
        }
    }


# Пример использования:
if __name__ == "__main__":
    
    # Прибыльные позиции которые закрываем сейчас
    closing = [
        {'entry_price': 50000, 'quantity': 0.5},   # купили по 50k
        {'entry_price': 51000, 'quantity': 0.3},   # купили по 51k
    ]
    
    # Текущая цена
    current = 52000
    
    # Все позиции на стеке (включая убыточные)
    stack = [
        {'entry_price': 53000, 'quantity': 1.0, 'is_long': True},   # -1000
        {'entry_price': 54000, 'quantity': 0.5, 'is_long': True},   # -1000
        {'entry_price': 51500, 'quantity': 0.2, 'is_long': True},   # +100 (прибыльная, не трогаем)
        {'entry_price': 55000, 'quantity': 0.8, 'is_long': True},   # -2400
    ]
    
    result = calculate_loss_coverage(closing, current, stack)
    
    print("\n" + "="*50)
    print("📊 РЕЗУЛЬТАТ:")
    print(f"Общая прибыль: ${result['total_profit']:.2f}")
    print(f"Использовано: ${result['profit_used']:.2f}")
    print(f"Осталось: ${result['profit_remaining']:.2f}")
    print(f"\nПозиций закрыто полностью: {result['summary']['fully_closed']}")
    print(f"Позиций уменьшено: {result['summary']['partially_closed']}")
