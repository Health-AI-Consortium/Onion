import numpy as np
import torch
from torch.nn import CrossEntropyLoss
from torch.optim import Adam
from torch.utils.data import DataLoader, TensorDataset

from .model import get_model


def train_locally(config, model_weights, data):
    """Train on this client's local MNIST data (proof of concept).

    ``model_weights`` is a torch state dict (or None for a fresh model); ``data`` is
    ``((x_train, y_train), (x_test, y_test))``. Optional config keys: ``seed``, ``lr``,
    ``epochs``, ``batch_size`` and ``max_samples`` (subsample, for quick tests).
    Returns ``{"model_weights": state_dict, "sample_size": int, "metrics": dict}``.
    """
    config = config or {}

    seed = config.get("seed", 7)
    torch.manual_seed(seed)
    np.random.seed(seed)

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")

    model = get_model(config)
    if model_weights:
        model.load_weights(model_weights)
    model = model.to(device)

    (x_train, y_train), (x_test, y_test) = data
    max_samples = config.get("max_samples")
    if max_samples:
        x_train, y_train = x_train[:max_samples], y_train[:max_samples]
        x_test, y_test = x_test[:max_samples], y_test[:max_samples]

    x_train = torch.from_numpy(np.array(x_train)).to(torch.float32).div(255.0).unsqueeze(1)
    y_train = torch.from_numpy(np.array(y_train)).to(torch.long)
    x_test = torch.from_numpy(np.array(x_test)).to(torch.float32).div(255.0).unsqueeze(1)
    y_test = torch.from_numpy(np.array(y_test)).to(torch.long)

    train_dataset = TensorDataset(x_train, y_train)
    train_loader = DataLoader(train_dataset, batch_size=config.get("batch_size", 64), shuffle=True)

    criterion = CrossEntropyLoss()
    optimizer = Adam(model.parameters(), lr=config.get("lr", 1e-3))

    epochs = config.get("epochs", 1)
    metrics = {}
    for epoch in range(1, epochs + 1):
        model.train()
        running_loss = 0.0
        for xb, yb in train_loader:
            xb, yb = xb.to(device), yb.to(device)
            optimizer.zero_grad()
            loss = criterion(model(xb), yb)
            loss.backward()
            optimizer.step()
            running_loss += loss.item() * xb.size(0)
        metrics[f"train_loss_epoch_{epoch}"] = running_loss / len(train_dataset)

    model.eval()
    with torch.no_grad():
        correct = (model(x_test.to(device)).argmax(dim=1) == y_test.to(device)).sum().item()
    metrics["test_accuracy"] = correct / len(y_test)

    weights = {k: v.cpu() for k, v in model.get_weights().items()}
    return {"model_weights": weights, "sample_size": len(train_dataset), "metrics": metrics}
