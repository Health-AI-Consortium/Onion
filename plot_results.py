"""Plot test accuracy of the flat vs hierarchical MNIST runs against each other."""

import glob
import json

import matplotlib.pyplot as plt


def leaf_accuracies(metrics):
    """Collect all leaf `test_accuracy` values from a (possibly nested) metrics dict."""
    if "test_accuracy" in metrics:
        return [metrics["test_accuracy"]]
    return [acc for v in metrics.values() for acc in leaf_accuracies(v)]


def load(pattern):
    path = glob.glob(pattern)[0]
    with open(path) as f:
        result = json.loads(json.load(f)["data"][0]["result"])
    metrics = result["metrics"]
    rounds = sorted(metrics, key=lambda r: int(r.split()[-1]))
    return [leaf_accuracies(metrics[r]) for r in rounds]


runs = {
    "flat (4 clients, 1 server)": load("flat_*.json"),
    "hierarchical (2x2 clients)": load("hierarchical_*.json"),
}

fig, ax = plt.subplots(figsize=(6, 4))
for (label, per_round), color in zip(runs.items(), ["tab:blue", "tab:orange"]):
    x = range(len(per_round))
    means = [sum(accs) / len(accs) for accs in per_round]
    ax.plot(x, means, marker="o", color=color, label=label)
    for i, accs in enumerate(per_round):
        ax.scatter([i] * len(accs), accs, color=color, alpha=0.3, s=15)

ax.set_xlabel("round")
ax.set_ylabel("test accuracy")
ax.set_xticks(range(max(len(r) for r in runs.values())))
ax.set_title("MNIST: flat vs hierarchical FL")
ax.grid(alpha=0.3)
ax.legend()
fig.tight_layout()
fig.savefig("accuracy_comparison.png", dpi=150)
plt.show()
