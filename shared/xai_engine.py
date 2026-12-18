"""Hybrid Graph XAI Engine (Attention Rollout + GNNExplainer + Subgraph-Only Privacy pruning)."""
from __future__ import annotations

import copy
import time
from typing import Collection, Dict, List, Optional, Tuple

import numpy as np
import torch
import torch.nn.functional as F
from torch_geometric.data import Batch, Data
from torch_geometric.explain.algorithm.utils import set_masks

from shared.config import BLOCK_MIN_DEVIATION, BLOCK_MIN_FLOWS, BLOCK_MIN_SHARE_OF_TOP, GNN_EPOCHS
from shared.gat_model import BotnetGAT


# Reference UNSW-BoT-IoT Normal flow center in standardized 10-feature space
# (prevents inversion when attack flows exceed 50% of a live window!)
NORMAL_STD_BASELINE = torch.tensor(
    [0.08, -0.48, -0.81, -0.20, 0.01, -0.36, -1.00, 0.02, 0.11, -0.44],
    dtype=torch.float32,
)


@torch.no_grad()
def compute_attention_rollout(
    model: BotnetGAT,
    graph: Data,
    device: str | torch.device = "cpu",
) -> Tuple[torch.Tensor, float]:
    """Multi-edge-aware GATv2 Attention Rollout (<10ms CPU).

    Combines accumulated node-pair rollout, direct per-edge GATv2 attention weights (preserving
    distinct multi-edge scores between the same pair of nodes), and distance from the fixed
    UNSW Normal baseline (never inverts even when attack flows exceed 50% of a window).
    """
    model.eval()
    t0 = time.perf_counter()
    x = graph.x.to(device)
    ei_in = graph.edge_index.to(device)
    ea = graph.edge_attr.to(device) if graph.edge_attr is not None else None
    batch_vec = torch.zeros(x.size(0), dtype=torch.long, device=device)

    _, attn_list = model(x, ei_in, edge_attr=ea, batch=batch_vec, return_attention=True)
    num_nodes = x.size(0)
    num_edges = ei_in.size(1)
    rollout = torch.eye(num_nodes, device=device)

    direct_edge_att = torch.zeros(num_edges, device=device)
    direct_layers = 0

    for ei, alpha in attn_list:
        alpha_mean = alpha.mean(dim=-1)
        if num_edges > 0 and alpha_mean.numel() >= num_edges:
            direct_edge_att = direct_edge_att + alpha_mean[:num_edges]
            direct_layers += 1

        # Sum parallel edge attentions (exact GATv2 message-passing contribution from src -> dst:
        # softmax already normalizes across all incoming edges to each target node, so A_sum row-sums to ~1.0!)
        A_sum = torch.zeros((num_nodes, num_nodes), device=device)
        A_sum.index_put_((ei[1], ei[0]), alpha_mean, accumulate=True)
        A_res = 0.5 * A_sum + 0.5 * torch.eye(num_nodes, device=device)
        A_res = A_res / A_res.sum(dim=-1, keepdim=True).clamp(min=1e-6)
        rollout = torch.matmul(A_res, rollout)

    if num_edges == 0:
        scores = torch.zeros(0, device=device)
    else:
        def _norm01(t: torch.Tensor) -> torch.Tensor:
            span = float((t.max() - t.min()).item())
            if span < 1e-6:
                return torch.full_like(t, 0.5)
            return (t - t.min()) / (span + 1e-8)

        rollout_e = _norm01(rollout[ei_in[1], ei_in[0]])
        if direct_layers > 0:
            direct_e = _norm01(direct_edge_att / float(direct_layers))
            att_score = 0.5 * rollout_e + 0.5 * direct_e
        else:
            att_score = rollout_e

        if ea is not None and ea.numel() > 0:
            # Measure distance from FIXED Normal baseline (robust even if >50% of window is attack!)
            ref = NORMAL_STD_BASELINE.to(device)
            if ea.size(-1) == ref.numel():
                feat_dev = torch.norm(ea - ref.unsqueeze(0), dim=-1)
            else:
                feat_dev = torch.norm(ea, dim=-1)
            feat_score = _norm01(feat_dev)
            scores = _norm01(0.35 * att_score + 0.65 * feat_score)
        else:
            scores = att_score

    latency_ms = (time.perf_counter() - t0) * 1000.0
    return scores.detach().cpu(), latency_ms


def compute_gnn_explainer(
    model: BotnetGAT,
    graph: Data,
    epochs: int = GNN_EPOCHS,
    lr: float = 0.2,
    device: str | torch.device = "cpu",
    num_masks: int = 4,
    size_coeff: float = 0.1,
    entropy_coeff: float = 1.0,
    seed: int = 0,
) -> Tuple[torch.Tensor, float]:
    """GNNExplainer edge mask (Ying et al., 2019) for the class the model predicts.

    Edges reach the prediction through TWO paths in BotnetGAT: the edge encoder feeding the node
    features, and the GATv2 messages. PyG's GNNExplainer only masks the second one, so information
    leaks around the mask. Here one mask controls both paths.

    The optimization starts from a random mask, so `num_masks` masks are optimized at once (as a
    batch of identical graphs) and averaged, which makes the explanation repeatable.
    """
    t0 = time.perf_counter()
    num_edges = graph.num_edges
    if num_edges == 0:
        return torch.zeros(0), 0.0

    # Work on a private copy: set_masks() changes the model's layers, while the defense thread may be
    # using the same model at the same time.
    model = copy.deepcopy(model).to(device).eval().requires_grad_(False)
    batch = Batch.from_data_list(
        [Data(x=graph.x, edge_index=graph.edge_index, edge_attr=graph.edge_attr)] * num_masks
    ).to(device)
    with torch.no_grad():
        target = model(batch.x, batch.edge_index, batch.edge_attr, batch.batch).argmax(dim=-1)

    generator = torch.Generator().manual_seed(seed)
    mask = torch.nn.Parameter(
        (torch.randn(num_masks * num_edges, generator=generator) * 0.1).to(device)
    )
    optimizer = torch.optim.Adam([mask], lr=lr)
    for _ in range(epochs):
        optimizer.zero_grad()
        weight = mask.sigmoid()
        set_masks(model, mask, batch.edge_index, apply_sigmoid=True)
        emb = model.encode_graph(
            batch.x, batch.edge_index, batch.edge_attr, batch.batch, edge_weight=weight
        )
        entropy = -weight * torch.log(weight + 1e-9) - (1 - weight) * torch.log(1 - weight + 1e-9)
        loss = (
            F.cross_entropy(model.classifier(emb), target, reduction="sum")
            + size_coeff * weight.sum()
            + entropy_coeff * entropy.mean() * num_masks
        )
        loss.backward()
        optimizer.step()

    scores = mask.detach().sigmoid().view(num_masks, num_edges).mean(dim=0).cpu()
    scores = (scores - scores.min()) / (scores.max() - scores.min() + 1e-8)
    return scores, (time.perf_counter() - t0) * 1000.0


def compute_hybrid_xai(
    model: BotnetGAT,
    graph: Data,
    gnn_epochs: int = GNN_EPOCHS,
    device: str | torch.device = "cpu",
) -> Tuple[torch.Tensor, float]:
    """Combine GNNExplainer (0.6) + Attention Rollout (0.4) for high-fidelity incident subgraphs."""
    rollout_scores, lat_att = compute_attention_rollout(model, graph, device=device)
    try:
        gnn_scores, lat_gnn = compute_gnn_explainer(
            model, graph, epochs=gnn_epochs, device=device
        )
        hybrid = 0.6 * gnn_scores + 0.4 * rollout_scores
        min_s, max_s = hybrid.min(), hybrid.max()
        hybrid = (hybrid - min_s) / (max_s - min_s + 1e-8)
        return hybrid, lat_att + lat_gnn
    except Exception:
        return rollout_scores, lat_att


@torch.no_grad()
def eval_subgraph_metrics(
    model: BotnetGAT,
    graph: Data,
    edge_scores: torch.Tensor,
    target_cls: int,
    threshold: float = 0.5,
    device: str | torch.device = "cpu",
    keep_ratio: Optional[float] = None,
) -> Dict[str, Optional[float]]:
    """Quality of an explanation, with p = probability of `target_cls`:

    - fidelity_plus  = p(full graph) - p(graph WITHOUT the important edges); higher is better.
    - fidelity_minus = p(full graph) - p(ONLY the important edges); lower is better.
    - sparsity       = % of edges left out of the explanation.
    - hit_rate       = % of the real attack edges that are in the explanation (needs graph.edge_y).

    Important edges = score > threshold, or the top `keep_ratio` share. Always use the same keep_ratio
    when comparing methods: all these metrics change with the number of edges kept.
    """
    model.eval()
    num_edges = graph.num_edges
    if num_edges == 0 or edge_scores.numel() == 0:
        return {
            "probability": 0.0,
            "fidelity_plus": 0.0,
            "fidelity_minus": 0.0,
            "sparsity": 0.0,
            "hit_rate": None,
            "important_edge_count": 0,
        }

    scores = edge_scores.to(device)
    if keep_ratio is not None:
        important_mask = torch.zeros(num_edges, dtype=torch.bool, device=device)
        important_mask[torch.topk(scores, k=max(1, round(keep_ratio * num_edges))).indices] = True
    else:
        important_mask = scores > threshold
        if important_mask.sum() == 0:
            important_mask[scores.argmax()] = True
        if important_mask.sum() == num_edges and num_edges > 1:
            important_mask[scores.argmin()] = False

    x = graph.x.to(device)
    ei = graph.edge_index.to(device)
    ea = graph.edge_attr.to(device) if graph.edge_attr is not None else None

    def prob(edge_mask: torch.Tensor) -> float:
        """Probability of the class on the subgraph made of these edges (isolated nodes removed)."""
        if not bool(edge_mask.any()):
            return 0.0
        nodes, relabeled = torch.unique(ei[:, edge_mask], return_inverse=True)
        out = model(x[nodes], relabeled.view(2, -1), edge_attr=ea[edge_mask] if ea is not None else None)
        return float(torch.softmax(out, dim=-1)[0, min(target_cls, out.size(-1) - 1)])

    p_full = prob(torch.ones_like(important_mask))
    num_important = int(important_mask.sum())

    hit_rate: Optional[float] = None
    if getattr(graph, "edge_y", None) is not None:
        is_attack = graph.edge_y.to(device) == 1
        if bool(is_attack.any()):
            hit_rate = 100.0 * float((is_attack & important_mask).sum()) / float(is_attack.sum())

    return {
        "probability": round(p_full, 4),
        "fidelity_plus": round(p_full - prob(~important_mask), 4),
        "fidelity_minus": round(p_full - prob(important_mask), 4),
        "sparsity": round(100.0 * (1.0 - num_important / num_edges), 2),
        "hit_rate": round(hit_rate, 2) if hit_rate is not None else None,
        "important_edge_count": num_important,
    }


def extract_important_subgraph(
    graph: Data,
    edge_scores: torch.Tensor,
    threshold: float = 0.45,
    min_edges: int = 4,
    max_keep_ratio: float = 0.55,
) -> Tuple[Data, torch.Tensor]:
    """Subgraph-Only Privacy pruning: keep ONLY XAI-important + high-anomaly attack edges.

    Prunes benign internal domain edges (typically 45%-75% reduction) before anonymization
    and export to Cloud, directly implementing XAI-guided Data Minimization.
    """
    num_edges = graph.num_edges
    if num_edges == 0:
        return graph.clone(), torch.zeros(0, dtype=torch.bool)

    scores = edge_scores.detach().cpu().float()
    # Combine XAI edge score with deviation from fixed Normal baseline so live unknown attacks
    # (which haven't been trained yet) still retain their true malicious edges cleanly!
    if graph.edge_attr is not None and graph.edge_attr.numel() > 0:
        ea_cpu = graph.edge_attr.detach().cpu().float()
        if ea_cpu.size(-1) == NORMAL_STD_BASELINE.numel():
            feat_norm = torch.norm(ea_cpu - NORMAL_STD_BASELINE.unsqueeze(0), dim=-1)
        else:
            feat_norm = torch.norm(ea_cpu, dim=-1)
        fn_min, fn_max = feat_norm.min(), feat_norm.max()
        feat_norm_scaled = (feat_norm - fn_min) / (fn_max - fn_min + 1e-8)
        combined = 0.55 * scores + 0.45 * feat_norm_scaled
    else:
        combined = scores

    mask = combined >= threshold
    max_edges = max(min_edges, int(np.floor(num_edges * max_keep_ratio)))
    min_req = min(num_edges, min_edges)

    if int(mask.sum().item()) < min_req:
        top_idx = torch.topk(combined, k=min_req).indices
        mask = torch.zeros(num_edges, dtype=torch.bool)
        mask[top_idx] = True
    elif int(mask.sum().item()) > max_edges:
        top_idx = torch.topk(combined, k=max_edges).indices
        mask = torch.zeros(num_edges, dtype=torch.bool)
        mask[top_idx] = True

    kept_edge_index = graph.edge_index[:, mask]
    unique_nodes, relabeled = torch.unique(kept_edge_index, return_inverse=True)
    new_edge_index = relabeled.view(2, -1)
    new_x = graph.x[unique_nodes].clone()
    new_edge_attr = graph.edge_attr[mask].clone() if graph.edge_attr is not None else None

    sub = Data(
        x=new_x,
        edge_index=new_edge_index,
        edge_attr=new_edge_attr,
    )
    if hasattr(graph, "ip_list") and graph.ip_list:
        sub.ip_list = [graph.ip_list[int(i)] for i in unique_nodes.tolist()]
    return sub, mask


def extract_top_source_ips(
    graph: Data,
    edge_scores: torch.Tensor,
    top_k: int = 2,
    trusted_ips: Collection[str] = (),
) -> List[str]:
    """Return the raw IPs to block (runs on the Edge, BEFORE anonymization).

    An IP is returned only if it is not a trusted device, sent at least BLOCK_MIN_FLOWS flows that
    deviate clearly from Normal, and its score is close enough to the worst offender's score.
    """
    if not hasattr(graph, "ip_list") or not graph.ip_list or graph.num_edges == 0:
        return []

    deviation = torch.norm(graph.edge_attr.detach().cpu() - NORMAL_STD_BASELINE, dim=-1)
    weights = 0.5 * edge_scores.detach().cpu() + 0.5 * deviation / (deviation.max() + 1e-8)

    ip_scores: Dict[str, float] = {}
    ip_flows: Dict[str, int] = {}
    for edge_idx, src_idx in enumerate(graph.edge_index[0].tolist()):
        src_ip = str(graph.ip_list[src_idx])
        if src_ip in trusted_ips or float(deviation[edge_idx]) < BLOCK_MIN_DEVIATION:
            continue
        ip_scores[src_ip] = ip_scores.get(src_ip, 0.0) + float(weights[edge_idx])
        ip_flows[src_ip] = ip_flows.get(src_ip, 0) + 1

    if not ip_scores:
        return []
    cutoff = BLOCK_MIN_SHARE_OF_TOP * max(ip_scores.values())
    ranked = sorted(ip_scores.items(), key=lambda kv: kv[1], reverse=True)
    return [ip for ip, sc in ranked if sc >= cutoff and ip_flows[ip] >= BLOCK_MIN_FLOWS][:top_k]


def benchmark_xai_with_threads(
    model: BotnetGAT,
    graph: Data,
    method: str,
    num_threads: int,
    gnn_epochs: int = GNN_EPOCHS,
    device: str | torch.device = "cpu",
) -> Tuple[torch.Tensor, float]:
    """Run XAI method with controlled CPU thread budget (e.g. 1 thread Edge vs all threads Cloud)."""
    prev_threads = torch.get_num_threads()
    try:
        if str(device) == "cpu":
            torch.set_num_threads(max(1, int(num_threads)))
        if method == "GNNExplainer":
            return compute_gnn_explainer(model, graph, epochs=gnn_epochs, device=device)
        return compute_attention_rollout(model, graph, device=device)
    finally:
        if str(device) == "cpu":
            torch.set_num_threads(prev_threads)
