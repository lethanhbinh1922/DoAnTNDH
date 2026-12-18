"""Thread 1: Real-Time Defense Worker (BotnetGAT Inference + Dual-Space OOD + Hybrid XAI
+ Surgical Active Mitigation + Subgraph-Only Privacy Incident Reporter)."""
from __future__ import annotations

import logging
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass
from typing import Any, Callable, Collection, Deque, Dict, List, Optional, Tuple

import httpx
import torch
from torch_geometric.data import Data

from edge_client.explain_worker import ExplainJob, ExplainWorker
from edge_client.health_monitor import EdgeHealthMonitor
from edge_client.iot_gateway import IoTGateway
from edge_client.model_store import ThreadSafeModelStore
from shared.anonymizer import SubgraphAnonymizer
from shared.config import (
    BASE_CLASS_NAMES,
    INCIDENT_COLLECT_SECS,
    INCIDENT_TARGET_WINDOWS,
    INCIDENT_WINDOW_MAX_AGE_SECS,
)
from shared.flow_extractor import LiveFlowGraphExtractor
from shared.schemas import (
    AlertTelemetryEvent,
    AnonymizedSubgraph,
    GatewayTelemetry,
    IncidentReportPayload,
    OODContext,
    SerializedGraph,
    TriggerType,
    utc_now_iso,
)
from shared.xai_engine import (
    compute_attention_rollout,
    compute_hybrid_xai,
    eval_subgraph_metrics,
    extract_important_subgraph,
    extract_top_source_ips,
)

logger = logging.getLogger("tnver5.defense")


EXPLANATION_VISIBLE_SECS = 30.0  # how long the Edge page keeps the last GNNExplainer view of an attack


@dataclass(frozen=True)
class _PendingIncident:
    trigger_type: TriggerType
    telemetry: GatewayTelemetry
    ood_ctx: OODContext
    status_seq: int
    deadline: float


class DefenseWorker:
    """Runs continuously on Edge Thread 1 without blocking Flower FL or Gateway I/O."""

    def __init__(
        self,
        client_id: str,
        domain: str,
        server_http_url: str,
        gateway: IoTGateway,
        model_store: ThreadSafeModelStore,
        health_monitor: EdgeHealthMonitor,
        flow_extractor: LiveFlowGraphExtractor,
        anonymizer: SubgraphAnonymizer,
        on_local_event: Optional[Callable[[Dict[str, Any]], None]] = None,
        trusted_ips: Collection[str] = (),
        explain_worker: Optional[ExplainWorker] = None,
    ) -> None:
        self.client_id = client_id
        self.domain = domain
        self.server_http_url = server_http_url.rstrip("/")
        self.gateway = gateway
        self.model_store = model_store
        self.health_monitor = health_monitor
        self.flow_extractor = flow_extractor
        self.anonymizer = anonymizer
        self.on_local_event = on_local_event
        self.trusted_ips = frozenset(trusted_ips)
        self.explain_worker = explain_worker

        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

        # Recent Unknown_OOD windows (time, graph, edge scores, pruned anonymized subgraph)
        self._ood_graph_buffer: Deque[Tuple[float, Data, torch.Tensor, SerializedGraph]] = deque(maxlen=10)
        self._pending_incident: Optional[_PendingIncident] = None
        self._recent_detections: Deque[Dict[str, Any]] = deque(maxlen=80)
        self._latest_xai_subgraph: Optional[Dict[str, Any]] = None
        self._latest_explanation: Optional[Dict[str, Any]] = None
        self._last_alert_push_ts: float = 0.0

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run_loop, name=f"defense-{self.client_id}", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3.0)

    def clear_ood_buffer(self) -> None:
        self._ood_graph_buffer.clear()

    def get_recent_detections(self) -> List[Dict[str, Any]]:
        return list(self._recent_detections)

    def get_latest_subgraph(self) -> Optional[Dict[str, Any]]:
        """Newest alert, shown with the GNNExplainer view of the same attack when there is a recent one."""
        latest, explained = self._latest_xai_subgraph, self._latest_explanation
        if (
            latest is not None
            and explained is not None
            and latest["predicted_class"] == explained["predicted_class"]
            and time.time() - explained["received_ts"] < EXPLANATION_VISIBLE_SECS
        ):
            return {**latest, "subgraph": explained["subgraph"]}
        return latest

    def attach_explanation(self, explanation: Dict[str, Any]) -> None:
        self._latest_explanation = {**explanation, "received_ts": time.time()}

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                graph = self.flow_extractor.pop_graph()
                if graph is not None and graph.num_edges > 0:
                    self._process_graph(graph)

                # Always evaluate Dual-Condition Trigger on live Gateway telemetry
                telemetry = self.gateway.get_telemetry()
                triggered, trigger_type, ood_ctx = self.health_monitor.evaluate_dual_condition(
                    telemetry
                )
                if triggered and trigger_type is not None and ood_ctx is not None:
                    self._pending_incident = _PendingIncident(
                        trigger_type,
                        telemetry,
                        ood_ctx,
                        status_seq=self.health_monitor.status_with_seq()[1],
                        deadline=time.time() + INCIDENT_COLLECT_SECS,
                    )
                self._dispatch_pending_incident()
            except Exception as exc:
                logger.warning("[%s] Defense loop warning: %s", self.client_id, exc)

            self._stop_event.wait(0.25)

    def _recent_ood_windows(self) -> List[Tuple[float, Data, torch.Tensor, SerializedGraph]]:
        oldest = time.time() - INCIDENT_WINDOW_MAX_AGE_SECS
        return [item for item in list(self._ood_graph_buffer) if item[0] >= oldest]

    def _dispatch_pending_incident(self) -> None:
        """Send the report once enough different attack windows were seen (or time ran out)."""
        pending = self._pending_incident
        if pending is None:
            return
        if self.health_monitor.status_with_seq()[1] != pending.status_seq:
            self._pending_incident = None  # recover/reset happened meanwhile: the incident is over
            return
        if (
            len(self._recent_ood_windows()) < INCIDENT_TARGET_WINDOWS
            and time.time() < pending.deadline
        ):
            return
        self._pending_incident = None
        self._dispatch_incident_report(pending)

    def _process_graph(self, graph: Data) -> None:
        snap = self.model_store.get_snapshot()
        pred_id, pred_name, confidence, ood_ctx = snap.ood_engine.score_graph(
            snap.model, graph, device=self.model_store.device
        )

        alert_uid = uuid.uuid4().hex

        # Case 1: Unknown Out-of-Distribution traffic -> DO NOT auto-mitigate!
        # Record OOD + prune Subgraph-Only Privacy sample for potential Incident Report
        if ood_ctx.is_ood:
            self.health_monitor.record_unknown_ood(
                ood_ctx,
                needs_confirmation=pred_id >= len(BASE_CLASS_NAMES)
                and confidence >= 0.55
                and ood_ctx.cosine_distance <= ood_ctx.cosine_threshold,
            )
            edge_scores, lat_ms = compute_attention_rollout(
                snap.model, graph, device=self.model_store.device
            )
            pruned_sub, _ = extract_important_subgraph(graph, edge_scores, threshold=0.42)
            ser_graph = self.anonymizer.serialize_pruned_graph(
                pruned_sub, original_edge_count=graph.num_edges, add_dp_noise=True
            )
            self._ood_graph_buffer.append((time.time(), graph, edge_scores, ser_graph))

            metrics = eval_subgraph_metrics(
                snap.model, graph, edge_scores, target_cls=pred_id, device=self.model_store.device
            )
            # Cloud-safe subgraph (0 raw/masked IP strings) vs Edge local view (masked IP + gateway title)
            anon_sub_cloud = self.anonymizer.anonymize_subgraph_view(
                graph,
                edge_scores,
                metrics,
                method="Attention_Rollout",
                latency_ms=lat_ms,
                predicted_class="Unknown_OOD",
                confidence=confidence,
                domain=self.domain,
                include_local_masked_ip=False,
                scaler_mean=self.flow_extractor.scaler_mean,
                scaler_scale=self.flow_extractor.scaler_scale,
            )
            anon_sub_local = self.anonymizer.anonymize_subgraph_view(
                graph,
                edge_scores,
                metrics,
                method="Attention_Rollout",
                latency_ms=lat_ms,
                predicted_class="Unknown_OOD",
                confidence=confidence,
                domain=self.domain,
                include_local_masked_ip=True,
                scaler_mean=self.flow_extractor.scaler_mean,
                scaler_scale=self.flow_extractor.scaler_scale,
            )
            self.gateway.record_attack_event("Unknown_OOD", "")
            self._latest_xai_subgraph = {
                "predicted_class": "Unknown_OOD",
                "nearest_class": ood_ctx.nearest_class_name,
                "confidence": confidence,
                "is_ood": True,
                "subgraph": anon_sub_local.model_dump(),
                "timestamp": utc_now_iso(),
            }
            det = {
                "timestamp": utc_now_iso(),
                "predicted_class": "Unknown_OOD",
                "nearest_class": ood_ctx.nearest_class_name,
                "confidence": round(confidence, 4),
                "is_ood": True,
                "mitigated": False,
                "behavior_dist": ood_ctx.behavior_distance,
                "cosine_dist": ood_ctx.cosine_distance,
                "reason": ood_ctx.ood_reason,
                "model_version": snap.version,
            }
            self._recent_detections.appendleft(det)
            self._emit_local({"type": "detection", "data": det, "subgraph": self._latest_xai_subgraph})
            sent = self._maybe_post_alert(
                event_type="UNKNOWN_OOD",
                predicted_class="Unknown_OOD",
                alert_uid=alert_uid,
                is_ood=True,
                mitigated=False,
                confidence=confidence,
                subgraph=anon_sub_cloud,
                details={"ood_reason": ood_ctx.ood_reason, "behavior_dist": ood_ctx.behavior_distance},
            )
            if sent and self.explain_worker is not None:
                self.explain_worker.submit_alert(
                    ExplainJob(snap, graph, pred_id, "Unknown_OOD", confidence, "LIVE", alert_uid)
                )
            return

        # Case 2: In-Distribution Known Attack (pred != Normal) -> Activate Surgical Active Mitigation!
        if pred_name != "Normal":
            self.health_monitor.record_known_attack()
            edge_scores, lat_ms = compute_attention_rollout(
                snap.model, graph, device=self.model_store.device
            )
            attacker_ips = extract_top_source_ips(
                graph, edge_scores, top_k=2, trusted_ips=self.trusted_ips
            )
            mitigated = False
            explicit_fam = snap.mitigation_families.get(pred_name)
            for raw_ip in attacker_ips:
                self.gateway.add_mitigation(
                    raw_ip=raw_ip,
                    attack_class=pred_name,
                    confidence=confidence,
                    mitigation_family=explicit_fam,
                )
                mitigated = True
            self.gateway.record_attack_event(pred_name, attacker_ips[0] if attacker_ips else "")

            metrics = eval_subgraph_metrics(
                snap.model, graph, edge_scores, target_cls=pred_id, device=self.model_store.device
            )
            anon_sub_cloud = self.anonymizer.anonymize_subgraph_view(
                graph,
                edge_scores,
                metrics,
                method="Attention_Rollout",
                latency_ms=lat_ms,
                predicted_class=pred_name,
                confidence=confidence,
                domain=self.domain,
                include_local_masked_ip=False,
                scaler_mean=self.flow_extractor.scaler_mean,
                scaler_scale=self.flow_extractor.scaler_scale,
            )
            anon_sub_local = self.anonymizer.anonymize_subgraph_view(
                graph,
                edge_scores,
                metrics,
                method="Attention_Rollout",
                latency_ms=lat_ms,
                predicted_class=pred_name,
                confidence=confidence,
                domain=self.domain,
                include_local_masked_ip=True,
                scaler_mean=self.flow_extractor.scaler_mean,
                scaler_scale=self.flow_extractor.scaler_scale,
            )
            self._latest_xai_subgraph = {
                "predicted_class": pred_name,
                "confidence": confidence,
                "is_ood": False,
                "mitigated": mitigated,
                "subgraph": anon_sub_local.model_dump(),
                "timestamp": utc_now_iso(),
            }
            det = {
                "timestamp": utc_now_iso(),
                "predicted_class": pred_name,
                "confidence": round(confidence, 4),
                "is_ood": False,
                "mitigated": mitigated,
                "mitigated_sources": len(attacker_ips),
                "behavior_dist": ood_ctx.behavior_distance,
                "cosine_dist": ood_ctx.cosine_distance,
                "model_version": snap.version,
            }
            self._recent_detections.appendleft(det)
            self._emit_local({"type": "detection", "data": det, "subgraph": self._latest_xai_subgraph})
            sent = self._maybe_post_alert(
                event_type="MITIGATED" if mitigated else "KNOWN_ATTACK",
                predicted_class=pred_name,
                alert_uid=alert_uid,
                is_ood=False,
                mitigated=mitigated,
                confidence=confidence,
                subgraph=anon_sub_cloud,
                details={
                    "mitigated_sources": len(attacker_ips),
                    "model_version": snap.version,
                    "mode": self.gateway.mitigation_mode,
                },
            )
            if sent and self.explain_worker is not None:
                self.explain_worker.submit_alert(
                    ExplainJob(snap, graph, pred_id, pred_name, confidence, "LIVE", alert_uid)
                )
            return

        # Case 3: Benign Normal traffic
        det = {
            "timestamp": utc_now_iso(),
            "predicted_class": "Normal",
            "confidence": round(confidence, 4),
            "is_ood": False,
            "mitigated": False,
            "behavior_dist": ood_ctx.behavior_distance,
            "cosine_dist": ood_ctx.cosine_distance,
            "model_version": snap.version,
        }
        self._recent_detections.appendleft(det)
        self._emit_local({"type": "detection", "data": det})

    def _dispatch_incident_report(self, pending: _PendingIncident) -> None:
        """Build Subgraph-Only Privacy IncidentReport (up to 10 different pruned windows, 0 raw IPs)."""
        trigger_type, telemetry, ood_ctx = pending.trigger_type, pending.telemetry, pending.ood_ctx
        snap = self.model_store.get_snapshot()

        windows = self._recent_ood_windows()
        if not windows:
            logger.error("[%s] Incident without any recent OOD window: nothing to report", self.client_id)
            return

        # Run deep Hybrid XAI (GNNExplainer + Attention Rollout) on the most recent attack window
        rep_graph = windows[-1][1]
        hybrid_scores, lat_ms = compute_hybrid_xai(
            snap.model, rep_graph, device=self.model_store.device
        )
        metrics = eval_subgraph_metrics(
            snap.model,
            rep_graph,
            hybrid_scores,
            target_cls=ood_ctx.nearest_class_id,
            device=self.model_store.device,
        )
        anon_sub = self.anonymizer.anonymize_subgraph_view(
            rep_graph,
            hybrid_scores,
            metrics,
            method="Hybrid_GNNExplainer_Rollout",
            latency_ms=lat_ms,
            predicted_class=f"Sự cố {trigger_type.value}",
            confidence=ood_ctx.confidence,
            domain=self.domain,
            include_local_masked_ip=False,
            scaler_mean=self.flow_extractor.scaler_mean,
            scaler_scale=self.flow_extractor.scaler_scale,
        )
        anon_sub_local = self.anonymizer.anonymize_subgraph_view(
            rep_graph,
            hybrid_scores,
            metrics,
            method="Hybrid_GNNExplainer_Rollout",
            latency_ms=lat_ms,
            predicted_class=f"Sự cố {trigger_type.value}",
            confidence=ood_ctx.confidence,
            domain=self.domain,
            include_local_masked_ip=True,
            scaler_mean=self.flow_extractor.scaler_mean,
            scaler_scale=self.flow_extractor.scaler_scale,
        )

        # One entry per DIFFERENT window. Never pad with noisy copies of the same window: the model
        # would then only learn the attack at the moment it was first seen.
        serialized_list: List[SerializedGraph] = [item[3] for item in windows]

        privacy_audit = self.anonymizer.build_privacy_audit(
            serialized_list, transfer_type="SUBGRAPH_ONLY_INCIDENT"
        )

        payload = IncidentReportPayload(
            client_id=self.client_id,
            domain=self.domain,
            trigger_type=trigger_type,
            model_version=snap.version,
            impact_telemetry=telemetry,
            ood_context=ood_ctx,
            anonymized_xai_subgraph=anon_sub,
            anonymized_graphs=serialized_list,
            privacy_audit=privacy_audit,
        )

        self._latest_xai_subgraph = {
            "predicted_class": f"INCIDENT:{trigger_type.value}",
            "confidence": ood_ctx.confidence,
            "is_ood": True,
            "subgraph": anon_sub_local.model_dump(),
            "privacy_audit": privacy_audit.model_dump(),
            "timestamp": utc_now_iso(),
        }
        self._emit_local(
            {
                "type": "incident_dispatched",
                "trigger_type": trigger_type.value,
                "status": "AFFECTED_ISOLATED",
                "privacy_audit": privacy_audit.model_dump(),
                "subgraph": self._latest_xai_subgraph,
            }
        )

        if self.health_monitor.status_with_seq()[1] != pending.status_seq:
            logger.info("[%s] Incident dropped: client was recovered/reset meanwhile", self.client_id)
            return
        try:
            with httpx.Client(timeout=10.0, trust_env=False) as client:
                resp = client.post(
                    f"{self.server_http_url}/api/incidents/report",
                    json=payload.model_dump(),
                )
                resp.raise_for_status()
                logger.info(
                    "[%s] Incident Report dispatched (%s) -> Server response: %s",
                    self.client_id,
                    trigger_type.value,
                    resp.json().get("incident_id"),
                )
        except Exception as exc:
            logger.error("[%s] Failed to send IncidentReport to Server: %s", self.client_id, exc)

    def _maybe_post_alert(
        self,
        event_type: str,
        predicted_class: str,
        is_ood: bool,
        mitigated: bool,
        confidence: float,
        subgraph: AnonymizedSubgraph,
        details: Dict[str, Any],
        alert_uid: str,
    ) -> bool:
        """Send at most one alert every 1.2 s. Returns True if this alert was sent."""
        now = time.time()
        if (now - self._last_alert_push_ts) < 1.2:
            return False
        self._last_alert_push_ts = now
        ev = AlertTelemetryEvent(
            client_id=self.client_id,
            domain=self.domain,
            event_type=event_type,
            predicted_class=predicted_class,
            is_ood=is_ood,
            mitigated=mitigated,
            confidence=round(confidence, 4),
            subgraph=subgraph,
            details=details,
            alert_uid=alert_uid,
        )
        try:
            with httpx.Client(timeout=4.0, trust_env=False) as client:
                client.post(f"{self.server_http_url}/api/clients/alert", json=ev.model_dump())
        except Exception as exc:
            logger.warning("[%s] Alert not delivered: %s", self.client_id, exc)
        return True

    def _emit_local(self, msg: Dict[str, Any]) -> None:
        if self.on_local_event:
            try:
                self.on_local_event(msg)
            except Exception:
                pass
