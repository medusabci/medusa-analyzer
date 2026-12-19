"""EEG graph feature identifiers shared by extraction and plotting."""

CONNECTIVITY_IDS = ("aec", "iac", "plv", "pli", "wpli")
GLOBAL_METRICS = {"assortativity", "complexity", "density", "efficiency", "modularity",
                  "path_length", "transitivity"}
GRAPH_METRICS = GLOBAL_METRICS | {"betweenness_centrality", "clustering_coefficient",
                                  "degree", "eigen_centrality", "participation_coefficient"}


def graph_metric_id(feature):
    metric, _, source = feature.rpartition("_")
    return metric if source in CONNECTIVITY_IDS and metric in GRAPH_METRICS else feature
