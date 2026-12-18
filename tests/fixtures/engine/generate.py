"""Generate the synthetic engine fixtures: `{ru,en}/transcript.json` + `candidates.json`.

Run from the repo root: `uv run python tests/fixtures/engine/generate.py`. Output is
deterministic (fixed seeds). Every word is a pseudo-word built from random syllables;
nothing comes from a real recording. The token stream imitates what Whisper returns
and what the guard chain must survive: word-level timestamps, short gaps inside a
sentence, longer pauses between sentences, a few long silences, an intro word before a
silence, unpunctuated lowercase stretches (RU), and compound words split across two
tokens with a leading "-" (RU). Candidates are line ranges with verbatim, fuzzy and
unmatched quotes, the way an LLM returns them; several fall under a 30 s floor.
"""

import json
import random
from pathlib import Path

OUT = Path(__file__).parent
WORDS_PER_LINE = 12  # server.segmentation.words_per_line in src/vidrezo/defaults.toml

LANGS = {
    "ru": {
        "seed": 1729,
        "consonants": "бвгдзклмнпрстфхцчшщж",
        "vowels": "аеиоуыэюя",
        "words": 3031,
        "end_seconds": 1412.1,
        "unpunctuated_words": 380,  # Whisper often drops RU punctuation for a stretch
        "hyphen_splits": 31,
        "mean_word_seconds": 0.36,
        # (start_idx, end_idx, score): line ranges as a generator returns them; the
        # last one points past the final line and is clamped to it by the engine.
        "candidates": [
            (1, 4, 95),
            (59, 68, 70),
            (99, 104, 65),
            (126, 129, 80),
            (226, 233, 75),
            (254, 269, 85),
        ],
    },
    "en": {
        "seed": 4242,
        "consonants": "bcdfghjklmnprstvwz",
        "vowels": "aeiou",
        "words": 3480,
        "end_seconds": 1028.74,
        "unpunctuated_words": 0,
        "hyphen_splits": 0,
        "mean_word_seconds": 0.22,
        "candidates": [
            (160, 185, 90),
            (257, 278, 85),
            (54, 67, 78),
            (114, 136, 76),
            (17, 32, 74),
            (72, 89, 70),
        ],
    },
}


def pseudo_word(rng: random.Random, cfg: dict) -> str:
    length = rng.choice([1, 2, 2, 3, 4, 4, 5, 5, 6, 6, 7, 7, 8, 9, 10, 11])
    letters, vowel = [], rng.random() < 0.4
    for _ in range(length):
        letters.append(rng.choice(cfg["vowels"] if vowel else cfg["consonants"]))
        vowel = not vowel
    return "".join(letters)


def tokens(rng: random.Random, cfg: dict) -> list[str]:
    """Words with sentence punctuation, capitals, a few numbers and hyphen splits."""
    out: list[str] = []
    split_at = set(
        rng.sample(range(cfg["unpunctuated_words"] + 50, cfg["words"] - 50), cfg["hyphen_splits"])
    )
    sentence_left = rng.randint(4, 18)
    new_sentence = True
    while len(out) < cfg["words"]:
        i = len(out)
        if i in split_at:
            out.append("-" + pseudo_word(rng, cfg))
            continue
        punctuated = i >= cfg["unpunctuated_words"]
        if rng.random() < 0.02:
            word = str(rng.randint(2, 2100)) + rng.choice(["", "", "%"])
        else:
            word = pseudo_word(rng, cfg)
            if punctuated and new_sentence:
                word = word.capitalize()
        new_sentence = False
        sentence_left -= 1
        if punctuated:
            if sentence_left <= 0:
                word += rng.choice([".", ".", ".", "?", "!"])
                sentence_left, new_sentence = rng.randint(4, 18), True
            elif rng.random() < 0.08:
                word += ","
        out.append(word)
    return out


def timings(rng: random.Random, cfg: dict, words: list[str]) -> list[tuple[float, float]]:
    """Intro word pair at ~17.7 s, silence to 30.0 s, then speech; scaled so the last
    word ends exactly at `end_seconds`."""
    raw: list[tuple[float, float]] = []
    t = 0.0
    long_silences = set(rng.sample(range(60, len(words) - 60), 3))
    for i, word in enumerate(words[2:], start=2):
        if i in long_silences:
            t += rng.uniform(8.0, 25.0)
        elif words[i - 1][-1:] in ".?!":
            t += rng.uniform(0.25, 1.2)
        elif rng.random() < 0.3:
            t += rng.uniform(0.02, 0.12)
        duration = max(0.06, rng.gauss(cfg["mean_word_seconds"], 0.12))
        if word.startswith("-"):
            duration *= 0.6
        raw.append((t, t + duration))
        t += duration
    speech_start = 30.0
    scale = (cfg["end_seconds"] - speech_start) / raw[-1][1]
    timed = [(17.74, 19.14), (19.14, 20.54)]
    timed += [
        (round(speech_start + s * scale, 2), round(speech_start + e * scale, 2)) for s, e in raw
    ]
    timed[-1] = (timed[-1][0], cfg["end_seconds"])
    return timed


def candidates(rng: random.Random, cfg: dict, lang: str, words: list[str]) -> list[dict]:
    lines = [words[i : i + WORDS_PER_LINE] for i in range(0, len(words), WORDS_PER_LINE)]
    out = []
    for n, (start_idx, end_idx, score) in enumerate(cfg["candidates"]):
        first = lines[min(start_idx, len(lines) - 1)]
        last = lines[min(end_idx, len(lines) - 1)]
        start_quote = first[: rng.randint(5, 8)]
        end_quote = last[-rng.randint(4, 7) :]
        if n == 2:  # a fuzzy quote: one word misheard
            start_quote = start_quote[:2] + [pseudo_word(rng, cfg)] + start_quote[3:]
        out.append(
            {
                "start_idx": start_idx,
                "end_idx": end_idx,
                "title": f"{lang} candidate {n + 1}",
                "start_quote": " ".join(start_quote),
                "end_quote": " ".join(end_quote),
                "reason": "Synthetic candidate for the guard-chain tests.",
                "score": score,
            }
        )
    return out


def main() -> None:
    for lang, cfg in LANGS.items():
        rng = random.Random(cfg["seed"])
        words = tokens(rng, cfg)
        if lang == "ru":
            words[0], words[1] = "ВСТУПЛЕНИЕ", "ПРОГРАММЫ"
        else:
            words[0], words[1] = "Intro", "music."
        timed = timings(rng, cfg, words)
        segments, i = [], 0
        while i < len(words):
            n = rng.randint(8, 16) if i else 2
            seg_words = [
                {"w": " " + w, "s": s, "e": e}
                for w, (s, e) in zip(words[i : i + n], timed[i : i + n], strict=True)
            ]
            segments.append(
                {
                    "i": len(segments),
                    "s": seg_words[0]["s"],
                    "e": seg_words[-1]["e"],
                    "text": " ".join(w["w"].strip() for w in seg_words),
                    "words": seg_words,
                }
            )
            i += n
        (OUT / lang).mkdir(exist_ok=True)
        transcript = {"lang": lang, "synthetic": True, "segments": segments}
        (OUT / lang / "transcript.json").write_text(
            json.dumps(transcript, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
        )
        cands = {"window": [30, 180], "candidates": candidates(rng, cfg, lang, words)}
        (OUT / lang / "candidates.json").write_text(
            json.dumps(cands, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
        )


if __name__ == "__main__":
    main()
