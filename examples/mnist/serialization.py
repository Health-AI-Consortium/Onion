"""Convert torch state dicts to/from JSON-serialisable dicts of nested lists."""
import base64
import json

import torch


def pt_to_dict(model_weights) -> dict:
    return {layer: tensor.tolist() for layer, tensor in model_weights.items()}


def dict_to_pt(model_weights: dict) -> dict:
    return {layer: torch.tensor(values) for layer, values in model_weights.items()}


def encode_config(config: dict) -> str:
    """Base64-encode a config dict so it survives being passed as a command-line argument."""
    return base64.b64encode(json.dumps(config).encode()).decode()
