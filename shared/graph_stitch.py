"""Graph helpers shared by Server retraining and Edge local FL training."""
from __future__ import annotations

from typing import Any, Dict, List, Sequence, Tuple

import numpy as np
import torch
from torch_geometric.data import Data

from shared.config import EDGE_FEATURE_COLS

CLASS_PROTOTYPE_GRAPHS = 112  # windows built to describe one added class


def strip_to_core_data(g: Data) -> Data:
    """Normalize PyG Data to uniform (x, edge_index, edge_attr, y) keys for safe batching."""
    return Data(
        x=g.x.detach().clone().float(),
        edge_index=g.edge_index.detach().clone().long(),
        edge_attr=g.edge_attr.detach().clone().float(),
        y=g.y.detach().clone().long(),
    )


def stitch_attack_subgraph_with_normal_bg(
    atk_sub: Data,
    normal_bg: Data,
    label_id: int,
    rng: np.random.Generator,
    noise_std: float = 0.08,
    attack_share: float = 0.5,
) -> Data:
    """Reconstruct a full 35-48 edge training window by stitching an anonymized XAI attack subgraph
    with a public Normal background graph from server_base_replay.pt.

    This bridges Subgraph-Only Privacy (pruned attack edges from Edge) with full-window inference
    on client2 and client3 without ever exporting client1's internal Normal topology!
    """
    n_bg_nodes = normal_bg.x.size(0)
    n_atk_nodes = atk_sub.x.size(0)
    bg_ei = normal_bg.edge_index.clone()
    bg_ea = normal_bg.edge_attr.clone()

    total_e = int(rng.integers(35, 43))
    target_atk_e = max(1, int(round(total_e * attack_share)))

    n_bg_e = bg_ei.size(1)
    keep_bg = min(n_bg_e, total_e - target_atk_e)
    if keep_bg < n_bg_e and keep_bg > 0:
        idx_bg = torch.tensor(rng.choice(n_bg_e, size=keep_bg, replace=False), dtype=torch.long)
        bg_ei = bg_ei[:, idx_bg]
        bg_ea = bg_ea[idx_bg]

    # Add mild feature-space augmentation to attack subgraph edges
    atk_ei = atk_sub.edge_index.clone()
    atk_ea = atk_sub.edge_attr.clone()
    n_atk_e = atk_ei.size(1)
    if n_atk_e > 0:
        idx_atk = torch.tensor(
            rng.choice(n_atk_e, size=target_atk_e, replace=(target_atk_e > n_atk_e)),
            dtype=torch.long,
        )
        atk_ei = atk_ei[:, idx_atk]
        atk_ea = atk_ea[idx_atk] + torch.tensor(
            rng.normal(0.0, noise_std, size=(target_atk_e, atk_ea.size(1))), dtype=torch.float32
        )

    # Connect attack subgraph's target hub (last node) onto a hub node in the Normal graph
    # while creating distinct source node indices offset by n_bg_nodes
    shifted_atk_ei = atk_ei + n_bg_nodes
    combined_ei = torch.cat([bg_ei, shifted_atk_ei], dim=1)
    combined_ea = torch.cat([bg_ea, atk_ea], dim=0)

    # Recompute exact 4-dim node features consistently across the stitched graph
    unique_nodes, relabeled = torch.unique(combined_ei, return_inverse=True)
    new_ei = relabeled.view(2, -1)
    total_nodes = int(unique_nodes.numel())
    total_edges_f = float(new_ei.size(1))

    srate_col = EDGE_FEATURE_COLS.index("srate")
    drate_col = EDGE_FEATURE_COLS.index("drate")
    ea_np = combined_ea.numpy()
    ei_np = new_ei.numpy()

    node_feats = np.zeros((total_nodes, 4), dtype=np.float32)
    for n_idx in range(total_nodes):
        sent_mask = ei_np[0] == n_idx
        rcvd_mask = ei_np[1] == n_idx
        node_feats[n_idx, 0] = float(sent_mask.sum()) / max(1.0, total_edges_f)
        node_feats[n_idx, 1] = float(rcvd_mask.sum()) / max(1.0, total_edges_f)
        node_feats[n_idx, 2] = float(ea_np[sent_mask, srate_col].mean()) if sent_mask.any() else 0.0
        node_feats[n_idx, 3] = float(ea_np[rcvd_mask, drate_col].mean()) if rcvd_mask.any() else 0.0

    node_feats += rng.normal(0.0, noise_std * 0.4, size=node_feats.shape).astype(np.float32)
    x = torch.tensor(node_feats, dtype=torch.float32)

    return Data(
        x=x,
        edge_index=new_ei,
        edge_attr=combined_ea,
        y=torch.tensor([label_id], dtype=torch.long),
    )


def split_train_val(items: Sequence[Any]) -> Tuple[List[Any], List[Any]]:
    """Every 4th item goes to validation, so both parts cover early AND late attack windows."""
    items = list(items)
    if len(items) < 4:
        return items, items  # too few distinct windows: validation is NOT independent here
    return [g for i, g in enumerate(items) if i % 4 != 1], [g for i, g in enumerate(items) if i % 4 == 1]


def build_class_graphs(
    subgraphs: Sequence[Data], normal_graphs: Sequence[Data], label_id: int, count: int, seed: int, noise_std: float = 0.07
) -> List[Data]:
    """Full training windows = shared anonymized attack subgraphs + this site's OWN Normal traffic.

    Live windows range from a few attack flows padded with benign ones (6 of 35) to almost only attack
    flows (36 of 39). Every subgraph is therefore used with attack shares spread evenly over that whole
    range (denser at both ends), instead of random ones that could miss, for example, the first moment.
    """
    if not subgraphs or not normal_graphs:
        return []
    rng = np.random.default_rng(seed)
    per_subgraph = int(np.ceil(count / len(subgraphs)))
    steps = (np.arange(per_subgraph) + 0.5) / per_subgraph
    shares = 0.12 + 0.83 * np.sin(0.5 * np.pi * steps) ** 2
    return [
        stitch_attack_subgraph_with_normal_bg(
            subgraphs[i % len(subgraphs)],
            normal_graphs[int(rng.integers(0, len(normal_graphs)))],
            label_id=label_id,
            rng=rng,
            noise_std=noise_std,
            attack_share=float(shares[i // len(subgraphs)]),
        )
        for i in range(count)
    ]
