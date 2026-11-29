"""Seeded knowledge base the demo agent searches.

Real, small, local facts about Atti Cafe (Gopi's shop in Salem) — the same
menu prices as the WhatsApp catalog. The agent's search_kb tool retrieves
from here; the LLM then answers in its own words from the retrieved text.
"""
KB = [
    {"id": "menu-popcorn", "topic": "chicken popcorn",
     "text": "Chicken Popcorn Large costs Rs 319 at Atti Cafe. It is crispy fried chicken popcorn, one of the best sellers."},
    {"id": "menu-strips", "topic": "chicken strips",
     "text": "Crispy Chicken Strips, 4 pieces, cost Rs 449 at Atti Cafe."},
    {"id": "menu-wings", "topic": "chicken wings",
     "text": "Crispy Chicken Wings, 6 pieces, cost Rs 459 at Atti Cafe."},
    {"id": "menu-pizza", "topic": "pizza",
     "text": "Tandoori Paneer Tikka Delight Pizza costs Rs 399. Crispy Chicken Fries Cheese Pizza also costs Rs 399 at Atti Cafe."},
    {"id": "menu-combo", "topic": "combo",
     "text": "Atti Popcorn Combo costs Rs 640, Super 10 Combo Rs 859, and the Ultimate Chicken Feast Bucket Rs 999 at Atti Cafe."},
    {"id": "menu-fried-chicken", "topic": "fried chicken",
     "text": "Fried Chicken 1 piece costs Rs 219. Crispy Chicken Leg, 3 pieces with a Coke, costs Rs 359 at Atti Cafe."},
    {"id": "menu-salad", "topic": "salad",
     "text": "High Protein Chicken Salad costs Rs 259 and Egg Salad costs Rs 199 at Atti Cafe."},
    {"id": "shop-hours", "topic": "opening hours",
     "text": "Atti Cafe is open 9 AM to 11 PM, seven days a week, in Seelanaickenpatti, Salem."},
    {"id": "shop-delivery", "topic": "delivery",
     "text": "Atti Cafe delivers in Salem through Swiggy and Zomato, and takes WhatsApp orders with Rapido delivery. A landmark is mandatory for delivery orders."},
    {"id": "shop-about", "topic": "about atti cafe",
     "text": "Atti Cafe is a fried-chicken and pizza cafe in Salem run by Gobinath Rangaraj. Its best sellers are chicken popcorn, crispy chicken strips and the Feast Bucket."},
    {"id": "salem", "topic": "salem",
     "text": "Salem is a city in Tamil Nadu, known for steel, mangoes and textiles. Atti Cafe is in the Seelanaickenpatti area of Salem."},
    {"id": "bbb", "topic": "budget bite box",
     "text": "Budget Bite Box (BBB) is the budget healthy-food brand from the same team as Atti Cafe, also in Seelanaickenpatti, Salem."},
]

MENU_PRICES = {
    "chicken popcorn large": 319,
    "crispy chicken strips 4pcs": 449,
    "crispy chicken wings 6 pcs": 459,
    "tandoori paneer tikka delight pizza": 399,
    "atti popcorn combo": 640,
    "fried chicken 1pc": 219,
    "crispy chicken fries cheese pizza": 399,
    "crispy chicken leg 3pcs + coke": 359,
    "super 10 combo": 859,
    "ultimate chicken feast bucket": 999,
    "high protein chicken salad": 259,
    "egg salad": 199,
}

SHOP_HOURS = "Atti Cafe is open 9 AM to 11 PM, seven days a week."


def search_kb(query: str, top_k: int = 2):
    """Naive keyword search over the seeded KB (deterministic, local)."""
    words = [w.strip("?.!,").lower() for w in query.split() if len(w) > 2]
    scored = []
    for entry in KB:
        hay = (entry["topic"] + " " + entry["text"]).lower()
        score = sum(1 for w in words if w in hay)
        if score:
            scored.append((score, entry))
    scored.sort(key=lambda t: -t[0])
    return [e for _, e in scored[:top_k]] or [KB[9]]  # fallback: about entry
