"""Convert torch state dicts to/from JSON-serialisable dicts of nested lists."""
import torch


def pt_to_dict(model_weights) -> dict:
    return {layer: tensor.tolist() for layer, tensor in model_weights.items()}


def dict_to_pt(model_weights: dict) -> dict:
    return {layer: torch.tensor(values) for layer, values in model_weights.items()}

