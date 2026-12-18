"""Background GNNExplainer thread of an Edge Client.

The defense thread answers an alert immediately with Attention Rollout (a few ms) and blocks the
attacker. GNNExplainer takes about half a second, so it runs here and never delays the blocking.
"""
from __future__ import annotations

import logging
import threading
from collections import deque
from dataclasses import dataclass
from typing import Any, Callable, Deque, Dict, List, Optional

import httpx
import torch
from torch_geometric.data import Data

from edge_client.model_store import ModelSnapshot
from edge_client.replay_buffer import LocalGraphStore
from shared.anonymizer import SubgraphAnonymizer
from shared.config import BASE_CLASS_NAMES, XAI_QUEUE_MAX
from shared.flow_extractor import LiveFlowGraphExtractor
from shared.schemas import ExplanationEvent
from shared.xai_engine import compute_gnn_explainer, eval_subgraph_metrics

logger = logging.getLogger("tnver5.explain")


@dataclass(frozen=True)
class ExplainJob:
    snapshot: ModelSnapshot  # the model that raised the alert, even if a newer one arrives meanwhile
    graph: Data
    class_id: int
    label: str
    confidence: float
    source_kind: str  # LIVE | MODEL_UPDATE
    alert_uid: str = ""


class ExplainWorker:
    def __init__(
        self,
        client_id: str,
        domain: str,
        server_http_url: str,
        anonymizer: SubgraphAnonymizer,
        flow_extractor: LiveFlowGraphExtractor,
        graph_store: LocalGraphStore,
        replay_fetcher: Optional[Callable[[], Dict[str, Any]]] = None,
        on_result: Optional[Callable[[Dict[str, Any]], None]] = None,
    ) -> None:
        self.client_id = client_id
        self.domain = domain
        self.server_http_url = server_http_url.rstrip("/")
        self.anonymizer = anonymizer
        self.flow_extractor = flow_extractor
        self.graph_store = graph_store
        self.replay_fetcher = replay_fetcher
        self.on_result = on_result

        self._cond = threading.Condition()
        self._alerts: Deque[ExplainJob] = deque()
        self._updated_model: Optional[ModelSnapshot] = None
        self._stopping = False
        self._thread: Optional[threading.Thread] = None
        self._stats = {"explained": 0, "dropped": 0, "failed": 0, "last_latency_ms": 0.0}

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stopping = False
        self._thread = threading.Thread(target=self._run, name=f"explain-{self.client_id}", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        with self._cond:
            self._stopping = True
            self._cond.notify()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3.0)

    def get_stats(self) -> Dict[str, Any]:
        with self._cond:
            return {**self._stats, "waiting": len(self._alerts)}

    def submit_alert(self, job: ExplainJob) -> None:
        """Never blocks. When the queue is full the oldest alert is dropped (and counted)."""
        with self._cond:
            if len(self._alerts) >= XAI_QUEUE_MAX:
                self._alerts.popleft()
                self._stats["dropped"] += 1
            self._alerts.append(job)
            self._cond.notify()

    def submit_model_update(self, snapshot: ModelSnapshot) -> None:
        with self._cond:
            self._updated_model = snapshot
            self._cond.notify()

    def _run(self) -> None:
        torch.set_num_threads(1)  # leave the other cores to the gateway and the defense thread
        pending_updates: Deque[ExplainJob] = deque()
        while True:
            with self._cond:
                while not (self._stopping or self._alerts or self._updated_model or pending_updates):
                    self._cond.wait()
                if self._stopping:
                    return
                job = self._alerts.popleft() if self._alerts else None  # live alerts go first
                snapshot = None
                if job is None and self._updated_model is not None:
                    snapshot, self._updated_model = self._updated_model, None
            try:
                if snapshot is not None:
                    pending_updates = deque(self._known_attack_jobs(snapshot))
                    continue
                self._explain(job or pending_updates.popleft())
            except Exception as exc:
                with self._cond:
                    self._stats["failed"] += 1
                logger.warning("[%s] GNNExplainer job failed: %s", self.client_id, exc)

    def _known_attack_jobs(self, snapshot: ModelSnapshot) -> List[ExplainJob]:
        """One correctly classified local graph per attack class, to show what the new model looks at."""
        names = snapshot.class_names
        has_new_class = len(names) > len(BASE_CLASS_NAMES)
        if has_new_class and self.replay_fetcher and not self.graph_store.class_replay:
            try:
                self.graph_store.set_class_replay(self.replay_fetcher())
            except Exception as exc:
                logger.warning("[%s] No examples of the new class: %s", self.client_id, exc)
        added = self.graph_store.get_class_replay_graphs("val", len(names))
        jobs: Dict[int, ExplainJob] = {}
        with torch.no_grad():
            for g in self.graph_store.test_graphs + added:
                cid = int(g.y.item())
                if cid == 0 or cid in jobs:
                    continue
                probs = torch.softmax(snapshot.model(g.x, g.edge_index, g.edge_attr)[0], dim=-1)
                if int(probs.argmax()) == cid:
                    jobs[cid] = ExplainJob(snapshot, g, cid, names[cid], float(probs[cid]), "MODEL_UPDATE")
        return [jobs[cid] for cid in sorted(jobs)]

    def _explain(self, job: ExplainJob) -> None:
        scores, latency_ms = compute_gnn_explainer(job.snapshot.model, job.graph)
        metrics = eval_subgraph_metrics(job.snapshot.model, job.graph, scores, target_cls=job.class_id)

        def view(local: bool):
            return self.anonymizer.anonymize_subgraph_view(
                job.graph,
                scores,
                metrics,
                method="GNNExplainer",
                latency_ms=latency_ms,
                predicted_class=job.label,
                confidence=job.confidence,
                domain=self.domain,
                include_local_masked_ip=local,
                scaler_mean=self.flow_extractor.scaler_mean,
                scaler_scale=self.flow_extractor.scaler_scale,
            )

        event = ExplanationEvent(
            client_id=self.client_id,
            domain=self.domain,
            source_kind=job.source_kind,
            predicted_class=job.label,
            model_version=job.snapshot.version,
            alert_uid=job.alert_uid,
            subgraph=view(local=False),
        )
        with httpx.Client(timeout=4.0, trust_env=False) as client:
            client.post(
                f"{self.server_http_url}/api/clients/explanation", json=event.model_dump()
            ).raise_for_status()
        with self._cond:
            self._stats["explained"] += 1
            self._stats["last_latency_ms"] = round(latency_ms, 1)
        if self.on_result:
            self.on_result(
                {
                    "source_kind": job.source_kind,
                    "predicted_class": job.label,
                    "subgraph": view(local=True).model_dump(),
                }
            )
