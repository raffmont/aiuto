"""Measure server-side voice processing using clearly synthetic speech."""
import argparse
import json
import statistics
import time

from .inference import evaluate
from .questions import rubric
from .voice import synthesize, transcribe

WORDS = {
    "en": ("Explain what happens on a cache miss.",
           "On a cache miss, the processor retrieves the data from a lower level of the memory hierarchy."),
    "it": ("Spiega cosa accade durante un miss nella cache.",
           "Quando il dato non è disponibile nella cache, il processore lo cerca a un livello inferiore della memoria."),
}


def benchmark(turns):
    rows = []
    for language, (question, answer) in WORDS.items():
        item = {"prompt": question, "answer": answer, "rubric": rubric(language), "language": language}
        audio = synthesize(answer, language)
        for index in range(turns):
            start = time.perf_counter()
            text = transcribe(audio, language)
            recognized = time.perf_counter()
            if not text:
                raise RuntimeError(f"No {language} transcript")
            result = evaluate({"transcript": text, "language": language, "allow_followup": False,
                               "spoken_question": question}, item)
            scored = time.perf_counter()
            wav = synthesize(result["feedback"], language)
            finished = time.perf_counter()
            row = {
                "data": "synthetic", "language": language, "turn": index + 1,
                "stt_ms": round((recognized - start) * 1000), "llm_ms": round((scored - recognized) * 1000),
                "tts_ms": round((finished - scored) * 1000), "total_ms": round((finished - start) * 1000),
                "feedback_bytes": len(wav), "score": result["scores"]["total"],
            }
            rows.append(row)
            print(json.dumps(row), flush=True)
    for language in WORDS:
        values = sorted(r["total_ms"] for r in rows if r["language"] == language)
        print(json.dumps({"data": "synthetic", "language": language, "turns": len(values),
                          "median_server_ms": statistics.median(values),
                          "p95_server_ms": values[-1 - ((len(values) - 1) // 20)]}), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--turns", type=int, default=1, choices=range(1, 101), metavar="1–100")
    benchmark(parser.parse_args().turns)
