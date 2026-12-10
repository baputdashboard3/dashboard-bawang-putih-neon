from sklearn.metrics import silhouette_score, davies_bouldin_score
# Silhouette makin besar biasanya makin baik; DBI makin kecil biasanya makin baik.
def evaluate(x, labels): return silhouette_score(x,labels), davies_bouldin_score(x,labels)
