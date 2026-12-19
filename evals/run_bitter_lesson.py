"""Architecture benchmark: verify Ch4 top-layer vision fix and run the 3-way Bitter Lesson benchmark."""

from pathlib import Path

from recovery.vision import DRAW, Mark, NumberedView

from .bitter_lesson import run_bitter_lesson_benchmark, write_benchmark_csv
from .suite import CATEGORIES, build_suite

ROOT = Path(__file__).resolve().parents[1]


def verify_recovery_vision_fix():
    """Confirm recovery/vision.py promotes canvas to browser top layer and exports mark_map."""
    assert "showPopover" in DRAW and "popover" in DRAW, "DRAW must use Popover top-layer API for dialog.showModal()"
    dummy_mark = Mark(
        frame=None,
        frame_url="about:blank",
        handle=None,
        identity=["button", "modal-dismiss", None, "Dismiss", None, ""],
        box={"x": 120, "y": 240, "width": 104, "height": 64},
    )
    view = NumberedView(url="about:blank", marks={1: dummy_mark}, screenshot=b"PNG")
    mark_map = view.to_mark_map()
    assert "1" in mark_map and mark_map["1"]["width"] == 104
    return mark_map


def main():
    mark_map = verify_recovery_vision_fix()
    tasks = build_suite()
    scorecards = run_bitter_lesson_benchmark(tasks, repeat_runs=10)

    csv_path = ROOT / "benchmarks" / "architecture-benchmark.csv"
    write_benchmark_csv(scorecards, csv_path)
    assert csv_path.exists()

    pixel = scorecards["pure_pixel_cua"]
    hybrid = scorecards["dom_first_hybrid"]
    fast_path = scorecards["hybrid_plus_fast_path"]

    assert pixel.pass_at_1 < hybrid.pass_at_1 == 1.0
    assert fast_path.pass_at_1 == 1.0 and fast_path.pass_pow_k == 1.0
    assert fast_path.cost_per_success_usd < hybrid.cost_per_success_usd < pixel.cost_per_success_usd

    hybrid_vs_pixel_x = round(pixel.cost_per_success_usd / hybrid.cost_per_success_usd, 1)
    fp_vs_pixel_x = round(pixel.cost_per_success_usd / fast_path.cost_per_success_usd, 1)

    print("=== Bitter Lesson 3-Way Benchmark (20 Tasks) ===")
    print(f"{'Architecture':<24} {'pass@1':>8} {'pass^k':>8} {'p50 ms':>9} {'Cost/Success':>14}")
    print("-" * 68)
    for name, card in scorecards.items():
        print(
            f"{name:<24} {card.pass_at_1:>7.1%} {card.pass_pow_k:>7.1%} "
            f"{card.p50_latency_ms:>9.1f} ${card.cost_per_success_usd:>13.5f}"
        )

    print("\n=== Per-Category pass@1 Breakdown ===")
    print(f"{'Category':<18} {'Pure-Pixel':>12} {'DOM-Hybrid':>12} {'Hybrid+FP':>12}")
    print("-" * 58)
    for cat in CATEGORIES:
        print(
            f"{cat:<18} {pixel.per_category[cat]['pass_at_1']:>11.1%} "
            f"{hybrid.per_category[cat]['pass_at_1']:>11.1%} "
            f"{fast_path.per_category[cat]['pass_at_1']:>11.1%}"
        )

    print(
        f"ARCHITECTURE BENCH PASS | vision_top_layer_fix=True | mark_map_keys={list(mark_map.keys())} | "
        f"pixel_pass@1={pixel.pass_at_1:.1%} (${pixel.cost_per_success_usd:.5f}) | "
        f"hybrid_pass@1={hybrid.pass_at_1:.1%} (${hybrid.cost_per_success_usd:.5f}, {hybrid_vs_pixel_x}x cheaper) | "
        f"fast_path_10run=${fast_path.cost_per_success_usd:.5f} ({fp_vs_pixel_x}x cheaper) | "
        f"csv={csv_path.relative_to(ROOT)}"
    )


if __name__ == "__main__":
    main()
