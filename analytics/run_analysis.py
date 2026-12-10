"""Analysis orchestration; database configuration is resolved only at runtime."""
from warehouse.connection import create_db_engine
from .features import build_features
from .normalize import zscore
from .elbow import calculate_elbow
from .kmeans_model import fit_model
from .evaluation import evaluate
from .insight import summarize


def run_analysis():
    engine = create_db_engine()
    try:
        features = build_features(engine)
    finally:
        engine.dispose()
    normalized, params = zscore(features)
    elbow = calculate_elbow(normalized)
    k = next((
        row["K"] for index, row in enumerate(elbow[1:], 1)
        if row["WCSS"] <= elbow[index - 1]["WCSS"] * .5
    ), 3)
    labels, centroids = fit_model(normalized, k)
    silhouette, dbi = evaluate(normalized[["Mean_Harga", "Std_Harga"]], labels.Cluster)
    summary, insight = summarize(features, labels)
    return dict(
        features=features, normalized=normalized, normalization_params=params,
        elbow_data=elbow, k_optimal=k, labels=labels, centroids=centroids,
        silhouette=silhouette, dbi=dbi, cluster_summary=summary, insight_text=insight,
    )
