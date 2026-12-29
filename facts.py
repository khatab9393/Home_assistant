"""Checked facts for Home Helper.

A small model is quick but muddles things when it is handed every fact at once. So server.py looks up only the
facts that match the question (or what the model saw in the photo), and limits the settings to correct values.

Each entry: (group, words to look for, allowed settings, fact). Within a group the first match wins,
so "chicken breast" is not also treated as a whole chicken. A group of None never blocks another entry, and a
list blocks every group in it: a black wool sweater is washed as wool, not as dark cotton.
"""
import re

NA = "Not applicable"


def place(where, shelf=NA):
    return {"place": [where], "shelf": [shelf]}


def bake(temp, rack="Middle"):
    return {"temp": [temp], "mode": ["Conventional"], "rack": [rack]}


def wash(temps, cycles, spin):
    return {"temp": temps, "cycle": cycles, "spin": [spin]}


FACTS = {
    "fridge": [
        (None, r"tomato", place("Counter"), "Tomatoes: counter, about 1 week. The fridge makes them mealy."),
        (None, r"banana", place("Counter"), "Bananas: counter, 3-7 days. The fridge blackens the skin."),
        (None, r"potato", place("Counter"), "Potatoes: cool dark cupboard, 2-4 weeks, away from onions."),
        (None, r"onion|garlic", place("Counter"), "Onions and garlic: cool dry cupboard, 1-2 months, not next to potatoes."),
        (None, r"bread\b", place("Counter"), "Bread: counter 3-5 days, or freeze it. The fridge makes it go stale faster."),
        (None, r"honey", place("Counter"), "Honey: cupboard, keeps for years."),
        (None, r"avocado", place("Counter, then fridge", "Drawer"), "Avocados: counter until ripe, then fridge 2-3 days."),
        (None, r"mango|papaya", place("Counter, then fridge", "Drawer"), "Mangoes: counter until ripe, then fridge up to 5 days."),
        (None, r"kiwi", place("Counter, then fridge", "Drawer"), "Kiwis: counter until ripe, then fridge 1-2 weeks."),
        (None, r"(straw|rasp|blue|black)?berr(y|ies)", place("Fridge", "Drawer"),
         "Berries: fridge, 2-3 days. Wash them just before eating and remove mouldy ones."),
        (None, r"(lemon|lime|orange|grapefruit|citrus)(e?s)?\b(?! (juice|soda|drink|bottle|colou?r))", place("Fridge", "Drawer"),
         "Citrus fruit: fridge drawer 3-4 weeks, or counter 1 week."),
        (None, r"apple(s)?\b(?! juice)", place("Fridge", "Drawer"), "Apples: fridge drawer 4-6 weeks, or counter 1 week."),
        (None, r"grape(s)?\b", place("Fridge", "Drawer"), "Grapes: fridge drawer 1-2 weeks, washed just before eating."),
        (None, r"peach|plum|pear(s)?\b|nectarine", place("Counter, then fridge", "Drawer"),
         "Peaches, plums and pears: counter until ripe, then fridge 3-5 days."),
        (None, r"eggplant|aubergine|cucumber|courgette|zucchini|(?<!black )pepper(s)?\b", place("Fridge", "Drawer"),
         "Eggplant, cucumber, courgette and peppers: fridge drawer, 5-7 days, whole and dry."),
        (None, r"carrot", place("Fridge", "Drawer"), "Carrots: fridge drawer 3-4 weeks, without their green tops."),
        (None, r"mushroom", place("Fridge", "Middle"), "Mushrooms: fridge 4-7 days, in a paper bag so they stay dry."),
        (None, r"butter\b", place("Fridge", "Middle"), "Butter: fridge 1-3 months, wrapped."),
        (None, r"salad|lettuce|spinach|leafy", place("Fridge", "Drawer"), "Leafy greens: fridge drawer, 3-7 days, kept dry."),
        (None, r"juice|soda|soft drink|bottle[sd]? (of )?(drink|beverage)", {"place": ["Fridge"]},
         "Juice and soft drinks: fine in the fridge door. Once open, juice keeps 7 days and soda 2-3 days."),
        (None, r"yog(h)?urt", place("Fridge", "Middle"), "Yogurt: fridge shelf until its date; 5-7 days once open."),
        (None, r"cheese", place("Fridge", "Middle"), "Cheese: wrapped, on a shelf. Once open, hard cheese keeps 3-4 weeks and soft cheese 1 week."),
        (None, r"milk\b", place("Fridge", "Middle"), "Milk: 5-7 days once open, on a shelf. Not in the door, the warmest spot."),
        ("egg", r"boiled egg", place("Fridge", "Middle"), "Hard-boiled eggs: fridge, 1 week."),
        ("egg", r"eggs?\b", place("Fridge", "Middle"), "Raw eggs: fridge, 3-5 weeks, in the carton on a shelf."),
        ("meal", r"rice", place("Fridge", "Middle"),
         "Cooked rice: 3-4 days, only if chilled within 1 hour of cooking. Reheat once until steaming hot. "
         "If it sat out for more than 2 hours, throw it away."),
        ("meal", r"(?<!un)cooked|leftover|soup|pasta|stew|curry|roasted", place("Fridge", "Middle"),
         "Cooked food and leftovers: 3-4 days, sealed, chilled within 2 hours. Reheat until steaming hot."),
        ("meal", r"chicken|turkey|poultry", place("Fridge", "Bottom"),
         "Raw poultry: 1-2 days, sealed, bottom shelf so it can't drip. Freeze it to keep it longer. "
         "Slimy, sticky or sour-smelling means throw it away."),
        ("meal", r"mince|ground (beef|meat)|sausage", place("Fridge", "Bottom"),
         "Raw mince and sausages: 1-2 days, sealed, bottom shelf. Freeze to keep longer."),
        ("meal", r"fish|salmon|tuna|shrimp|prawn|seafood", place("Fridge", "Bottom"),
         "Raw fish and seafood: 1-2 days, sealed, bottom shelf. A strong fishy or ammonia smell means throw it away."),
        ("meal", r"beef|steak|lamb|pork|meat", place("Fridge", "Bottom"),
         "Raw steaks, chops and roasts: 3-5 days, sealed, bottom shelf. Raw mince: only 1-2 days."),
    ],
    "oven": [
        ("bird", r"chicken breast|breast", bake(200), "Chicken breast: 200 °C, 20-25 min. Done at 74 °C inside. Rest 5 minutes."),
        ("bird", r"wing", bake(220), "Chicken wings: 220 °C, 40-45 min in one layer, turned halfway. Done at 74 °C inside."),
        ("bird", r"(chicken|poultry|turkey).{0,30}(piece|part|cut|thigh|leg|drumstick)|(thigh|drumstick)|(piece|part|cut)s? of (raw )?chicken",
         bake(200), "Chicken pieces with bone: 200 °C, 35-45 min in one layer on a baking tray. Done at 74 °C inside with clear juices. "
                    "Never rinse raw chicken: it spreads bacteria."),
        ("bird", r"duck", bake(180), "Whole duck: 180 °C, about 45 min per kg. Prick the skin first. Done at 74 °C in the thickest part."),
        ("bird", r"turkey", bake(160), "Whole turkey: 160 °C, about 35-40 min per kg. Done at 74 °C in the thickest part. Rest 30 minutes."),
        ("bird", r"chicken", bake(200), "Whole chicken of 1.5 kg: 200 °C, 60-75 min. Add about 20 min per extra 500 g. "
                                        "Done at 74 °C in the thickest part. Never rinse raw chicken: it spreads bacteria."),
        (None, r"pizza", bake(220, "Low"), "Frozen pizza: 220 °C, 12-15 min, low rack, fully preheated. Fresh dough: 250 °C, 8-10 min."),
        (None, r"fish|salmon|cod\b|trout|sea ?bass", bake(200),
         "Fish fillets: 200 °C, 12-15 min, on baking paper. Done at 63 °C inside, when it flakes easily. The number of fillets doesn't change the time, thickness does."),
        ("meat", r"burger|meatball|mince|ground (beef|meat)", bake(200), "Burgers and meatballs: 200 °C, 18-20 min, turned once. Done at 71 °C inside."),
        ("meat", r"lamb", bake(180), "Roast lamb: 180 °C, about 45 min per kg for medium. Safe at 63 °C inside, then rest 15 minutes."),
        ("meat", r"pork", bake(180), "Roast pork: 180 °C, about 55 min per kg. Safe at 63 °C inside, then rest 10 minutes."),
        ("meat", r"beef", bake(180), "Roast beef: 180 °C, about 40 min per kg for medium. Safe at 63 °C inside, then rest 15 minutes."),
        (None, r"cookie|biscuit", bake(180), "Cookies: 180 °C, 10-12 min. Take them out while the centres look soft."),
        (None, r"fries|chips", bake(220), "Fries: 220 °C, 20-25 min in one layer, turned halfway."),
        (None, r"(?<!sweet )potato", bake(220), "Roast potatoes: 220 °C, 35-45 min in one layer, turned halfway."),
        (None, r"vegetable|carrot|broccoli|pepper|courgette|zucchini", bake(200), "Roast vegetables: 200 °C, 25-35 min with oil, in one layer."),
        (None, r"cake|muffin", bake(175), "Cake: 175 °C, 30-40 min (muffins 18-22 min). Keep the door shut early on. Done when a skewer comes out clean."),
        (None, r"bread|loaf", bake(220), "Bread loaf: 220 °C, 30-35 min. Done when it sounds hollow underneath."),
        (None, r"lasagn", bake(190), "Lasagne: 190 °C, 40-45 min, covered with foil for the first 25 min. Rest 10 minutes."),
    ],
    "washer": [
        (["wool", "dark", "light", "colour"], r"wool|cashmere|silk|knit", wash([30], ["Wool", "Hand wash"], 400),
         "Wool and silk: 30 °C wool cycle or hand wash, 400 rpm. Mild wool detergent, no softener. Dry flat, never tumble dry. "
         "If the label says hand wash or dry clean, follow the label."),
        (None, r"towel", wash([60], ["Cotton"], 1200), "Towels: 60 °C cotton, 1200 rpm. No softener: it stops them absorbing."),
        (None, r"sheet|bedding|pillowcase|duvet", wash([60], ["Cotton"], 1200), "Bed sheets: 60 °C cotton, 1200 rpm. Don't overfill the drum."),
        (None, r"sport|gym|synthetic|polyester|nylon", wash([30], ["Synthetic"], 800), "Sportswear: 30 °C synthetic, 800 rpm. No softener. Air dry."),
        (None, r"jean|denim", wash([30], ["Cotton"], 800), "Jeans: 30 °C cotton, 800 rpm, inside out, with other darks. Wash new denim alone: it bleeds."),
        ("dark", r"black|dark (clothes|colou?rs?|laundry|items)|darks", wash([30], ["Cotton"], 800),
         "Black and dark clothes: 30 °C cotton, 800 rpm, inside out, together with other darks, never with whites. Use detergent for colours or blacks."),
        ("colour", r"mixed|multi-?colou?r|colou?rful|various colou?rs|different colou?rs|assorted", wash([30], ["Cotton"], 1000),
         "Mixed colours: split into three loads: whites, bright colours, and darks. If you wash colours together, 30 °C cotton, 1000 rpm. "
         "Wash new red or bright items alone the first time."),
        ("light", r"white", wash([40, 60], ["Cotton"], 1200), "Whites: 40 °C cotton, 1200 rpm, only with whites."),
        ("colour", r"colou?r|\bred\b|blue|green|pink|yellow|purple", wash([30], ["Cotton"], 1000),
         "Colours: 30 °C cotton, 1000 rpm, detergent for colours. Wash new reds alone the first time."),
    ],
}
FACTS = {k: [(g, re.compile(r"(?<![a-z])(?:" + p + ")", re.I), s, f) for g, p, s, f in v] for k, v in FACTS.items()}
FAN = re.compile(r"\b(fan|convection)\b", re.I)
OTHER_WAY = re.compile(r"\b(grill|broil|air ?fry\w*)\b", re.I)  # the oven facts don't cover these


WEIGHT = re.compile(r"(\d+(?:[.,]\d+)?)\s*(kg|kilos?|kilograms?|g|grams?|lbs?|pounds?)\b", re.I)
PER_KG = re.compile(r"about (\d+)(?:-(\d+))? min per kg")
WHOLE_CHICKEN = "Whole chicken of 1.5 kg: 200 °C, 60-75 min. Add about 20 min per extra 500 g."


def for_weight(fact, text):
    """Work out the cooking time for the weight in the question. A small model gets this sum wrong."""
    found = WEIGHT.search(text)
    if not found:
        return fact
    unit = found[2].lower()
    kg = float(found[1].replace(",", ".")) * (1 if unit[0] == "k" else 0.001 if unit[0] == "g" else 0.454)
    if not 0.3 <= kg <= 10:
        return fact
    near_5 = lambda minutes: 5 * round(minutes / 5)
    if fact.startswith(WHOLE_CHICKEN) and kg >= 1.5:
        extra = near_5((kg - 1.5) * 40)
        return fact.replace(WHOLE_CHICKEN, f"Whole chicken of {kg:.2g} kg: 200 °C, {60 + extra}-{75 + extra} min.")
    return PER_KG.sub(lambda m: "-".join(str(near_5(int(n) * kg)) for n in m.groups() if n) + f" min for {kg:.2g} kg", fact)


def only_time(fact):
    """The one cooking time a fact gives, or None when it gives several or depends on the weight."""
    times = re.findall(r"(\d+(?:-\d+)?) min\b", fact)
    return times[0] + " min" if len(times) == 1 and " per kg" not in fact else None


def look_up(appliance, text):
    """Facts that match the text, the settings they all allow, and whether they need different settings."""
    found, blocked = [], set()
    for group, words, settings, fact in FACTS[appliance]:
        groups = set(group) if isinstance(group, list) else {group} - {None}
        if groups & blocked or not words.search(text):
            continue
        blocked |= groups
        found.append((settings, for_weight(fact, text) if appliance == "oven" else fact))
    facts = [f for _, f in found]
    if appliance == "oven" and OTHER_WAY.search(text):
        return facts, {}, False
    allowed = {}
    for field in {f for s, _ in found for f in s}:
        lists = [s[field] for s, _ in found if field in s]
        allowed[field] = [v for v in lists[0] if all(v in x for x in lists)]
    if appliance == "oven" and len(found) == 1 and only_time(facts[0]):
        allowed["time"] = [only_time(facts[0])]
    if FAN.search(text):
        facts, allowed = use_fan(facts, allowed)
    if "hand wash" in text.lower() and "Hand wash" in allowed.get("cycle", []):
        allowed["cycle"] = ["Hand wash"]  # the care label decides
    return facts, {k: v for k, v in allowed.items() if v}, not all(allowed.values())


def use_fan(facts, allowed):
    """The oven facts are for conventional mode; fan mode is 20 °C lower for the same time."""
    if not allowed.get("temp") or "mode" not in allowed:
        return facts, allowed
    temps = [t - 20 for t in allowed["temp"]]
    return [*facts, f"In fan mode, use {temps[0]} °C for the same time."], {**allowed, "temp": temps, "mode": ["Fan"]}
