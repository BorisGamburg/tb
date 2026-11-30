from metrics.exit_layer_resolver import ExitLayerResolver


def run_test():

    entries = [
        {"price": 105, "qty": 1},
        {"price": 104, "qty": 1},
        {"price": 103, "qty": 1},
        {"price": 102, "qty": 1},
        {"price": 101, "qty": 1},
        {"price": 100, "qty": 1},
    ]

    current_price = 100.5

    resolver = ExitLayerResolver(
        side="Sell",
        w_m5=0.2,
        w_m15=0.3,
        w_h1=0.5
    )

    print("\n======================")
    print("STACK")

    for e in entries:
        print(e)

    print("\nCURRENT PRICE:", current_price)

    # profitable
    profitable = resolver._filter_profitable(entries, current_price)

    # sort
    profitable = resolver._sort_stack(profitable)

    # zones
    total_qty = resolver._calc_total_qty(profitable)
    zones = resolver._classify_levels(profitable, total_qty)

    groups = {
        "M5": [],
        "M15": [],
        "H1": []
    }

    for zone, entry in zones:
        groups[zone].append(entry)

    print("\n======================")
    print("ZONE SPLIT")

    for zone in ["M5", "M15", "H1"]:

        print(f"\n{zone}:")

        if not groups[zone]:
            print("none")
            continue

        for e in groups[zone]:
            print(e)


if __name__ == "__main__":
    run_test()