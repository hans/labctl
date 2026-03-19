"""
labctl basic demo — iris classifier comparison

Shows 3 analysis arms running concurrently, each blocked by a different thing:
  Arm A: "Logistic regression"  — blocked by compute    (computing → waiting-on-me)
  Arm B: "Random forest sweep"  — blocked by compute    (computing → waiting-on-me, takes longer)
  Arm C: "Feature importance"   — blocked by Claude     (waiting-on-claude → waiting-on-me)

Each arm generates a matplotlib figure that gets attached as an artifact and
embedded in the batch report.

Requires:
  labctl serve            (running in another terminal)
  scikit-learn, matplotlib  (uv pip install scikit-learn matplotlib)

Usage:
  .venv/bin/python demo/01_basic/demo_flow.py
"""

import sys
import threading
import time
from pathlib import Path

import matplotlib
import matplotlib.pyplot as plt
import requests
from sklearn.datasets import load_iris
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import ConfusionMatrixDisplay, confusion_matrix
from sklearn.model_selection import GridSearchCV, cross_val_score, train_test_split

matplotlib.use("Agg")  # non-interactive backend — no display needed

BASE = "http://localhost:8450"
PROJECT = "iris"
ARTIFACTS = Path.home() / ".labctl" / "artifacts"


# ── API helper ─────────────────────────────────────────────────────────────────

def api(method, path, **kwargs):
    try:
        r = requests.request(method, BASE + path, **kwargs)
        r.raise_for_status()
        return r.json()
    except requests.ConnectionError:
        print(f"\n[ERROR] Cannot connect to labctl server at {BASE}")
        print("        Start it with:  labctl serve")
        sys.exit(1)


def save_fig(task_id: str, name: str) -> Path:
    """Save current matplotlib figure to the labctl artifacts dir."""
    dest = ARTIFACTS / task_id
    dest.mkdir(parents=True, exist_ok=True)
    path = dest / name
    plt.savefig(path, dpi=120, bbox_inches="tight")
    plt.close()
    return path


def attach_plot(task_id: str, path: Path, description: str):
    api("post", f"/tasks/{task_id}/artifacts", json={
        "artifact_type": "plot",
        "path": str(path),
        "description": description,
    })


# ── Analysis arms ──────────────────────────────────────────────────────────────

def arm_a(task_id):
    """Logistic regression baseline — blocked by compute."""
    print(f"[A] Fitting logistic regression on iris... ({task_id})")
    time.sleep(4)

    iris = load_iris()
    X_train, X_test, y_train, y_test = train_test_split(
        iris.data, iris.target, test_size=0.3, random_state=42
    )
    clf = LogisticRegression(max_iter=200)
    clf.fit(X_train, y_train)

    scores = cross_val_score(clf, iris.data, iris.target, cv=5)
    acc, std = scores.mean(), scores.std()

    # Confusion matrix plot
    cm = confusion_matrix(y_test, clf.predict(X_test))
    fig, ax = plt.subplots(figsize=(5, 4))
    ConfusionMatrixDisplay(cm, display_labels=iris.target_names).plot(ax=ax, colorbar=False)
    ax.set_title(f"Logistic Regression — CV acc {acc:.3f} ± {std:.3f}")
    path = save_fig(task_id, "confusion_matrix.png")

    log = f"5-fold CV accuracy: {acc:.3f} ± {std:.3f}"
    api("post", f"/tasks/{task_id}/log", json={"content": log, "source": "demo"})
    attach_plot(task_id, path, "Confusion matrix (held-out test set)")
    api("patch", f"/tasks/{task_id}", json={"status": "waiting-on-me"})
    print(f"[A] {log} — plot attached → waiting-on-me")


def arm_b(task_id):
    """Random forest grid search — blocked by compute (longer run)."""
    print(f"[B] Running random forest grid search... ({task_id})")
    time.sleep(7)

    iris = load_iris()
    param_grid = {"n_estimators": [10, 50, 100], "max_depth": [2, 4, None]}
    gs = GridSearchCV(
        RandomForestClassifier(random_state=42), param_grid, cv=5, refit=True
    )
    gs.fit(iris.data, iris.target)

    # Heatmap of mean CV scores over the grid
    import numpy as np
    results = gs.cv_results_
    n_depths = len(param_grid["max_depth"])
    n_trees = len(param_grid["n_estimators"])
    scores_grid = gs.cv_results_["mean_test_score"].reshape(n_depths, n_trees)

    fig, ax = plt.subplots(figsize=(6, 4))
    im = ax.imshow(scores_grid, vmin=0.9, vmax=1.0, cmap="YlGn")
    ax.set_xticks(range(n_trees))
    ax.set_xticklabels(param_grid["n_estimators"])
    ax.set_yticks(range(n_depths))
    ax.set_yticklabels(["2", "4", "None"])
    ax.set_xlabel("n_estimators")
    ax.set_ylabel("max_depth")
    ax.set_title("Random Forest grid search — mean CV accuracy")
    for i in range(n_depths):
        for j in range(n_trees):
            ax.text(j, i, f"{scores_grid[i, j]:.3f}", ha="center", va="center", fontsize=9)
    plt.colorbar(im, ax=ax)
    path = save_fig(task_id, "grid_search_heatmap.png")

    log = f"Best: {gs.best_params_}. CV accuracy: {gs.best_score_:.3f}"
    api("post", f"/tasks/{task_id}/log", json={"content": log, "source": "demo"})
    attach_plot(task_id, path, "Grid search CV accuracy heatmap")
    api("patch", f"/tasks/{task_id}", json={"status": "waiting-on-me"})
    print(f"[B] {log} — plot attached → waiting-on-me")


def arm_c(task_id):
    """Feature importance analysis — simulating Claude doing the analysis."""
    print(f"[C] Claude analyzing feature importances... ({task_id})")
    time.sleep(3)

    iris = load_iris()
    rf = RandomForestClassifier(n_estimators=100, random_state=42)
    rf.fit(iris.data, iris.target)

    importances = rf.feature_importances_
    ranked_idx = importances.argsort()[::-1]
    names = [iris.feature_names[i] for i in ranked_idx]
    vals = importances[ranked_idx]

    # Horizontal bar chart
    fig, ax = plt.subplots(figsize=(6, 3))
    colors = ["#2196F3" if i == 0 else "#90CAF9" for i in range(len(names))]
    ax.barh(names[::-1], vals[::-1], color=colors[::-1])
    ax.set_xlabel("Mean decrease in impurity")
    ax.set_title("Feature importances — Random Forest (iris)")
    ax.set_xlim(0, vals[0] * 1.2)
    for i, (n, v) in enumerate(zip(names[::-1], vals[::-1])):
        ax.text(v + 0.005, i, f"{v:.3f}", va="center", fontsize=9)
    plt.tight_layout()
    path = save_fig(task_id, "feature_importances.png")

    summary = ", ".join(f"{n}: {v:.3f}" for n, v in zip(names, vals))
    log = f"Feature importances (descending): {summary}"
    api("post", f"/tasks/{task_id}/log", json={"content": log, "source": "claude-code"})
    attach_plot(task_id, path, "Feature importance bar chart")
    api("patch", f"/tasks/{task_id}", json={"status": "waiting-on-me"})
    print(f"[C] Feature importances logged — plot attached → waiting-on-me")


# ── Main ───────────────────────────────────────────────────────────────────────

def main():
    print("=" * 60)
    print("labctl demo — iris classifier comparison")
    print("=" * 60)
    print()

    demo_script = str(Path(__file__).resolve())

    # Register all three tasks up front
    a = api("post", "/tasks", json={
        "name": "Logistic regression baseline",
        "project": PROJECT,
        "status": "computing",
        "source": "demo",
        "description": "5-fold CV of logistic regression on iris dataset",
        "script_path": demo_script,
    })
    b = api("post", "/tasks", json={
        "name": "Random forest sweep",
        "project": PROJECT,
        "status": "computing",
        "source": "demo",
        "description": "Grid search over n_estimators and max_depth",
        "tmux_session": "iris-rf",
    })
    c = api("post", "/tasks", json={
        "name": "Feature importance analysis",
        "project": PROJECT,
        "status": "waiting-on-claude",
        "source": "claude-code",
        "description": "Claude ranks iris features by RF importance",
        "script_path": demo_script,
    })

    print(f"Registered: {a['id']}  {b['id']}  {c['id']}")
    print(f"Dashboard:  {BASE}/dashboard")
    print()

    # Run all three arms concurrently
    threads = [
        threading.Thread(target=arm_a, args=(a["id"],), daemon=True),
        threading.Thread(target=arm_b, args=(b["id"],), daemon=True),
        threading.Thread(target=arm_c, args=(c["id"],), daemon=True),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    print()
    print("All arms complete — generating batch report...")

    report = api("post", "/reports", json={
        "project": PROJECT,
        "statuses": ["waiting-on-me", "done", "failed"],
        "format": "html",
    })

    print(f"\nReport: {report['report_path']}")
    print(f"URL:    {report['report_url']}")


if __name__ == "__main__":
    main()
