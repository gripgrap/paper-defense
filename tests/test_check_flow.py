"""확인용 대본이 기대한 갈림길을 모두 지나는지 봅니다. API 키가 필요 없습니다."""
from test_graph import Fake

from defense import check_flow, graph


def test_script_follows_the_three_flows(monkeypatch):
    fake = Fake(monkeypatch, ["어긋남", "일치", "어긋남", "어긋남", "어긋남", ("어긋남", 2)])
    turns = check_flow.run(fake.graph, graph.run_config("flow"))
    assert [[t["verdict"] for t in item][:len(s["expected"])] for item, s in zip(turns, check_flow.STEPS)] == \
        [s["expected"] for s in check_flow.STEPS]
