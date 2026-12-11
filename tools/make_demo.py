"""Generate the built-in demo dataset: 60 lines of instruction data with
typical flaws (duplicates, empty outputs, truncations, malformed lines,
label imbalance) so the health check has something to find.
"""
import json
from pathlib import Path

GOOD = [
    ("Explain photosynthesis in two sentences.", "Photosynthesis is how plants convert sunlight, water, and carbon dioxide into glucose and oxygen. It stores light energy as chemical energy that the plant later uses to grow.", "science"),
    ("Write a haiku about autumn leaves.", "Crimson leaves drift down, / whispering through the cooling air — / earth prepares to sleep.", "creative"),
    ("What is the capital of Australia?", "The capital of Australia is Canberra, chosen as a compromise between Sydney and Melbourne.", "qa"),
    ("Summarize why the sky is blue.", "Sunlight scatters off air molecules, and blue light scatters far more than other colors, so the sky appears blue to our eyes.", "science"),
    ("Give a tip for better sleep.", "Keep a consistent wake time every day, including weekends; a stable rhythm anchors your body clock better than any supplement.", "advice"),
    ("Translate 'good morning' to French.", "'Good morning' in French is 'bonjour', used from morning until early evening.", "language"),
    ("What does HTTP stand for?", "HTTP stands for HyperText Transfer Protocol, the foundation of data exchange on the web.", "qa"),
    ("Write a product tagline for a water bottle.", "Hydration that keeps up with you — cold for 24 hours, wherever the day goes.", "creative"),
    ("Explain compound interest simply.", "Compound interest means you earn interest on your interest, so savings grow faster over time the longer they stay invested.", "finance"),
    ("How do I boil an egg perfectly?", "Place eggs in cold water, bring to a boil, remove from heat, cover for 10 minutes, then cool in ice water for easy peeling.", "advice"),
    ("What is gravity?", "Gravity is the attraction between masses; on Earth it pulls objects toward the planet's center at about 9.8 meters per second squared.", "science"),
    ("Name three primary colors.", "The three primary colors in pigment mixing are red, blue, and yellow.", "qa"),
    ("Write a one-line joke about programmers.", "There are only 10 types of people: those who understand binary and those who don't.", "creative"),
    ("What is a budget?", "A budget is a plan that assigns your income to spending, saving, and debt payments before the month begins.", "finance"),
    ("Translate 'thank you' to Japanese.", "'Thank you' in Japanese is 'arigatou gozaimasu' in polite form.", "language"),
    ("How does a vaccine work?", "A vaccine trains the immune system with a harmless preview of a pathogen, so it can respond quickly if the real one arrives.", "science"),
    ("Give a tip for public speaking.", "Slow down and pause between points; silence feels longer to you than to the audience and makes you sound confident.", "advice"),
    ("What year did humans land on the Moon?", "Humans first landed on the Moon in 1969, during NASA's Apollo 11 mission.", "qa"),
    ("Write a slogan for a bakery.", "Baked at dawn, gone by noon — taste the morning.", "creative"),
    ("Explain inflation in one sentence.", "Inflation is the gradual rise in prices that reduces how much each unit of currency can buy.", "finance"),
    ("What is DNA?", "DNA is the molecule that stores genetic instructions for building and running a living organism.", "science"),
    ("Translate 'where is the station' to Spanish.", "'Where is the station?' in Spanish is '¿Dónde está la estación?'", "language"),
    ("How do I improve my focus?", "Work in 25-minute blocks with your phone in another room; removing the cue beats relying on willpower.", "advice"),
    ("What is the largest ocean?", "The Pacific Ocean is the largest, covering more area than all land on Earth combined.", "qa"),
    ("Write a four-word story.", "For sale: baby shoes, never worn — is six words, so: 'She left. Door stayed open.'", "creative"),
    ("What is an index fund?", "An index fund holds a broad basket of stocks that mirrors a market index, keeping fees low and diversification high.", "finance"),
    ("Why do we see lightning before thunder?", "Light travels far faster than sound, so the flash reaches your eyes almost instantly while thunder lags behind.", "science"),
    ("Translate 'I love you' to Italian.", "'I love you' in Italian is 'ti amo'.", "language"),
    ("Give a tip for learning a language.", "Speak from day one, even badly; conversation exposes gaps that flashcards never will.", "advice"),
    ("Who painted the Mona Lisa?", "Leonardo da Vinci painted the Mona Lisa in the early 16th century.", "qa"),
    ("Write a tagline for a coffee shop.", "Small cups, big mornings.", "creative"),
    ("What is diversification?", "Diversification spreads investments across assets so one bad performer cannot sink the whole portfolio.", "finance"),
    ("How do antibiotics work?", "Antibiotics kill bacteria or stop them multiplying, which is why they do nothing against viral infections like the common cold.", "science"),
    ("Translate 'good night' to German.", "'Good night' in German is 'gute Nacht'.", "language"),
    ("How do I start running?", "Alternate one minute of running with two minutes of walking for 20 minutes, three times a week, and build slowly.", "advice"),
    ("What is the boiling point of water at sea level?", "Water boils at 100 degrees Celsius (212 degrees Fahrenheit) at sea level.", "qa"),
    ("Write a poem opening about the sea.", "The sea keeps every secret it is told, / and returns them only as salt.", "creative"),
    ("What is a mortgage?", "A mortgage is a loan secured by property, repaid in monthly installments over a set term, often 15 or 30 years.", "finance"),
]

TRUNCATED = [
    ("Explain the water cycle in detail.", "The water cycle begins when the sun heats oceans, lakes, and rivers, causing water to evaporate into the atmosphere where it cools and condenses into clouds, and then eventually falls back to Earth as precipitation, after which it collects in bodies of water and the process starts all over again, but there is also a lesser-known stage called", "science"),
    ("Describe how airplanes fly.", "An airplane wing is shaped so that air moves faster over the top surface than underneath, creating a pressure difference that generates lift, while the engines provide thrust to overcome drag, and the tail surfaces keep the aircraft stable, which together allow something far heavier than air to remain airborne for hours at a time, although the full explanation also involves", "science"),
    ("Write a short story about a lighthouse keeper.", "Old Tomas had kept the lighthouse for forty years, climbing the ninety-seven steps every evening to light the lamp, and on the night the storm took the fishing fleet he stayed at his post until dawn, watching each boat find its way home through the rain, and when the last one passed the rocks he finally allowed himself to", "creative"),
    ("Explain how the internet routes packets.", "When you send data across the internet it is broken into small packets, each carrying a destination address, and routers along the way read that address and forward the packet toward its target using routing tables that are constantly updated, so packets from a single message may travel entirely different paths and be reassembled at the destination, which is why the network keeps working even when", "qa"),
]

SHORT = [
    ("Is the Earth flat?", "No.", "qa"),
    ("Name a color.", "Blue", "qa"),
    ("Say hello.", "Hi", "language"),
]

EMPTY = [
    ("Explain quantum entanglement.", "", "science"),
    ("Write a resume summary for a chef.", "", "creative"),
    ("What is the speed of light?", "   ", "qa"),
    ("Give budgeting advice for students.", "", "finance"),
    ("Translate 'see you later' to Korean.", "", "language"),
]


def main() -> None:
    rows = [{"instruction": i, "output": o, "label": l} for i, o, l in GOOD]
    # 8 exact duplicates of early rows
    rows += [dict(rows[i]) for i in (0, 2, 5, 9, 13, 17, 21, 30)]
    rows += [{"instruction": i, "output": o, "label": l} for i, o, l in TRUNCATED]
    rows += [{"instruction": i, "output": o, "label": l} for i, o, l in SHORT]
    rows += [{"instruction": i, "output": o, "label": l} for i, o, l in EMPTY]
    lines = [json.dumps(r, ensure_ascii=False) for r in rows]
    # 2 malformed lines, as found in real scraped datasets
    lines.insert(17, '{"instruction": "Broken row missing the rest"')
    lines.insert(43, "instruction,output,this is not json at all")
    assert len(lines) == 60, len(lines)
    out = Path(__file__).resolve().parent.parent / "demo" / "demo_dataset.jsonl"
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"wrote {out} ({len(lines)} lines)")


if __name__ == "__main__":
    main()
