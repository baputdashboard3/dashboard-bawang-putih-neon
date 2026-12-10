from sklearn.cluster import KMeans
# inertia_ sklearn adalah WCSS untuk K dari 1 sampai batas maksimum.
# Menghasilkan kurva pembanding jumlah klaster, bukan memilih K secara langsung.
def calculate_elbow(normalized, max_k=10):
    # Dua fitur sudah dinormalisasi. Baris dengan fitur hilang dibuang tanpa imputasi.
    x=normalized[["Mean_Harga","Std_Harga"]].dropna(); rows=[]
    # Secara bawaan, uji K=1 sampai 10, dibatasi jumlah baris yang tersedia.
    # WCSS ialah jumlah kuadrat jarak setiap titik ke pusat klasternya.
    # Nilai lebih kecil berarti lebih rapat, tetapi biasanya turun saat K bertambah.
    # Sepuluh inisialisasi dan seed tetap membantu perbandingan saat demonstrasi.
    for k in range(1,min(max_k,len(x))+1): rows.append({"K":k,"WCSS":KMeans(n_clusters=k,n_init=10,random_state=42).fit(x).inertia_})
    return rows
