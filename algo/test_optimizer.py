"""Tests algo — exécuter : python test_optimizer.py"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from optimizer import (  # noqa: E402
    Bin, build_mission, build_naive_route, build_optimized_route,
    compute_priority, load_bins, load_graph, new_mission_id,
    prioritize, run,
)


def test_prioritize():
    bins = [Bin("BAC_01", 95, 12), Bin("BAC_02", 45, 6), Bin("BAC_03", 88, 10), Bin("BAC_05", 92, 14)]
    r = prioritize(bins)
    assert r[0].bin_id == "BAC_01"
    assert r[-1].bin_id == "BAC_02"
    print("  ✓ prioritize")


def test_dynamic_weights():
    bins = [Bin("A", 95, 1), Bin("B", 60, 30)]
    assert prioritize(bins, fill_weight=1, staleness_weight=0)[0].bin_id == "A"
    assert prioritize(bins, fill_weight=0, staleness_weight=1)[0].bin_id == "B"
    print("  ✓ pondérations dynamiques")


def test_load_data():
    bins = load_bins()
    assert len(bins) >= 5
    graph, depot = load_graph()
    assert depot and graph.number_of_nodes() > 5
    for b in bins:
        assert graph.has_node(b.bin_id), f"{b.bin_id} absent du graphe"
    print(f"  ✓ load data ({len(bins)} bacs, {graph.number_of_nodes()} nœuds)")


def test_routes_gain_positive():
    bins = prioritize(load_bins())
    graph, depot = load_graph()
    _, opt_d = build_optimized_route(graph, depot, bins)
    _, naive_d = build_naive_route(graph, depot, bins)
    assert opt_d > 0 and naive_d > 0
    assert opt_d <= naive_d + 1e-9, f"optimisée={opt_d} > naïve={naive_d}"
    gain = (naive_d - opt_d) / naive_d * 100
    print(f"  ✓ routes : opt={opt_d:.2f}km naive={naive_d:.2f}km gain={gain:.1f}%")


def test_priority_levels():
    assert compute_priority([Bin("B", 95, 0)]) == "HIGH"
    assert compute_priority([Bin("B", 70, 0)]) == "MEDIUM"
    assert compute_priority([Bin("B", 30, 0)]) == "LOW"
    assert compute_priority([]) == "LOW"
    print("  ✓ compute_priority")


def test_mission_contract():
    bins = prioritize(load_bins())
    graph, depot = load_graph()
    opt_route, opt_d = build_optimized_route(graph, depot, bins)
    _, naive_d = build_naive_route(graph, depot, bins)
    m = build_mission("M_TEST", "ROBOT_01", bins, opt_route, opt_d, naive_d)
    assert m["type"] == "mission_created" and m["source"] == "colab"
    p = m["payload"]
    for k in ("mission_id", "robot_id", "priority", "stops",
              "route_distance_km", "naive_distance_km", "gain_percent", "status"):
        assert k in p, f"missing {k}"
    assert p["status"] == "PENDING" and p["gain_percent"] >= 0
    assert len(p["stops"]) == len(p["stops_detail"])
    print(f"  ✓ contrat mission : {p['priority']}, gain={p['gain_percent']}%")


def test_auto_mission_id_and_source():
    m = run(source="backend")
    assert m["source"] == "backend"
    assert m["payload"]["mission_id"].startswith("MISSION_")
    assert new_mission_id() != ""
    print(f"  ✓ identifiant auto : {m['payload']['mission_id']}")


def test_notebook_is_valid():
    nb_path = Path(__file__).with_name("tana_colab_notebook.ipynb")
    with open(nb_path, encoding="utf-8") as f:
        nb = json.load(f)
    assert nb.get("nbformat") == 4 and nb.get("cells"), "notebook vide ou invalide"
    code_cells = 0
    for cell in nb["cells"]:
        source = cell.get("source", [])
        text = "".join(source) if isinstance(source, list) else str(source)
        assert text.strip(), "cellule vide dans le notebook"
        if cell.get("cell_type") == "code":
            code_cells += 1
            lines = [ln for ln in text.splitlines() if not ln.lstrip().startswith("!")]
            compile("\n".join(lines), "<notebook>", "exec")
    assert code_cells >= 3, "pas assez de cellules code dans le notebook"
    print(f"  ✓ notebook valide ({len(nb['cells'])} cellules, {code_cells} code)")


if __name__ == "__main__":
    print("Running optimizer tests…")
    test_prioritize()
    test_dynamic_weights()
    test_load_data()
    test_routes_gain_positive()
    test_priority_levels()
    test_mission_contract()
    test_auto_mission_id_and_source()
    test_notebook_is_valid()
    print("ALL TESTS PASSED ✓")
