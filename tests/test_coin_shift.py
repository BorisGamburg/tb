from pprint import pprint
from action_resolver.hedge_2_strategy.coin_distributor import coin_shift, NEXT_DISTRIBUTION_NO_MORE_STATES


def run_distribution_sequence(
    coins_on_levels,
    level_capacities,
    max_steps=100,
):
    """
    Run distribution progression sequence.
    """

    step = 0

    current_distribution = coins_on_levels.copy()

    print()
    print("INITIAL DISTRIBUTION")
    print(current_distribution)
    print()

    while True:

        step += 1

        code, next_distribution = coin_shift(
            coins_on_levels=current_distribution,
            level_capacities=level_capacities,
        )

        #
        # No more states
        #

        if code == NEXT_DISTRIBUTION_NO_MORE_STATES:

            print("NO MORE STATES")
            break

        #
        # Print next state
        #

        print(
            f"STEP {step}: "
            f"{next_distribution}"
        )

        current_distribution = next_distribution

        #
        # Safety stop
        #

        if step >= max_steps:

            print("MAX STEPS REACHED")
            break


if __name__ == "__main__":

    coins_on_levels = [
        5,
        3,
        0,
        0,
        0,
    ]

    level_capacities = [
        5,
        5,
        5,
        5,
        5,
    ]

    run_distribution_sequence(
        coins_on_levels=coins_on_levels,
        level_capacities=level_capacities,
        max_steps=200,
    )