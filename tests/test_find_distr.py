from action_resolver.hedge_2_strategy.coin_distributor import (
    find_distribution,
)


def main():

    #
    # Coin values by level
    #

    coin_values = [
        2,
        4,
        10,
        20,
        40,
    ]

    #
    # Max coins per level
    #

    level_capacities = [
        10,
        10,
        10,
        10,
        10,
    ]

    #
    # Total coins
    #

    total_coins = 10

    #
    # Target value
    #

    target_value = 25

    #
    # Print input data
    #

    print()
    print("INPUT DATA")
    print()

    print(f"coin_values      = {coin_values}")
    print(f"level_capacities = {level_capacities}")
    print(f"total_coins      = {total_coins}")
    print(f"target_value     = {target_value}")

    #
    # Search
    #

    result = find_distribution(
        total_coins=total_coins,
        level_capacities=level_capacities,
        coin_values=coin_values,
        target_value=target_value,
    )

    #
    # Print result
    #

    if result is None:

        print()
        print("NO SOLUTION")
        return

    total_value = 0

    print()
    print("FOUND DISTRIBUTION")
    print()

    for level in range(len(result)):

        coins = result[level]
        coin_value = coin_values[level]

        level_total = coins * coin_value

        total_value += level_total

        print(
            f"level={level} "
            f"coins={coins} "
            f"value={coin_value} "
            f"level_total={level_total}"
        )

    print()
    print(f"distribution = {result}")

    print()
    print(f"TOTAL VALUE = {total_value}")


if __name__ == "__main__":
    main()