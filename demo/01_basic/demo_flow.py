"""
labctl basic demo — iris classifier comparison

Shows 3 analysis arms running concurrently, each blocked by a different thing:
  Arm A: "Logistic regression"  — blocked by compute    (computing → waiting-on-me)
  Arm B: "Random forest sweep"  — blocked by compute    (computing → waiting-on-me, takes longer)
  Arm C: "Feature importance"   — blocked by Claude     (waiting-on-claude → waiting-on-me)

Requires:
  1. labctl server running:  labctl serve
  2. (optional) scikit-learn: pip install scikit-learn
     Without sklearn, the demo uses simulated results but the workflow is identical.

Usage:
  python demo/01_basic/demo_flow.py
"""

import random
import sys
import threading
import time

import requests

BASE = "http://localhost:8450"
PROJECT = "iris"


# ── sklearn is optional — fall back to simulated results ──────────────────────

try:
    from sklearn.datasets import load_iris
    from sklearn.ensemble import RandomForestClassifier
    from sklearn.linear_model import LogisticRegression
    from sklearn.model_selection import GridSearchCV, cross_val_score

    SKLEARN = True
except ImportError:
    SKLEARN = False
    print("[demo] scikit-learn not installed — using simulated results\n")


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


# ── Analysis arms ──────────────────────────────────────────────────────────────

def arm_a(task_id):
    """Logistic regression baseline — blocked by compute."""
    print(f"[A] Fitting logistic regression on iris... ({task_id})")
    time.sleep(4)

    if SKLEARN:
        iris = load_iris()
        scores = cross_val_score(
            LogisticRegression(max_iter=200), iris.data, iris.target, cv=5
        )
        acc, std = scores.mean(), scores.std()
    else:
        acc, std = round(random.uniform(0.94, 0.98), 3), round(random.uniform(0.01, 0.03), 3)

    log = f"5-fold CV accuracy: {acc:.3f} ± {std:.3f}"
    api("post", f"/tasks/{task_id}/log", json={"content": log, "source": "demo"})
    api("patch", f"/tasks/{task_id}", json={"status": "waiting-on-me"})
    print(f"[A] {log} → waiting-on-me")


def arm_b(task_id):
    """Random forest grid search — blocked by compute (longer run)."""
    print(f"[B] Running random forest grid search... ({task_id})")
    time.sleep(7)

    if SKLEARN:
        iris = load_iris()
        param_grid = {"n_estimators": [10, 50, 100], "max_depth": [2, 4, None]}
        gs = GridSearchCV(
            RandomForestClassifier(random_state=42), param_grid, cv=5
        )
        gs.fit(iris.data, iris.target)
        best_params = gs.best_params_
        acc = gs.best_score_
    else:
        best_params = {"max_depth": None, "n_estimators": 100}
        acc = round(random.uniform(0.95, 0.99), 3)

    log = f"Best params: {best_params}. CV accuracy: {acc:.3f}"
    api("post", f"/tasks/{task_id}/log", json={"content": log, "source": "demo"})
    api("patch", f"/tasks/{task_id}", json={"status": "waiting-on-me"})
    print(f"[B] {log} → waiting-on-me")


def arm_c(task_id):
    """Feature importance analysis — simulating Claude doing the analysis."""
    print(f"[C] Claude analyzing feature importances... ({task_id})")
    time.sleep(3)

    if SKLEARN:
        iris = load_iris()
        rf = RandomForestClassifier(n_estimators=100, random_state=42)
        rf.fit(iris.data, iris.target)
        ranked = sorted(
            zip(iris.feature_names, rf.feature_importances_),
            key=lambda x: x[1],
            reverse=True,
        )
        summary = ", ".join(f"{n}: {v:.3f}" for n, v in ranked)
    else:
        features = [
            ("petal length (cm)", 0.441),
            ("petal width (cm)", 0.419),
            ("sepal length (cm)", 0.095),
            ("sepal width (cm)", 0.045),
        ]
        summary = ", ".join(f"{n}: {v:.3f}" for n, v in features)

    log = f"Feature importances (descending): {summary}"
    api("post", f"/tasks/{task_id}/log", json={"content": log, "source": "claude-code"})
    api("patch", f"/tasks/{task_id}", json={"status": "waiting-on-me"})
    print(f"[C] {log} → waiting-on-me")


# ── Main ───────────────────────────────────────────────────────────────────────

def main():
    print("=" * 60)
    print("labctl demo — iris classifier comparison")
    print("=" * 60)
    print()

    # Register all three tasks up front
    a = api("post", "/tasks", json={
        "name": "Logistic regression baseline",
        "project": PROJECT,
        "status": "computing",
        "source": "demo",
        "description": "5-fold CV of logistic regression on iris dataset",
    })
    b = api("post", "/tasks", json={
        "name": "Random forest sweep",
        "project": PROJECT,
        "status": "computing",
        "source": "demo",
        "description": "Grid search over n_estimators and max_depth",
    })
    c = api("post", "/tasks", json={
        "name": "Feature importance analysis",
        "project": PROJECT,
        "status": "waiting-on-claude",
        "source": "claude-code",
        "description": "Claude ranks iris features by RF importance",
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
    print("All arms complete. Generating batch report...")

    report = api("post", "/reports", json={
        "project": PROJECT,
        "statuses": ["waiting-on-me", "done", "failed"],
        "format": "html",
    })

    print(f"\nReport saved: {report['report_path']}")
    print(f"Report URL:  {report['report_url']}")
    print()
    print(report["markdown"])


if __name__ == "__main__":
    main()
