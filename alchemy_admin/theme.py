"""Class strings and colors taken from django-unfold (MIT), see static/unfold/LICENSE.md."""

_BASE = (
    "border border-base-200 bg-white font-medium min-w-20 placeholder-base-400 rounded-default shadow-xs "
    "text-font-default-light text-sm focus:outline-2 focus:-outline-offset-2 focus:outline-primary-600 "
    "group-[.errors]:border-red-600 focus:group-[.errors]:outline-red-600 dark:bg-base-900 dark:border-base-700 "
    "dark:text-font-default-dark dark:group-[.errors]:border-red-500 dark:scheme-dark disabled:!bg-base-50 "
    "dark:disabled:!bg-base-800 px-3 py-2 w-full"
)

CLASSES = {
    "input": _BASE + " max-w-2xl",
    "textarea": _BASE + " max-w-4xl appearance-none",
    "select": _BASE + " pe-8! max-w-2xl appearance-none text-ellipsis",
    "checkbox": (
        "appearance-none bg-white block border border-base-300 h-4 min-w-4 relative rounded-[4px] shadow-xs w-4 "
        "dark:bg-base-900 dark:border-base-700 dark:checked:after:text-white after:absolute "
        r"after:content-['check\_small'] after:flex! after:h-4 after:items-center after:justify-center "
        "after:leading-none after:material-symbols-outlined after:-ml-px after:-mt-px after:text-white after:w-4 "
        "dark:after:text-transparent checked:bg-primary-600 dark:checked:bg-primary-600 "
        "checked:border-primary-600 dark:checked:border-primary-600"
    ),
    "switch": (
        "appearance-none bg-base-300 block cursor-pointer h-5 relative rounded-full w-8 min-w-8 "
        "disabled:cursor-not-allowed disabled:opacity-50 focus:outline-none after:absolute after:content-[''] "
        "after:bg-red-300 after:h-3 after:rounded-full after:shadow-xs after:transition-all after:start-1 "
        "after:top-1 after:w-3 checked:bg-green-500 checked:after:start-4 dark:bg-base-600 "
        "dark:checked:bg-green-700 after:bg-white"
    ),
    "file": (
        "bg-white border border-base-200 flex grow items-center overflow-hidden rounded-default shadow-xs "
        "max-w-2xl focus-within:outline-2 focus-within:-outline-offset-2 focus-within:outline-primary-600 "
        "group-[.errors]:border-red-600 dark:bg-base-900 dark:border-base-700"
    ),
}

_SHADES = ("50", "100", "200", "300", "400", "500", "600", "700", "800", "900", "950")
_BASE_COLORS = (
    "98.5% .002 247.839",
    "96.7% .003 264.542",
    "92.8% .006 264.531",
    "87.2% .01 258.338",
    "70.7% .022 261.325",
    "55.1% .027 264.364",
    "44.6% .03 256.802",
    "37.3% .034 259.733",
    "27.8% .033 256.848",
    "21% .034 264.665",
    "13% .028 261.692",
)
_PRIMARY = (
    "97.7% .014 308.299",
    "94.6% .033 307.174",
    "90.2% .063 306.703",
    "82.7% .119 306.383",
    "71.4% .203 305.504",
    "62.7% .265 303.9",
    "55.8% .288 302.321",
    "49.6% .265 301.924",
    "43.8% .218 303.724",
    "38.1% .176 304.987",
    "29.1% .149 302.717",
)
# Share of the chosen color mixed with white (light shades) or black (dark shades).
_MIX = (
    ("white", 5),
    ("white", 12),
    ("white", 25),
    ("white", 45),
    ("white", 65),
    ("white", 85),
    ("white", 100),
    ("black", 85),
    ("black", 70),
    ("black", 55),
    ("black", 40),
)


def colors_css(primary: str | None) -> str:
    rules = [f"--color-base-{s}:oklch({c})" for s, c in zip(_SHADES, _BASE_COLORS, strict=False)]
    if primary is None:
        rules += [f"--color-primary-{s}:oklch({c})" for s, c in zip(_SHADES, _PRIMARY, strict=False)]
    else:
        rules += [
            f"--color-primary-{s}:color-mix(in oklab, {primary} {share}%, {other})"
            for s, (other, share) in zip(_SHADES, _MIX, strict=False)
        ]
    for name, light, dark in (("subtle", 500, 400), ("default", 600, 300), ("important", 900, 100)):
        rules.append(f"--color-font-{name}-light:var(--color-base-{light})")
        rules.append(f"--color-font-{name}-dark:var(--color-base-{dark})")
    return ":root{" + ";".join(rules) + "}"


ICON_ALIASES = {
    "table": "table_rows",
    "users": "group",
    "box": "inventory_2",
    "tag": "sell",
    "cart": "shopping_cart",
    "file": "description",
    "chart": "bar_chart",
}


def page_range(page: int, pages: int) -> list[int | None]:
    """Page numbers to show; ``None`` stands for a gap."""
    shown = sorted({1, pages, *range(max(1, page - 2), min(pages, page + 2) + 1)})
    result: list[int | None] = []
    for number in shown:
        if result and number - (result[-1] or 0) > 1:
            result.append(None)
        result.append(number)
    return result
