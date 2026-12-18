"""Regression tests for bugs that used to break the demo (recover, fl-round, reset, blocking, retraining)."""
from __future__ import annotations

import asyncio
import json
import random
import shutil
from pathlib import Path
from typing import List

import pytest
import torch

from data_pipeline.csv_to_graphs import load_dataset_manifest
from edge_client.explain_worker import ExplainJob
from edge_client.main import EdgeClientRuntime
from server.client_registry import ClientRegistry
from server.database import DatabaseManager
from shared.config import BASE_CLASS_NAMES, BASE_MODEL_PATH, STAGED_GRAPHS_DIR, XAI_QUEUE_MAX
from shared.flow_extractor import FlowRecord
from shared.schemas import ClientHeartbeatPayload, ClientStatus, GatewayTelemetry, OODContext
from shared.xai_engine import (
    compute_attention_rollout,
    compute_gnn_explainer,
    eval_subgraph_metrics,
    extract_top_source_ips,
)


def _benign(subnet: str, count: int, seed: int = 0) -> List[FlowRecord]:
    rng = random.Random(seed)
    return [
        FlowRecord(
            saddr=f"{subnet}.{rng.randint(10, 16)}",
            daddr=f"{subnet}.1",
            proto="udp" if rng.random() < 0.45 else "tcp",
            stddev=rng.uniform(0.005, 0.06),
            n_in_conn_src=rng.randint(8, 26),
            min_dur=rng.uniform(0.005, 0.15),
            mean_dur=rng.uniform(0.01, 0.35),
            n_in_conn_dst=rng.randint(4, 14),
            drate=rng.uniform(0.5, 8.0),
            srate=rng.uniform(0.5, 12.0),
            max_dur=rng.uniform(0.02, 0.45),
        )
        for _ in range(count)
    ]


def _slowloris(src: str, subnet: str, hold: float, count: int) -> List[FlowRecord]:
    """Same values as IoTGateway._emit_slowloris_flow for 24 sockets held `hold` seconds."""
    dur = max(5.5, min(24.0, hold * 4.0))
    return [
        FlowRecord(
            saddr=src, daddr=f"{subnet}.1", stddev=5.6, n_in_conn_src=72.0, min_dur=max(2.5, dur * 0.45),
            state_number=8.0, mean_dur=dur, n_in_conn_dst=72.0, drate=0.0, srate=0.22,
            max_dur=dur * 1.45, is_anomalous_hint=True,
        )
        for _ in range(count)
    ]


def _recon(src: str, subnet: str, count: int) -> List[FlowRecord]:
    return [
        FlowRecord(
            saddr=src, daddr=f"{subnet}.1", stddev=0.002, n_in_conn_src=76.0, min_dur=0.005,
            state_number=1.5, mean_dur=0.012, n_in_conn_dst=86.0, drate=12.0, srate=82.0,
            max_dur=0.02, is_anomalous_hint=True,
        )
        for _ in range(count)
    ]


def _legit_http(src: str, subnet: str, count: int) -> List[FlowRecord]:
    """Same values the gateway emits for a normal GET /iot/status."""
    return [
        FlowRecord(
            saddr=src, daddr=f"{subnet}.1", stddev=0.02, n_in_conn_src=4.0, min_dur=0.008,
            mean_dur=0.01, n_in_conn_dst=6.0, drate=4.5, srate=5.0, max_dur=0.012,
        )
        for _ in range(count)
    ]


@pytest.fixture()
def runtime(tmp_path: Path) -> EdgeClientRuntime:
    """client1 with its graphs already provisioned (no network started)."""
    info = load_dataset_manifest(STAGED_GRAPHS_DIR)["clients"]["client1"]
    root = tmp_path / "edge" / "client1"
    root.mkdir(parents=True)
    shutil.copy(info["graph_file"], root / "local_graphs.pt")
    (root / "scaler_meta.json").write_text(
        json.dumps({"scaler_mean": info["scaler_mean"], "scaler_scale": info["scaler_scale"]})
    )
    return EdgeClientRuntime("client1", storage_root=tmp_path / "edge", gateway_port=0, enable_flower=False)


def test_unknown_attack_still_detected_after_recover_to_base_model(runtime, monkeypatch):
    async def _download(*_a, **_k):
        class R:
            content = BASE_MODEL_PATH.read_bytes()

            def raise_for_status(self):
                pass

        return R()

    monkeypatch.setattr("httpx.AsyncClient.get", _download)
    asyncio.run(runtime.recover_client(target_version=1))

    snap = runtime.model_store.get_snapshot()
    g = runtime.flow_extractor.build_graph(
        _benign("10.0.1", 16) + _slowloris("172.16.5.13", "10.0.1", 2.0, 24)
    )
    assert snap.ood_engine.is_calibrated()
    assert snap.ood_engine.score_graph(snap.model, g)[3].is_ood is True


def test_blocking_uses_device_list_and_threshold(runtime):
    model = runtime.model_store.get_snapshot().model

    def blocked(flows):
        g = runtime.flow_extractor.build_graph(flows)
        scores, _ = compute_attention_rollout(model, g)
        return extract_top_source_ips(g, scores, top_k=2, trusted_ips=runtime.trusted_ips)

    attacker_inside = "10.0.1.99"  # inside the subnet but NOT a registered device
    user = "192.168.1.50"
    flows = _benign("10.0.1", 16) + _legit_http(user, "10.0.1", 8)
    assert blocked(flows + _recon(attacker_inside, "10.0.1", 14)) == [attacker_inside]
    assert blocked(flows + _recon("172.16.5.13", "10.0.1", 14)) == ["172.16.5.13"]
    assert blocked(flows) == []


def _heartbeat(status: ClientStatus, seq: int) -> ClientHeartbeatPayload:
    return ClientHeartbeatPayload(
        client_id="client1", status=status, status_seq=seq, model_version=1,
        class_names=list(BASE_CLASS_NAMES), local_graph_count=0, telemetry=GatewayTelemetry(),
    )


def test_stale_heartbeat_cannot_relock_client_after_reset(tmp_path: Path):
    reg = ClientRegistry(DatabaseManager(f"sqlite:///{(tmp_path / 'a.db').as_posix()}"))
    reg.update_heartbeat(_heartbeat(ClientStatus.AFFECTED_ISOLATED, 1))
    assert reg.get_isolated_client_ids() == ["client1"]

    reg.expect_status_seq("client1", 2)  # the client answered the reset command
    reg.db.clear_runtime_tables()
    reg.reset_all()
    reg.update_heartbeat(_heartbeat(ClientStatus.AFFECTED_ISOLATED, 1))  # built before the reset
    assert reg.get_isolated_client_ids() == []

    reg.update_heartbeat(_heartbeat(ClientStatus.AFFECTED_ISOLATED, 3))  # a real new incident
    assert reg.get_isolated_client_ids() == ["client1"]


def test_manifest_has_no_machine_specific_paths():
    raw = json.loads((STAGED_GRAPHS_DIR / "dataset_manifest.json").read_text(encoding="utf-8"))
    stored = [c["graph_file"] for c in raw["clients"].values()] + [raw["server_base_replay"]["path"]]
    assert all(not Path(p).is_absolute() and ":" not in p for p in stored)
    resolved = load_dataset_manifest(STAGED_GRAPHS_DIR)
    assert all(Path(c["graph_file"]).exists() for c in resolved["clients"].values())


def test_incident_report_contains_different_windows(runtime, monkeypatch):
    """Windows must cover several stages of the attack, not noisy copies of the first one."""
    sent = []

    class _Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"incident_id": "INC-001"}

    monkeypatch.setattr("httpx.Client.post", lambda self, url, json=None: sent.append((url, json)) or _Resp())
    worker, mon = runtime.defense_worker, runtime.health_monitor
    under_attack = GatewayTelemetry(conn_pool_pct=100.0, conn_pool_high_secs=4.0)
    monkeypatch.setattr(runtime.gateway, "get_telemetry", lambda *a, **k: under_attack)

    holds = iter([float(h) for h in range(1, 9)])

    def _next_window():
        h = next(holds, None)
        if h is None:
            return None
        return runtime.flow_extractor.build_graph(
            _benign("10.0.1", 16, seed=int(h)) + _slowloris("172.16.5.13", "10.0.1", h, 24)
        )

    monkeypatch.setattr(runtime.flow_extractor, "pop_graph", _next_window)
    worker.start()
    for _ in range(100):
        if any("incidents/report" in u for u, _ in sent):
            break
        asyncio.run(asyncio.sleep(0.1))
    worker.stop()

    reports = [p for u, p in sent if "incidents/report" in u]
    assert len(reports) == 1 and mon.is_isolated()
    graphs = reports[0]["anonymized_graphs"]
    assert 5 <= len(graphs) <= 8  # 8 windows, or as many as arrived before the deadline
    # mean_dur (column 5) grows with the holding time, so different windows have different maxima
    peaks = sorted(max(row[5] for row in g["edge_attr"]) for g in graphs)
    assert peaks[-1] - peaks[0] > 3.0


def test_added_class_is_part_of_local_training_and_prototypes(runtime):
    sub = runtime.flow_extractor.build_graph(_slowloris("172.16.5.13", "10.0.1", 2.0, 12))
    subs = [
        runtime.anonymizer.serialize_pruned_graph(sub, original_edge_count=35).model_dump()
        for _ in range(4)
    ]
    runtime.graph_store.set_class_replay(
        {"sha256": "x", "classes": {"4": {"class_name": "Slowloris", "subgraphs": subs}}}
    )
    labels = torch.cat([b.y for b in runtime.graph_store.get_train_loader(num_classes=5)])
    assert int((labels == 4).sum()) == 44
    assert int((torch.cat([b.y for b in runtime.graph_store.get_train_loader()]) == 4).sum()) == 0

    model = runtime.model_store.get_snapshot().model
    bank = runtime.graph_store.compute_local_prototypes(model, BASE_CLASS_NAMES + ["Slowloris"], version=3)
    assert {p.class_id for p in bank.prototypes} == {0, 1, 2, 3, 4} and bank.version == 3


def test_old_database_gets_new_columns(tmp_path: Path):
    from sqlalchemy import create_engine, inspect, text

    url = f"sqlite:///{(tmp_path / 'old.db').as_posix()}"
    DatabaseManager(url).close()
    eng = create_engine(url)
    with eng.begin() as c:
        c.execute(text("ALTER TABLE fl_rounds DROP COLUMN per_class_recall"))
    eng.dispose()
    db = DatabaseManager(url)
    assert "per_class_recall" in {c["name"] for c in inspect(db.engine).get_columns("fl_rounds")}
    db.close()


def test_gnn_explainer_beats_random_and_does_not_change_the_model(runtime):
    model = runtime.model_store.get_snapshot().model
    weights = {k: v.clone() for k, v in model.state_dict().items()}
    samples = runtime.graph_store.sample_known_attack_test_graphs(model, max_samples=18)
    rng = torch.Generator().manual_seed(0)
    gnn, rnd = [], []
    for cid, _name, g in samples:
        scores, _ = compute_gnn_explainer(model, g)
        candidates = [(gnn, scores)] + [(rnd, torch.rand(g.num_edges, generator=rng)) for _ in range(5)]
        for out, sc in candidates:
            m = eval_subgraph_metrics(model, g, sc, target_cls=cid, keep_ratio=0.3)
            assert m["important_edge_count"] == round(0.3 * g.num_edges)  # fair: same size for everyone
            out.append([m["fidelity_plus"], m["fidelity_minus"]])
    gnn_plus, gnn_minus = torch.tensor(gnn).mean(0).tolist()
    rnd_plus, rnd_minus = torch.tensor(rnd).mean(0).tolist()
    assert gnn_plus > rnd_plus + 0.1  # removing the important edges hurts more
    assert gnn_minus < rnd_minus - 0.05  # keeping only the important edges hurts less

    again, _ = compute_gnn_explainer(model, samples[0][2])
    assert torch.equal(again, compute_gnn_explainer(model, samples[0][2])[0])
    assert all(torch.equal(v, weights[k]) for k, v in model.state_dict().items())
    assert not any(getattr(layer, "explain", False) for layer in model.modules())


def test_each_alert_and_each_model_update_gets_a_gnn_explanation(runtime, monkeypatch):
    sent = []

    class _Resp:
        def raise_for_status(self):
            pass

    monkeypatch.setattr("httpx.Client.post", lambda self, url, json=None: sent.append((url, json)) or _Resp())

    def explanations():
        return [p for u, p in sent if u.endswith("/api/clients/explanation")]

    def wait_for(count):
        for _ in range(200):
            if len(explanations()) >= count:
                return
            asyncio.run(asyncio.sleep(0.05))

    g = runtime.flow_extractor.build_graph(_benign("10.0.1", 16) + _recon("172.16.5.13", "10.0.1", 14))
    runtime.defense_worker._process_graph(g)
    alerts = [p for u, p in sent if u.endswith("/api/clients/alert")]
    assert len(alerts) == 1 and not explanations()  # the alert did not wait for GNNExplainer

    runtime.explain_worker.start()
    wait_for(1)
    (live,) = explanations()
    assert live["alert_uid"] == alerts[0]["alert_uid"] and live["source_kind"] == "LIVE"
    assert live["subgraph"]["method"] == "GNNExplainer"
    assert "172.16.5.13" not in json.dumps(live) and "10.0.1." not in json.dumps(live)

    runtime.explain_worker.submit_model_update(runtime.model_store.get_snapshot())
    wait_for(4)
    runtime.explain_worker.stop()
    updates = explanations()[1:]
    assert [u["predicted_class"] for u in updates] == BASE_CLASS_NAMES[1:]
    assert {u["source_kind"] for u in updates} == {"MODEL_UPDATE"}
    assert runtime.defense_worker.get_latest_subgraph()["subgraph"]["method"] == "GNNExplainer"


def test_explanation_queue_is_bounded_and_drops_the_oldest(runtime):
    worker = runtime.explain_worker  # not started, so nothing is consumed
    for i in range(XAI_QUEUE_MAX + 3):
        worker.submit_alert(ExplainJob(None, None, 1, "DDoS", 1.0, "LIVE", str(i)))
    assert worker.get_stats()["dropped"] == 3 and worker.get_stats()["waiting"] == XAI_QUEUE_MAX
    assert worker._alerts[0].alert_uid == "3"


def test_one_borderline_window_of_a_learned_class_does_not_isolate(runtime):
    """Vaccinated clients used to isolate themselves on the first or last window of a known attack."""
    mon = runtime.health_monitor
    outage = GatewayTelemetry(conn_pool_pct=100.0, conn_pool_high_secs=4.0)
    ctx = OODContext(is_ood=True)

    mon.record_unknown_ood(ctx, needs_confirmation=True)
    assert mon.evaluate_dual_condition(outage)[0] is False
    mon.record_known_attack()  # recognized in the next window: the doubt is gone
    mon.record_unknown_ood(ctx, needs_confirmation=True)
    assert mon.evaluate_dual_condition(outage)[0] is False
    mon.record_unknown_ood(ctx, needs_confirmation=True)  # second one in a row: really unknown
    assert mon.evaluate_dual_condition(outage)[0] is True

    mon.set_status(ClientStatus.HEALTHY)
    mon.record_unknown_ood(ctx)  # clearly unknown: isolated at once, as before
    assert mon.evaluate_dual_condition(outage)[0] is True
