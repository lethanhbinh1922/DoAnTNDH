"""Local Graph Storage & Replay Buffer for each Edge Client (edge_storage/<client_id>/)."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import torch
from torch_geometric.data import Data
from torch_geometric.loader import DataLoader

from shared.config import BASE_CLASS_NAMES, EDGE_STORAGE_DIR
from shared.anonymizer import deserialize_graph
from shared.gat_model import BotnetGAT, compute_file_sha256
from shared.graph_stitch import CLASS_PROTOTYPE_GRAPHS, build_class_graphs, split_train_val, strip_to_core_data
from shared.ood_engine import DualSpaceOODEngine
from shared.schemas import PrototypeBankPayload, SerializedGraph


class LocalGraphStore:
    """Manages local_graphs.pt and scaler_meta.json strictly on the Edge Client."""

    def __init__(self, client_id: str, storage_root: Optional[Path] = None) -> None:
        self.client_id = client_id
        self.root = (storage_root or EDGE_STORAGE_DIR) / client_id
        self.root.mkdir(parents=True, exist_ok=True)
        self.graphs_path = self.root / "local_graphs.pt"
        self.meta_path = self.root / "scaler_meta.json"

        self.graphs: List[Data] = []
        self.train_graphs: List[Data] = []
        self.test_graphs: List[Data] = []
        self.scaler_meta: Dict[str, Any] = {}
        self.file_sha256: str = ""
        # Classes learned after v1: {class_id: {"train": [...], "val": [...]}}
        self.class_replay_path = self.root / "class_replay.json"
        self.class_replay: Dict[int, Dict[str, List[Data]]] = {}
        self.class_replay_sha256: str = ""

        # Auto-load if already provisioned on disk
        if self.graphs_path.exists():
            self.load_from_disk()
        if self.class_replay_path.exists():
            self.set_class_replay(json.loads(self.class_replay_path.read_text(encoding="utf-8")))

    def set_class_replay(self, payload: Dict[str, Any], train_count: int = 44, val_count: int = 16) -> None:
        """Build training windows for the added classes: shared anonymized attack subgraphs from the
        Server + this client's own Normal graphs. Without them FedAvg forgets those classes, because
        the local CSV graphs only contain the 4 base classes."""
        normal_train = [g for g in self.train_graphs if int(g.y.item()) == 0]
        normal_val = [g for g in self.test_graphs if int(g.y.item()) == 0]
        seed = int(hashlib.sha256(self.client_id.encode("utf-8")).hexdigest()[:8], 16)
        replay: Dict[int, Dict[str, List[Data]]] = {}
        for cid_str, bundle in payload.get("classes", {}).items():
            cid = int(cid_str)
            subs = [
                deserialize_graph(SerializedGraph.model_validate(sg), label_id=cid)
                for sg in bundle["subgraphs"]
            ]
            sub_train, sub_val = split_train_val(subs)
            replay[cid] = {
                "train": build_class_graphs(sub_train, normal_train, cid, train_count, seed + cid),
                "val": build_class_graphs(sub_val, normal_val, cid, val_count, seed + cid + 1000),
                "proto": build_class_graphs(
                    subs, normal_train, cid, CLASS_PROTOTYPE_GRAPHS, seed + cid + 2000
                ),
            }
        self.class_replay = replay
        self.class_replay_sha256 = str(payload.get("sha256", ""))
        self.class_replay_path.write_text(json.dumps(payload), encoding="utf-8")

    def clear_class_replay(self) -> None:
        self.class_replay = {}
        self.class_replay_sha256 = ""
        self.class_replay_path.unlink(missing_ok=True)

    def get_class_replay_graphs(self, split: str, num_classes: int) -> List[Data]:
        return [g for cid, b in sorted(self.class_replay.items()) if cid < num_classes for g in b[split]]

    def save_provisioned_bytes(
        self,
        raw_bytes: bytes,
        expected_sha256: Optional[str] = None,
        scaler_meta: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        self.graphs_path.write_bytes(raw_bytes)
        actual_sha = compute_file_sha256(self.graphs_path)
        if expected_sha256 and actual_sha != expected_sha256:
            self.graphs_path.unlink(missing_ok=True)
            raise ValueError(
                f"SHA-256 mismatch for {self.client_id} graphs: expected {expected_sha256}, got {actual_sha}"
            )
        if scaler_meta:
            self.meta_path.write_text(json.dumps(scaler_meta, indent=2), encoding="utf-8")
        return self.load_from_disk()

    def load_from_disk(self) -> Dict[str, Any]:
        if not self.graphs_path.exists():
            return {"loaded": False, "total": 0, "train": 0, "test": 0}

        loaded = torch.load(self.graphs_path, map_location="cpu", weights_only=False)
        self.graphs = list(loaded)
        self.train_graphs = [g for g in self.graphs if getattr(g, "split", "train") == "train"]
        self.test_graphs = [g for g in self.graphs if getattr(g, "split", "test") == "test"]
        if not self.test_graphs and len(self.graphs) > 10:
            cut = int(len(self.graphs) * 0.8)
            self.train_graphs = self.graphs[:cut]
            self.test_graphs = self.graphs[cut:]

        self.file_sha256 = compute_file_sha256(self.graphs_path)
        if self.meta_path.exists():
            self.scaler_meta = json.loads(self.meta_path.read_text(encoding="utf-8"))

        return {
            "loaded": True,
            "total": len(self.graphs),
            "train": len(self.train_graphs),
            "test": len(self.test_graphs),
            "sha256": self.file_sha256,
        }

    def has_data(self) -> bool:
        return len(self.graphs) > 0

    def get_train_loader(
        self, batch_size: int = 32, shuffle: bool = True, num_classes: int = len(BASE_CLASS_NAMES)
    ) -> DataLoader:
        graphs = self.train_graphs + self.get_class_replay_graphs("train", num_classes)
        return DataLoader([strip_to_core_data(g) for g in graphs], batch_size=batch_size, shuffle=shuffle)

    def get_test_loader(self, batch_size: int = 32) -> DataLoader:
        return DataLoader(self.test_graphs, batch_size=batch_size, shuffle=False)

    def compute_local_prototypes(
        self,
        model: BotnetGAT,
        class_names: Optional[List[str]] = None,
        version: int = 1,
        device: str = "cpu",
    ) -> PrototypeBankPayload:
        """Compute 128-dim GAT + 10-dim behavioral prototypes strictly on Edge (0 B data exported)."""
        names = list(class_names or BASE_CLASS_NAMES)
        source = (self.train_graphs or self.graphs) + self.get_class_replay_graphs("proto", len(names))
        ood = DualSpaceOODEngine(class_names=list(class_names or BASE_CLASS_NAMES), version=version)
        return ood.fit_from_graphs(
            model=model,
            graphs=source,
            class_names=list(class_names or BASE_CLASS_NAMES),
            version=version,
            device=device,
        )

    def sample_known_attack_test_graphs(
        self,
        model: BotnetGAT,
        max_samples: int = 15,
        device: str = "cpu",
    ) -> List[Tuple[int, str, Data]]:
        """Sample correctly predicted known attack graphs (DDoS/DoS/Recon) with edge_y ground truth."""
        source = self.test_graphs if self.test_graphs else self.graphs
        per_cls_limit = max(1, max_samples // 3)
        counts: Dict[int, int] = {1: 0, 2: 0, 3: 0}
        selected: List[Tuple[int, str, Data]] = []

        model.eval()
        with torch.no_grad():
            for g in source:
                true_cls = int(g.y.item())
                if true_cls not in (1, 2, 3):
                    continue
                if counts[true_cls] >= per_cls_limit:
                    continue
                b_vec = torch.zeros(g.num_nodes, dtype=torch.long, device=device)
                pred = (
                    model(g.x.to(device), g.edge_index.to(device), edge_attr=g.edge_attr.to(device), batch=b_vec)
                    .argmax(dim=-1)
                    .item()
                )
                if int(pred) == true_cls:
                    cname = BASE_CLASS_NAMES[true_cls]
                    selected.append((true_cls, cname, g))
                    counts[true_cls] += 1
                if len(selected) >= max_samples:
                    break
        return selected
