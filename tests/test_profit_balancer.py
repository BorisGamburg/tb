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
        5,
        5,
        5,
        5,
        5,
    ]

    #
    # Total coins
    #

    total_coins = 8

    #
    # Target value
    #

    target_value = 50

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

    for level in range(len(result)):
        total_value += (
            result[level]
            * coin_values[level]
        )

    print()
    print("FOUND DISTRIBUTION")
    print(result)

    print()
    print(f"TOTAL VALUE: {total_value}")


if __name__ == "__main__":
    main()