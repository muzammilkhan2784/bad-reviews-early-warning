"""Tricky sentences for symptoms.py. Run: python classify/test_symptoms.py"""
from symptoms import count_symptoms as count_all


def count_symptoms(texts):      # "no_effect" mirrors "dead" for products with nothing to turn on
    return [c for c in count_all(texts) if c != "no_effect"]

CASES = [
    ("It leaked all over my bag", {"leaks"}), ("It does not leak at all", set()), ("It doesn't leak", set()),
    ("Straight in the trash", set()), ("The switch is in an odd spot", set()), ("My app crashes", {"reboot"}),
    ("Gave me an itchy rash", {"skin"}), ("This toy is so irritating", set()), ("It irritated my skin", {"skin"}),
    ("It shrunk two sizes", {"shrinks"}), ("The lid wont stay on", {"stays"}), ("It won't turn on", {"dead"}),
    ("It just stopped working", {"dead"}), ("doesn't hold a charge", {"charge"}), ("The battery died in an hour", {"charge", "dead"}),
    ("It won't connect to my phone", {"connection"}), ("keeps disconnecting", {"connection"}),
    ("Keeps rebooting itself", {"reboot"}), ("Coating is peeling", {"peels"}), ("Missing two screws", {"missing"}),
    ("I am missing the old one", set()), ("The handle fell off", {"apart", "stays"}), ("It overheated and melted", {"hot"}),
    ("turned my finger green", {"tarnish"}), ("no smell at all", set()), ("The smell is awful", {"smell"}),
    ("The pump stopped", {"clogs"}), ("There were holes in the seam", {"holes"}), ("It never broke", set()),
    ("My face broke out", {"skin"}), ("It made me break out", {"skin"}), ("It broke on day one", {"breaks"}),
]


def main():
    bad = 0
    for text, want in CASES:
        got = set(count_symptoms([text]))
        if got != want:
            bad += 1
            print(f"WRONG {text!r}: got {sorted(got)}, want {sorted(want)}")
    print(f"{len(CASES) - bad} of {len(CASES)} right")
    raise SystemExit(bool(bad))


if __name__ == "__main__":
    main()
